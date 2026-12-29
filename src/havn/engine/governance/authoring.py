"""What somebody a mask applies to may save in a model.

The rows of a model are chosen when it is built, by the system, on the real
values. ``SELECT name FROM hr WHERE salary > 900000`` shows no salary, and
tells who has one. The query page refuses that filter to those who see the
salary masked, and a model they save follows the same rule.

The rule goes by what a column is made of, and not by its name, through the
models as their files are and not only as they were last built. A change that
makes a column of another model masked is refused as well when that model
already filters on it: the two could otherwise be saved one after the other.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any, Iterable

import duckdb
import sqlglot
from sqlglot import exp

from havn.engine.no_python import is_no_python

from .origins import _OUTSIDE, _Tracer, _sets, reaches_outside
from .rewrite import GovernanceError, viewer_policies
from .trace import Origin, function_name, resolve
from .viewer import Viewer, viewer_from_user

logger = logging.getLogger("havn.governance")

Column = tuple[str, str]  # ("schema.table", "column"), lowercased
#: Stands for a filter that could not be followed.
_SOMETHING = "a column havn cannot follow"


class _Deciding(_Tracer):
    """What decides which rows a query has, and in which order: everything the query page refuses a masked column in."""

    def conditions(self, scope: Any) -> Iterable[Origin]:
        node = scope.expression
        if isinstance(node, (exp.Except, exp.Intersect)):
            for side in scope.union_scopes:
                yield from (self.output(side, i) for i in range(len(side.expression.selects)))
        held: list[exp.Expression] = []
        if isinstance(node, exp.SetOperation):
            names = self.names(node)
            for one in node.args["order"].expressions if node.args.get("order") else []:
                key = one.this
                place = int(key.name) - 1 if isinstance(key, exp.Literal) and key.is_int else (
                    names.index(key.name.lower()) if isinstance(key, exp.Column) and key.name.lower() in names else -1)
                yield self.output(scope, place) if 0 <= place < len(names) else Origin(known=False)
        elif isinstance(node, exp.Select):
            held = [node.args[k].this for k in ("where", "having", "qualify") if node.args.get(k)]
            for join in node.args.get("joins") or []:
                if join.args.get("on"):
                    held.append(join.args["on"])
                if join.args.get("using"):
                    yield Origin(known=False)
            if group := node.args.get("group"):
                plain = list(group.find_all(exp.Column)) if _sets(group) else list(group.expressions)
                held += [g for g in plain if not self.keeps(scope, g)]
            if (distinct := node.args.get("distinct")) and distinct.args.get("on"):
                held.append(distinct.args["on"])
            if node.args.get("order"):
                held += [o.this for o in node.args["order"].expressions]
            held += [node.args[k] for k in ("limit", "offset") if node.args.get(k)]
        for one in held:
            yield self.expression(scope, one)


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
        """The masked columns that decide which rows model ``name`` has."""
        self.read(name)
        model, tree = self.models[name], self.trees.get(name)
        if name in self.opaque or tree is None or not self.hidden_behind(model):
            return set()  # nobody it is masked for can read an opaque table
        found = resolve(tree, self.columns, list(model.depends_on))
        if found is None:
            return {_SOMETHING}
        try:
            origins = _Deciding(found[0], self.columns, self.plain).run(found[1])
        except Exception as e:  # noqa: BLE001 - not followed is an answer here
            logger.debug("Could not follow the filters of %s: %s", name, e)
            return {_SOMETHING}
        named = {c for t, c in origins.conditions if self.hides(t, c)}
        return named or (set() if origins.known else {_SOMETHING})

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
    start = f"This change makes {names} masked in {other}, which filters, sorts or joins on it. " if other else (
        f"Column {names} is masked for you, and this model filters, sorts or joins on it. ")
    return start + "Which rows are left would tell what the column holds. Ask somebody who sees it to save the model."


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
            _check_macros(project_dir, file, text)
    if not (vp.masks or sql_only):
        return
    after = _Project(conn, vp, _models(project_dir, changes))
    for file, text in changes.items():
        if text and file.suffix in (".yml", ".yaml") and file.is_relative_to(project_dir / "contracts"):
            _check_contracts(after, text)
    own = {name for name, m in after.models.items() if Path(m.path).resolve() in changes}
    for name in sorted(own):
        model = after.models[name]
        if sql_only:
            after.read(name)
            if (tree := after.trees.get(name)) is None or reads_outside(tree, after.catalog):
                raise GovernanceError(
                    "This account cannot run Python, and a model it saves reads tables only: no files, addresses or settings.")
        if vp.masks and (refused := after.refused(name) | after.first_filter(name)):
            raise GovernanceError(_sentence(refused))
        if vp.masks and (told := after.checked_by(name, [a for a, _severity in model.assertion_specs])):
            raise GovernanceError(_sentence(told).replace("filters, sorts or joins on it", "has a check on it"))
        if sql_only and (opened := after.opened(name)):
            raise GovernanceError(
                f"@declassify would show {', '.join(sorted(opened))} to everybody, and the column is masked for you. "
                "Ask an administrator to save the model.")
    if not vp.masks:
        return
    below = _below(after.models, own)
    now = {name: found for name in sorted(below) if (found := after.refused(name))}
    if now:
        before = _Project(conn, vp, _models(project_dir, {}))
        for name, found in now.items():
            if new := found - (before.refused(name) if name in before.models else set()):
                raise GovernanceError(_sentence(new, other=name))


def _check_macros(project_dir: Path, file: Path, text: str | None) -> None:
    """A file in ``macros/`` runs as it is, as the system: for somebody with SQL only it makes macros and nothing else."""
    if not text or file.suffix != ".sql" or not file.is_relative_to(project_dir / "macros"):
        return
    try:
        kinds = [sqlglot.parse_one(s.query, read="duckdb") for s in duckdb.extract_statements(text)]
    except (duckdb.Error, sqlglot.errors.SqlglotError):
        kinds = [None]
    if not all(isinstance(k, exp.Create) and (k.args.get("kind") or "").upper() in ("MACRO", "FUNCTION") for k in kinds):
        raise GovernanceError("This account cannot run Python, and a file it saves in macros/ can only hold CREATE MACRO.")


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
    if refused := _Project(conn, vp, {"": model}).refused(""):
        raise GovernanceError(_sentence(refused).replace("this model", "this view").replace("save the model", "make it"))
