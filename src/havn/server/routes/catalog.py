"""Catalog endpoints: seeds, sources, exposures, environment, versioning, and overview."""

from __future__ import annotations

import logging
from typing import Any, Literal

import duckdb
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from havn import yamlio
from havn.clock import stamp
from havn.config import ProjectConfigError, check_memory_limit
from havn.engine import people
from havn.engine.currency import project_currency, set_currency
from havn.engine.database import ensure_meta_table
from havn.engine.defer import defer_target_path, target_lockable
from havn.engine.sample import clear_sample
from havn.engine.seeds import discover_seeds, run_seeds
from havn.engine.utils import quote_identifier, quote_path
from havn.engine.versioning import (
    create_version,
    diff_versions,
    get_version,
    list_versions,
    restore_version,
    table_timeline,
)
from havn.engine.wizard.config import MODEL_NAME, WizardConfigError, model_choice, set_model_choice
from havn.server.deps import (
    DETAILS_KEPT_BACK,
    DbConn,
    DbConnReadOnly,
    DbConnReadOnlyOptional,
    clear_config_cache,
    counts_withheld_from,
    details_withheld_from,
    get_backend,
    get_config,
    get_project_dir,
    get_read_pool,
    invalidate_config_cache,
    require_permission,
    reset_shared_conn,
    set_active_env,
)
from havn.server.routes.branch import branch_payload
from havn.server.routes.pipeline import exclusive_run
from havn.templates import files_beside_the_sample, name_a_few

logger = logging.getLogger("havn.server")

router = APIRouter()


# --- Pydantic models ---


class SeedRequest(BaseModel):
    force: bool = False
    schema_name: str = Field(
        default="seeds",
        max_length=100,
        pattern=r"^[a-zA-Z_][a-zA-Z0-9_]*$",
    )


# --- Seeds ---


@router.get("/api/seeds")
def list_seeds_endpoint(request: Request) -> list[dict]:
    """List all seed CSV files."""
    require_permission(request, "read")

    seeds_dir = get_project_dir() / "seeds"
    seeds = discover_seeds(seeds_dir)
    return [
        {
            "name": s["name"],
            "full_name": s["full_name"],
            "schema": s["schema"],
            "path": s["path"].relative_to(get_project_dir()).as_posix(),
        }
        for s in seeds
    ]


@router.post("/api/seeds")
def run_seeds_endpoint(request: Request, req: SeedRequest, conn: DbConn) -> dict:
    """Load all seeds."""
    require_permission(request, "execute")

    with exclusive_run("seeds"):
        results = run_seeds(
            conn, get_project_dir() / "seeds", schema=req.schema_name, force=req.force
        )
    return {"results": results}


# --- Sources ---


@router.get("/api/sources")
def list_sources_endpoint(request: Request) -> list[dict]:
    """List declared sources from sources.yml."""
    require_permission(request, "read")
    config = get_config()
    return [
        {
            "name": s.name,
            "schema": s.schema,
            "description": s.description,
            "freshness_hours": s.freshness_hours,
            "connection": s.connection,
            "tables": [
                {
                    "name": t.name,
                    "description": t.description,
                    "columns": [
                        {"name": c.name, "description": c.description}
                        for c in t.columns
                    ],
                    "loaded_at_column": t.loaded_at_column,
                }
                for t in s.tables
            ],
        }
        for s in config.sources
    ]


