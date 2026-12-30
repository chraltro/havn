"""SQL query execution, table browsing, and autocomplete endpoints."""

from __future__ import annotations

import logging
import re
import time
from datetime import datetime, timezone
from decimal import Decimal

import duckdb
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from havn.engine import query_store
from havn.clock import stamp
from havn.engine.utils import quote_identifier
from havn.server.deps import (
    PageLimit,
    DbConn,
    DbConnReadOnly,
    _get_config,
    _get_project_dir,
    _govern,
    _require_permission,
    _serialize,
    _validate_identifier,
)
from havn.engine.masking import list_policies, create_policy, delete_policy, get_policy
from havn.server.routes.masking import MANAGE_MASKING_PERMISSION

logger = logging.getLogger("havn.server")

router = APIRouter()

# --- Constants ---

_SLOW_QUERY_THRESHOLD_MS = 5000
#: How many tables the list of what is in each looks into.
MAX_CONTENTS = 300


# --- SQL safety validation ---
# The implementation lives in havn.engine.sql_safety so non-HTTP surfaces
# (MCP server, semantic layer, CLI) share the exact same rules.

from havn.engine.sql_safety import (  # noqa: E402
    ReadOnlyQueryError,
    validate_read_only_query,
)


def _validate_query_sql(sql: str, conn=None, user: dict | None = None) -> None:
    """Reject SQL that is not a safe read-only query (HTTP flavour).

    See :func:`havn.engine.sql_safety.validate_read_only_query` for the rules.
    Pass the connection the query will run on (unknown functions and types
    are then refused instead of auto-loading an extension) and the user (an
    admin may read settings).
    """
    try:
        validate_read_only_query(
            sql, admin=bool(user) and user.get("role") == "admin" and not user.get("agent"), conn=conn,
        )
    except ReadOnlyQueryError as e:
        raise HTTPException(e.status_code, str(e))


# --- Pydantic models ---


QueryParams = dict[str, str | int | float | bool | None]


class QueryRequest(BaseModel):
    sql: str = Field(..., min_length=1, max_length=100_000)
    limit: int | None = Field(default=None, gt=0, le=50_000)
    offset: int = Field(default=0, ge=0)
    params: QueryParams | None = Field(
        default=None, description="Named values bound to $name placeholders"
    )
    remember: bool = Field(default=False, description="Keep the query in the history of the person who runs it")


class ExplainRequest(BaseModel):
    sql: str = Field(..., min_length=1, max_length=100_000)
    params: QueryParams | None = None


from havn.engine.query_governor import STOPPED, TOO_LONG, QueryTimeoutError, get_timeout_for_role

_QUERY_TIMEOUT_SECONDS = 30  # fallback; overridden per-role below


# --- Explain / Profile endpoints ---


def _plannable(governed) -> str:
    """The SQL to plan, unless the plan would tell of rows a row policy filters (see ``govern_query``)."""
    if governed.filtered:
        raise HTTPException(
            403,
            "This query reads a table with a row policy, and its plan would tell of rows "
            "the policy filters. The query itself runs as usual.",
        )
    return governed.sql


@router.post("/api/query/explain")
def explain_endpoint(request: Request, req: ExplainRequest, conn: DbConnReadOnly) -> dict:
    """Run EXPLAIN on a SQL query and return structured plan + raw text."""
    user = _require_permission(request, "read")
    _validate_query_sql(req.sql, conn, user)
    # A plan carries row estimates (and, analysed, actual counts) of what it
    # reads, so it is planned for the governed query, not the raw one.
    sql = _plannable(_govern(req.sql, user, conn, params=req.params))
    try:
        from havn.engine.explain import explain_query as _explain_query, plan_to_dict

        plan_node, raw = _explain_query(conn, sql, params=req.params)
        return {"plan": plan_to_dict(plan_node), "raw": raw}
    except Exception as e:
        logger.warning("EXPLAIN failed: %s", e)
        raise HTTPException(400, str(e))


