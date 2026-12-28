"""Finding a column in one file: projections, relations, YAML, directives and config."""

from __future__ import annotations

import re
from bisect import bisect_right
from pathlib import Path
from typing import Any

from sqlglot import exp

from havn.engine.selectors import model_rel_path
from havn.engine.sql_analysis import (
    _CONFIG_PAREN,
    _CONFIG_SPACE,
    _LEGACY_CONFIG_PATTERN,
    relation_aliases,
)
from havn.textio import read_project_text

from .sites import (
    Blocker,
    COLUMNS_EXPR,
    CONFIG_EXPRESSION,
    OPAQUE_RELATION,
    PACKAGES_DIR,
    POSITION,
    RenameSite,
    STAR,
    UNION_BY_NAME,
    UNRESOLVED,
    YAML_MENTION,
)


_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

# Directories whose YAML files name columns in plain text.
_YAML_DIRS = ("metrics", "contracts")

# What stands before and after a key in block YAML: ``name:``, ``- name:``.
_YAML_BEFORE_KEY = re.compile(r"\s*(?:-\s+)*")
_YAML_AFTER_KEY = re.compile(r"\s*:(?:\s|$)")

# Directive lines that name columns in text ``strip_config_comments`` blanks
# before anything parses it, so no AST node ever points at them. They are
# scanned as plain file text instead, which needs no offset map: a match in
# the original file already is a file offset.
_DIRECTIVE_PREFIXES = (
    "@assert",
    "@col",
    "@grain",
    "-- assert:",
    "-- col:",
)


# @config keys whose value is a list of the model's own output columns. A
# rename that leaves ``unique_key=customer_id`` behind breaks an incremental
# merge, a snapshot or a microbatch on the next build.
_CONFIG_COLUMN_KEYS = frozenset({
    "unique_key",
    "partition_by",
    "event_time",
    "updated_at",
    "check_cols",
    "watermark",
})

# @config keys whose value is a SQL expression. A mention there may be the
# model's own column or an upstream's, which text matching cannot tell apart,
# so it is a blocker rather than an edit.
_CONFIG_EXPRESSION_KEYS = frozenset({"incremental_filter"})

# ``key=value`` pairs inside a config body; a value runs to the next
# ``, key=`` (same rule as sql_analysis._split_config_pairs).
_CONFIG_PAIR = re.compile(r"(\w+)\s*=\s*(.*?)\s*(?=,\s*\w+\s*=|$)", re.DOTALL)


# ---------------------------------------------------------------------------
# Offsets
# ---------------------------------------------------------------------------


def _line_starts(text: str) -> list[int]:
    starts = [0]
    for i, ch in enumerate(text):
        if ch == "\n":
            starts.append(i + 1)
    return starts


class _OffsetMap:
    """Translate an offset in a model's stripped query into a file offset.

    Both texts have the same number of lines, and every line that survived
    stripping is byte-identical, so the translation is a per-line shift. When
    the line counts disagree the map reports itself unusable rather than
    producing an offset that points at the wrong character.
    """

    def __init__(self, file_text: str, query: str) -> None:
        self._query_starts = _line_starts(query)
        self._file_starts = _line_starts(file_text)
        self.usable = len(self._query_starts) == len(self._file_starts)

    def to_file(self, offset: int) -> int:
        index = bisect_right(self._query_starts, offset) - 1
        if index < 0:
            index = 0
        return self._file_starts[index] + (offset - self._query_starts[index])


# ---------------------------------------------------------------------------
# Reading a model's shape
# ---------------------------------------------------------------------------


def _output_selects(parsed: exp.Expression) -> list[exp.Select]:
    """The SELECTs whose projections form the query's output columns.

    A set operation has one per branch: each branch names the output, so a
    rename has to reach all of them.
    """
    if isinstance(parsed, exp.Select):
        return [parsed]
    if isinstance(parsed, exp.Union):
        found: list[exp.Select] = []
        for side in (parsed.this, parsed.expression):
            if side is not None:
                found.extend(_output_selects(side))
        return found
    select = parsed.find(exp.Select)
    return [select] if select is not None else []


def _has_star(select: exp.Select) -> bool:
    """True when the projection expands a star, with or without EXCLUDE."""
    for projection in select.expressions:
        if isinstance(projection, exp.Star):
            return True
        if isinstance(projection, exp.Column) and isinstance(projection.this, exp.Star):
            return True
    return False