@router.get("/api/sources/freshness")
def check_sources_freshness(
    request: Request, conn: DbConnReadOnly
) -> list[dict]:
    """Check source freshness against declared SLAs."""
    require_permission(request, "read")
    config = get_config()

    results = []
    ensure_meta_table(conn)
    for src in config.sources:
        sla_hours = src.freshness_hours
        if sla_hours is None:
            continue
        for tbl in src.tables:
            full_name = f"{src.schema}.{tbl.name}"
            last_loaded = None
            if tbl.loaded_at_column:
                try:
                    row = conn.execute(
                        f'SELECT MAX({quote_identifier(tbl.loaded_at_column)}) FROM {quote_path(src.schema, tbl.name)}'
                    ).fetchone()
                    if row and row[0]:
                        last_loaded = stamp(row[0])
                except duckdb.Error:
                    pass
            if not last_loaded:
                try:
                    row = conn.execute(
                        "SELECT MAX(started_at) FROM _havn.run_log "
                        "WHERE target = ? AND status = 'success'",
                        [full_name],
                    ).fetchone()
                    if row and row[0]:
                        last_loaded = stamp(row[0])
                except duckdb.Error:
                    pass

            hours_ago = None
            is_stale = last_loaded is None
            if last_loaded:
                try:
                    row = conn.execute(
                        "SELECT EXTRACT(EPOCH FROM (current_timestamp - ?::TIMESTAMP)) / 3600",
                        [last_loaded],
                    ).fetchone()
                    if row:
                        hours_ago = round(row[0], 1)
                        is_stale = hours_ago > sla_hours
                except Exception:
                    is_stale = True

            results.append(
                {
                    "source": src.name,
                    "table": full_name,
                    "sla_hours": sla_hours,
                    "last_loaded": last_loaded,
                    "hours_ago": hours_ago,
                    "is_stale": is_stale,
                }
            )
    return results


# --- Exposures ---


@router.get("/api/exposures")
def list_exposures_endpoint(request: Request) -> list[dict]:
    """List declared exposures from exposures.yml."""
    require_permission(request, "read")
    config = get_config()
    return [
        {
            "name": e.name,
            "description": e.description,
            "owner": e.owner,
            "depends_on": e.depends_on,
            "type": e.type,
            "url": e.url,
        }
        for e in config.exposures
    ]


# --- Environment management ---


# --- Database resource settings ---


@router.get("/api/config/database")
def get_database_config(request: Request) -> dict:
    """Get database resource settings."""
    require_permission(request, "read")
    config = get_config()
    return {
        "memory_limit": config.database.memory_limit or "",
        "threads": config.database.threads,
    }


class DatabaseConfigUpdate(BaseModel):
    memory_limit: str | None = None
    threads: int | None = Field(default=None, ge=0, le=1024)


@router.put("/api/config/database")
def update_database_config(request: Request, body: DatabaseConfigUpdate) -> dict:
    """Update database resource settings in project.yml."""
    require_permission(request, "write")
    project_dir = get_project_dir()
    yml_path = project_dir / "project.yml"
    if not yml_path.exists():
        raise HTTPException(404, "project.yml not found")

    if body.memory_limit and body.memory_limit.strip():
        try:
            check_memory_limit(body.memory_limit)
        except ValueError as e:
            raise HTTPException(400, str(e)) from e

    # Edited in place (comments kept), written atomically.
    try:
        with yamlio.edit_yaml(yml_path) as raw:
            database = yamlio.ensure_map(raw, "database")

            if body.memory_limit is not None:
                if body.memory_limit.strip():
                    yamlio.set_value(database, "memory_limit", body.memory_limit.strip())
                else:
                    yamlio.delete_key(raw, "database", "memory_limit")

            if body.threads is not None:
                if body.threads > 0:
                    yamlio.set_value(database, "threads", body.threads)
                else:
                    yamlio.delete_key(raw, "database", "threads")
    except yamlio.YamlLoadError as e:
        raise HTTPException(400, str(e))

    # Reset shared connection so new settings take effect
    reset_shared_conn()
    clear_config_cache()

    return {"status": "ok", "memory_limit": body.memory_limit, "threads": body.threads}


@router.get("/api/config/currency")
def get_currency(request: Request) -> dict:
    """The currency amounts are shown in: ``set`` in project.yml, and ``used``, which is it or that of the accounts."""
    require_permission(request, "read")

    config = get_config()
    return {"set": config.currency, "used": project_currency(get_project_dir(), config)}


class CurrencyUpdate(BaseModel):
    #: Empty takes the setting away.
    currency: str = Field(default="", pattern=r"^\s*([A-Za-z]{3})?\s*$")


@router.put("/api/config/currency")
def update_currency(request: Request, body: CurrencyUpdate) -> dict:
    """Write ``currency`` in project.yml."""
    require_permission(request, "write")
    path = get_project_dir() / "project.yml"
    if not path.exists():
        raise HTTPException(404, "project.yml not found")
    code = body.currency.strip().upper()
    try:
        set_currency(get_project_dir(), code)
    except yamlio.YamlLoadError as e:
        raise HTTPException(400, str(e)) from e
    clear_config_cache()
    return get_currency(request)