@router.post("/api/query/explain-analyze")
def explain_analyze_endpoint(request: Request, req: ExplainRequest, conn: DbConnReadOnly) -> dict:
    """Run EXPLAIN ANALYZE on a SQL query and return structured plan + raw text."""
    user = _require_permission(request, "read")
    _validate_query_sql(req.sql, conn, user)
    sql = _plannable(_govern(req.sql, user, conn, params=req.params))
    from havn.engine.explain import enrich_plan_dict, explain_analyze_query, plan_to_dict
    from havn.engine.governed_query import GovernedQueryError, read_only_execution, watched

    try:
        # EXPLAIN ANALYZE runs the query: same read-only transaction, time limit and Stop as /api/query.
        with watched(conn, user.get("username"), get_timeout_for_role(user.get("role", "viewer")), f"explain:{req.sql[:60]}"):
            plan_node, raw = explain_analyze_query(conn, sql, params=req.params, guard=read_only_execution)
        return {"plan": enrich_plan_dict(plan_to_dict(plan_node)), "raw": raw}
    except GovernedQueryError as e:
        raise HTTPException(e.status_code, str(e)) from e
    except Exception as e:
        logger.warning("EXPLAIN ANALYZE failed: %s", e)
        raise HTTPException(400, str(e))


@router.post("/api/query/profile")
def profile_query(request: Request, req: ExplainRequest, conn: DbConnReadOnly) -> dict:
    """Run EXPLAIN ANALYZE on a SQL query and return the profiled plan."""
    return explain_analyze_endpoint(request, req, conn)


# --- Slow query metrics ---


@router.get("/api/metrics/slow-queries")
def get_slow_queries(request: Request, conn: DbConnReadOnly, limit: PageLimit = 50) -> list[dict]:
    """Return recent slow queries from _havn.slow_queries.

    For an administrator: the list is of everybody's queries, with the values they typed.
    """
    user = _require_permission(request, "read")
    if user.get("role") != "admin":
        return []
    try:
        from havn.engine.database import ensure_meta_table
        ensure_meta_table(conn)
        rows = conn.execute(
            "SELECT query_text, duration_ms, row_count, executed_at "
            "FROM _havn.slow_queries ORDER BY executed_at DESC LIMIT ?",
            [min(limit, 500)],
        ).fetchall()
        return [
            {
                "query_text": r[0],
                "duration_ms": r[1],
                "row_count": r[2],
                "executed_at": stamp(r[3]),
            }
            for r in rows
        ]
    except Exception as e:
        logger.warning("Failed to fetch slow queries: %s", e)
        raise HTTPException(400, str(e))


# --- Query endpoint ---


@router.post("/api/query")
def run_query(request: Request, req: QueryRequest, conn: DbConnReadOnly) -> dict:
    """Run an ad-hoc SQL query with a timeout."""
    user = _require_permission(request, "read")
    if not req.remember or user.get("agent"):
        return _run_query(request, req, conn, user)
    started = time.perf_counter()
    entry = {"sql": req.sql, "params": req.params, "status": "failed"}
    try:
        data = _run_query(request, req, conn, user)
        entry.update(status="ok", rows=len(data["rows"]))
        return data
    except HTTPException as e:
        entry["error"] = str(e.detail)
        if e.status_code == STOPPED:
            entry["status"] = "stopped"
        raise
    finally:
        entry["duration_ms"] = round((time.perf_counter() - started) * 1000)
        try:
            query_store.remember(_get_project_dir(), _person(user), [entry])
        except (OSError, TypeError, ValueError):
            logger.warning("The query history could not be written", exc_info=True)


def _person(user: dict) -> str:
    return str(user.get("username") or "anonymous")


# --- What a person ran and saved ---


class KeptQuery(BaseModel):
    sql: str = Field(..., min_length=1, max_length=100_000)
    params: QueryParams | None = None
    ts: datetime | None = None


class KeepRequest(BaseModel):
    queries: list[KeptQuery] = Field(..., min_length=1, max_length=100)


class SaveQueryRequest(BaseModel):
    name: str = Field(..., max_length=500)
    sql: str = Field(..., min_length=1, max_length=100_000)
    replace: bool = False


@router.get("/api/query/history")
def get_query_history(request: Request) -> dict:
    """What you ran in the last days, failed or not, and the queries you have saved. Nobody else's."""
    return query_store.load(_get_project_dir(), _person(_require_permission(request, "read")))


@router.get("/api/query/history/everybody")
def get_everybodys_history(request: Request, conn: DbConnReadOnly) -> dict:
    """What everybody ran in the last days, with who. For administrators, who have the same in the audit log."""
    user = _require_permission(request, "manage_users")
    if user.get("agent"):
        raise HTTPException(403, "An agent does not read what others have run.")
    from havn.engine.auth import list_users

    names = {str(u["username"]) for u in list_users(conn)} | {_person(user)}
    return {"history": query_store.of_everybody(_get_project_dir(), sorted(names)), "days": query_store.KEEP_DAYS}