def _identifier_span(node: exp.Expression | None) -> tuple[int, int, int, int] | None:
    """``(line, col, start, end_exclusive)`` for an identifier node."""
    meta = getattr(node, "meta", None) or {}
    if "start" not in meta or "end" not in meta:
        return None
    return (
        int(meta.get("line", 0)),
        int(meta.get("col", 0)),
        int(meta["start"]),
        int(meta["end"]) + 1,
    )


def _unquote(text: str) -> str:
    if len(text) >= 2 and text[0] == '"' and text[-1] == '"':
        return text[1:-1]
    return text


def _defining_projections(
    select: exp.Select, column: str
) -> list[tuple[exp.Expression, bool]]:
    """Projections whose **output** is named ``column``.

    Returns ``(node, is_alias)``: ``node`` is the identifier that gives the
    output its name, which is the alias when there is one and the column
    identifier otherwise. The expression behind an alias is not inspected;
    ``COUNT(*) AS customer_id`` defines the column just as much as a plain
    projection does.
    """
    found: list[tuple[exp.Expression, bool]] = []
    for projection in select.expressions:
        if isinstance(projection, exp.Alias):
            if _unquote(projection.alias).lower() == column:
                found.append((projection.args.get("alias"), True))
            continue
        if not isinstance(projection, exp.Column) or isinstance(
            projection.this, exp.Star
        ):
            continue
        if _unquote(projection.name).lower() == column:
            found.append((projection.this, False))
    return found


def _source_projections(
    select: exp.Select,
    column: str,
    relations: set[str],
    aliases: dict[str, str],
    own_relations: set[str] | None = None,
) -> list[tuple[exp.Expression, str, bool]]:
    """Projections that **read** ``column`` out of one of ``relations``.

    Returns ``(node, output_name, is_alias)``: ``node`` is the identifier that
    names the output. ``relations`` holds lower-cased relation names; an empty
    set means "any relation".

    An unqualified projection is attributed through ``own_relations``, the
    relations this SELECT reads: with exactly one of them there is nothing to
    be ambiguous about, and with more than one the projection is left alone
    rather than assigned to a guess.
    """
    found: list[tuple[exp.Expression, str, bool]] = []
    for projection in select.expressions:
        inner = projection.this if isinstance(projection, exp.Alias) else projection
        if not isinstance(inner, exp.Column) or isinstance(inner.this, exp.Star):
            continue
        if _unquote(inner.name).lower() != column:
            continue
        if relations:
            qualifier = _unquote(inner.table or "").lower()
            if qualifier:
                if aliases.get(qualifier, qualifier) not in relations:
                    continue
            else:
                scope = own_relations or set()
                if len(scope) != 1 or not (scope & relations):
                    continue
        if isinstance(projection, exp.Alias):
            found.append(
                (projection.args.get("alias"), _unquote(projection.alias).lower(), True)
            )
        else:
            found.append((inner.this, column, False))
    return found


def _classify_projections(
    select: exp.Select, column: str, exposed: set[str], aliases: dict[str, str]
) -> tuple[bool, list[exp.Expression], list[tuple[exp.Expression, str]]]:
    """Split one SELECT's projections of ``column`` three ways.

    Returns ``(re_exported, same_name_aliases, renamed_aliases)``:

    - ``re_exported`` is True when the SELECT outputs the column under its own
      name, so whatever reads this relation sees the rename too.
    - ``same_name_aliases`` are ``x AS x`` alias identifiers, which have to be
      renamed alongside the reference for the name to keep travelling.
    - ``renamed_aliases`` are ``x AS other`` identifiers: the name stops here,
      so they are reported and never edited.
    """
    re_exported = False
    same_name: list[exp.Expression] = []
    renamed: list[tuple[exp.Expression, str]] = []
    own = _select_relations(select, aliases)
    for node, out_name, is_alias in _source_projections(
        select, column, exposed, aliases, own
    ):
        if not is_alias:
            re_exported = True
        elif out_name == column:
            same_name.append(node)
            re_exported = True
        else:
            renamed.append((node, out_name))
    return re_exported, same_name, renamed


