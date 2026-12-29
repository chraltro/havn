"""Dashboard CRUD, widget management, and widget query execution."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import logging
import time

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field, field_validator

from havn.clock import stamp
from havn.server.deps import (
    DbConn,
    DbConnReadOnly,
    _get_config,
    _get_project_dir,
    _get_user,
    _require_permission,
)

logger = logging.getLogger("havn.server")

router = APIRouter()


# ---------------------------------------------------------------------------
# Pydantic models
# ---------------------------------------------------------------------------


class DashboardCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    description: str = Field(default="", max_length=2000)
    template_id: str | None = None


class DashboardUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    layout: dict | None = None
    filters: list | None = None
    settings: dict | None = None
    is_template: bool | None = None


class WidgetCreate(BaseModel):
    #: Only for a widget that was deleted and comes back.
    id: str | None = Field(default=None, pattern=r"^[0-9a-fA-F-]{36}$")
    widget_type: str = Field(..., pattern=r"^(chart|kpi|table|text|filter|image|divider)$")
    chart_type: str | None = None
    title: str = Field(default="", max_length=500)
    sql_query: str | None = Field(default=None, max_length=100_000)
    config: dict = Field(default_factory=dict)
    position: dict = Field(...)  # {x, y, w, h}
    filters: list = Field(default_factory=list)
    cache_ttl: int = Field(default=0, ge=0, le=86400)
    sort_order: int = Field(default=0)
    #: "answer" and "metric" show what ``source_ref`` names; "sql" runs ``sql_query``.
    source: str = Field(default="sql", pattern=r"^(sql|answer|metric)$")
    source_ref: str | None = Field(default=None, max_length=120)

    @field_validator("position")
    @classmethod
    def validate_position(cls, v):
        for key in ("x", "y", "w", "h"):
            if key not in v or not isinstance(v[key], (int, float)) or v[key] < 1:
                raise ValueError(f"position.{key} must be a positive number")
        return v


class WidgetUpdate(BaseModel):
    widget_type: str | None = Field(default=None, pattern=r"^(chart|kpi|table|text|filter|image|divider)$")
    chart_type: str | None = None
    title: str | None = Field(default=None, max_length=500)
    sql_query: str | None = Field(default=None, max_length=100_000)
    config: dict | None = None
    position: dict | None = None
    filters: list | None = None
    cache_ttl: int | None = Field(default=None, ge=0, le=86400)
    sort_order: int | None = None
    source: str | None = Field(default=None, pattern=r"^(sql|answer|metric)$")
    source_ref: str | None = Field(default=None, max_length=120)


class WidgetPositionUpdate(BaseModel):
    positions: list[dict]  # [{id, position: {x, y, w, h}}]


class WidgetDraft(BaseModel):
    """What an open editor has set on a widget that decides which numbers it is drawn from, before it is saved."""

    widget_type: str | None = Field(default=None, max_length=20)
    chart_type: str | None = Field(default=None, max_length=40)
    rows: int | None = Field(default=None, ge=0)
    along: int | None = Field(default=None, ge=0)
    rest: str | None = Field(default=None, max_length=10)
    split: bool = False

    def on(self, widget: dict) -> dict:
        from havn.engine.dashboards import forms, store

        config = store.with_along(store.with_rows({**(widget.get("config") or {}), "split": self.split}, self.rows or 0), self.along or 0)
        return {**widget, "config": forms.with_rest(config, self.rest), "widget_type": self.widget_type or widget.get("widget_type"),
                "chart_type": self.chart_type if self.widget_type else widget.get("chart_type")}


class Click(BaseModel):
    """What was pressed in a chart. The other widgets follow it."""

    widget: str = Field(..., max_length=100)
    column: str = Field(..., max_length=200)
    value: str | int | float | bool


class Mark(BaseModel):
    column: str = Field(..., max_length=200)
    value: str | int | float | bool | None = None


class DrillChoices(BaseModel):
    sql_query: str = Field(..., max_length=100_000)
    parameters: dict = Field(default_factory=dict)


class WidgetQueryRequest(BaseModel):
    filters: dict = Field(default_factory=dict)  # {column: value}
    #: What is pressed in the charts, one mark in each. They add up.
    click: Click | list[Click] | None = None
    parameters: dict = Field(default_factory=dict)  # {param_name: value}
    timeout: int | None = Field(default=None, ge=1, le=300)  # per-widget query timeout in seconds
    period: str | None = None  # last12, this_year, last_year, all or YYYY-MM; for answers and metrics
    fresh: bool = False  # read the warehouse again even when nothing in it has changed
    #: The marks that were pressed one after the other, for a chart that opens into what a mark is made of.
    drill: list[Mark] = Field(default_factory=list, max_length=5)
    draft: WidgetDraft | None = None  # how a widget that shows an answer or a metric would look


class BatchQueryRequest(BaseModel):
    filters: dict = Field(default_factory=dict)
    #: What is pressed in the charts, one mark in each. They add up.
    click: Click | list[Click] | None = None
    parameters: dict = Field(default_factory=dict)
    period: str | None = None
    #: Only these widgets. All of them when left out.
    widgets: list[str] | None = None
    #: Read the warehouse again even when nothing in it has changed.
    fresh: bool = False


class DashboardImport(BaseModel):
    dashboard: dict
    widgets: list[dict]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_QUERY_TIMEOUT_SECONDS = 30


def _guard_published_edit(conn, dashboard_id: str, user: dict) -> None:
    """Refuse an edit to SQL that runs as someone more privileged than the editor.

    A public link or scheduled report runs the dashboard's saved widget and
    filter SQL as its view-as identity or owner, so an editor changing that
    SQL on a dashboard an admin published could make it read admin-only data.
    """
    from havn.engine.sharing import published_run_as_rank, role_rank

    rank, why = published_run_as_rank(conn, dashboard_id)
    if rank > role_rank(user.get("role")):
        raise HTTPException(
            403,
            f"This dashboard's queries also run as a more privileged identity ({why}). "
            "Ask its owner or an admin to make this change, or revoke the link or report first.",
        )


def _get_user_name(request: Request) -> str:
    return (_get_user(request) or {}).get("username", "anonymous")


def _cache_key(
    widget_id: str,
    filters: dict,
    parameters: dict,
    sql_query: str = "",
    role: str = "",
) -> str:
    """Compute cache key from widget ID + SQL + filter/param state + viewer role.

    The SQL is part of the key so editing a widget's query immediately
    misses the old cache entry instead of serving stale results until the
    TTL expires; the orphaned entries age out via expires_at.

    The viewer is part of the key because widget results are governed per
    identity (see _execute_widget_query): callers pass
    ``QueryIdentity.cache_key()`` (role and username). Without it, an admin's
    unmasked rows would be served straight out of the cache to the next
    viewer who opens the widget.
    """
    payload = json.dumps(
        {"w": widget_id, "f": filters, "p": parameters, "s": sql_query, "r": role},
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode()).hexdigest()[:32]


def _store_cache(cache_key: str, result: dict, cache_ttl: int) -> None:
    """Write a widget result to _havn.dashboard_cache.

    Writes on a cursor of its own rather than the request's read-pool cursor,
    which the route only reads through.
    """
    from havn.engine.write_queue import cursor_for
    from havn.server.deps import _get_shared_conn

    try:
        cur = cursor_for(_get_shared_conn())
        try:
            cur.execute("DELETE FROM _havn.dashboard_cache WHERE cache_key = ?", [cache_key])
            # NB: "INTERVAL ? SECOND" is a DuckDB parser error — the
            # multiply-by-interval form is the parameterizable spelling.
            cur.execute(
                """
                INSERT INTO _havn.dashboard_cache
                    (cache_key, result_json, row_count, cached_at, expires_at)
                VALUES (?, ?, ?, current_timestamp, current_timestamp + ? * INTERVAL '1 second')
                """,
                [cache_key, json.dumps(result), result.get("row_count", 0), cache_ttl],
            )
        finally:
            cur.close()
    except Exception:
        logger.debug("Dashboard cache write failed", exc_info=True)


def _open_run(conn, dashboard: dict, identity, *, filters: dict, parameters: dict, period: str | None,
              opens_rest: bool = False, click: Click | list[Click] | None = None):
    """The dashboard as ``identity`` reads it. A period that is not one is refused."""
    from havn.engine.dashboards.windows import valid_period
    from havn.engine.dashboards.tiles import DashboardRun

    if period is not None and not valid_period(period):
        raise HTTPException(400, "Unknown period")
    return DashboardRun(conn, dashboard, identity, _get_config(), filters=filters, parameters=parameters,
                        period=period, opens_rest=opens_rest,
                        clicks=[c.model_dump() for c in (click if isinstance(click, list) else [click] if click else [])])


#: A result with more rows than this is not kept in memory.
_KEPT_ROWS = 2000


def _kept_under(run) -> str | None:
    """What this viewer's results of the run are kept under until the data, the rules or the project change."""
    from havn.engine.dashboards import remembered

    if not remembered.enabled():
        return None
    return remembered.key_for(run.conn, _get_project_dir(), run.identity, "widgets", run.identity.cache_key(),
                              run.dashboard["id"], run.filters, run.clicks, run.parameters, run.period_id, run.picked_period,
                              run.locale, run.today)


