"""A dashboard as somebody gets it who may see it and no more: layout and labels, no SQL.

And whose rights its saved SQL is run with when nobody is there, which decides who may change it.
"""

from __future__ import annotations

import datetime as _dt
from pathlib import Path
from typing import Any

import duckdb

from havn.engine import links, people
from havn.engine.dashboards.widget import config_of

_SAFE_FILTER_KEYS = ("id", "label", "type", "column", "placeholder", "options", "default", "shown")
_SAFE_PARAM_KEYS = ("name", "label", "type", "default", "options", "placeholder")


def strip_sql(obj: Any) -> Any:
    """Drop any key that could carry SQL from nested widget config."""
    if isinstance(obj, dict):
        return {
            k: strip_sql(v)
            for k, v in obj.items()
            if not (isinstance(k, str) and ("sql" in k.lower() or k.lower() in ("query", "queries")))
        }
    if isinstance(obj, list):
        return [strip_sql(v) for v in obj]
    return obj


def viewer_definition(dashboard: dict, project_dir: Path | None = None, today: Any = None) -> dict:
    """The dashboard as a published page sees it: layout and labels, no SQL."""
    from havn.engine.dashboards import filter_choices, layout, store, themes
    from havn.engine.dashboards.queries import runs_query

    filters = []
    for f in dashboard.get("filters") or []:
        if not isinstance(f, dict) or not f.get("column"):
            continue
        safe = {k: f[k] for k in _SAFE_FILTER_KEYS if k in f}
        safe["has_options"] = bool(f.get("options_sql") or f.get("options"))
        filters.append(safe)
    settings = dashboard.get("settings") or {}
    params = [
        {k: p[k] for k in _SAFE_PARAM_KEYS if k in p}
        for p in settings.get("parameters") or []
        if isinstance(p, dict) and p.get("name")
    ]
    widgets = []
    # What stands on no page is not shown, and nothing about it is told.
    for w in layout.on_pages({**dashboard, "widgets": dashboard.get("widgets") or []}):
        config = strip_sql(config_of(w))
        if w.get("widget_type") == "text" and not config.get("content") and w.get("sql_query"):
            # Text widgets fall back to sql_query for their markdown.
            config["content"] = w["sql_query"]
        widgets.append({
            "id": w["id"],
            "widget_type": w.get("widget_type"),
            "chart_type": w.get("chart_type"),
            "title": w.get("title") or "",
            "config": config,
            "position": w.get("position") or {},
            "sort_order": w.get("sort_order") or 0,
            "has_query": runs_query(w),
        })
    return {
        "id": dashboard["id"],
        "name": dashboard.get("name") or "",
        "description": dashboard.get("description") or "",
        "layout": dashboard.get("layout") or {},
        "filters": filters,
        "starts": filter_choices.starting(dashboard.get("filters"), today or _dt.date.today()),
        "settings": {
            "parameters": params,
            **({"showFooters": True} if settings.get("showFooters") else {}),
            "pages": [
                {"id": str(p.get("id")), "name": str(p.get("name") or "")}
                for p in settings.get("pages") or []
                if isinstance(p, dict) and p.get("id")
            ],
        },
        "arranged": store.arranged(dashboard),
        "theme": themes.shown(settings, project_dir),
        "widgets": widgets,
    }


_ROLE_RANK = {"viewer": 0, "editor": 1, "admin": 2}


def role_rank(role: str | None) -> int:
    """Privilege order of a havn role; unknown roles rank lowest."""
    return _ROLE_RANK.get(role or "", 0)


def published_run_as_rank(conn: duckdb.DuckDBPyConnection, dashboard_id: str) -> tuple[int, str | None]:
    """The most privileged identity the dashboard's saved SQL runs as unattended.

    Active public links run as their view-as user or role, and enabled
    scheduled reports run as their owner. Whoever edits the dashboard's
    widgets or filters decides what SQL those identities run, so an edit must
    come from someone at least that privileged. Returns ``(rank, why)``;
    ``why`` names the link or report that set the rank.
    """
    best, why = -1, None
    for role, link in links.run_as(conn, dashboard_id):
        if role_rank(role) > best:
            best, why = role_rank(role), link
    try:
        owners = conn.execute(
            "SELECT name, owner FROM _havn.reports WHERE dashboard_id = ? AND enabled",
            [dashboard_id],
        ).fetchall()
    except duckdb.CatalogException:
        owners = []
    for name, owner in owners:
        role = "admin" if owner == "local" else (people.person(conn, owner) or {}).get("role")
        if role_rank(role) > best:
            best, why = role_rank(role), f"report '{name}' (runs as {owner})"
    return best, why