@router.post("/api/query/history")
def keep_queries(request: Request, req: KeepRequest) -> dict:
    """Put text that was not run here in your history: an unrun draft, or what a browser kept before."""
    person = _person(_require_permission(request, "read"))
    now = datetime.now(timezone.utc)
    query_store.remember(_get_project_dir(), person, [
        {"sql": q.sql, "params": q.params,
         "ts": min(q.ts.astimezone(timezone.utc), now).isoformat(timespec="milliseconds") if q.ts else None}
        for q in req.queries
    ])
    return query_store.load(_get_project_dir(), person)


@router.delete("/api/query/history")
def clear_query_history(request: Request) -> dict:
    """Empty your own history. Saved queries stay."""
    query_store.clear(_get_project_dir(), _person(_require_permission(request, "read")))
    return {"status": "cleared"}


@router.post("/api/query/saved")
def save_query(request: Request, req: SaveQueryRequest) -> dict:
    """Keep a query under a name, for yourself."""
    person = _person(_require_permission(request, "read"))
    try:
        return query_store.save(_get_project_dir(), person, req.name, req.sql, replace=req.replace)
    except ValueError as e:
        raise HTTPException(409 if "already" in str(e) else 400, str(e)) from e


@router.delete("/api/query/saved")
def delete_saved_query(request: Request, name: str) -> dict:
    if not query_store.forget(_get_project_dir(), _person(_require_permission(request, "read")), name):
        raise HTTPException(404, f"There is no query named {name}")
    return {"status": "deleted", "name": name}