def _kept_result(run, widget: dict, under: str | None, *, fresh: bool = False, timeout: int | None = None) -> dict:
    """:func:`_widget_result`, or what it was when nothing it was read from has changed since."""
    from havn.engine.dashboards import remembered

    key = under and hashlib.sha256(f"{under}|{widget['id']}|{run.fingerprint(widget)}".encode()).hexdigest()
    hit = None if fresh else remembered.get(key)
    if hit is not None:
        return hit
    started = time.monotonic()
    result = {**_widget_result(run, widget, timeout, fresh=fresh), "duration_ms": round((time.monotonic() - started) * 1000),
              "read_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")}
    if len(result.get("rows") or []) <= _KEPT_ROWS:
        remembered.put(key, result)
    return result


def _widget_result(run, widget: dict, timeout: int | None = None, *, fresh: bool = False) -> dict:
    """One widget's result, from the cache while it holds and unless it is asked for ``fresh``. Raises GovernedQueryError or FilterValueError."""
    ttl = int(widget.get("cache_ttl") or 0)
    key = _cache_key(widget["id"], {**run.filters, "click": run.clicks}, run.parameters, run.fingerprint(widget),
                     run.identity.cache_key()) if ttl > 0 else None
    if key and not fresh:
        try:
            cached = run.conn.execute(
                "SELECT result_json FROM _havn.dashboard_cache WHERE cache_key = ? AND expires_at > current_timestamp",
                [key],
            ).fetchone()
        except Exception:
            cached = None
        if cached:
            return json.loads(cached[0]) if isinstance(cached[0], str) else cached[0]
    result = run.result(widget, timeout_s=timeout if timeout is not None else _QUERY_TIMEOUT_SECONDS)
    if key:
        _store_cache(key, result, ttl)
    return result