def _combined_aliases(parsed: exp.Expression) -> dict[str, str]:
    """Local relation name to the thing it refers to, tables and CTEs alike."""
    tables, ctes, _ = relation_aliases(parsed)
    combined = dict(tables)
    combined.update(ctes)
    return combined


# ---------------------------------------------------------------------------
# The index
# ---------------------------------------------------------------------------


def is_package_path(path: str) -> bool:
    """True when ``path`` lives inside an installed package checkout.

    The path may be project-relative (the usual case) or absolute, so the test
    is on the parts rather than a prefix string: ``havn_packages_backup/x.sql``
    is not a package path.
    """
    return PACKAGES_DIR in Path(path).parts


def _site_from_span(
    model: Any,
    project_dir: Path | None,
    offsets: _OffsetMap,
    span: tuple[int, int, int, int],
    *,
    column: str,
    kind: str,
    clause: str,
    resolved: bool = True,
    needs_alias: bool = False,
) -> RenameSite | None:
    """Turn a query span into a file site, or None when the text disagrees.

    The check is the whole point: an offset that does not land on the
    identifier it claims to is a bug that would corrupt a file, so it is
    dropped here and reported as a blocker by the caller.
    """
    line, col, q_start, q_end = span
    if not offsets.usable:
        return None
    start = offsets.to_file(q_start)
    end = offsets.to_file(q_end - 1) + 1
    text = model.sql[start:end]
    if _unquote(text).lower() != column:
        return None
    return RenameSite(
        model=model.full_name,
        path=model_rel_path(model, project_dir),
        line=line,
        col=col,
        start=start,
        end=end,
        clause=clause,
        kind=kind,
        resolved=resolved,
        text=text,
        needs_alias=needs_alias,
    )


def _select_relations(select: exp.Select, aliases: dict[str, str]) -> set[str]:
    """The relations a SELECT reads directly, resolved through its aliases.

    Only its own FROM and JOINs: a nested subquery is a scope of its own and
    its sources do not feed this SELECT's star.
    """
    found: set[str] = set()
    # sqlglot 30 keys the FROM clause as ``from_``; older releases used
    # ``from``. Reading both keeps this working either way.
    for key in ("from_", "from", "joins"):
        node = select.args.get(key)
        if node is None:
            continue
        for part in node if isinstance(node, list) else [node]:
            relation = part.this if isinstance(part, (exp.From, exp.Join)) else part
            if isinstance(relation, exp.Subquery) and relation.alias:
                # A derived table is read under its alias; the tables inside
                # it belong to the subquery's scope, not this one.
                found.add(relation.alias.lower())
                continue
            for table in part.find_all(exp.Table):
                name = _unquote(table.name or "").lower()
                db = _unquote(table.db or "").lower()
                fqn = f"{db}.{name}" if db else name
                found.add(aliases.get(fqn, aliases.get(name, fqn)))
    return found


def _star_blocker(
    model: Any,
    path: str,
    select: exp.Select,
    exposed: set[str],
    aliases: dict[str, str],
    where: str,
) -> Blocker | None:
    """A blocker when ``select`` stars over a relation that carries the column.

    A star elsewhere in the model is not this rename's business, so the check
    is scoped to the relations that actually hold the renamed column.
    """
    if not _has_star(select):
        return None
    if not (_select_relations(select, aliases) & exposed):
        return None
    return Blocker(
        STAR,
        model.full_name,
        path,
        f"{where} expands SELECT * over a relation that carries the column, "
        "so there is no identifier to rename",
    )


def _scan_blockers(
    model: Any, project_dir: Path | None, parsed: exp.Expression
) -> list[Blocker]:
    """Model-wide constructs a reference index cannot see a column through."""
    path = model_rel_path(model, project_dir)
    found: list[Blocker] = []
    if any(parsed.find_all(exp.Columns)):
        found.append(
            Blocker(
                COLUMNS_EXPR,
                model.full_name,
                path,
                "uses COLUMNS(...), which expands to columns that are not written out",
            )
        )
    for union in parsed.find_all(exp.Union):
        if union.args.get("by_name"):
            found.append(
                Blocker(
                    UNION_BY_NAME,
                    model.full_name,
                    path,
                    "uses UNION BY NAME, which matches columns by name at run time",
                )
            )
            break
    for table in parsed.find_all(exp.Table):
        inner = table.this
        if isinstance(inner, exp.Func):
            found.append(
                Blocker(
                    OPAQUE_RELATION,
                    model.full_name,
                    path,
                    f"reads from {inner.sql(dialect='duckdb')}, whose SQL is not visible",
                )
            )
            break
    return found