def _run_query(request: Request, req: QueryRequest, conn, user: dict) -> dict:
    sql = req.sql

    # Audit log the query execution
    try:
        from havn.engine.audit import query_text
        from havn.server.deps import log_audit_shared

        client_ip = request.client.host if request.client else None
        log_audit_shared(
            user=user.get("username", "anonymous"),
            action="query",
            resource=query_text(sql),
            detail="asked by a coding agent" if user.get("agent") else None,
            ip_address=client_ip,
        )
    except Exception:
        logger.debug("Failed to write audit log for query", exc_info=True)

    # --- Masking SQL command interception ---
    sql_stripped = sql.strip()

    # SHOW MASKING POLICIES
    if re.match(r'^\s*SHOW\s+MASKING\s+POLIC', sql_stripped, re.IGNORECASE | re.DOTALL):
        from havn.engine.masking import ensure_masking_table
        from havn.engine.write_queue import cursor_for
        from havn.server.deps import _get_shared_conn
        conn_rw = cursor_for(_get_shared_conn())
        try:
            ensure_masking_table(conn_rw)
            policies = list_policies(conn_rw)
            columns = ["id", "schema_name", "table_name", "column_name", "method", "method_config", "condition_column", "condition_value", "exempted_roles", "exempted_users", "created_at", "created_by"]
            rows = []
            for p in policies:
                rows.append([p.get(c, "") for c in columns])
            return {"columns": columns, "rows": rows, "row_count": len(rows), "truncated": False}
        finally:
            conn_rw.close()

    create_match = re.match(
        r'^\s*CREATE\s+MASKING\s+POLICY\s+ON\s+(\w+)\.(\w+)\.(\w+)\s+METHOD\s+(\w+)(?:\s+EXEMPT\s+([\w,\s.@-]+))?\s*$',
        sql_stripped, re.IGNORECASE | re.DOTALL
    )
    if create_match:
        # Same gate as the /api/masking/policies endpoints (admin only).
        _require_permission(request, MANAGE_MASKING_PERMISSION)
        schema, table, column, method, exempt_str = create_match.groups()
        method = method.lower()
        if method not in ('hash', 'redact', 'null', 'partial'):
            raise HTTPException(400, "Invalid masking method. Use: hash, redact, null, partial")
        from havn.engine.masking import ensure_masking_table, split_exempt
        exempted, people = split_exempt(exempt_str) if exempt_str else (['admin'], [])
        from havn.engine.write_queue import cursor_for
        from havn.server.deps import _get_shared_conn
        conn_rw = cursor_for(_get_shared_conn())
        try:
            ensure_masking_table(conn_rw)
            try:
                policy = create_policy(conn_rw, schema_name=schema, table_name=table, column_name=column, method=method,
                                       exempted_roles=exempted, exempted_users=people)
            except ValueError as e:
                raise HTTPException(400, str(e)) from e
            log_audit_shared(user.get("username", "anonymous"), "masking_policy_create", f"{schema}.{table}.{column}",
                             f"method={method}, exempt: {', '.join(exempted + people) or 'nobody'}")
            return {"columns": ["result", "id"], "rows": [["Masking policy created", policy["id"]]], "row_count": 1, "truncated": False}
        finally:
            conn_rw.close()

    drop_match = re.match(r'^\s*DROP\s+MASKING\s+POLICY\s+([\w-]+)\s*$', sql_stripped, re.IGNORECASE | re.DOTALL)
    if drop_match:
        _require_permission(request, MANAGE_MASKING_PERMISSION)
        policy_id = drop_match.group(1)
        from havn.engine.masking import ensure_masking_table
        from havn.engine.write_queue import cursor_for
        from havn.server.deps import _get_shared_conn
        conn_rw = cursor_for(_get_shared_conn())
        try:
            ensure_masking_table(conn_rw)
            before = get_policy(conn_rw, policy_id)
            deleted = delete_policy(conn_rw, policy_id)
            if deleted:
                log_audit_shared(user.get("username", "anonymous"), "masking_policy_delete",
                                 f"{before['schema_name']}.{before['table_name']}.{before['column_name']}", f"was {before['method']}")
                return {"columns": ["result"], "rows": [["Masking policy deleted"]], "row_count": 1, "truncated": False}
            raise HTTPException(404, f"Policy {policy_id} not found")
        finally:
            conn_rw.close()

    # Validation, governance rewrites (masking, and anything added to
    # prepare_governed_sql later), the role timeout and post-query masking
    # all live in the shared governed read path, so dashboards, published
    # links and reports apply exactly the same rules as this endpoint.
    from havn.engine.governed_query import (
        GovernedQueryError,
        QueryIdentity,
        run_governed_query,
    )

    try:
        data = run_governed_query(
            conn,
            sql,
            QueryIdentity.from_user(user, source="query"),
            params=req.params,
            limit=req.limit,
            offset=req.offset,
            timeout_s=get_timeout_for_role(user.get("role", "viewer")),
        )
    except GovernedQueryError as e:
        if e.status_code == 400:
            logger.warning("Query failed: %s", e)
        raise HTTPException(e.status_code, str(e))
    duration_ms = data.pop("duration_ms", 0)

    # Log slow queries
    if duration_ms >= _SLOW_QUERY_THRESHOLD_MS:
        try:
            from havn.engine.database import ensure_meta_table
            from havn.engine.write_queue import cursor_for
            from havn.server.deps import _get_shared_conn
            conn_rw = cursor_for(_get_shared_conn())
            try:
                ensure_meta_table(conn_rw)
                conn_rw.execute(
                    "INSERT INTO _havn.slow_queries (query_text, duration_ms, row_count) VALUES (?, ?, ?)",
                    [req.sql[:10_000], duration_ms, len(data["rows"])],
                )
            finally:
                conn_rw.close()
        except Exception:
            logger.debug("Failed to log slow query", exc_info=True)

    return data


# --- Tables ---


@router.get("/api/tables")
def list_tables(
    request: Request, conn: DbConnReadOnly, schema: str | None = None
) -> list[dict]:
    """List warehouse tables and views.

    Excludes ``information_schema`` and the ``_havn`` metadata schema so
    users only see their own data and the backend's queryable system
    tables (e.g. DuckLake's ``main.ducklake_*`` bookkeeping). Tables in
    a non-default catalog (DuckLake's ``__ducklake_metadata_warehouse``)
    are returned with the catalog prefixed onto the schema field, so
    a SELECT generated from the click handler is correctly qualified
    (``SELECT * FROM __ducklake_metadata_warehouse.main.ducklake_column``).
    """
    _require_permission(request, "read")
    # information_schema views don't list themselves in
    # information_schema.tables (chicken-and-egg with the SQL spec), so we
    # UNION in their rows from duckdb_views() to make them browseable.
    base_sql = """
        SELECT table_schema AS schema_label, table_name, table_type
        FROM information_schema.tables
        WHERE table_catalog = current_database()
        UNION ALL
        SELECT DISTINCT schema_name, view_name, 'VIEW'
        FROM duckdb_views()
        WHERE schema_name = 'information_schema'
    """
    if schema:
        _validate_identifier(schema, "schema")
        rows = conn.execute(
            f"SELECT * FROM ({base_sql}) WHERE schema_label = ? ORDER BY 1, 2",
            [schema],
        ).fetchall()
    else:
        rows = conn.execute(f"SELECT * FROM ({base_sql}) ORDER BY 1, 2").fetchall()
    return [{"schema": r[0], "name": r[1], "type": r[2]} for r in rows]


