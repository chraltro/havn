"""What somebody a mask applies to may save in a model.

The rows of a model are chosen when it is built, by the system, on the real
values. ``SELECT name FROM hr WHERE salary > 900000`` shows no salary, and
tells who has one. The query page refuses that filter to those who see the
salary masked, and a model they save follows the same rule.

The rule goes by what a column is made of, and not by its name, through the
models as their files are and not only as they were last built. A change that
makes a column of another model masked is refused as well when that model
already filters on it: the two could otherwise be saved one after the other.

The order of the rows tells as much as which rows are there. A table comes out
as it was written, and ``row_number() OVER (ORDER BY salary)`` writes it by
salary, whatever its own column shows. So a window over a masked column is
refused like ORDER BY. What only fills a column (a CASE, ``arg_max``, a list in
the order of the salary) is saved: that column is hidden, in the same way in
every row.

Somebody who may not run Python has been promised that masks hold everywhere.
For them grouping by a masked column is refused too, and DISTINCT and UNION:
rows that end up together have the same value, and one of them can be a value
the author put there.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any, Iterable

import duckdb
import sqlglot
from sqlglot import exp
from sqlglot.optimizer.scope import walk_in_scope

from havn.engine.masking import SIMPLE_VIEW
from havn.engine.no_python import is_no_python

from .origins import _OUTSIDE, _Tracer, _sets, reaches_outside
from .rewrite import GovernanceError, viewer_policies
from .trace import Origin, function_name, joins_of, resolve
from .viewer import Viewer, viewer_from_user

logger = logging.getLogger("havn.governance")

Column = tuple[str, str]  # ("schema.table", "column"), lowercased
#: Stands for a filter that could not be followed.
_SOMETHING = "a column havn cannot follow"
#: What a SQL macro does beyond giving a value back: it sorts the rows, makes more of them, reads a table or stops the build.
_ACTS = re.compile(r"\b(?:over|order|select|unnest|error|query|query_table)\b|\(\s*from\b", re.IGNORECASE)


class _Deciding(_Tracer):
    """What decides which rows a query has, and in which order: everything the query page refuses a masked column in."""

    #: Whether what decides which rows end up together counts too.
    together = False
    #: The macros that do more than give a value back.
    acting: frozenset[str] = frozenset()

    def conditions(self, scope: Any) -> Iterable[Origin]:
        node = scope.expression
        yield from self.arranged(scope)
        if self.together and isinstance(node, exp.Select) and node.args.get("distinct"):
            yield from self.outputs(scope)
        if isinstance(node, (exp.Except, exp.Intersect)) or (self.together and isinstance(node, exp.Union) and node.args.get("distinct")):
            for side in scope.union_scopes:
                yield from (self.output(side, i) for i in range(len(side.expression.selects)))
        held: list[exp.Expression] = []
        if isinstance(node, exp.SetOperation):
            names = self.names(node)
            for one in node.args["order"].expressions if node.args.get("order") else []:
                key = one.this
                if _is_all(key):
                    yield from self.outputs(scope)
                    continue
                place = int(key.name) - 1 if isinstance(key, exp.Literal) and key.is_int else (
                    names.index(key.name.lower()) if isinstance(key, exp.Column) and key.name.lower() in names else -1)
                yield self.output(scope, place) if 0 <= place < len(names) else Origin(known=False)
        elif isinstance(node, exp.Select):
            held = [node.args[k].this for k in ("where", "having", "qualify") if node.args.get(k)]
            for join in joins_of(node):
                if join.args.get("on"):
                    held.append(join.args["on"])
                if join.args.get("using"):
                    yield Origin(known=False)
            if group := node.args.get("group"):
                plain = list(group.find_all(exp.Column)) if _sets(group) else list(group.expressions)
                if group.args.get("all"):
                    plain += [s for s in node.selects if not s.find(exp.AggFunc)]
                held += [g for g in plain if self.together or not self.keeps(scope, g)]
            if (distinct := node.args.get("distinct")) and distinct.args.get("on"):
                held.append(distinct.args["on"])
            if node.args.get("order"):
                keys = [o.this for o in node.args["order"].expressions]
                held += node.selects if any(map(_is_all, keys)) else keys
            held += [node.args[k] for k in ("limit", "offset") if node.args.get(k)]
        for one in held:
            yield self.expression(scope, one)

    def arranged(self, scope: Any) -> Iterable[Origin]:
        """What the windows of ``scope`` sort and split its rows by, and what a macro that sorts them is given."""
        for part in walk_in_scope(scope.expression):
            if isinstance(part, exp.Window):
                by = [*(part.args.get("partition_by") or []), *(o.this for o in getattr(part.args.get("order"), "expressions", []))]
                if spec := part.args.get("spec"):
                    by += [spec.args[k] for k in ("start", "end") if isinstance(spec.args.get(k), exp.Expression)]
                if any(map(_is_all, by)):
                    yield Origin(known=False)
                for one in by:
                    yield self.expression(scope, one)
            elif isinstance(part, exp.Func) and function_name(part) in self.acting:
                yield self.expression(scope, part)

    def worked_out(self, reads_the_same: Any, counted_openly: Any) -> set[str]:
        """The hidden columns some output of the query is worked out from, or mixed with a value of the query's own.

        ``reads_the_same`` says whether the rows with one value of a column are shown alike, and
        ``counted_openly`` whether a count of its values is shown.
        """
        found: set[str] = set()
        for index, select in enumerate(self.root.expression.selects):
            counted = select.find(exp.Count) if isinstance(self.root.expression, exp.Select) and self.counts(self.root, select) else None
            hides = reads_the_same if counted is None else counted_openly
            hidden = {s for s in self.output(self.root, index).sources if hides(*s)}
            if not hidden:
                continue
            if counted is not None:
                given = counted.this.expressions if isinstance(counted.this, exp.Distinct) else [counted.this]
                held = [self.value(self.root, g) for g in given]
            else:
                held = [self.output_value(self.root, index)]
            if any(h is None or "filled" in h[1] or not all(hides(*s) for s in h[0]) for h in held):
                found |= {c for _, c in hidden}
        return found


def _is_all(key: Any) -> bool:
    """Whether ``key`` is the ALL of ORDER BY ALL."""
    return isinstance(key, (exp.Var, exp.Star)) or (isinstance(key, exp.Column) and not key.table and key.name.upper() == "ALL")


class _Project:
    """The SQL models of a project as their files are, and which of their columns a viewer sees masked."""

    def __init__(self, conn: duckdb.DuckDBPyConnection, vp: Any, models: dict[str, Any]) -> None:
        from havn.engine.sql_analysis import fetch_column_catalog

        from .lineage import load_model_lineage, with_inlined

        self.vp, self.models, self.catalog = vp, models, vp.snapshot.catalog
        self.columns = with_inlined(fetch_column_catalog(conn), load_model_lineage(conn))
        self.masked: set[Column] = {
            (f"{p['schema_name']}.{p['table_name']}".lower(), p["column_name"].lower()) for p in vp.masks}
        self.opaque = {".".join(k) for k in vp.opaque}
        #: Hidden from everybody on the simple view's pages, where a count of them is shown.
        self.on_pages: set[Column] = {(f"{p['schema_name']}.{p['table_name']}".lower(), p["column_name"].lower())
                                      for p in vp.masks if p.get("origin") == SIMPLE_VIEW}
        #: Those of them that are text: there the same value reads the same in every row.
        self.stand_ins: set[Column] = {(f"{p['schema_name']}.{p['table_name']}".lower(), p["column_name"].lower())
                                       for p in vp.masks if p.get("origin") == SIMPLE_VIEW and p["method"] != "null"}
        self.sql_only = is_no_python(vp.viewer)
        self.acting = _acting(conn)
        self.trees: dict[str, exp.Expression | None] = {}
        self.seen: set[str] = set()

    def plain(self, node: exp.Func) -> bool:
        """Whether a function works on its arguments only."""
        from havn.engine.ai.gate import built_in_functions

        name = function_name(node)
        if name in _OUTSIDE:
            return False
        if name in self.catalog.macros:
            return self.catalog.macros[name].parsed and not self.catalog.macro_closure(name)
        return not isinstance(node, (exp.Anonymous, exp.AnonymousAggFunc)) or name in built_in_functions()

    def read(self, name: str) -> None:
        """Take ``name`` as its file has it: its columns, and which of them are made of a masked one."""
        from .lineage import trace_columns

        model = self.models.get(name)
        if model is None or name in self.seen:
            return
        self.seen.add(name)
        for up in model.depends_on:
            self.read(up.lower())
        declass = {c.lower() for c in model.declassified}
        self.trees[name] = tree = self.parsed(model.query)
        record = trace_columns(tree.sql(dialect="duckdb"), self.columns, list(model.depends_on)) if tree is not None else None
        calls = {c for c in (record or {}).get("calls", []) if self.catalog.macro_closure(c)}
        if record is None or not record["traced"] or calls:
            if self.hidden_behind(model) and "*" not in declass:
                self.opaque.add(name)
            return
        if record["columns"]:
            self.columns[name] = list(record["columns"])
        for column, entry in record["columns"].items():
            if "*" not in declass and column not in declass and any(self.hides(t, c) for t, c in entry["sources"]):
                self.masked.add((name, column))
                for kind in (self.on_pages, self.stand_ins):
                    if any((t, c) in kind for t, c in entry["sources"]):
                        kind.add((name, column))

    def parsed(self, query: str) -> exp.Expression | None:
        try:
            tree = sqlglot.parse_one(query, read="duckdb")
        except (sqlglot.errors.SqlglotError, RecursionError):
            return None
        if not isinstance(tree, exp.Query):
            return None
        self.catalog.canonicalize(tree)
        return tree

    def hides(self, table: str, column: str) -> bool:
        return (table, column) in self.masked or table in self.opaque

    def hidden_behind(self, model: Any) -> bool:
        reads = {d.lower() for d in model.depends_on}
        for up in list(reads):
            reads |= {".".join(k) for k in self.vp.snapshot.behind(tuple(up.split(".", 1)))} if "." in up else set()
        return bool(reads & ({t for t, _ in self.masked} | self.opaque))

    def refused(self, name: str) -> set[str]:
        """The masked columns that decide which rows model ``name`` has, and in which order."""
        self.read(name)
        model, tree = self.models[name], self.trees.get(name)
        if tree is not None and self.sql_only and self.reads_hidden_by_macro(tree):
            return {_SOMETHING}
        if not self.hidden_behind(model):
            return set()
        if tree is not None and (named := self.names_columns(tree)):
            return named
        if name in self.opaque or tree is None:
            # Nobody it is masked for can read an opaque table. How many rows it has is another matter.
            return {_SOMETHING} if self.sql_only else set()
        return self._decided(tree, model)

    def grouped(self, name: str) -> set[str]:
        """The masked columns that decide which rows of model ``name`` end up as one."""
        model, tree = self.models[name], self.trees.get(name)
        return self._decided(tree, model, together=True) if tree is not None and self.hidden_behind(model) else set()

    def _decided(self, tree: exp.Expression, model: Any, together: bool = False) -> set[str]:
        tracer = self._tracer(tree, model)
        if tracer is None:
            return {_SOMETHING}
        follow, qualified = tracer
        follow.together = together
        try:
            origins = follow.run(qualified)
        except Exception as e:  # noqa: BLE001 - not followed is an answer here
            logger.debug("Could not follow the filters of a model: %s", e)
            return {_SOMETHING}
        named = {c for t, c in origins.conditions if self.hides(t, c)}
        return named or (set() if origins.known else {_SOMETHING})

    def _tracer(self, tree: exp.Expression, model: Any) -> tuple[_Deciding, exp.Expression] | None:
        found = resolve(tree, self.columns, list(model.depends_on))
        if found is None:
            return None
        follow = _Deciding(found[0], self.columns, self.plain)
        follow.acting = self.acting
        return follow, found[1]

    def mixed(self, name: str) -> set[str]:
        """The columns hidden by a stand-in that model ``name`` works something out from, or puts values of its own among.

        Rows with the same stand-in have the same value, so one written in the query would name the rest.
        """
        model, tree = self.models[name], self.trees.get(name)
        if tree is None or not self.on_pages or not self.hidden_behind(model) or (tracer := self._tracer(tree, model)) is None:
            return set()
        return tracer[0].worked_out(lambda t, c: (t, c) in self.stand_ins, lambda t, c: (t, c) in self.on_pages)

    def names_columns(self, tree: exp.Expression) -> set[str]:
        """The masked columns a PIVOT makes column names of."""
        by = {c.name.lower() for p in tree.find_all(exp.Pivot) if not p.args.get("unpivot")
              for e in p.expressions if not isinstance(e, exp.In) for c in e.find_all(exp.Column)}
        return by & {c for _, c in self.masked}

    def reads_hidden_by_macro(self, tree: exp.Expression) -> bool:
        """Whether ``tree`` calls a macro that reads a table with something masked in it, or a view on one."""
        behind = {k for f in tree.find_all(exp.Func) for k in self.catalog.macro_closure(function_name(f))}
        hidden = {t for t, _ in self.masked} | self.opaque
        return any({".".join(k) for k in self.vp.snapshot.behind(key)} & hidden for key in behind)

    def checked_by(self, name: str, checks: Iterable[str]) -> set[str]:
        """The masked columns among those that ``checks`` on table ``name`` tell of: a check that fails says something.

        That a column has no empty values, or no value twice, is not counted.
        """
        self.read(name)
        found: set[str] = set()
        for check in checks:
            if re.fullmatch(r"\s*(?:no_nulls|unique)\(\s*\w+\s*\)\s*|\s*row_count\b[^a-zA-Z(]*", check):
                continue
            try:
                tree = sqlglot.parse_one(f"SELECT {check}", read="duckdb")
            except (sqlglot.errors.SqlglotError, RecursionError):
                words = {w.lower() for w in re.findall(r"\w+", check)}
                found |= {c for t, c in self.masked if t == name and c in words}
                continue
            found |= {c.name.lower() for c in tree.find_all(exp.Column) if self.hides(name, c.name.lower())}
            self.catalog.canonicalize(tree)
            for table in tree.find_all(exp.Table):
                key = f"{table.db}.{table.name}".lower()
                self.read(key)
                names = {c.name.lower() for c in tree.find_all(exp.Column)}
                found |= {c for t, c in self.masked if t == key and c in names}
                if key in self.opaque:
                    found.add(_SOMETHING)
        return found

    def first_filter(self, name: str) -> set[str]:
        """The masked columns in the filter an incremental model has in its settings."""
        model = self.models[name]
        text = getattr(model, "incremental_filter", None)
        words = {w.lower() for w in re.findall(r"\w+", text or "")} | {str(getattr(model, "watermark", None) or "").lower()}
        if self.sql_only:  # a row goes when another with its key comes
            words |= {w.lower() for k in ("unique_key", "partition_by") for w in re.findall(r"\w+", str(getattr(model, k, None) or ""))}
        reads = {d.lower() for d in model.depends_on} | {name}
        return {c for t, c in self.masked if t in reads and c in words}

    def opened(self, name: str) -> set[str]:
        """The columns ``@declassify`` shows in model ``name`` that would be masked without it."""
        self.read(name)
        model, tree = self.models[name], self.trees.get(name)
        if not model.declassified:
            return set()
        if tree is None or name not in self.seen or not self.hidden_behind(model):
            return set()
        return {c for c in model.declassified if c != "*rows"}


def _acting(conn: duckdb.DuckDBPyConnection) -> frozenset[str]:
    """The SQL macros here that do more than give a value back, by themselves or through one they call."""
    try:
        bodies = conn.execute("SELECT lower(function_name), coalesce(macro_definition, '') FROM duckdb_functions() "
                              "WHERE function_type IN ('macro', 'table_macro') AND NOT internal").fetchall()
    except duckdb.Error:
        return frozenset()
    acting = {name for name, body in bodies if _ACTS.search(body)}
    while more := {name for name, body in bodies if name not in acting and {w.lower() for w in re.findall(r"\w+", body)} & acting}:
        acting |= more
    return frozenset(acting)


def reads_outside(tree: exp.Expression, catalog: Any, registered: frozenset[str] = frozenset()) -> bool:
    """Whether ``tree`` reads something that is not in this database: a file, an address, a setting."""
    from .catalog import is_cte_reference

    if reaches_outside(tree, catalog.macros):
        return True
    for table in tree.find_all(exp.Table):
        if table.db or is_cte_reference(table) or table.name.lower() in registered:
            continue
        # DuckDB opens a file when nothing else has the name.
        if isinstance(table.this, exp.Identifier) and re.search(r"[./\\*?:]", table.name) and catalog.resolve(table) is None:
            return True
        if isinstance(table.this, exp.Literal):
            return True
    return False


def _models(project_dir: Path, changes: dict[Path, str | None]) -> dict[str, Any]:
    """The SQL models of the project with ``changes`` made, a file at a time: one that is broken hides no other."""
    from havn.engine.transform.discovery import _sql_model
    from havn.textio import read_project_text

    root = (project_dir / "transform").resolve()
    files = {f.resolve() for f in root.rglob("*.sql")} | {f for f in changes if f.suffix == ".sql" and f.is_relative_to(root)}
    models = {}
    for file in sorted(files):
        try:
            text = changes[file] if file in changes else read_project_text(file)
            if text is not None:
                model = _sql_model(file, text, root)
                models[model.full_name.lower()] = model
        except Exception as e:  # noqa: BLE001 - it cannot be built either
            logger.debug("%s is not a model: %s", file, e)
    return models


def _sentence(columns: set[str], *, other: str = "") -> str:
    names = ", ".join(sorted(f"'{c}'" for c in columns - {_SOMETHING}))
    if not names:
        return (
            f"{other or 'This model'} reads a table with masked columns, and havn cannot tell whether it filters, "
            "sorts or joins on one of them. Write that part more simply, or ask somebody who sees the columns to save it.")
    start = f"This change makes {names} masked in {other}, which filters, sorts, ranks or joins on it. " if other else (
        f"Column {names} is masked for you, and this model filters, sorts, ranks or joins on it. ")
    return start + ("Which rows are left, or the order they come in, would tell what the column holds. "
                    "Ask somebody who sees it to save the model.")


def _sentence_together(columns: set[str], *, other: str = "") -> str:
    if columns == {_SOMETHING}:
        return _sentence(columns, other=other)
    names = ", ".join(sorted(f"'{c}'" for c in columns - {_SOMETHING}))
    start = f"This change makes {names} masked in {other}, which groups by it or keeps one of each. " if other else (
        f"Column {names} is masked for you, and this model groups by it or keeps one of each (GROUP BY, DISTINCT or UNION). ")
    return start + ("Which rows end up together would tell what the column holds. "
                    "Group by another column, such as an id, and take this one with any_value().")


def check_models(
    conn: duckdb.DuckDBPyConnection,
    viewer: Viewer | dict | None,
    project_dir: Path,
    changes: dict[Path, str | None],
) -> None:
    """Refuse ``changes`` (path to new text, None for a file that goes) that would tell ``viewer`` of a masked column.

    Raises GovernanceError. Somebody who may not run Python has nothing but
    SQL, so for them it is closed where Python would have been the way: a
    model reads no file, and opens no masked column with ``@declassify``.
    """
    v = viewer_from_user(viewer)
    vp = viewer_policies(conn, v, project_dir)
    project_dir = Path(project_dir).resolve()
    changes = {Path(f).resolve(): text for f, text in changes.items()}
    sql_only = is_no_python(v)
    if sql_only:
        for file, text in changes.items():
            _check_macros(conn, project_dir, file, text)
    if not (vp.masks or sql_only):
        return
    after = _Project(conn, vp, _models(project_dir, changes))
    for file, text in changes.items():
        if text and file.suffix in (".yml", ".yaml") and file.is_relative_to(project_dir / "contracts"):
            _check_contracts(after, text)
    own = {name for name, m in after.models.items() if Path(m.path).resolve() in changes}
    was: list[_Project] = []

    def before() -> _Project:
        if not was:
            was.append(_Project(conn, vp, _models(project_dir, {})))
        return was[0]

    def says_the_same(name: str) -> bool:
        """Whether the model has the query it had: a new description of what somebody else wrote tells nothing."""
        if name not in before().models:
            return False
        before().read(name)
        return (tree := before().trees.get(name)) is not None and tree == after.trees.get(name)

    for name in sorted(own):
        model = after.models[name]
        if sql_only:
            after.read(name)
            tree = after.trees.get(name)
            if tree is not None and any(t.db.lower() == "_havn" for t in tree.find_all(exp.Table)):
                raise GovernanceError("The _havn schema holds havn's own tables, with figures from columns that are masked for you. "
                                      "Only an administrator reads them.")
            if tree is None or reads_outside(tree, after.catalog):
                raise GovernanceError(
                    "This account cannot run Python, and a model it saves reads tables only: no files, addresses or settings.")
        if vp.masks and (refused := after.first_filter(name)):
            raise GovernanceError(_sentence(refused))
        if vp.masks and (refused := after.refused(name)) and not says_the_same(name):
            raise GovernanceError(_sentence(refused))
        if vp.masks and sql_only and not says_the_same(name):
            if refused := after.grouped(name):
                raise GovernanceError(_sentence_together(refused))
            if refused := after.mixed(name):
                raise GovernanceError(
                    f"Column {', '.join(sorted(repr(c) for c in refused))} is hidden from everybody in the simple view, and this model works something out "
                    "from it or puts a value of its own among it. The rows that then read the same would tell what the column holds. "
                    "Take the column as it is.")
            if any(function_name(f) == "error" for f in after.trees[name].find_all(exp.Func)) and after.hidden_behind(model):
                raise GovernanceError("This model reads a table with masked columns, and error() in it would tell what they hold "
                                      "by stopping the build. Leave error() out.")
        if vp.masks and (told := after.checked_by(name, [a for a, _severity in model.assertion_specs])):
            raise GovernanceError(_sentence(told).replace("filters, sorts, ranks or joins on it", "has a check on it"))
        if sql_only and (opened := after.opened(name)):
            raise GovernanceError(
                f"@declassify would show {', '.join(sorted(opened))} to everybody, and the column is masked for you. "
                "Ask an administrator to save the model.")
    if not vp.masks:
        return
    below = sorted(_below(after.models, own))
    for ask, say in ((_Project.refused, _sentence), *(((_Project.grouped, _sentence_together),) if sql_only else ())):
        for name, found in [(name, found) for name in below if (found := ask(after, name))]:
            if name in before().models:
                before().read(name)
                found = found - ask(before(), name)
            if found:
                raise GovernanceError(say(found, other=name))


def _check_macros(conn: duckdb.DuckDBPyConnection, project_dir: Path, file: Path, text: str | None) -> None:
    """A file in ``macros/`` runs as it is, as the system: for somebody with SQL only it makes macros and nothing else."""
    if not text or file.suffix != ".sql" or not file.is_relative_to(project_dir / "macros"):
        return
    try:
        kinds = [sqlglot.parse_one(s.query, read="duckdb") for s in duckdb.extract_statements(text)]
    except (duckdb.Error, sqlglot.errors.SqlglotError):
        kinds = [None]
    if not all(isinstance(k, exp.Create) and (k.args.get("kind") or "").upper() in ("MACRO", "FUNCTION") for k in kinds):
        raise GovernanceError("This account cannot run Python, and a file it saves in macros/ can only hold CREATE MACRO.")
    # A model that calls it was looked at before this change, and is not looked at again.
    bodies = [k.expression.sql(dialect="duckdb") for k in kinds]
    if any(_ACTS.search(body) or {w.lower() for w in re.findall(r"\w+", body)} & _acting(conn) for body in bodies):
        raise GovernanceError("This account cannot run Python, and a macro it saves works out one value from what it is given: "
                              "no SELECT, OVER, ORDER BY, unnest() or error() in it. Write that part in the model.")


def _check_contracts(project: _Project, text: str) -> None:
    import yaml

    try:
        contracts = (yaml.safe_load(text) or {}).get("contracts") or []
        checks = [(str(c.get("model") or "").lower(), [str(a) for a in c.get("assertions") or []]) for c in contracts]
    except (yaml.YAMLError, AttributeError, TypeError):
        return  # it does not run either
    for model, assertions in checks:
        if told := project.checked_by(model, assertions):
            names = ", ".join(sorted(f"'{c}'" for c in told))
            raise GovernanceError(
                f"Column {names} of {model} is masked for you, and a check on it tells what it holds. "
                "Ask somebody who sees it to save the check.")


def _below(models: dict[str, Any], changed: set[str]) -> set[str]:
    found: set[str] = set()
    while True:
        more = {n for n, m in models.items() if n not in found | changed
                and {d.lower() for d in m.depends_on} & (found | changed)}
        if not more:
            return found
        found |= more


def check_view(conn: duckdb.DuckDBPyConnection, vp: Any, tree: exp.Expression) -> None:
    """The same rule for a view somebody makes with SQL: it too is read without its filter being looked at again."""
    from types import SimpleNamespace

    if not vp.masks:
        return
    reads = [".".join(k) for k in vp.snapshot.catalog.reference_counts(tree)]
    model = SimpleNamespace(query=tree.sql(dialect="duckdb"), depends_on=reads, declassified={})
    project = _Project(conn, vp, {"": model})
    if refused := project.refused(""):
        raise GovernanceError(_sentence(refused).replace("this model", "this view").replace("save the model", "make it"))
    if project.sql_only and (refused := project.grouped("")):
        raise GovernanceError(_sentence_together(refused).replace("this model", "this view"))