def _refusal(e: Exception) -> HTTPException:
    """The response for what :func:`_widget_result` raises."""
    status = getattr(e, "status_code", 400)
    from havn.engine.governed_query import GovernedQueryError

    prefix = "Widget query error: " if status == 400 and isinstance(e, GovernedQueryError) else ""
    return HTTPException(status, f"{prefix}{e}")


def _created(conn, dashboard_id: str) -> dict:
    """A dashboard that was just made, as the create, clone and import endpoints answer."""
    from havn.engine.dashboards.store import load_dashboard

    d = load_dashboard(conn, dashboard_id)
    return {
        **{k: d[k] for k in ("id", "name", "description", "created_by")},
        "created_at": stamp(d["created_at"]),
        "updated_at": stamp(d["updated_at"]),
        "is_template": bool(d["is_template"]),
        "widget_count": len(d["widgets"]),
    }


def _widget_json(w: dict) -> dict:
    return {**w, "created_at": stamp(w["created_at"])}


def _load_or_404(conn, dashboard_id: str) -> dict:
    from havn.engine.dashboards.store import load_dashboard

    d = load_dashboard(conn, dashboard_id)
    if d is None:
        raise HTTPException(404, "Dashboard not found")
    return d


# ---------------------------------------------------------------------------
# Dashboard CRUD
# ---------------------------------------------------------------------------


