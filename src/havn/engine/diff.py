"""Diff engine for comparing model SQL output against materialized tables.

Computes row-level and schema-level deltas without modifying the warehouse.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

import duckdb

from havn.engine.utils import quote_identifier, quote_list, quote_path, serialize_value

logger = logging.getLogger("havn.diff")


# -- Primary key detection patterns --

# SQL comment: -- havn:primary_key = id   or   -- havn:primary_key = id, date
PK_PATTERN = re.compile(r"^--\s*havn:primary_key\s*=\s*(.+)$", re.MULTILINE)


@dataclass
class SchemaChange:
    """A single column-level schema change."""

    column: str
    change_type: str  # "added", "removed", "type_changed"
    old_type: str | None = None
    new_type: str | None = None


@dataclass
class DiffResult:
    """Result of comparing a model's output against its materialized table."""

    model: str
    added: int = 0
    removed: int = 0
    modified: int = 0
    total_before: int = 0
    total_after: int = 0
    sample_added: list[dict] = field(default_factory=list)
    sample_removed: list[dict] = field(default_factory=list)
    sample_modified: list[dict] = field(default_factory=list)
    # What the changed columns of each of those rows held before, under their own names.
    sample_before: list[dict] = field(default_factory=list)
    schema_changes: list[SchemaChange] = field(default_factory=list)
    error: str | None = None
    is_new: bool = False
    skipped: bool = False
    # Models this one reads whose own rows change, so its rows move with them.
    because: list[str] = field(default_factory=list)
    # The rows read were the ones there now, not the changed ones.
    old_inputs: bool = False
    # What the rows were paired by, and the columns that differ in the pairs: {"column", "rows"}, most rows first.
    primary_key: list[str] | None = None
    changed_columns: list[dict] = field(default_factory=list)
    # Why a key that is given could not be used: a changed row then counts as one removed and one added.
    key_problem: str | None = None


def parse_primary_key_from_sql(sql: str) -> list[str] | None:
    """Parse primary key from SQL comment: -- havn:primary_key = col1, col2."""
    match = PK_PATTERN.search(sql)
    if not match:
        return None
    cols = [c.strip() for c in match.group(1).split(",") if c.strip()]
    return cols if cols else None


def get_primary_key_from_config(project_config, model_full_name: str) -> list[str] | None:
    """Get primary key from project.yml models section."""
    if project_config is None:
        return None
    raw = getattr(project_config, "_raw", None)
    if raw is None:
        return None
    models_section = raw.get("models", {})
    if not models_section or not isinstance(models_section, dict):
        return None
    model_config = models_section.get(model_full_name, {})
    if not model_config or not isinstance(model_config, dict):
        return None
    pk = model_config.get("primary_key")
    if pk is None:
        return None
    if isinstance(pk, str):
        return [pk]
    if isinstance(pk, list):
        return [str(c) for c in pk]
    return None


def get_primary_key(sql: str, project_config=None, model_full_name: str = "") -> list[str] | None:
    """Get primary key for a model. SQL comment takes precedence over project.yml."""
    pk = parse_primary_key_from_sql(sql)
    if pk is not None:
        return pk
    return get_primary_key_from_config(project_config, model_full_name)


def model_key(model, project_config=None) -> list[str] | None:
    """The columns that tell a model's rows apart, wherever the project says so.

    A ``havn:primary_key`` comment, then project.yml, then what the model
    itself promises: ``@grain``, ``unique_key``, or a ``unique(...)`` check.
    """
    from havn.engine.sql_analysis import parse_grain

    named = get_primary_key(model.sql or "", project_config, model.full_name) or model.grain or parse_grain(model.sql or "")
    if not named and model.unique_key:
        named = [k.strip() for k in str(model.unique_key).split(",")]
    if not named:
        promised = (re.fullmatch(r"unique\((.+)\)", a.strip()) for a in model.assertions)
        named = next(([c.strip() for c in p.group(1).split(",")] for p in promised if p), None)
    return [c.strip('" ') for c in named if c.strip('" ')] or None if named else None


def _get_column_info(
    conn: duckdb.DuckDBPyConnection, schema: str, table: str, catalog: str | None = None
) -> dict[str, str]:
    """Get column name -> type mapping for an existing table.

    ``catalog`` reads an attached database instead of the connection's own.
    """
    try:
        rows = conn.execute(
            "SELECT column_name, data_type FROM information_schema.columns "
            "WHERE lower(table_catalog) = lower(coalesce(?, current_database())) "
            "AND table_schema = ? AND table_name = ? "
            "ORDER BY ordinal_position",
            [catalog, schema, table],
        ).fetchall()
        return {row[0]: row[1] for row in rows}
    except duckdb.Error as e:
        logger.debug("Could not get column types: %s", e)
        return {}