def _yaml_sites(
    project_dir: Path | None, column: str
) -> tuple[list[RenameSite], list[Blocker]]:
    """Plain-text mentions of ``column`` in metrics/ and contracts/ YAML.

    A YAML file names columns in expressions havn never parses, so a match
    here is a word match, nothing stronger: ``amount`` may be another model's
    column, or a word in a description. It is listed and it blocks, and no
    rename rewrites it, ``force`` or not.
    """
    if project_dir is None:
        return [], []
    pattern = re.compile(rf"\b{re.escape(column)}\b", re.IGNORECASE)
    sites: list[RenameSite] = []
    blocked: list[Blocker] = []
    root = Path(project_dir)
    for folder in _YAML_DIRS:
        directory = root / folder
        if not directory.is_dir():
            continue
        for path in sorted(directory.iterdir()):
            if path.suffix not in (".yml", ".yaml") or not path.is_file():
                continue
            try:
                # The same reader apply_rename uses, so a BOM or CRLF file's
                # offsets line up when the splice is checked.
                text = read_project_text(path)
            except OSError:
                continue
            starts = _line_starts(text)
            rel = path.relative_to(root).as_posix()
            hits = 0
            for match in pattern.finditer(text):
                line = bisect_right(starts, match.start())
                # ``name:`` is the file's own word, whatever the columns are called.
                before = text[starts[line - 1]:match.start()]
                if _YAML_BEFORE_KEY.fullmatch(before) and _YAML_AFTER_KEY.match(text, match.end()):
                    continue
                sites.append(
                    RenameSite(
                        model="",
                        path=rel,
                        line=line,
                        col=match.start() - starts[line - 1] + 1,
                        start=match.start(),
                        end=match.end(),
                        clause="yaml",
                        kind="yaml",
                        resolved=False,
                        text=match.group(0),
                    )
                )
                hits += 1
            if hits:
                blocked.append(
                    Blocker(
                        YAML_MENTION,
                        "",
                        rel,
                        f"names the column in {hits} place{'' if hits == 1 else 's'}; "
                        "YAML is matched as text, so change it there by hand",
                    )
                )
    return sites, blocked


def _directive_sites(
    model: Any, root: Path | None, column: str
) -> list[RenameSite]:
    """Whole-word mentions of ``column`` on this model's directive lines.

    ``@assert``, ``@col`` and ``@grain`` name columns in text that
    ``strip_config_comments`` blanks out before the query is parsed, so the
    index that walks the AST cannot see them. Left behind, an ``@assert
    amount >= 0`` fails on the next build and a ``@col amount:`` silently
    documents a column that no longer exists.

    The offsets are into the original file, which is what a
    :class:`RenameSite` carries, so no offset map is involved.
    """
    text = getattr(model, "sql", "") or ""
    if not text:
        return []
    pattern = re.compile(rf"\b{re.escape(column)}\b", re.IGNORECASE)
    path = model_rel_path(model, root)
    sites: list[RenameSite] = []
    offset = 0
    for index, line in enumerate(text.split("\n"), start=1):
        stripped = line.lstrip()
        if any(stripped.startswith(prefix) for prefix in _DIRECTIVE_PREFIXES):
            for match in pattern.finditer(line):
                sites.append(
                    RenameSite(
                        model=model.full_name,
                        path=path,
                        line=index,
                        col=match.start() + 1,
                        start=offset + match.start(),
                        end=offset + match.end(),
                        clause="directive",
                        kind="directive",
                        resolved=True,
                        text=match.group(0),
                    )
                )
        offset += len(line) + 1
    return sites