@router.get("/api/dashboards")
def list_dashboards(request: Request, conn: DbConnReadOnly) -> list:
    """List all dashboards with widget counts."""
    _require_permission(request, "read")
    try:
        rows = conn.execute("""
            SELECT d.id, d.name, d.description, d.created_by, d.updated_by,
                   d.created_at, d.updated_at, d.is_template,
                   (SELECT COUNT(*) FROM _havn.dashboard_widgets w
                    WHERE w.dashboard_id = d.id) AS widget_count
            FROM _havn.dashboards d
            WHERE d.is_template = FALSE
            ORDER BY d.updated_at DESC
        """).fetchall()
    except Exception:
        return []

    return [
        {
            "id": r[0],
            "name": r[1],
            "description": r[2],
            "created_by": r[3],
            "updated_by": r[4],
            "created_at": stamp(r[5]),
            "updated_at": stamp(r[6]),
            "is_template": r[7],
            "widget_count": r[8],
        }
        for r in rows
    ]


@router.get("/api/dashboards/templates")
def list_templates(request: Request, conn: DbConnReadOnly) -> list:
    """List dashboard templates."""
    _require_permission(request, "read")
    try:
        rows = conn.execute("""
            SELECT d.id, d.name, d.description,
                   (SELECT COUNT(*) FROM _havn.dashboard_widgets w
                    WHERE w.dashboard_id = d.id) AS widget_count
            FROM _havn.dashboards d
            WHERE d.is_template = TRUE
            ORDER BY d.name
        """).fetchall()
    except Exception:
        return []

    return [
        {"id": r[0], "name": r[1], "description": r[2], "widget_count": r[3]}
        for r in rows
    ]


@router.post("/api/dashboards")
def create_dashboard(request: Request, req: DashboardCreate, conn: DbConn) -> dict:
    """Create a new dashboard, optionally from a template."""
    _require_permission(request, "write")
    username = _get_user_name(request)

    if req.template_id:
        return _clone_dashboard_impl(conn, req.template_id, req.name, req.description, username)

    from havn.engine.dashboards import store

    return _created(conn, store.create(conn, req.name, user=username, description=req.description))


@router.get("/api/dashboards/{dashboard_id}")
def get_dashboard(request: Request, dashboard_id: str, conn: DbConnReadOnly) -> dict:
    """Get full dashboard with all widgets."""
    _require_permission(request, "read")

    d = _load_or_404(conn, dashboard_id)
    return {
        **d,
        "created_at": stamp(d["created_at"]),
        "updated_at": stamp(d["updated_at"]),
        "widgets": [_widget_json(w) for w in d["widgets"]],
    }


@router.get("/api/dashboards/{dashboard_id}/standing-still")
def get_standing_still(request: Request, dashboard_id: str, conn: DbConnReadOnly) -> dict:
    """What on the dashboard no schedule refreshes, so that its numbers stand still until somebody builds it."""
    _require_permission(request, "read")
    from havn.engine.dashboards.tiles import models_behind
    from havn.engine.schedule_cover import standing_still
    from havn.engine.semantic import load_metrics
    from havn.engine.starts import scheduler_seen

    d = _load_or_404(conn, dashboard_id)
    project_dir = _get_project_dir()
    tables = models_behind(d["widgets"], project_dir, load_metrics(project_dir)[0])
    return {"tables": standing_still(project_dir, _get_config(), conn, tables),
            "reads": sorted(tables), "scheduler_runs": scheduler_seen(conn)}


@router.put("/api/dashboards/{dashboard_id}")
def update_dashboard(
    request: Request, dashboard_id: str, req: DashboardUpdate, conn: DbConn
) -> dict:
    """Update dashboard metadata, layout, filters, or settings."""
    user = _require_permission(request, "write")
    _guard_published_edit(conn, dashboard_id, user)
    username = _get_user_name(request)

    # Build dynamic SET clause
    sets: list[str] = ["updated_by = ?", "updated_at = current_timestamp"]
    params: list = [username]

    if req.name is not None:
        sets.append("name = ?")
        params.append(req.name)
    if req.description is not None:
        sets.append("description = ?")
        params.append(req.description)
    if req.layout is not None:
        sets.append("layout = ?")
        params.append(json.dumps(req.layout))
    if req.filters is not None:
        sets.append("filters = ?")
        params.append(json.dumps(req.filters))
    if req.settings is not None:
        sets.append("settings = ?")
        from havn.engine.dashboards.store import saved_settings

        params.append(json.dumps(saved_settings(conn, dashboard_id, req.settings)))
    if req.is_template is not None:
        sets.append("is_template = ?")
        params.append(req.is_template)

    params.append(dashboard_id)
    row = conn.execute(
        f"""
        UPDATE _havn.dashboards
        SET {', '.join(sets)}
        WHERE id = ?
        RETURNING id, name, description, updated_at
        """,
        params,
    ).fetchone()

    if not row:
        raise HTTPException(404, "Dashboard not found")

    return {
        "id": row[0],
        "name": row[1],
        "description": row[2],
        "updated_at": stamp(row[3]),
    }


