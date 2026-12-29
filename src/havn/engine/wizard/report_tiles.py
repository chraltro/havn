"""What stands on a dashboard and is no saved answer, in a meeting report.

A chart from the engineer view runs a query of its own, or a metric. A report
names it ``@tile:<dashboard>/<widget>`` where it names a saved answer by its
slug, and shows it the way the dashboard does, for the report's dates where
the widget has a date column to follow. havn has nothing to check it against,
and the report says so. No text is drafted about it.
"""

from __future__ import annotations

import datetime as _dt
from pathlib import Path

from havn.engine.wizard.periods import MONTHS_IN, Period, add_months, last_closed

MARK = "@tile:"


def is_tile(ref: str) -> bool:
    return ref.startswith(MARK)


def name_of(dashboard_id: str, widget_id: str) -> str:
    return f"{MARK}{dashboard_id}/{widget_id}"


def _find(conn, ref: str) -> tuple[dict, dict] | None:
    from havn.engine.dashboards.queries import runs_query
    from havn.engine.dashboards.store import load_dashboard, source_of

    dashboard, _, widget = ref.removeprefix(MARK).partition("/")
    d = load_dashboard(conn, dashboard) if widget else None
    w = next((w for w in (d or {}).get("widgets") or [] if w["id"] == widget), None)
    if w is None or not runs_query(w) or w.get("widget_type") == "filter" or source_of(w) == "answer":
        return None
    return d, w


def may_use(conn, ref: str, user: dict) -> bool:
    """Whether ``ref`` is a tile on a dashboard ``user`` may open."""
    from havn.engine.wizard.access import may_open_dashboard

    found = _find(conn, ref)
    return found is not None and may_open_dashboard(found[0], user)


def _reads(run, widget: dict) -> tuple[list[str], list[str]]:
    """``(relations, columns)`` the widget reads, lower case. ``*`` stands for what cannot be told."""
    import sqlglot
    from sqlglot import exp

    from havn.engine.dashboards import placed
    from havn.engine.dashboards.queries import build_widget_sql, period_column
    from havn.engine.dashboards.store import source_of
    from havn.engine.wizard.plan import table_refs

    if source_of(widget) != "sql":
        metric = run.metrics.get(str(widget.get("source_ref") or ""))
        if metric is None:
            return ["*"], ["*"]
        spec = (run.source(widget) or {}).get("spec") or {}
        parts = [metric.measure, *(spec.get("dimensions") or [])]
        relations, trees = {metric.model.lower()}, [sqlglot.parse_one(str(p), read="duckdb") for p in parts]
    else:
        try:
            # The date the period is read by is one of its columns.
            day = run.today
            sql, _ = build_widget_sql(placed.filled(widget["sql_query"], period_column(widget), day, day), None, run.parameters, None)
            relations, problems = table_refs(sql)
            trees = [sqlglot.parse_one(sql, read="duckdb")]
        except Exception:  # noqa: BLE001 - a query that cannot be read is treated as one that reads everything
            return ["*"], ["*"]
        if problems:
            return sorted({*relations, "*"}), ["*"]
    columns = {c.name.lower() for tree in trees for c in tree.find_all(exp.Column) if not isinstance(c.this, exp.Star)}
    # count(*) reads no column. SELECT * reads them all.
    stars = any(True for tree in trees for s in tree.find_all(exp.Star) if not isinstance(s.parent, exp.Count))
    return sorted(relations), sorted({*columns, *({"*"} if stars else ())})


def relations(conn, project_dir: Path, ref: str) -> list[str]:
    """The tables and models behind the tile, for asking when they were built."""
    found = _find(conn, ref)
    return [r for r in _reads(_run(conn, project_dir, found[0], {"username": "havn", "role": "admin"}), found[1])[0] if r != "*"] if found else []


def _run(conn, project_dir: Path, dashboard: dict, user: dict, period: str | None = None, locale: str | None = None):
    from havn.config import load_project
    from havn.engine.dashboards.tiles import DashboardRun
    from havn.engine.governed_query import QueryIdentity

    return DashboardRun(conn, dashboard, QueryIdentity.from_user(user, source="simple view"), load_project(project_dir), period=period, locale=locale)