class ModelUpdate(BaseModel):
    model: str = Field(pattern=MODEL_NAME)
    effort: Literal["low", "medium", "high", "xhigh", "max"]


@router.get("/api/config/model")
def get_model(request: Request) -> dict:
    """The language model that works out answers in the simple view, how much it thinks, and what there is to choose."""
    require_permission(request, "read")
    try:
        return model_choice(get_config())
    except WizardConfigError as e:
        raise HTTPException(400, str(e)) from e


@router.put("/api/config/model")
def update_model(request: Request, body: ModelUpdate) -> dict:
    """Write both under ``ai: wizard:`` in project.yml. The next question uses them."""
    require_permission(request, "write")
    path = get_project_dir() / "project.yml"
    if not path.exists():
        raise HTTPException(404, "project.yml not found")
    try:
        set_model_choice(get_project_dir(), body.model, body.effort)
    except yamlio.YamlLoadError as e:
        raise HTTPException(400, str(e)) from e
    clear_config_cache()
    return get_model(request)


@router.get("/api/environment")
def get_environment(request: Request) -> dict:
    """Get current environment and available environments."""
    require_permission(request, "read")
    config = get_config()
    return {
        "active": config.active_environment,
        "available": list(config.environments.keys()),
        "database_path": config.database.path,
        "defer": _defer_status(config),
        "branch": _branch_status(config),
    }


def _branch_status(config) -> dict:
    """The branch warehouse resolution, so the switcher can show it."""
    return branch_payload(config)


def _defer_status(config) -> dict | None:
    """The active environment's defer target, and whether it can be read now.

    ``lockable`` is what decides whether the next deferred run starts at all:
    DuckDB refuses a read-only attach while any process holds that file open
    for writing. It is probed by opening and closing the file, so it
    describes this instant and not the one after it.
    """
    if config.branch.active:
        # A branch warehouse defers to its base, not to an environment's
        # `defer:` (it has no active environment at all).
        from havn.engine.branches import base_warehouse_path

        lockable, reason = target_lockable(base_warehouse_path(config))
        return {
            "target": config.branch.base_label,
            "path": config.branch.base_path,
            "lockable": lockable,
            "reason": reason,
        }

    env_name = config.active_environment
    env_cfg = config.environments.get(env_name) if env_name else None
    target = getattr(env_cfg, "defer", None) if env_cfg is not None else None
    if not target:
        return None
    path = defer_target_path(config, target)
    resolved = None
    if path is not None:
        resolved = path if path.is_absolute() else (config.project_dir / path)
    lockable, reason = (False, "no database path") if resolved is None else target_lockable(resolved)
    return {
        "target": target,
        "path": str(path) if path is not None else None,
        "lockable": lockable,
        "reason": reason,
    }


@router.put("/api/environment/{env_name}")
def switch_environment(request: Request, env_name: str) -> dict:
    """Switch the active environment."""
    require_permission(request, "write")
    config = get_config()
    if env_name not in config.environments:
        raise HTTPException(404, f"Environment '{env_name}' not found")
    set_active_env(env_name)
    invalidate_config_cache()
    try:
        new_config = get_config()
    except ProjectConfigError as e:
        # Staying on an environment that cannot be read would answer every
        # request with an error, the one that switches back included.
        set_active_env(config.active_environment)
        invalidate_config_cache()
        raise HTTPException(400, str(e)) from e
    # Reset DB connection so it reconnects to the new environment's database
    reset_shared_conn()
    return {
        "active": new_config.active_environment,
        "database_path": new_config.database.path,
    }


# --- Overview ---