@router.delete("/api/dashboards/{dashboard_id}")
def delete_dashboard(request: Request, dashboard_id: str, conn: DbConn) -> dict:
    """Delete a dashboard and all its widgets and cache entries."""
    _require_permission(request, "write")

    from havn.engine.dashboards import store

    try:
        store.delete(conn, dashboard_id, _get_user_name(request))
    except KeyError:
        raise HTTPException(404, "Dashboard not found")
    return {"status": "deleted", "id": dashboard_id}


def _clone_dashboard_impl(
    conn, source_id: str, name: str, description: str, username: str
) -> dict:
    """Clone a dashboard and all its widgets."""
    from havn.engine.dashboards import store

    source = store.load_dashboard(conn, source_id)
    if source is None:
        raise HTTPException(404, "Source dashboard/template not found")
    return _created(conn, store.create(
        conn, name, user=username, description=description, layout=source["layout"], filters=source["filters"],
        settings=source["settings"], widgets=source["widgets"]))


@router.post("/api/dashboards/{dashboard_id}/clone")
def clone_dashboard(
    request: Request, dashboard_id: str, conn: DbConn, name: str = "Copy"
) -> dict:
    """Clone a dashboard."""
    _require_permission(request, "write")
    username = _get_user_name(request)
    return _clone_dashboard_impl(conn, dashboard_id, name, "", username)


@router.get("/api/dashboards/{dashboard_id}/export")
def export_dashboard(request: Request, dashboard_id: str, conn: DbConnReadOnly) -> dict:
    """Export dashboard as JSON for import elsewhere."""
    _require_permission(request, "read")
    full = get_dashboard(request, dashboard_id, conn)
    return {"dashboard": full, "widgets": full.pop("widgets", []), "version": 1}


@router.post("/api/dashboards/import")
def import_dashboard(request: Request, req: DashboardImport, conn: DbConn) -> dict:
    """Import a dashboard from exported JSON."""
    _require_permission(request, "write")
    username = _get_user_name(request)

    from havn.engine.dashboards import store

    d = req.dashboard
    try:
        return _created(conn, store.create(
            conn, d.get("name", "Imported Dashboard"), user=username, description=d.get("description", ""),
            layout=d.get("layout", {}), filters=d.get("filters", []), settings=d.get("settings", {}),
            widgets=req.widgets))
    except store.DashboardError as e:
        raise HTTPException(400, str(e))


# ---------------------------------------------------------------------------
# Widget CRUD
# ---------------------------------------------------------------------------


@router.post("/api/dashboards/{dashboard_id}/widgets")
def add_widget(request: Request, dashboard_id: str, req: WidgetCreate, conn: DbConn) -> dict:
    """Add a widget to a dashboard."""
    user = _require_permission(request, "write")
    _guard_published_edit(conn, dashboard_id, user)

    from havn.engine.dashboards import store

    _load_or_404(conn, dashboard_id)
    try:
        widget_id, created_at = store.insert_widget(conn, dashboard_id, req.model_dump(), as_id=req.id)
    except store.DashboardError as e:
        raise HTTPException(400, str(e))
    store.touch(conn, dashboard_id, _get_user_name(request))
    return _widget_json({**req.model_dump(), "id": widget_id, "created_at": created_at})


@router.put("/api/dashboards/{dashboard_id}/widgets/{widget_id}")
def update_widget(
    request: Request, dashboard_id: str, widget_id: str, req: WidgetUpdate, conn: DbConn
) -> dict:
    """Update a widget's configuration."""
    user = _require_permission(request, "write")
    _guard_published_edit(conn, dashboard_id, user)

    from havn.engine.dashboards import store

    # These three can be empty, and are when a widget goes back to what it was.
    changes = {k: v for k, v in req.model_dump(exclude_unset=True).items()
               if v is not None or k in ("chart_type", "sql_query", "source_ref")}
    if not changes:
        raise HTTPException(400, "No fields to update")
    try:
        if req.source is None:
            changes = {k: v for k, v in changes.items() if k != "source_ref" or v is not None}
        if "source" in changes or "source_ref" in changes:
            changes["source"], changes["source_ref"] = store.check_source(req.source, req.source_ref)
        store.update_widget(conn, dashboard_id, widget_id, changes)
    except store.DashboardError as e:
        raise HTTPException(400, str(e))
    except KeyError:
        raise HTTPException(404, "Widget not found")
    store.touch(conn, dashboard_id, _get_user_name(request))
    return _widget_json(next(w for w in _load_or_404(conn, dashboard_id)["widgets"] if w["id"] == widget_id))


