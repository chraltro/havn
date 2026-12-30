"""What a pull request changes: lineage impact and row diffs between two warehouses."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import duckdb

from havn.engine.diff import diff_model, model_key, rows_to_dicts
from havn.engine.utils import quote_list

logger = logging.getLogger("havn.pr")

#: The rows a build keeps to show what changed. They are values of the tables: see ``routes/pr.py:_build_shown_to``.
SAMPLES = ("sample_added", "sample_removed", "sample_modified", "sample_before")


# ---------------------------------------------------------------------------
# Lineage impact
# ---------------------------------------------------------------------------


def compute_lineage_impact(
    changed_files: list[str],
    dag: list,
    project_dir: Path,
    extra_roots: list[Path] | None = None,
) -> dict:
    """Map changed SQL files to their downstream impact.

    ``extra_roots`` are other checkouts the DAG's models may live in -- the
    PR build's worktree, where a model that exists only on the branch is
    found. Matching against the project root alone never matched those, so
    a PR that only added models showed no impact and no metric diff.

    Returns ``{changed: [...model fqns...], impacted: [...downstream fqns...]}``.
    """
    changed_models: set[str] = set()
    # Most specific root first: the worktree sits inside the project
    # (.havn/pr-build/<id>), so the project root would also "match" a branch
    # model and yield .havn/pr-build/<id>/transform/... instead of transform/...
    roots = sorted(
        {project_dir.resolve(), *(r.resolve() for r in (extra_roots or []))},
        key=lambda r: len(r.parts),
        reverse=True,
    )
    # Normalize each changed file to posix-separator relative path for matching
    changed_rel = {f.replace("\\", "/") for f in changed_files}

    for model in dag:
        rel = None
        for root in roots:
            try:
                rel = model.path.resolve().relative_to(root).as_posix()
                break
            except (ValueError, OSError):
                continue
        if rel in changed_rel:
            changed_models.add(model.full_name)

    # BFS downstream
    impacted: set[str] = set(changed_models)
    work = list(changed_models)
    while work:
        current = work.pop()
        for model in dag:
            if current in (model.depends_on or []) and model.full_name not in impacted:
                impacted.add(model.full_name)
                work.append(model.full_name)

    downstream_only = impacted - changed_models
    return {
        "changed": sorted(changed_models),
        "impacted": sorted(downstream_only),
    }


# ---------------------------------------------------------------------------
# Cross-attached diff
# ---------------------------------------------------------------------------


def diff_across_attached(
    main_conn: duckdb.DuckDBPyConnection,
    dag: list | None = None,
    attached_alias: str = "pr_db",
    config: Any = None,
) -> dict[str, dict]:
    """Diff every user table in main vs the attached PR database.

    Enumerates the union of tables from both databases so newly-added tables
    on the PR branch show up as ``status='added'`` and tables removed on the
    PR branch show up as ``status='removed'``. ``dag`` is the models of both
    sides: a view is compared when it is one of them, since a view of somebody
    else's was never copied to the PR database.

    Returns a mapping of ``schema.name`` to a diff record with status, row
    counts, added/removed counts, and schema column changes. System schemas
    (``_havn``, ``information_schema``, ``main``) are skipped. A table whose rows
    differ also has ``modified_rows`` and up to 20 rows of each kind in ``SAMPLES``.
    """
    results: dict[str, dict] = {}

    main_db = main_conn.execute("SELECT current_database()").fetchone()[0]
    skip_schemas = {"_havn", "information_schema", "main"}

    try:
        main_tables = main_conn.execute(
            "SELECT schema_name, table_name FROM duckdb_tables() "
            "WHERE database_name = ? AND internal = false",
            [main_db],
        ).fetchall()
        pr_tables = main_conn.execute(
            "SELECT schema_name, table_name FROM duckdb_tables() "
            "WHERE database_name = ? AND internal = false",
            [attached_alias],
        ).fetchall()
    except duckdb.Error as e:
        logger.debug("Table enumeration failed: %s", e)
        return results

    main_set = {(s, n) for s, n in main_tables if s not in skip_schemas}
    pr_set = {(s, n) for s, n in pr_tables if s not in skip_schemas}
    by_name = {m.full_name.lower(): m for m in dag or []}
    models = set(by_name)
    for database, found in ((main_db, main_set), (attached_alias, pr_set)):
        for s, n in main_conn.execute(
            "SELECT schema_name, view_name FROM duckdb_views() WHERE database_name = ? AND internal = false",
            [database],
        ).fetchall():
            if f"{s}.{n}".lower() in models:
                found.add((s, n))
    all_tables = sorted(main_set | pr_set)

    for schema, name in all_tables:
        fqn = f"{schema}.{name}"
        main_exists = (schema, name) in main_set
        pr_exists = (schema, name) in pr_set

        if not main_exists:
            try:
                pr_count = main_conn.execute(
                    f'SELECT COUNT(*) FROM "{attached_alias}"."{schema}"."{name}"'
                ).fetchone()[0]
            except duckdb.Error:
                pr_count = 0
            results[fqn] = {
                "status": "added",
                "main_rows": 0,
                "pr_rows": pr_count,
                "added_rows": pr_count,
                "removed_rows": 0,
                "schema_changes": [],
                "sample_added": _short(rows_to_dicts(main_conn,
                                                     f'SELECT * FROM "{attached_alias}"."{schema}"."{name}"')),
            }
            continue

        if not pr_exists:
            try:
                main_count = main_conn.execute(
                    f'SELECT COUNT(*) FROM "{schema}"."{name}"'
                ).fetchone()[0]
            except duckdb.Error:
                main_count = 0
            results[fqn] = {
                "status": "removed",
                "main_rows": main_count,
                "pr_rows": 0,
                "added_rows": 0,
                "removed_rows": main_count,
                "schema_changes": [],
            }
            continue

        # Both exist — schema diff first
        try:
            main_cols = main_conn.execute(
                "SELECT column_name, data_type FROM duckdb_columns() "
                "WHERE database_name = current_database() "
                "AND schema_name = ? AND table_name = ? ORDER BY column_index",
                [schema, name],
            ).fetchall()
            pr_cols = main_conn.execute(
                "SELECT column_name, data_type FROM duckdb_columns() "
                "WHERE database_name = ? "
                "AND schema_name = ? AND table_name = ? ORDER BY column_index",
                [attached_alias, schema, name],
            ).fetchall()
        except duckdb.Error as e:
            logger.debug("Column introspection failed for %s: %s", fqn, e)
            continue

        main_col_map = {c[0]: c[1] for c in main_cols}
        pr_col_map = {c[0]: c[1] for c in pr_cols}
        schema_changes: list[dict] = []
        for col, dtype in pr_col_map.items():
            if col not in main_col_map:
                schema_changes.append({"type": "added", "column": col, "data_type": dtype})
            elif main_col_map[col] != dtype:
                schema_changes.append({
                    "type": "type_changed",
                    "column": col,
                    "from": main_col_map[col],
                    "to": dtype,
                })
        for col in main_col_map:
            if col not in pr_col_map:
                schema_changes.append({"type": "removed", "column": col})

        # Row counts — query each side independently so a failure on one
        # doesn't zero both and produce a misleading "removed" delta
        main_count: int | None = None
        pr_count: int | None = None
        try:
            main_count = main_conn.execute(
                f'SELECT COUNT(*) FROM "{schema}"."{name}"'
            ).fetchone()[0]
        except duckdb.Error as e:
            logger.debug("main row count failed for %s: %s", fqn, e)
        try:
            pr_count = main_conn.execute(
                f'SELECT COUNT(*) FROM "{attached_alias}"."{schema}"."{name}"'
            ).fetchone()[0]
        except duckdb.Error as e:
            logger.debug("pr row count failed for %s: %s", fqn, e)

        added = 0
        removed = 0
        # Compute row-level diff using columns common to both sides. Previously
        # any schema change (even an additive-only new column) skipped this
        # entirely and silently reported 0 added/removed — that hid row
        # modifications. We now diff common columns whenever we have any.
        common_cols = [
            c for c in main_col_map
            if c in pr_col_map and main_col_map[c] == pr_col_map[c]
        ]
        if common_cols:
            col_list = quote_list(common_cols)
            try:
                added = main_conn.execute(
                    f"SELECT COUNT(*) FROM ("
                    f'SELECT {col_list} FROM "{attached_alias}"."{schema}"."{name}" '
                    f"EXCEPT "
                    f'SELECT {col_list} FROM "{schema}"."{name}"'
                    f")"
                ).fetchone()[0]
                removed = main_conn.execute(
                    f"SELECT COUNT(*) FROM ("
                    f'SELECT {col_list} FROM "{schema}"."{name}" '
                    f"EXCEPT "
                    f'SELECT {col_list} FROM "{attached_alias}"."{schema}"."{name}"'
                    f")"
                ).fetchone()[0]
            except duckdb.Error as e:
                logger.debug("Row diff failed for %s: %s", fqn, e)

        # Use 0 as the displayed fallback for failed row counts, but mark the
        # entry modified whenever anything differs
        display_main = main_count if main_count is not None else 0
        display_pr = pr_count if pr_count is not None else 0
        status = "unchanged"
        if schema_changes or added or removed or display_main != display_pr:
            status = "modified"
        results[fqn] = {
            "status": status,
            "main_rows": display_main,
            "pr_rows": display_pr,
            "added_rows": added,
            "removed_rows": removed,
            "schema_changes": schema_changes,
        }
        if added or removed:
            results[fqn].update(_rows_that_differ(main_conn, by_name.get(fqn.lower()), config, attached_alias, schema, name, common_cols))

    return results


def _rows_that_differ(
    conn: duckdb.DuckDBPyConnection, model: Any, config: Any, alias: str, schema: str, name: str, columns: list[str],
) -> dict:
    """What changed in a table and the first of the rows, paired by the model's key when it has one."""
    listed = quote_list(columns)
    try:
        found = diff_model(
            conn, f'SELECT {listed} FROM "{alias}"."{schema}"."{name}"', schema, name,
            primary_key=model_key(model, config) if model is not None else None)
    except Exception as e:
        logger.debug("The rows of %s.%s could not be compared: %s", schema, name, e)
        return {}
    if found.error:
        return {}
    return {
        "added_rows": found.added, "removed_rows": found.removed, "modified_rows": found.modified,
        "primary_key": found.primary_key, "changed_columns": found.changed_columns, "key_problem": found.key_problem,
        **{key: _short(getattr(found, key)) for key in SAMPLES},
    }


def _short(rows: list[dict]) -> list[dict]:
    """A build is kept, and a document in a column would be kept with each of its rows."""
    return [{c: f"{v[:200]}…" if isinstance(v, str) and len(v) > 200 else v for c, v in row.items()} for row in rows]