@router.get("/api/tables/contents")
def list_table_contents(request: Request, conn: DbConnReadOnly) -> list[dict]:
    """How much is in each of the project's own tables: rows, columns, first and last date, vouchers, and when it was built."""
    user = _require_permission(request, "read")
    from functools import partial

    from havn.engine.ingest_sources import script_tables
    from havn.engine.wizard import answers, warehouse
    from havn.engine.wizard.contents import table_contents
    from havn.engine.wizard.flows.new_source import connections
    from havn.server.deps import _counts_withheld, _discover_models_cached

    withheld, out = _counts_withheld(user, conn), []
    recorded = connections(_get_project_dir())
    scripts = {f"landing.{t}".lower(): str(e.get("script") or "") for e in recorded.values() for t in e.get("tables") or []}
    # A script somebody wrote or set up in Data Sources loads its tables just as well.
    for path, tables in script_tables(_get_project_dir()).items():
        for table in tables:
            scripts.setdefault(table, path)
    models = {m.full_name.lower(): _file_of(m) for m in _discover_models_cached(_get_project_dir() / "transform")}
    found = conn.execute(
        "SELECT table_schema, table_name FROM information_schema.tables WHERE table_catalog = current_database() "
        "AND table_schema NOT IN ('_havn', 'information_schema', 'pg_catalog') AND table_schema NOT LIKE '\\_\\_%' ESCAPE '\\' "
        "ORDER BY 1, 2 LIMIT ?", [MAX_CONTENTS]).fetchall()
    for schema, name in found:
        if withheld(f"{schema}.{name}"):
            out.append({"schema": schema, "name": name})
            continue
        got = table_contents(conn, schema, name, partial(answers.read_rows, conn, user=user))
        full = f"{schema}.{name}".lower()
        script = None if full in models else scripts.get(full)
        built = warehouse.last_sync(conn, script)[0] if script else warehouse.last_built(conn, f"{schema}.{name}")
        out.append({**{k: float(v) if isinstance(v, Decimal) else str(v) if k in ("first", "last") else v for k, v in got.items()},
                    "built_at": str(built) if built else None, "bytes": _bytes(conn, schema, name),
                    "made_by": models.get(full) or script or None})
    return out


def _file_of(model) -> str | None:
    try:
        return model.path.relative_to(_get_project_dir()).as_posix()
    except ValueError:
        return f"havn_packages/{model.package}" if getattr(model, "package", None) else None


def _bytes(conn, schema: str, name: str) -> int | None:
    """Room the table takes in the warehouse file, in whole blocks. None for a view, and where the file is not DuckDB's."""
    try:
        blocks, size = conn.execute(
            "SELECT count(DISTINCT block), any_value(s.block_size) FROM ("
            "SELECT unnest(list_append(additional_block_ids, block_id)) AS block FROM pragma_storage_info(?) WHERE persistent) p, "
            "(SELECT block_size FROM pragma_database_size() WHERE database_name = current_database()) s WHERE block >= 0",
            [f"{quote_identifier(schema)}.{quote_identifier(name)}"]).fetchall()[0]
    except duckdb.Error:
        return None
    return int(blocks) * int(size or 0) if blocks else None


def _shown_type(user: dict, kind: str) -> str:
    """A type as somebody may see it. An ENUM lists the values of the column, which may be masked."""
    from havn.engine.governance.source import type_label

    return kind if user.get("role") == "admin" and not user.get("agent") else type_label(kind)