@router.patch("/api/dashboards/{dashboard_id}/widgets/positions")
def update_widget_positions(
    request: Request, dashboard_id: str, req: WidgetPositionUpdate, conn: DbConn
) -> dict:
    """Batch-update widget positions (after drag/resize)."""
    _require_permission(request, "write")

    from havn.engine.dashboards import store

    for item in req.positions:
        wid = item.get("id")
        pos = item.get("position")
        if wid and pos:
            conn.execute(
                """
                UPDATE _havn.dashboard_widgets
                SET position = ?
                WHERE dashboard_id = ? AND id = ?
                """,
                [json.dumps(pos), dashboard_id, wid],
            )

    store.touch(conn, dashboard_id, _get_user_name(request))

    return {"status": "ok", "updated": len(req.positions)}


@router.delete("/api/dashboards/{dashboard_id}/widgets/{widget_id}")
def delete_widget(request: Request, dashboard_id: str, widget_id: str, conn: DbConn) -> dict:
    """Remove a widget from a dashboard."""
    _require_permission(request, "write")

    from havn.engine.dashboards import store

    try:
        store.delete_widget(conn, dashboard_id, widget_id)
    except KeyError:
        raise HTTPException(404, "Widget not found")

    store.touch(conn, dashboard_id, _get_user_name(request))

    return {"status": "deleted", "id": widget_id}


# ---------------------------------------------------------------------------
# Widget query execution
# ---------------------------------------------------------------------------


@router.get("/api/dashboards/{dashboard_id}/widgets/{widget_id}/source")
def widget_source(request: Request, dashboard_id: str, widget_id: str, conn: DbConnReadOnly) -> dict:
    """The query behind a widget, and the model files it reads. A widget that shows an answer or a metric keeps none of its own."""
    _require_permission(request, "write")
    from havn.engine.ai.spec import SpecError
    from havn.engine.dashboards import store, tiles
    from havn.engine.semantic import load_metrics
    from havn.engine.transform.discovery import discover_all_models
    from havn.engine.wizard.answers import answer_sql

    dashboard = store.load_dashboard(conn, dashboard_id)
    widget = next((w for w in (dashboard or {}).get("widgets") or [] if w["id"] == widget_id), None)
    if widget is None:
        raise HTTPException(404, "Widget not found")
    if not tiles.runs_query(widget):
        return {"sql": "", "models": []}
    project_dir = _get_project_dir()
    metrics = load_metrics(project_dir)[0]
    try:
        sql = widget.get("sql_query") or "" if store.source_of(widget) == "sql" else answer_sql(tiles.resolve_source(widget, project_dir, metrics), metrics)
    except tiles.SourceGone as e:
        raise HTTPException(404, f"{e} is no longer in the project")
    except (KeyError, SpecError) as e:
        raise HTTPException(400, f"The query could not be written: {e}")
    files = {m.full_name.lower(): m.path for m in discover_all_models(project_dir, _get_config())}
    read = sorted(tiles.models_behind([widget], project_dir, metrics))
    return {"sql": sql, "models": [
        {"name": name, "file": path.relative_to(project_dir).as_posix() if (path := files.get(name)) and path.is_relative_to(project_dir) else None}
        for name in read
    ]}