def _get_temp_column_info(conn: duckdb.DuckDBPyConnection, temp_table: str) -> dict[str, str]:
    """Get column name -> type mapping for a temp table."""
    try:
        rows = conn.execute(
            f"SELECT column_name, column_type FROM (DESCRIBE {temp_table})"
        ).fetchall()
        return {row[0]: row[1] for row in rows}
    except duckdb.Error as e:
        logger.debug("Could not get primary key: %s", e)
        return {}


def _compute_schema_changes(
    old_columns: dict[str, str], new_columns: dict[str, str]
) -> list[SchemaChange]:
    """Compare column signatures and report additions, removals, and type changes."""
    changes: list[SchemaChange] = []
    old_set = set(old_columns.keys())
    new_set = set(new_columns.keys())

    for col in sorted(new_set - old_set):
        changes.append(SchemaChange(column=col, change_type="added", new_type=new_columns[col]))

    for col in sorted(old_set - new_set):
        changes.append(SchemaChange(column=col, change_type="removed", old_type=old_columns[col]))

    for col in sorted(old_set & new_set):
        if old_columns[col] != new_columns[col]:
            changes.append(SchemaChange(
                column=col,
                change_type="type_changed",
                old_type=old_columns[col],
                new_type=new_columns[col],
            ))

    return changes


def rows_to_dicts(
    conn: duckdb.DuckDBPyConnection, sql: str, limit: int = 20
) -> list[dict]:
    """Execute SQL and return results as list of dicts, capped at limit."""
    try:
        result = conn.execute(f"SELECT * FROM ({sql}) AS _q LIMIT {limit}")
        columns = [desc[0] for desc in result.description]
        rows = result.fetchall()
        return [
            {col: serialize_value(val) for col, val in zip(columns, row)}
            for row in rows
        ]
    except Exception as e:
        logger.debug("Could not detect schema changes: %s", e)
        return []


def _table_exists(
    conn: duckdb.DuckDBPyConnection, schema: str, table: str, catalog: str | None = None
) -> bool:
    """Check if a table/view exists in this warehouse (or in ``catalog``).

    Scoped to one database: information_schema spans every attached one, so a
    model only the defer target holds looked present here.
    """
    try:
        result = conn.execute(
            "SELECT COUNT(*) FROM information_schema.tables "
            "WHERE lower(table_catalog) = lower(coalesce(?, current_database())) "
            "AND table_schema = ? AND table_name = ?",
            [catalog, schema, table],
        ).fetchone()
        return result[0] > 0 if result else False
    except duckdb.Error as e:
        logger.debug("Could not check table existence: %s", e)
        return False


def _quote_columns(columns: list[str]) -> str:
    """Quote column names for safe SQL usage."""
    return quote_list(columns)


def row_hash_expr(columns: list[str]) -> str:
    """Build a deterministic per-row hash expression.

    Casting every column to VARCHAR before hashing avoids the type-comparison
    drift that bit `EXCEPT` on tables whose temp-rebuilt types differ slightly
    from the materialised types (e.g. DECIMAL precision on SUMs). Each value
    is prefixed (`V:` for present, `N` for NULL) so no real value can hash to
    the same shape as a NULL.

    Inside a value, backslash and ``|`` are backslash-escaped before the values
    are joined on ``|``. Without the escape the encoding was ambiguous:
    ``('x|V:y', 'z')`` and ``('x', 'y|V:z')`` both joined to ``V:x|V:y|V:z``,
    so a snapshot missed a real change and a unit test passed on wrong rows.

    The escape is deliberately the only change from the original encoding: a
    value containing neither character hashes exactly as before, so the
    ``row_hash`` already stored in snapshot (SCD2) tables stays valid. Only a
    row whose tracked values contain ``|`` or a backslash hashes differently after
    the upgrade, and gets one new history version on its next snapshot run.
    """
    parts = ", ".join(
        "COALESCE('V:' || REPLACE(REPLACE("
        f"\"{c}\"::VARCHAR, '\\', '\\\\'), '|', '\\|'), 'N')"
        for c in columns
    )
    return f"MD5(CONCAT_WS('|', {parts}))"