@router.get("/api/tables/{schema}/{table}")
def describe_table(
    request: Request, schema: str, table: str, conn: DbConnReadOnly
) -> dict:
    """Get column info for a table."""
    from havn.server.deps import _validate_schema_label

    user = _require_permission(request, "read")
    catalog, schema_name = _validate_schema_label(schema)
    _validate_identifier(table, "table")
    if catalog is None:
        cols = conn.execute(
            """
            SELECT column_name, data_type, is_nullable
            FROM information_schema.columns
            WHERE table_catalog = current_database()
              AND table_schema = ? AND table_name = ?
            ORDER BY ordinal_position
            """,
            [schema_name, table],
        ).fetchall()
    else:
        cols = conn.execute(
            """
            SELECT column_name, data_type, is_nullable
            FROM information_schema.columns
            WHERE table_catalog = ? AND table_schema = ? AND table_name = ?
            ORDER BY ordinal_position
            """,
            [catalog, schema_name, table],
        ).fetchall()
    if not cols and schema_name == "information_schema":
        # information_schema.columns doesn't describe its own views; fall
        # back to duckdb_columns(). Don't filter by database_name — DuckDB
        # reports info_schema under 'system' even when current_database()
        # is something else (e.g. 'warehouse' on DuckLake).
        cols = conn.execute(
            """
            SELECT column_name, data_type, CASE WHEN is_nullable THEN 'YES' ELSE 'NO' END
            FROM duckdb_columns()
            WHERE schema_name = ? AND table_name = ?
            ORDER BY column_index
            """,
            [schema_name, table],
        ).fetchall()
    return {
        "schema": schema,
        "name": table,
        "columns": [
            {"name": c[0], "type": _shown_type(user, c[1]), "nullable": c[2] == "YES"} for c in cols
        ],
    }


def _to_drop(request: Request, conn, schema: str, table: str) -> tuple[dict, dict]:
    """``(user, what goes)`` for an administrator who is about to drop a table."""
    from havn.engine.drop_table import about

    user = _require_permission(request, "manage_users")
    if user.get("agent"):
        raise HTTPException(403, "An agent cannot drop a table")
    try:
        return user, about(conn, _get_project_dir(), _get_config(), schema, table)
    except LookupError as e:
        raise HTTPException(404, e.args[0])
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/api/tables/{schema}/{table}/drop")
def about_dropping(request: Request, schema: str, table: str, conn: DbConnReadOnly) -> dict:
    """What builds, loads and reads a table, to show before it is dropped. Administrators only."""
    return _to_drop(request, conn, schema, table)[1]


@router.delete("/api/tables/{schema}/{table}")
def drop_table(request: Request, schema: str, table: str, conn: DbConn) -> dict:
    """Drop a table or view. Administrators only. Its masking and row policies are kept for a table of the same name."""
    from havn.engine.audit import log_audit
    from havn.engine.drop_table import drop
    from havn.server.routes.pipeline import exclusive_run

    user, found = _to_drop(request, conn, schema, table)
    name = f"{found['schema']}.{found['name']}"
    with exclusive_run(f"drop {name}"):
        drop(conn, found)
    log_audit(conn, user.get("username") or "local", "table_drop", name,
              ip_address=request.client.host if request.client else None)
    return {"status": "dropped", "table": name}