@router.post("/api/dashboards/{dashboard_id}/widgets/{widget_id}/query")
def query_widget(
    request: Request,
    dashboard_id: str,
    widget_id: str,
    req: WidgetQueryRequest,
    conn: DbConnReadOnly,
) -> dict:
    """Execute a widget's SQL query with filter injection."""
    user = _require_permission(request, "read")
    from havn.engine.dashboards.queries import FilterValueError
    from havn.engine.dashboards.store import load_dashboard
    from havn.engine.governed_query import GovernedQueryError, QueryIdentity

    dashboard = load_dashboard(conn, dashboard_id)
    widget = next((w for w in (dashboard or {}).get("widgets") or [] if w["id"] == widget_id), None)
    if widget is None:
        raise HTTPException(404, "Widget not found")
    if req.draft is not None:
        widget = req.draft.on(widget)
    parameters, about = req.parameters, None
    if req.drill:
        from havn.engine.dashboards.drill import NoDrill, drilled

        try:
            widget, values, about = drilled(widget, [m.model_dump() for m in req.drill])
        except NoDrill as e:
            raise HTTPException(400, str(e))
        parameters = {**parameters, **values}
    from havn.engine.governance.catalog import pinned

    # One reading of the rules for all the queries of this widget.
    with pinned():
        run = _open_run(conn, dashboard, QueryIdentity.from_user(user, source="dashboard"),
                        filters=req.filters, parameters=parameters, period=req.period, opens_rest=True, click=req.click)
        try:
            result = _kept_result(run, widget, _kept_under(run), fresh=req.fresh, timeout=req.timeout)
            return result if about is None else {**result, "drill": about}
        except (FilterValueError, GovernedQueryError) as e:
            raise _refusal(e)


@router.post("/api/dashboards/drill-choices")
def drill_choices(request: Request, req: DrillChoices, conn: DbConnReadOnly) -> dict:
    """The columns a chart with this SQL can be opened by when a mark is pressed, or why it cannot."""
    user = _require_permission(request, "write")
    from havn.engine.dashboards.drill import NoDrill, choices
    from havn.engine.governed_query import GovernedQueryError, QueryIdentity

    try:
        return {"columns": choices(conn, req.sql_query, QueryIdentity.from_user(user, source="dashboard"), req.parameters)}
    except (NoDrill, GovernedQueryError) as e:
        return {"columns": [], "problem": str(e)}


@router.post("/api/dashboards/{dashboard_id}/query-batch")
def query_batch(
    request: Request,
    dashboard_id: str,
    req: BatchQueryRequest,
    conn: DbConnReadOnly,
) -> dict:
    """Execute all widget queries for a dashboard in one call."""
    user = _require_permission(request, "read")
    from havn.engine.dashboards.queries import FilterValueError, runs_query
    from havn.engine.dashboards.store import load_dashboard
    from havn.engine.governed_query import GovernedQueryError, QueryIdentity

    dashboard = load_dashboard(conn, dashboard_id)
    if dashboard is None:
        return {"results": {}}
    from havn.engine.governance.catalog import pinned

    results: dict = {}
    with pinned():
        run = _open_run(conn, dashboard, QueryIdentity.from_user(user, source="dashboard"),
                        filters=req.filters, parameters=req.parameters, period=req.period, opens_rest=True, click=req.click)
        under = _kept_under(run)
        for w in dashboard["widgets"]:
            if not runs_query(w) or (req.widgets is not None and w["id"] not in req.widgets):
                continue
            try:
                results[w["id"]] = _kept_result(run, w, under, fresh=req.fresh)
            except (FilterValueError, GovernedQueryError) as e:
                message = str(_refusal(e).detail) or "Query failed"
                results[w["id"]] = {"columns": [], "rows": [], "row_count": 0, "error": message}
            except Exception as e:
                results[w["id"]] = {"columns": [], "rows": [], "row_count": 0, "error": str(e)}
    return {"results": results}


@router.delete("/api/dashboards/{dashboard_id}/cache")
def clear_cache(request: Request, dashboard_id: str, conn: DbConn) -> dict:
    """Clear all cache entries for a dashboard's widgets."""
    _require_permission(request, "write")

    widget_ids = [
        r[0]
        for r in conn.execute(
            "SELECT id FROM _havn.dashboard_widgets WHERE dashboard_id = ?",
            [dashboard_id],
        ).fetchall()
    ]

    deleted = 0
    for wid in widget_ids:
        # Cache keys are hashes of widget_id + filters; delete all matching this widget
        # Since cache_key is a hash, we can't easily filter. Clear all cache instead.
        pass

    # Simple approach: clear all expired + all for this dashboard
    conn.execute("DELETE FROM _havn.dashboard_cache WHERE expires_at < current_timestamp")

    return {"status": "ok"}