@router.get("/api/overview")
def get_overview(request: Request, conn: DbConnReadOnlyOptional) -> dict:
    """Get an overview of the platform: pipeline health, warehouse stats, recent activity."""
    user = require_permission(request, "read")
    withheld = counts_withheld_from(user, conn) if conn is not None else (lambda _name=None: False)
    noted = details_withheld_from(user, conn) if conn is not None else (lambda _name=None: False)

    result: dict[str, Any] = {
        "recent_runs": [],
        "schemas": [],
        "total_tables": 0,
        "total_rows": 0,
        "connectors": 0,
        "has_data": False,
        "streams": {},
    }

    config = get_config()
    result["project_name"] = config.name
    result["is_sample"] = config.sample and not files_beside_the_sample(get_project_dir())
    result["can_start_fresh"] = result["is_sample"] and not people.any_in(conn)
    result["streams"] = {
        name: {"description": s.description, "schedule": s.schedule}
        for name, s in config.streams.items()
    }

    try:
        import havn.connectors  # noqa: F401
        from havn.engine.connector import list_configured_connectors

        result["connectors"] = len(list_configured_connectors(get_project_dir()))
    except Exception:
        pass

    if conn is not None:
        try:
            rows = conn.execute(
                """
                SELECT r.run_id, r.run_type, r.target, r.status,
                       r.started_at, r.duration_ms, r.rows_affected, r.error
                FROM _havn.run_log r
                INNER JOIN (
                    SELECT target, MAX(started_at) AS max_started
                    FROM _havn.run_log
                    GROUP BY target
                ) latest ON r.target = latest.target
                        AND r.started_at = latest.max_started
                ORDER BY r.started_at DESC
                """
            ).fetchall()
            result["recent_runs"] = [
                {
                    "run_id": r[0],
                    "run_type": r[1],
                    "target": r[2],
                    "status": r[3],
                    "started_at": stamp(r[4]),
                    "duration_ms": r[5],
                    "rows_affected": None if withheld(r[2]) else r[6],
                    "error": DETAILS_KEPT_BACK if r[7] and noted(r[2]) else r[7],
                }
                for r in rows
            ]
        except duckdb.Error:
            logger.debug("Recent runs could not be read", exc_info=True)

    if conn is not None:
        try:
            tables = conn.execute(
                """
                SELECT table_schema, table_name, table_type
                FROM information_schema.tables
                WHERE table_catalog = current_database()
                UNION ALL
                SELECT DISTINCT schema_name, view_name, 'VIEW'
                FROM duckdb_views()
                WHERE schema_name = 'information_schema'
                ORDER BY 1, 2
                """
            ).fetchall()

            schema_map: dict[str, dict] = {}
            for schema, table_name, table_type in tables:
                if schema not in schema_map:
                    schema_map[schema] = {
                        "name": schema,
                        "tables": 0,
                        "views": 0,
                        "total_rows": 0,
                    }
                if table_type == "VIEW":
                    schema_map[schema]["views"] += 1
                else:
                    schema_map[schema]["tables"] += 1

            # Use cached row counts from model_state — never live COUNT(*)
            try:
                cached_rows = conn.execute(
                    "SELECT model_path, row_count FROM _havn.model_state WHERE row_count IS NOT NULL"
                ).fetchall()
                for model_path, rc in cached_rows:
                    parts = model_path.split(".", 1)
                    if len(parts) == 2 and parts[0] in schema_map and not withheld(model_path):
                        schema_map[parts[0]]["total_rows"] += rc
            except duckdb.Error:
                logger.debug("Row counts could not be read", exc_info=True)

            SCHEMA_ORDER = ["landing", "bronze", "silver", "gold"]
            sorted_schemas = sorted(
                schema_map.values(),
                key=lambda s: (
                    SCHEMA_ORDER.index(s["name"])
                    if s["name"] in SCHEMA_ORDER
                    else 100,
                    s["name"],
                ),
            )
            result["schemas"] = sorted_schemas
            # Header counters represent USER data only — `_havn` is havn's
            # own metadata and `information_schema` is the SQL standard
            # introspection catalog. Including them produces "41 tables"
            # on a fresh project where the user has 15 user tables, which
            # is the kind of confusion the case-test pass surfaced.
            def _is_user_schema(name: str) -> bool:
                if not name:
                    return False
                if name in ("_havn", "information_schema", "main"):
                    return False
                if name.startswith("__"):
                    return False
                return True

            user_schemas = [s for s in sorted_schemas if _is_user_schema(s["name"])]
            result["total_tables"] = sum(
                s["tables"] + s["views"] for s in user_schemas
            )
            result["total_rows"] = sum(s["total_rows"] for s in user_schemas)
            result["has_data"] = result["total_tables"] > 0
        except duckdb.Error:
            logger.debug("The list of tables could not be read", exc_info=True)

    return result