def diff_model(
    conn: duckdb.DuckDBPyConnection,
    model_sql: str,
    target_schema: str,
    target_table: str,
    primary_key: list[str] | None = None,
    full: bool = False,
    target_catalog: str | None = None,
    keep_as: str | None = None,
) -> DiffResult:
    """Compare a model's SELECT output against its currently materialized table.

    ``target_catalog`` compares against the table in an attached database
    instead of this one: a branch warehouse's model against the base's copy.

    Args:
        conn: DuckDB connection
        model_sql: The SELECT statement for the model
        target_schema: Schema of the target table (e.g., "gold")
        target_table: Name of the target table (e.g., "earthquake_summary")
        primary_key: The columns that pair a row with what it was, so that a changed row is one that changed
        full: If True, return all changed rows instead of capped samples
        keep_as: Leave the model's new rows behind in a temp table of this name

    Returns:
        DiffResult with row counts and sample data
    """
    model_name = f"{target_schema}.{target_table}"
    sample_limit = 1_000_000 if full else 20

    # Step 1: Run the model SQL into a temp table
    new = keep_as or "_havn_diff_new"
    try:
        conn.execute(f"CREATE OR REPLACE TEMP TABLE {new} AS\n{model_sql}")
    except duckdb.Error as e:
        return DiffResult(model=model_name, error=f"Model SQL failed: {e}")

    # Step 2: Get new table info
    new_columns = _get_temp_column_info(conn, new)
    total_after = conn.execute(f"SELECT COUNT(*) FROM {new}").fetchone()[0]

    # Step 3: Check if target exists
    target_exists = _table_exists(conn, target_schema, target_table, target_catalog)
    target_ref = f"{quote_path(target_schema, target_table)}"
    if target_catalog:
        target_ref = f'"{target_catalog}".{target_ref}'

    if not target_exists:
        # Everything is new
        sample_added = rows_to_dicts(conn, f"SELECT * FROM {new}", sample_limit)
        if not keep_as:
            conn.execute(f"DROP TABLE IF EXISTS {new}")
        return DiffResult(
            model=model_name,
            added=total_after,
            removed=0,
            modified=0,
            total_before=0,
            total_after=total_after,
            sample_added=sample_added,
            is_new=True,
        )

    # Step 4: Get existing table info
    old_columns = _get_column_info(conn, target_schema, target_table, target_catalog)
    total_before = conn.execute(f"SELECT COUNT(*) FROM {target_ref}").fetchone()[0]

    # Step 5: Compute schema changes
    schema_changes = _compute_schema_changes(old_columns, new_columns)

    # Step 6: Compute row-level delta
    # Find common columns for comparison (only compare overlapping columns)
    common_cols = sorted(set(old_columns.keys()) & set(new_columns.keys()))

    if not common_cols:
        # No common columns — can't compare rows
        if not keep_as:
            conn.execute(f"DROP TABLE IF EXISTS {new}")
        return DiffResult(
            model=model_name,
            total_before=total_before,
            total_after=total_after,
            schema_changes=schema_changes,
        )

    quoted_common = _quote_columns(common_cols)
    row_hash = row_hash_expr(common_cols)

    # Compare via content hash rather than direct EXCEPT. EXCEPT depends on
    # row type compatibility — when the temp-table column types don't exactly
    # match the materialised ones (precision drift on DECIMAL/DOUBLE
    # aggregates, etc.) it reports rows as different even though their values
    # are the same. Hashing on the VARCHAR projection sidesteps that.
    new_hashes_sql = f"SELECT {quoted_common}, {row_hash} AS _havn_h FROM {new}"
    old_hashes_sql = f"SELECT {quoted_common}, {row_hash} AS _havn_h FROM {target_ref}"

    # Added rows: hash present in new, absent from old.
    added_sql = (
        f"SELECT {quoted_common} FROM ({new_hashes_sql}) AS _new "
        f"WHERE _new._havn_h NOT IN (SELECT _havn_h FROM ({old_hashes_sql}) AS _old)"
    )
    added_count = conn.execute(f"SELECT COUNT(*) FROM ({added_sql}) AS _a").fetchone()[0]
    sample_added = rows_to_dicts(conn, added_sql, sample_limit)

    # Removed rows: hash present in old, absent from new.
    removed_sql = (
        f"SELECT {quoted_common} FROM ({old_hashes_sql}) AS _old "
        f"WHERE _old._havn_h NOT IN (SELECT _havn_h FROM ({new_hashes_sql}) AS _new)"
    )
    removed_count = conn.execute(f"SELECT COUNT(*) FROM ({removed_sql}) AS _r").fetchone()[0]
    sample_removed = rows_to_dicts(conn, removed_sql, sample_limit)

    # Changed rows: found by the key, when there is one that tells the rows apart.
    modified_count = 0
    sample_modified: list[dict] = []
    sample_before: list[dict] = []
    changed_columns: list[dict] = []
    key, key_problem = _usable_key(conn, primary_key, {new: new_columns, target_ref: old_columns})
    if key:
        others = [c for c in new_columns if c in old_columns and c not in key]
        same = " AND ".join(f"_old.{c} = _new.{c}" for c in map(quote_identifier, key))
        joined = f"{new} AS _new JOIN {target_ref} AS _old ON {same}"
        # As text, as in the hashes above, so that the counts agree.
        differs = {c: "_old.{0}::VARCHAR IS DISTINCT FROM _new.{0}::VARCHAR".format(quote_identifier(c)) for c in others}
        if differs:
            counted = ", ".join(["count(*)", *(f"count(*) FILTER ({d})" for d in differs.values())])
            any_of = " OR ".join(differs.values())
            modified_count, *each = conn.execute(f"SELECT {counted} FROM {joined} WHERE {any_of}").fetchone()
            changed_columns = sorted(({"column": c, "rows": n} for c, n in zip(differs, each) if n), key=lambda x: -x["rows"])
        if modified_count:
            moved = [x["column"] for x in changed_columns]
            # The key, what changed, and then the rest.
            shown = [*key, *moved, *(c for c in new_columns if c not in key and c not in moved)]
            both = conn.execute(
                f"SELECT {', '.join([f'_new.{_quote_columns([c])}' for c in shown] + [f'_old.{_quote_columns([c])}' for c in moved])} "
                f"FROM {joined} WHERE {any_of} LIMIT {sample_limit}").fetchall()
            for row in both:
                values = [serialize_value(v) for v in row]
                sample_modified.append(dict(zip(shown, values)))
                sample_before.append(dict(zip(moved, values[len(shown):])))

            # A changed row is in both of the others too, under its old and its new values.
            added_count = max(0, added_count - modified_count)
            removed_count = max(0, removed_count - modified_count)
            keys = _quote_columns(key)
            changed_keys = "SELECT " + ", ".join(f"_new.{c}" for c in map(quote_identifier, key)) + f" FROM {joined} WHERE {any_of}"
            sample_added = rows_to_dicts(conn, f"SELECT * FROM ({added_sql}) AS _a WHERE ({keys}) NOT IN ({changed_keys})", sample_limit)
            sample_removed = rows_to_dicts(conn, f"SELECT * FROM ({removed_sql}) AS _r WHERE ({keys}) NOT IN ({changed_keys})", sample_limit)

    # Cleanup
    if not keep_as:
        conn.execute(f"DROP TABLE IF EXISTS {new}")

    return DiffResult(
        model=model_name,
        added=added_count,
        removed=removed_count,
        modified=modified_count,
        total_before=total_before,
        total_after=total_after,
        sample_added=sample_added,
        sample_removed=sample_removed,
        sample_modified=sample_modified,
        sample_before=sample_before,
        schema_changes=schema_changes,
        primary_key=key,
        changed_columns=changed_columns,
        key_problem=key_problem,
    )


