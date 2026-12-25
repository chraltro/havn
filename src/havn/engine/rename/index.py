"""The reference index: every site of a column across the models that read it."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from sqlglot import exp

from havn.engine.selectors import descendants, model_rel_path
from havn.engine.sql_analysis import extract_column_references, parse_sql

from .scan import (
    _OffsetMap,
    _alias_clause_sites,
    _classify_projections,
    _combined_aliases,
    _config_sites,
    _defining_projections,
    _directive_sites,
    _has_star,
    _identifier_span,
    _output_selects,
    _scan_blockers,
    _select_relations,
    _site_from_span,
    _star_blocker,
    _unquote,
    _yaml_sites,
    is_package_path,
)
from .sites import (
    Blocker,
    NO_DEFINITION,
    PACKAGE,
    PACKAGE_MESSAGE,
    POSITION,
    PYTHON,
    PYTHON_MESSAGE,
    ReferenceReport,
    RenameError,
    RenameSite,
    STAR,
    UNPARSED,
    UNRESOLVED,
)


def find_column_references(
    models: list[Any],
    target_model: str,
    column: str,
    *,
    schemas: dict[str, list[tuple[str, str]]] | None = None,
    project_dir: Path | str | None = None,
) -> ReferenceReport:
    """Index every written mention of ``target_model``'s ``column``.

    The walk starts at the column's defining site in ``target_model`` and
    follows the downstream closure. A downstream model that projects the
    column unaliased re-exports it under the same name, so its own children
    are walked too; a model that re-aliases it ends the chain there and the
    alias is reported so the reader can see where the name stops travelling.
    CTEs inside a model are followed the same way.

    Args:
        models: Every model in the project.
        target_model: ``schema.name`` of the model whose column is renamed.
        column: The column name, case-insensitive.
        schemas: ``{"schema.table": [(column, type), ...]}`` from the bind pass
            or ``_havn.model_columns``. Used to attribute an unqualified
            column when the model reads more than one relation.
        project_dir: Project root, for project-relative paths and for the
            YAML scan.

    Returns:
        A :class:`ReferenceReport`. It iterates over its sites, and carries
        the blockers separately.

    Raises:
        RenameError: ``target_model`` is not one of ``models``.
    """
    column = _unquote(column).lower()
    target_key = target_model.lower()
    by_name = {m.full_name.lower(): m for m in models}
    target = by_name.get(target_key)
    if target is None:
        raise RenameError(f"Unknown model: {target_model}")

    report = ReferenceReport(target=target.full_name, column=column)
    root = Path(project_dir) if project_dir is not None else None

    # Directive lines are scanned per model, once, as plain file text. The
    # walk below can reach one model through two different producers, and a
    # site spliced twice fails the apply, so the set keeps it to one visit.
    scanned_directives: set[str] = set()

    def scan_directives(model: Any) -> None:
        key = model.full_name.lower()
        if key in scanned_directives or getattr(model, "is_python", False):
            return
        scanned_directives.add(key)
        report.sites.extend(_directive_sites(model, root, column))
        config_sites, config_blocked = _config_sites(model, root, column)
        report.sites.extend(config_sites)
        report.blocked.extend(config_blocked)

    # The definition, in the target itself.
    exports_own_name = _index_definition(report, target, root, column, schemas)
    scan_directives(target)

    # Downstream, one hop at a time, carrying the column only where it keeps
    # its name.
    closure = descendants(target.full_name, models, include_self=False)
    children: dict[str, list[Any]] = {}
    for model in models:
        for dep in model.depends_on or []:
            children.setdefault(dep.lower(), []).append(model)

    if exports_own_name:
        producing = {target.full_name.lower()}
        visited: set[tuple[str, str]] = set()
        queue = [target.full_name.lower()]
        while queue:
            producer = queue.pop(0)
            for child in children.get(producer, []):
                if child.full_name not in closure:
                    continue
                key = (child.full_name.lower(), producer)
                if key in visited:
                    continue
                visited.add(key)
                if _index_downstream(report, child, root, column, producing, schemas):
                    # Directives (@assert, @col, @grain, @config keys) name
                    # the model's own output columns, so they follow the
                    # rename only where the model re-exports the column under
                    # its name. A model that merely joins on it may well
                    # assert on a different table's column of the same name.
                    scan_directives(child)
                    if child.full_name.lower() not in producing:
                        producing.add(child.full_name.lower())
                        queue.append(child.full_name.lower())

    yaml_sites, yaml_blocked = _yaml_sites(root, column)
    report.sites.extend(yaml_sites)
    report.blocked.extend(yaml_blocked)
    _block_package_sites(report)
    # One identifier can be reached twice (an alias clause scan and the
    # reference index both seeing ``ORDER BY x``); a site spliced twice fails
    # the apply, so keep the first.
    unique: dict[tuple[str, int, int], RenameSite] = {}
    for site in report.sites:
        unique.setdefault((site.path, site.start, site.end), site)
    report.sites = sorted(unique.values(), key=lambda s: (s.path, s.start))
    return report


def _block_package_sites(report: ReferenceReport) -> None:
    """Move every site inside an installed package out of the edit plan.

    A package checkout is rebuilt by the next ``havn packages install``, which
    deletes the directory: an edit written there is gone by the next install
    and the project stops building because the package still exports the old
    name. The sites are reported as blockers so the reader learns the rename
    reaches into a package and where to make it instead, but nothing is ever
    written there, with or without ``--force``.
    """
    kept: list[RenameSite] = []
    seen: set[str] = set()
    for site in report.sites:
        if not is_package_path(site.path):
            kept.append(site)
            continue
        if site.path in seen:
            continue
        seen.add(site.path)
        report.blocked.append(
            Blocker(PACKAGE, site.model, site.path, PACKAGE_MESSAGE, site.line)
        )
    report.sites = kept


def _index_definition(
    report: ReferenceReport,
    target: Any,
    root: Path | None,
    column: str,
    schemas: dict[str, list[tuple[str, str]]] | None = None,
) -> bool:
    """Record the defining site in the target model. True if it was found."""
    path = model_rel_path(target, root)
    if getattr(target, "is_python", False):
        report.blocked.append(Blocker(PYTHON, target.full_name, path, PYTHON_MESSAGE))
        return False
    parsed = getattr(target, "ast", None) or parse_sql(target.query)
    if parsed is None:
        report.blocked.append(
            Blocker(UNPARSED, target.full_name, path, "does not parse")
        )
        return False

    offsets = _OffsetMap(target.sql, target.query)
    aliases = _combined_aliases(parsed)
    found = False
    for select in _output_selects(parsed):
        projections = _defining_projections(select, column)
        if not projections and _has_star(select):
            report.blocked.append(
                Blocker(
                    STAR,
                    target.full_name,
                    path,
                    f"projects SELECT * , so {column} has no defining identifier",
                )
            )
            continue
        for node, is_alias in projections:
            span = _identifier_span(node)
            if span is None:
                continue
            site = _site_from_span(
                target,
                root,
                offsets,
                span,
                column=column,
                kind="definition",
                clause="select",
                needs_alias=not is_alias,
            )
            if site is None:
                report.blocked.append(
                    Blocker(
                        POSITION,
                        target.full_name,
                        path,
                        f"the definition of {column} could not be located in the file",
                        line=span[0],
                    )
                )
                continue
            report.sites.append(site)
            found = True
            behind = node.parent.this if isinstance(node.parent, exp.Alias) else None
            if is_alias and not (
                # ``c.customer_id AS customer_id ... GROUP BY customer_id``:
                # the clause binds the source column, which keeps its name.
                isinstance(behind, exp.Column)
                and _unquote(behind.name).lower() == column
            ):
                clause_sites, clause_blocked = _alias_clause_sites(
                    target, root, offsets, select, column, schemas, aliases
                )
                report.sites.extend(clause_sites)
                report.blocked.extend(clause_blocked)

    if not found and not any(b.model == target.full_name for b in report.blocked):
        report.blocked.append(
            Blocker(
                NO_DEFINITION,
                target.full_name,
                path,
                f"does not output a column named {column}",
            )
        )
    return found


def _index_downstream(
    report: ReferenceReport,
    model: Any,
    root: Path | None,
    column: str,
    producing: set[str],
    schemas: dict[str, list[tuple[str, str]]] | None,
) -> bool:
    """Record every mention in one downstream model.

    Returns True when the model re-exports the column under the same name, so
    the caller knows to carry the rename on to the model's own children.
    """
    path = model_rel_path(model, root)
    if getattr(model, "is_python", False):
        # Reading the column through ref() is invisible to a SQL index, so
        # the model is a blocker rather than a silent miss.
        report.blocked.append(Blocker(PYTHON, model.full_name, path, PYTHON_MESSAGE))
        return False
    parsed = getattr(model, "ast", None) or parse_sql(model.query)
    if parsed is None:
        report.blocked.append(Blocker(UNPARSED, model.full_name, path, "does not parse"))
        return False

    report.blocked.extend(_scan_blockers(model, root, parsed))
    offsets = _OffsetMap(model.sql, model.query)
    aliases = _combined_aliases(parsed)

    # Relations inside this model that carry the column under its own name:
    # the upstream models already renamed, plus every CTE that re-exports it.
    # CTEs are walked in definition order, which is the order the column can
    # travel through them.
    #
    # Derived tables (``FROM (SELECT customer_id ...) s``) are local relations
    # exactly like CTEs: the inner reference is renamed, so ``s.customer_id``
    # outside has to be too, or the outer query names a column the subquery
    # no longer outputs. A derived table can sit inside a CTE and the other
    # way round, so the exposed set is grown to a fixpoint before any site is
    # recorded, and the sites are taken in one final pass.
    local: list[tuple[str, exp.Expression, str]] = []
    for node in parsed.find_all(exp.CTE, exp.Subquery, bfs=False):
        name = (node.alias or "").lower()
        if not name:
            continue
        body = node.this
        label = f"CTE {name}" if isinstance(node, exp.CTE) else f"subquery {name}"
        local.append((name, body, label))

    exposed = set(producing)
    for _ in range(len(local) + 1):
        grew = False
        for name, body, _label in local:
            if name in exposed:
                continue
            for select in _output_selects(body):
                if _has_star(select) and _select_relations(select, aliases) & exposed:
                    break
                if _classify_projections(select, column, exposed, aliases)[0]:
                    exposed.add(name)
                    grew = True
                    break
        if not grew:
            break

    alias_sites: list[tuple[exp.Expression, str]] = []
    same_name_aliases: list[exp.Expression] = []
    for name, body, label in local:
        for select in _output_selects(body):
            star = _star_blocker(model, path, select, exposed, aliases, label)
            if star is not None:
                report.blocked.append(star)
                continue
            _re_exported, same_name, renamed = _classify_projections(
                select, column, exposed, aliases
            )
            alias_sites.extend(renamed)
            same_name_aliases.extend(same_name)

    re_export = False
    for select in _output_selects(parsed):
        star = _star_blocker(model, path, select, exposed, aliases, "the output")
        if star is not None:
            report.blocked.append(star)
            continue
        exported, same_name, renamed = _classify_projections(
            select, column, exposed, aliases
        )
        alias_sites.extend(renamed)
        same_name_aliases.extend(same_name)
        re_export = re_export or exported

    for node, out_name in alias_sites:
        span = _identifier_span(node)
        if span is None:
            continue
        site = _site_from_span(
            model,
            root,
            offsets,
            span,
            column=out_name,
            kind="alias",
            clause="select",
        )
        if site is not None:
            report.sites.append(site)

    # ``x AS x`` keeps the name on purpose. Renaming only the reference would
    # pin the old name to the model's output, so the alias is renamed with it
    # and the column keeps travelling.
    for node in same_name_aliases:
        span = _identifier_span(node)
        if span is None:
            continue
        site = _site_from_span(
            model,
            root,
            offsets,
            span,
            column=column,
            kind="definition",
            clause="select",
        )
        if site is not None:
            report.sites.append(site)

    refs = extract_column_references(
        model.query,
        model.depends_on,
        schema=schemas,
        ast=parsed,
    )
    for ref in refs:
        if ref.column != column:
            continue
        resolved = ref.table in exposed
        if not resolved:
            if ref.table:
                continue
            report.blocked.append(
                Blocker(
                    UNRESOLVED,
                    model.full_name,
                    path,
                    f"an unqualified {column} on line {ref.line} could not be "
                    "attributed to one relation",
                    line=ref.line,
                )
            )
        site = _site_from_span(
            model,
            root,
            offsets,
            (ref.line, ref.col, ref.start, ref.end + 1),
            column=column,
            kind="reference",
            clause=ref.clause,
            resolved=resolved,
        )
        if site is None:
            report.blocked.append(
                Blocker(
                    POSITION,
                    model.full_name,
                    path,
                    f"a mention of {column} on line {ref.line} could not be located "
                    "in the file",
                    line=ref.line,
                )
            )
            continue
        report.sites.append(site)

    return re_export