def _config_sites(
    model: Any, root: Path | None, column: str
) -> tuple[list[RenameSite], list[Blocker]]:
    """Mentions of ``column`` in this model's ``@config`` column settings.

    ``unique_key``, ``partition_by``, ``event_time``, ``updated_at``,
    ``check_cols`` and ``watermark`` name the model's own output columns, and
    the config line is blanked before parsing like every directive, so the
    AST walk never sees them. An ``incremental_filter`` is an expression over
    the model's and its upstreams' columns alike, so a mention there is
    reported as a blocker instead of being guessed at.
    """
    text = getattr(model, "sql", "") or ""
    if not text:
        return [], []
    word = re.compile(rf"\b{re.escape(column)}\b", re.IGNORECASE)
    path = model_rel_path(model, root)
    starts = _line_starts(text)
    sites: list[RenameSite] = []
    blocked: list[Blocker] = []
    seen: set[int] = set()
    for pattern in (_CONFIG_PAREN, _CONFIG_SPACE, _LEGACY_CONFIG_PATTERN):
        for header in pattern.finditer(text):
            body_start = header.start(1)
            if body_start in seen:
                continue
            seen.add(body_start)
            for pair in _CONFIG_PAIR.finditer(header.group(1)):
                key = pair.group(1).lower()
                value_start = body_start + pair.start(2)
                hits = list(word.finditer(pair.group(2)))
                if not hits:
                    continue
                line = bisect_right(starts, value_start)
                if key in _CONFIG_EXPRESSION_KEYS:
                    blocked.append(
                        Blocker(
                            CONFIG_EXPRESSION,
                            model.full_name,
                            path,
                            f"@config {key} mentions {column}; it is an expression, "
                            "so edit it by hand",
                            line=line,
                        )
                    )
                    continue
                if key not in _CONFIG_COLUMN_KEYS:
                    continue
                for hit in hits:
                    start = value_start + hit.start()
                    sites.append(
                        RenameSite(
                            model=model.full_name,
                            path=path,
                            line=line,
                            col=start - starts[line - 1] + 1,
                            start=start,
                            end=start + len(hit.group(0)),
                            clause="config",
                            kind="directive",
                            resolved=True,
                            text=hit.group(0),
                        )
                    )
    return sites, blocked


def _alias_clause_sites(
    model: Any,
    root: Path | None,
    offsets: _OffsetMap,
    select: exp.Select,
    column: str,
    schemas: dict[str, list[tuple[str, str]]] | None,
    aliases: dict[str, str],
) -> tuple[list[RenameSite], list[Blocker]]:
    """Unqualified uses of an output alias in the SELECT's own later clauses.

    ``SELECT id AS customer_id ... ORDER BY customer_id`` names the alias in
    ORDER BY (DuckDB also takes it in GROUP BY, HAVING and QUALIFY). Renaming
    the alias without them leaves a reference to a column that no longer
    exists. A mention is skipped when a relation the SELECT reads is known to
    carry a column of that name, since it may then mean that column; that
    case is a blocker.
    """
    sites: list[RenameSite] = []
    blocked: list[Blocker] = []
    clauses = (("group", "group"), ("order", "order"), ("having", "having"), ("qualify", "qualify"))
    candidates: list[tuple[exp.Column, str]] = []
    for key, clause in clauses:
        node = select.args.get(key)
        if node is None:
            continue
        for col in node.find_all(exp.Column):
            if col.table or _unquote(col.name).lower() != column:
                continue
            # Only this SELECT's scope: a nested subquery binds its own names.
            if col.find_ancestor(exp.Select) is not select:
                continue
            candidates.append((col, clause))
    if not candidates:
        return sites, blocked

    path = model_rel_path(model, root)
    known = schemas or {}
    shadowed = any(
        column in {name.lower() for name, _ in known.get(rel, []) or []}
        for rel in _select_relations(select, aliases)
    )
    for col, clause in candidates:
        span = _identifier_span(col.this)
        if span is None:
            continue
        if shadowed:
            blocked.append(
                Blocker(
                    UNRESOLVED,
                    model.full_name,
                    path,
                    f"{column} on line {span[0]} may name the output alias or a "
                    "source column of the same name",
                    line=span[0],
                )
            )
            continue
        site = _site_from_span(
            model, root, offsets, span, column=column, kind="reference", clause=clause
        )
        if site is None:
            blocked.append(
                Blocker(
                    POSITION,
                    model.full_name,
                    path,
                    f"a mention of {column} on line {span[0]} could not be located "
                    "in the file",
                    line=span[0],
                )
            )
            continue
        sites.append(site)
    return sites, blocked