@router.post("/api/project/clear-sample")
def clear_sample_project(request: Request) -> dict:
    """Clear sample project files and reset to an empty project."""
    require_permission(request, "write")

    config = get_config()
    if not config.sample:
        raise HTTPException(400, "This is not a sample project")

    # Not while something is running: the wipe takes the warehouse from under it.
    with exclusive_run("Start fresh"):
        return _clear_sample(config)


def _clear_sample(config) -> dict:
    project_dir = get_project_dir()
    if get_backend().exists():
        with get_read_pool().connection() as conn:
            if people.any_in(conn):
                raise HTTPException(
                    409,
                    "The accounts people sign in with are kept in this warehouse, and starting fresh would delete "
                    "them, so it is refused here. To delete them too, stop the server and run havn clear.",
                )
    own = files_beside_the_sample(project_dir)
    if own:
        raise HTTPException(
            409,
            f"This project has files of its own next to the sample ({name_a_few(own)}). "
            "Starting fresh would delete them, so it is refused here. "
            "Delete the sample files you no longer want from the file list.",
        )

    # Before the file goes.
    reset_shared_conn()

    clear_sample(project_dir, config)

    # Invalidate caches
    invalidate_config_cache()

    return {"status": "ok", "message": "Sample project cleared"}


# --- Versioning / Time Travel ---


@router.get("/api/versions")
def list_versions_endpoint(
    request: Request, conn: DbConnReadOnly
) -> list[dict]:
    """List all warehouse versions."""
    user = require_permission(request, "read")

    versions = list_versions(conn)
    if counts_withheld_from(user, conn)():
        for version in versions:
            version["total_rows"] = None
    return versions


@router.post("/api/versions")
def create_version_endpoint(request: Request, conn: DbConn) -> dict:
    """Create a new version snapshot."""
    require_permission(request, "write")

    return create_version(conn, get_project_dir())


@router.get("/api/versions/{version_id}")
def get_version_endpoint(
    request: Request, version_id: str, conn: DbConnReadOnly
) -> dict:
    """Get details of a specific version."""
    user = require_permission(request, "read")

    result = get_version(conn, version_id)
    if not result:
        raise HTTPException(404, f"Version '{version_id}' not found")
    withheld = counts_withheld_from(user, conn)
    for name, table in result["tables"].items():
        if isinstance(table, dict) and "row_count" in table and withheld(name):
            table["row_count"] = None
    return result


@router.get("/api/versions/{from_version}/diff")
def diff_versions_endpoint(
    request: Request,
    from_version: str,
    to_version: str | None = None,
    conn: DbConnReadOnlyOptional = None,
) -> dict:
    """Diff two versions or a version against current state."""
    user = require_permission(request, "read")

    if not conn:
        return {"error": "Database not found"}
    result = diff_versions(conn, get_project_dir(), from_version, to_version)
    withheld = counts_withheld_from(user, conn)
    for change in result.get("changes") or []:
        if withheld(change.get("table")):
            change.update({k: None for k in ("rows", "rows_before", "rows_after", "row_diff") if k in change})
    return result


@router.post("/api/versions/{version_id}/restore")
def restore_version_endpoint(
    request: Request, version_id: str, conn: DbConn
) -> dict:
    """Restore tables from a version snapshot."""
    require_permission(request, "write")

    return restore_version(conn, get_project_dir(), version_id)


@router.get("/api/versions/timeline/{table_name}")
def get_table_timeline(
    request: Request, table_name: str, conn: DbConnReadOnly
) -> list[dict]:
    """Get the version history timeline for a specific table."""
    user = require_permission(request, "read")

    versions = table_timeline(conn, table_name)
    if counts_withheld_from(user, conn)(table_name):
        for version in versions:
            version["row_count"] = None
    return versions