def _usable_key(
    conn: duckdb.DuckDBPyConnection, key: list[str] | None, sides: dict[str, dict[str, str]],
) -> tuple[list[str] | None, str | None]:
    """The key as the tables spell it, or None and why it cannot pair the rows of the two ``sides``."""
    if not key:
        return None, None
    named = ", ".join(key)
    spelled = None
    for ref, columns in sides.items():
        found = {c.lower(): c for c in columns}
        spelled = [found.get(c.lower()) for c in key]
        if None in spelled:
            return None, f"The key {named} is not in both versions"
        quoted = _quote_columns(spelled)
        twice = conn.execute(f"SELECT 1 FROM {ref} GROUP BY {quoted} HAVING count(*) > 1 LIMIT 1").fetchone()
        if twice:
            return None, f"The key {named} is not unique"
    return spelled, None


def _diff_python_model(
    conn: duckdb.DuckDBPyConnection,
    model,
    all_models: list,
    project_config,
    full: bool,
    keep_as: str | None = None,
) -> DiffResult:
    """Diff a Python model: run its function, then diff the staged result.

    The function runs exactly as a SQL model's query does here, as a full
    (non-incremental) build into a temp table; nothing is written to the
    model's own table.
    """
    from havn.engine.transform.python_models import (
        PythonModelError,
        drop_staged,
        run_python_model,
    )

    try:
        staged = run_python_model(
            conn, model,
            model_map={m.full_name: m for m in all_models},
            is_incremental=False,
        )
    except PythonModelError as e:
        return DiffResult(model=model.full_name, error=f"Model function failed: {e}")
    try:
        pk = model_key(model, project_config)
        return diff_model(
            conn, f"SELECT * FROM {staged}", model.schema, model.name,
            primary_key=pk, full=full, keep_as=keep_as,
        )
    finally:
        drop_staged(conn, staged)