def dates_of(p: Period) -> str:
    """The report's period as a dashboard names it."""
    if p.kind == "month":
        return p.start.strftime("%Y-%m")
    if p.kind == "quarter":
        return f"{p.start.year}-Q{(p.start.month + 2) // 3}"
    return f"{p.start.isoformat()}_{(p.end - _dt.timedelta(days=1)).isoformat()}"


def section(conn, project_dir: Path, ref: str, user: dict, p: Period, locale: str) -> dict:
    """The tile as a part of the report. Raises KeyError when it is gone."""
    from havn.engine.wizard import answers
    from havn.engine.wizard.meeting import _stamp, built_at

    found = _find(conn, ref)
    if found is None:
        raise KeyError(ref)
    dashboard, widget = found
    run = _run(conn, project_dir, dashboard, user, dates_of(p), locale)
    tile = run.tile(widget) or {"title": widget.get("title") or "", "problem": "empty"}
    reads, columns = _reads(run, widget)
    known = [r for r in reads if r != "*"]
    # The dashboard opens with these chosen, and the report has no filters to look at.
    follows = set(run.picked(widget)[0]) - set(tile.get("unfiltered") or [])
    here = run.said([f for f in dashboard.get("filters") or [] if isinstance(f, dict) and f.get("column") in follows])
    title = tile.get("title") or dashboard["name"]
    if here:
        title = f"{title} ({'; '.join(here)})"
    problem = {"failed": "failed", "hidden": "hidden", "deleted": "deleted"}.get(str(tile.get("problem") or ""))
    limited = answers.is_limited(conn, project_dir, known, user)
    return {
        "slug": ref, "title": title, "kind": "tile", "problem": problem, "value": None,
        "tile": None if problem else {**tile, "trust": None, "result": tile.get("result")},
        # Without a date column to follow, it shows what it shows on the dashboard.
        "by_model": (run.source(widget) or {}).get("origin") == "model",
        "dated": bool(tile.get("in_period")), "comment": "", "checks": [], "limited": limited or problem == "hidden",
        "period": None, "built_at": _stamp(built_at(conn, {"models": known})), "relations": reads, "columns_read": columns,
    }


def of_dashboard(dashboard: dict, today, period: str | None = None) -> dict:
    """What a new report starts with when it is made from ``dashboard``: its name, its period and what stands on it, in order.

    ``period`` is the one on the screen, when it is another than the dashboard's own. ``answers`` are ``{"slug", "title"}``, the title empty where the tile has no name of its own. An answer that
    stands there twice is in the report once.
    """
    from havn.engine.dashboards.queries import runs_query
    from havn.engine.dashboards.store import in_reading_order, source_of
    from havn.engine.dashboards.windows import valid_period

    chosen: dict[str, dict] = {}
    for w in in_reading_order(dashboard):
        if not runs_query(w) or w.get("widget_type") == "filter":
            continue
        answer = source_of(w) == "answer"
        ref = str(w["source_ref"]) if answer else name_of(dashboard["id"], w["id"])
        chosen.setdefault(ref, {"slug": ref, "title": w.get("title") or ""})
    saved = period or (dashboard.get("settings") or {}).get("period")
    return {"title": dashboard["name"], "period": closed_period(saved if saved and valid_period(saved) else None, today),
            "answers": list(chosen.values())}


def closed_period(period_id: str | None, today) -> Period | None:
    """The report period that a dashboard's period is, when it is over or can be cut to the months that are."""
    from havn.engine.dashboards.windows import _named

    this_month = today.replace(day=1)
    if period_id == "this_year":
        return last_closed("ytd", today)
    if period_id == "last_year":
        return Period("ytd", this_month.replace(year=today.year - 1, month=1), this_month.replace(month=1))
    kind, dates = _named(period_id) or (None, None)
    if kind == "year":
        found = Period("ytd", dates.start, min(dates.end, this_month))
    elif kind in MONTHS_IN:
        found = Period(kind, dates.start, dates.end)
    elif kind == "custom":
        ends = [k for k, months in (("month", 1), ("quarter", 3)) if dates.start.day == 1 and add_months(dates.start, months) == dates.end]
        if not ends and (dates.start.month, dates.start.day, dates.end.day) != (1, 1, 1):
            return None
        found = Period(ends[0] if ends else "ytd", dates.start, dates.end)
    else:
        return None
    return found if found.start < found.end <= this_month else None