@router.get("/api/tables/{schema}/{table}/sample")
def sample_table(
    request: Request,
    schema: str,
    table: str,
    conn: DbConnReadOnly,
    limit: int = 100,
    offset: int = 0,
) -> dict:
    """Get sample rows from a table with pagination."""
    from havn.server.deps import _validate_schema_label

    user = _require_permission(request, "read")
    catalog, schema_name = _validate_schema_label(schema)
    _validate_identifier(table, "table")
    limit = max(1, min(limit, 100_000))
    offset = max(0, offset)
    try:
        quoted = (
            f"{quote_identifier(catalog)}.{quote_identifier(schema_name)}.{quote_identifier(table)}" if catalog
            else f"{quote_identifier(schema_name)}.{quote_identifier(table)}"
        )
        governed = _govern(f"SELECT * FROM {quoted} LIMIT {limit} OFFSET {offset}", user, conn)
        result = conn.execute(governed.sql)
        columns = [desc[0] for desc in result.description]
        rows = [[_serialize(v) for v in row] for row in result.fetchall()]
        rows = governed.post_mask(columns, rows, conn)
        return {
            "schema": schema,
            "table": table,
            "columns": columns,
            "rows": rows,
            "limit": limit,
            "offset": offset,
            **({"masked": hidden} if (hidden := governed.hidden(columns, conn)) else {}),
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.warning("Sample query failed for %s.%s: %s", schema, table, e)
        raise HTTPException(400, str(e))


@router.get("/api/tables/{schema}/{table}/profile")
def profile_table(
    request: Request, schema: str, table: str, conn: DbConnReadOnly
) -> dict:
    """Get column-level statistics for a table."""
    from havn.server.deps import _validate_schema_label

    user = _require_permission(request, "read")
    catalog, schema_name = _validate_schema_label(schema)
    _validate_identifier(table, "table")
    try:
        quoted = (
            f"{quote_identifier(catalog)}.{quote_identifier(schema_name)}.{quote_identifier(table)}" if catalog
            else f"{quote_identifier(schema_name)}.{quote_identifier(table)}"
        )
        if catalog is None:
            cols = conn.execute(
                "SELECT column_name, data_type FROM information_schema.columns "
                "WHERE table_catalog = current_database() "
                "  AND table_schema = ? AND table_name = ? ORDER BY ordinal_position",
                [schema_name, table],
            ).fetchall()
        else:
            cols = conn.execute(
                "SELECT column_name, data_type FROM information_schema.columns "
                "WHERE table_catalog = ? AND table_schema = ? AND table_name = ? "
                "ORDER BY ordinal_position",
                [catalog, schema_name, table],
            ).fetchall()
        if not cols and schema_name == "information_schema":
            cols = conn.execute(
                "SELECT column_name, data_type FROM duckdb_columns() "
                "WHERE schema_name = ? AND table_name = ? ORDER BY column_index",
                [schema_name, table],
            ).fetchall()

        # Every statistic is computed over what this viewer may see: the
        # row-filtered relation, with masked columns already masked. Naming
        # the columns lets the rewriter mask each one before the query runs;
        # one it cannot (a by-name post-query policy) gets no min/max/avg
        # and masked samples.
        select_list = ", ".join(quote_identifier(c) for c, _t in cols) if cols else "*"
        governed = _govern(f"SELECT {select_list} FROM {quoted}", user, conn)
        source = f"({governed.sql}) AS _g"
        residual = {
            p["column_name"].lower() for p in governed.masks
            if not governed.masking_rewritten or p["id"] not in governed.handled_ids
        }
        row_count = conn.execute(f"SELECT COUNT(*) FROM {source}").fetchone()[0]

        profiles = []
        for col_name, col_type in cols:
            qcol = quote_identifier(col_name)
            stats: dict = {"name": col_name, "type": _shown_type(user, col_type)}
            post_masked = col_name.lower() in residual

            basic = conn.execute(
                f"SELECT COUNT(*) - COUNT({qcol}), COUNT(DISTINCT {qcol}) FROM {source}"
            ).fetchone()
            stats["null_count"] = basic[0]
            stats["distinct_count"] = basic[1]

            is_numeric = any(
                t in col_type.upper()
                for t in (
                    "INT",
                    "FLOAT",
                    "DOUBLE",
                    "DECIMAL",
                    "NUMERIC",
                    "BIGINT",
                    "SMALLINT",
                    "TINYINT",
                    "HUGEINT",
                )
            )
            if post_masked:
                stats["min"] = stats["max"] = None
                if is_numeric:
                    stats["avg"] = None
            elif is_numeric:
                num = conn.execute(
                    f"SELECT MIN({qcol}), MAX({qcol}), AVG(TRY_CAST({qcol} AS DOUBLE)) FROM {source}"
                ).fetchone()
                stats["min"] = _serialize(num[0])
                stats["max"] = _serialize(num[1])
                stats["avg"] = round(num[2], 4) if num[2] is not None else None
            else:
                minmax = conn.execute(
                    f"SELECT MIN({qcol}::VARCHAR), MAX({qcol}::VARCHAR) FROM {source}"
                ).fetchone()
                stats["min"] = minmax[0]
                stats["max"] = minmax[1]

            samples = conn.execute(
                f"SELECT DISTINCT {qcol}::VARCHAR FROM {source} WHERE {qcol} IS NOT NULL LIMIT 5"
            ).fetchall()
            values = [[s[0]] for s in samples]
            if post_masked:
                values = governed.post_mask([col_name], values, conn)
            stats["sample_values"] = [v[0] for v in values]

            profiles.append(stats)

        return {
            "schema": schema,
            "table": table,
            "row_count": row_count,
            "columns": profiles,
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.warning("Profile failed for %s.%s: %s", schema, table, e)
        raise HTTPException(400, str(e))


# --- Autocomplete ---


@router.get("/api/autocomplete")
def get_autocomplete(request: Request, conn: DbConnReadOnly) -> dict:
    """Get table and column names for query autocomplete."""
    user = _require_permission(request, "read")
    tables = conn.execute(
        """
        SELECT table_schema, table_name
        FROM information_schema.tables
        WHERE table_catalog = current_database()
        UNION ALL
        SELECT DISTINCT schema_name, view_name
        FROM duckdb_views()
        WHERE schema_name = 'information_schema'
        ORDER BY 1, 2
        """
    ).fetchall()

    columns = conn.execute(
        """
        SELECT table_schema, table_name, column_name, data_type
        FROM information_schema.columns
        WHERE table_catalog = current_database()
        UNION ALL
        SELECT DISTINCT schema_name, table_name, column_name, data_type
        FROM duckdb_columns()
        WHERE schema_name = 'information_schema'
        ORDER BY 1, 2
        """
    ).fetchall()

    return {
        "tables": [
            {"schema": t[0], "name": t[1], "full_name": f"{t[0]}.{t[1]}"}
            for t in tables
        ],
        "columns": [
            {
                "schema": c[0],
                "table": c[1],
                "name": c[2],
                "type": _shown_type(user, c[3]),
                "full_name": f"{c[0]}.{c[1]}.{c[2]}",
            }
            for c in columns
        ],
    }


# --- Export to CSV ---


class ExportRequest(BaseModel):
    sql: str = Field(..., min_length=1, max_length=100_000)
    params: QueryParams | None = None


@router.post("/api/query/export-csv")
def export_csv(request: Request, req: ExportRequest):
    """Stream query results as CSV download. No row limit."""
    user = _require_permission(request, "read")
    import csv
    import io

    # Validate the SQL is a safe read-only query
    _validate_query_sql(req.sql)

    # FastAPI (0.106+) closes yield-dependency cursors before a StreamingResponse body runs, so manage the read cursor manually and release it when the stream ends
    from havn.server.deps import _get_backend, _get_read_pool, _require_db

    _require_db(_get_backend())
    pool_ctx = _get_read_pool().connection()
    conn = pool_ctx.__enter__()

    def _release():
        try:
            pool_ctx.__exit__(None, None, None)
        except Exception:
            logger.debug("Failed to release export-csv cursor", exc_info=True)

    try:
        from havn.engine.governed_query import (
            GovernedQueryError,
            QueryIdentity,
            apply_post_query_governance,
            prepare_governed_sql,
        )

        csv_identity = QueryIdentity.from_user(user, source="export")
        try:
            csv_prepared = prepare_governed_sql(conn, req.sql, csv_identity, params=req.params)
        except GovernedQueryError as e:
            raise HTTPException(e.status_code, str(e))
        csv_sql = csv_prepared.sql

        csv_timeout = get_timeout_for_role(user.get("role", "viewer"))
        try:
            from havn.engine.query_governor import execute_governed
            result, _ = execute_governed(conn, csv_sql, timeout_s=csv_timeout, params=req.params)
            try:
                columns = [desc[0] for desc in result.description]
            except BaseException:
                result.close()
                raise
        except QueryTimeoutError as e:
            raise HTTPException(TOO_LONG, str(e))
        except Exception as e:
            raise HTTPException(400, f"SQL error: {e}")
    except BaseException:
        _release()
        raise

    def generate():
        try:
            buf = io.StringIO()
            writer = csv.writer(buf)
            # Header
            writer.writerow(columns)
            yield buf.getvalue()
            buf.seek(0)
            buf.truncate(0)
            # Stream rows in batches, applying masking to each batch
            while True:
                batch = result.fetchmany(5000)
                if not batch:
                    break
                serialized = [[_serialize(v) for v in row] for row in batch]
                serialized = apply_post_query_governance(
                    csv_prepared, columns, serialized, csv_identity, conn,
                )
                for row in serialized:
                    writer.writerow(row)
                yield buf.getvalue()
                buf.seek(0)
                buf.truncate(0)
        finally:
            result.close()  # ends the read-only transaction execute_governed opened
            _release()

    return StreamingResponse(
        generate(),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=export.csv"},
    )