def diff_models(
    conn: duckdb.DuckDBPyConnection,
    transform_dir,
    targets: list[str] | None = None,
    target_schema: str | None = None,
    project_config=None,
    full: bool = False,
    mode: str = "all",
) -> list[DiffResult]:
    """Diff multiple models.

    A model below a changed one is compared as it will be once that one is
    built: it reads the changed rows, not the table as it is now. Reading the
    table as it is now, it came out the same as before, and a reviewer was
    told that nothing below the change moves.

    Args:
        conn: DuckDB connection
        transform_dir: Path to the transform/ directory
        targets: Specific models to diff (None = all)
        target_schema: Only diff models in this schema
        project_config: Project config for PK lookup
        full: If True, return all changed rows
        mode: "single" (only targets), "changed" (only changed + downstream), "all"

    Returns:
        List of DiffResult objects
    """
    from havn.engine.sql_rewrite import rewrite_table_refs
    from havn.engine.transform import build_dag, discover_all_models, resolve_query

    all_models = discover_all_models(transform_dir.parent)
    if not all_models:
        return []

    ordered = build_dag(all_models)
    by_name = {m.full_name: m for m in ordered}

    # Models whose SQL or upstream changed, plus everything downstream of
    # them. That is exactly ``state:modified+``, so it goes through the
    # shared selector rather than a fourth hand-rolled downstream closure.
    from havn.engine.selectors import select_models

    pending = set(select_models(["state:modified+"], ordered, conn=conn).selected)

    wanted = ordered
    if targets:
        target_set = set(targets)
        wanted = [m for m in wanted if m.full_name in target_set or m.name in target_set]
    if target_schema:
        wanted = [m for m in wanted if m.schema == target_schema]
    shown = {m.full_name for m in wanted}
    skipped = shown - pending if mode == "changed" and not targets else set()

    # What has to be worked out to answer for `shown`: those models, and the
    # pending ones above them.
    needed: set[str] = set()
    stack = [n for n in shown if n not in skipped]
    while stack:
        name = stack.pop()
        if name in needed:
            continue
        needed.add(name)
        stack += [d for d in by_name[name].depends_on if d in pending]

    staged: dict[str, str] = {}  # changed model -> temp table with its new rows
    kept: list[str | None] = []
    failed: set[str] = set()
    moved: set[str] = set()  # changed models, ephemeral ones included
    results: list[DiffResult] = []
    try:
        for model in ordered:
            name = model.full_name
            if name in skipped:
                results.append(DiffResult(model=name, skipped=True))
                continue
            if name not in needed:
                continue
            because = [d for d in model.depends_on if d in moved]
            broken = [d for d in model.depends_on if d in failed]
            keep_as = f"_havn_diff_{len(kept)}" if name in pending else None
            kept.append(keep_as)
            if broken:
                result = DiffResult(model=name, error=f"Not compared: {', '.join(broken)} cannot be built")
            elif model.materialized == "ephemeral":
                # Never a table of its own; the models that read it carry it.
                if because or name in pending:
                    moved.add(name)
                if name in shown:
                    results.append(DiffResult(model=name, skipped=True, because=because))
                continue
            elif model.is_python:
                result = _diff_python_model(conn, model, all_models, project_config, full, keep_as)
                result.old_inputs = bool(because)
            else:
                try:
                    query = resolve_query(
                        model, by_name, (lambda sql: rewrite_table_refs(sql, staged)) if staged else None
                    )
                except Exception as e:
                    logger.debug("Could not resolve %s for a diff: %s", name, e)
                    query, because = model.query, []
                result = diff_model(
                    conn, query, model.schema, model.name,
                    primary_key=model_key(model, project_config),
                    full=full, keep_as=keep_as,
                )
            result.because = because
            if result.error:
                failed.add(name)
            elif keep_as:
                if result.added or result.removed or result.modified or result.is_new or result.schema_changes:
                    staged[name] = f"temp.main.{keep_as}"
                    moved.add(name)
                else:
                    conn.execute(f"DROP TABLE IF EXISTS temp.main.{keep_as}")
            if name in shown:
                results.append(result)
    finally:
        for table in staged.values():
            conn.execute(f"DROP TABLE IF EXISTS {table}")
    return results
