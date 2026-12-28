"""Dashboards in the simple view: the ones in ``_havn.dashboards``, as tiles.

Reading takes ``read`` and changing takes ``write``. The dashboards are the
engineer view's own (:mod:`havn.engine.dashboards`), so one made here opens
there and the other way round. Every number is read as the calling user
through the governed read path, so masks and row policies apply to a tile as
they do to the answer behind it.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from havn.server.deps import (
    DbConn,
    DbConnReadOnly,
    _get_config,
    _get_project_dir,
)
from havn.server.deps import _require_simple_permission as _require_permission
from havn.server.routes.simple import (
    _answer_or_404,
    _has,
    _job_failed,
    _jobs,
    _locale,
    _metrics,
    _require_enabled,
    _run_jobs,
    _running_jobs,
    _stamp,
)

logger = logging.getLogger("havn.server.simple")
router = APIRouter()


class NewDashboard(BaseModel):
    title: str = Field(max_length=200)
    #: Put this answer on it straight away.
    answer: str | None = None


class DashboardChange(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    #: Tile ids in the order they are to stand.
    order: list[str] | None = Field(default=None, max_length=500)
    #: The suggested question that is not to be shown any more, as it is written.
    drop_suggestion: str | None = Field(default=None, max_length=2000)
    #: Show this one on the front page, in place of the one that is there.
    front: bool = False


class NewTile(BaseModel):
    answer: str
    form: str | None = None
    size: str | None = None
    step: str | None = None
    title: str = Field(default="", max_length=200)
    #: Position; last when it is left out.
    at: int | None = Field(default=None, ge=0)


class TileChange(BaseModel):
    form: str | None = None
    size: str | None = None
    #: What the numbers are shown per: day, week, month, quarter or year.
    step: str | None = None
    #: How many rows or bars it shows; 0 leaves it to the question and the size.
    rows: int | None = Field(default=None, ge=0)
    #: How many names stand along the axis of a chart that also splits them; 0 leaves it to the question.
    along: int | None = Field(default=None, ge=0)
    #: What becomes of the names it does not show: together or out; an empty one leaves it to the chart.
    rest: str | None = Field(default=None, max_length=10)
    #: An empty title gives the tile its answer's own back.
    title: str | None = Field(default=None, max_length=200)
    #: The order of its names: desc, asc or name; an empty one gives the answer's own back.
    order: str | None = Field(default=None, max_length=10)
    #: How the chart looks, in the words of engine/dashboards/look.py: colours, numbers at the marks, the key.
    look: dict | None = None


def _user(request: Request, permission: str) -> dict:
    _require_enabled()
    return _require_permission(request, permission)


def _dashboard(conn, dashboard_id: str, user: dict) -> dict:
    from havn.engine.dashboards.store import load_dashboard
    from havn.engine.wizard.access import may_open_dashboard

    d = load_dashboard(conn, dashboard_id)
    if d is None or not may_open_dashboard(d, user):
        raise HTTPException(404, "Dashboard not found")
    return d


def _for_change(conn, dashboard_id: str, user: dict) -> dict:
    from havn.server.routes.dashboards import _guard_published_edit

    d = _dashboard(conn, dashboard_id, user)
    _guard_published_edit(conn, dashboard_id, user)
    return d


def _tile(d: dict, tile_id: str) -> dict:
    for w in d["widgets"]:
        if w["id"] == tile_id:
            return w
    raise HTTPException(404, "Tile not found")


def _summary(d: dict, titles: dict[str, str]) -> dict:
    from havn.engine.dashboards.queries import runs_query
    from havn.engine.dashboards.store import in_reading_order, source_of

    tiles = [w for w in in_reading_order(d) if runs_query(w)]
    return {
        "id": d["id"], "title": d["name"], "updated_at": _stamp(d["updated_at"]),
        "answers": [w["source_ref"] for w in tiles if source_of(w) == "answer"],
        "contents": [t for w in tiles if (t := w["title"] or titles.get(w["source_ref"] or ""))],
    }


def _titles(locale: str) -> dict[str, str]:
    from havn.engine.wizard import answers
    from havn.engine.wizard.copy import pick

    return {a["slug"]: pick(a.get("title"), locale) or a["slug"] for a in answers.list_answers(_get_project_dir())}


def _changed(conn, dashboard_id: str, user: dict, locale: str) -> dict:
    """The answer to every change: the dashboard's summary as it is now."""
    from havn.engine.dashboards import store

    store.touch(conn, dashboard_id, str(user.get("username") or "local"))
    return _summary(store.load_dashboard(conn, dashboard_id), _titles(locale))


@router.get("/api/simple/dashboards")
def list_dashboards(request: Request, conn: DbConnReadOnly) -> dict:
    """Names only: the dashboards, and the answers that can be put on one."""
    user = _user(request, "read")
    from havn.engine.dashboards import store
    from havn.engine.wizard.access import may_open_dashboard

    titles = _titles(_locale(request))
    found = [d for d in store.list_dashboards(conn) if may_open_dashboard(d, user)]
    return {
        "dashboards": [_summary(d, titles) for d in found],
        "front": (store.front_of(found, set(titles)) or {}).get("id"),
        "answers": [{"slug": slug, "title": title} for slug, title in titles.items()],
        "can": {"change": _has(user, "write"), "build": _has(user, "write", "execute")},
    }


@router.post("/api/simple/dashboards")
def create_dashboard(body: NewDashboard, request: Request, conn: DbConn) -> dict:
    user = _user(request, "write")
    from havn.engine.dashboards import store

    widgets = [store.answer_widget(_answer_or_404(body.answer))] if body.answer else []
    try:
        made = store.create_from_answers(conn, body.title, widgets, user=str(user.get("username") or "local"),
                                         settings={"simple": True})
    except store.DashboardError as e:
        raise HTTPException(400, str(e))
    return _summary(store.load_dashboard(conn, made), _titles(_locale(request)))


@router.get("/api/simple/dashboards/{dashboard_id}")
def get_dashboard(dashboard_id: str, request: Request, conn: DbConnReadOnly) -> dict:
    """The dashboard with its numbers in ``?period=``, read as the calling user."""
    user = _user(request, "read")
    from havn.engine.dashboards import remembered
    from havn.engine.dashboards.tiles import DashboardRun
    from havn.engine.dashboards.windows import valid_period
    from havn.engine.governance.catalog import pinned
    from havn.engine.governed_query import QueryIdentity

    d = _dashboard(conn, dashboard_id, user)
    period = request.query_params.get("period") or None
    if period and not valid_period(period):
        raise HTTPException(400, "Unknown period")
    locale = _locale(request)
    run = DashboardRun(conn, d, QueryIdentity.from_user(user, source="simple view"), _get_config(), period=period,
                       locale=locale, opens_rest=True)
    with pinned():
        key = remembered.key_for(conn, _get_project_dir(), run.identity, "dashboard", d, run.period_id, locale,
                                 run.today) if remembered.enabled() else None
        body = remembered.remembered(key, lambda: _shown(conn, run, user))
    return _as_it_is_now(conn, body, user)


def _shown(conn, run, user: dict) -> dict:
    """Everything the page shows that stays the same until the data, the rules or the dashboard change."""
    from havn.engine.wizard import answers
    from havn.engine.wizard.plan import caveat

    d, locale = run.dashboard, run.locale
    shown = run.view()
    jobs: dict[str, list[str]] = {}
    for tile in shown["tiles"]:
        if not tile["trust"]:
            continue
        tile["trust"]["updated_at"] = _stamp(run.trust(_tile(d, tile["id"]))["updated_at"])
        a = answers.load_answer(_get_project_dir(), tile["answer"]) if tile["answer"] else {}
        tile["caveat"] = caveat(a, locale) if a else None
        tile["trust"]["refresh"] = {"running": False, "failed": _job_failed(conn, a)}
        jobs[tile["id"]] = _jobs(a)
    ideas = d["settings"].get("suggestions")
    behind = _jobs_behind(d)
    return {"id": d["id"], "title": d["name"], "front": _front(conn, user, _titles(locale)) == d["id"],
            "suggestions": [str(s) for s in ideas] if isinstance(ideas, list) else [], **shown,
            "_jobs": {"tiles": jobs, "behind": behind, "failed": _failed_sources(conn, behind, locale)}}


def _as_it_is_now(conn, body: dict, user: dict) -> dict:
    """``body`` with what no stored copy can say: which jobs run this second, and what this user may do."""
    jobs = body.pop("_jobs")
    going = _running_jobs()
    for tile in body["tiles"]:
        if tile["trust"]:
            tile["trust"]["refresh"]["running"] = not set(jobs["tiles"].get(tile["id"]) or []).isdisjoint(going)
    running = [name for name in going if name in jobs["behind"]]
    return {**body,
            "refresh": {"jobs": len(jobs["behind"]), "running": bool(running), "done": _ended(conn, running),
                        "total": len(running), "failed": [] if running else jobs["failed"]},
            "can": {"change": _has(user, "write"), "ask": _has(user, "write", "execute"),
                    "refresh": _has(user, "execute")}}


def _front(conn, user: dict, titles: dict[str, str]) -> str | None:
    """The id of the dashboard ``user`` gets on the front page."""
    from havn.engine.dashboards import store
    from havn.engine.wizard.access import may_open_dashboard

    seen = [d for d in store.list_dashboards(conn) if may_open_dashboard(d, user)]
    return (store.front_of(seen, set(titles)) or {}).get("id")


def _jobs_behind(d: dict) -> list[str]:
    """Each job that loads and builds something on the dashboard, once, in reading order."""
    from havn.engine.dashboards.store import in_reading_order, source_of
    from havn.engine.wizard import answers

    names: dict[str, None] = {}
    for w in in_reading_order(d):
        if source_of(w) != "answer":
            continue
        try:
            names.update(dict.fromkeys(_jobs(answers.load_answer(_get_project_dir(), w["source_ref"]))))
        except KeyError:
            continue
    return list(names)


def _refresh(conn, names: list[str], locale: str) -> dict:
    """How far an update of ``names`` has come, and the sources whose last one did not finish."""
    running = [name for name in _running_jobs() if name in names]
    return {"jobs": len(names), "running": bool(running), "done": _ended(conn, running), "total": len(running),
            "failed": [] if running else _failed_sources(conn, names, locale)}


def _ended(conn, running: list[str]) -> int:
    """How many of the jobs of the operation going on now have ended: they run in order, and one that began a new
    run after the operation started and is not running has."""
    from datetime import datetime

    from havn.server.routes.pipeline import _pipeline_state

    if len(running) < 2:
        return 0
    began = datetime.fromtimestamp(_pipeline_state["started_at"] or 0)
    try:
        return conn.execute(
            f"SELECT count(DISTINCT job_name) FROM _havn.job_runs WHERE job_name IN ({', '.join('?' for _ in running)}) "
            "AND started_at >= CAST(? AS TIMESTAMP) AND status <> 'running'", [*running, began]).fetchone()[0]
    except Exception:  # noqa: BLE001 - no job has run yet
        return 0


def _failed_sources(conn, names: list[str], locale: str) -> list[str]:
    from havn.engine.wizard.flows.new_source import connections, source_label

    known = connections(_get_project_dir())
    out = []
    for name in names:
        if _job_failed(conn, {"job": name}):
            source = name.removeprefix("simple-")
            out.append(source_label(source, known[source], locale) if source in known else name)
    return out


@router.get("/api/simple/dashboards/{dashboard_id}/refresh")
def refresh_state(dashboard_id: str, request: Request, conn: DbConnReadOnly) -> dict:
    """How far the update has come, without reading the numbers."""
    d = _dashboard(conn, dashboard_id, _user(request, "read"))
    return _refresh(conn, _jobs_behind(d), _locale(request))


@router.post("/api/simple/dashboards/{dashboard_id}/refresh")
def refresh_dashboard(dashboard_id: str, request: Request, conn: DbConn) -> dict:
    """Load the sources behind the tiles again and build what is made from them: every job once, as one operation."""
    user = _user(request, "execute")
    from havn.engine.orchestration import _find_job

    # A tile whose job someone has deleted keeps its age, and does not stop the others.
    names = [n for n in _jobs_behind(_dashboard(conn, dashboard_id, user)) if _find_job(_get_project_dir(), n)]
    if not names:
        raise HTTPException(409, "No tile on this dashboard has a job")
    return _run_jobs(names, user, all_of_them=True)


@router.patch("/api/simple/dashboards/{dashboard_id}")
def change_dashboard(dashboard_id: str, body: DashboardChange, request: Request, conn: DbConn) -> dict:
    user = _user(request, "write")
    from havn.engine.dashboards import store

    if body.front:
        # Where it is shown is not what is on it: the guard on published ones is about their contents.
        _dashboard(conn, dashboard_id, user)
        store.show_on_front(conn, dashboard_id)
        if body.model_dump(exclude_defaults=True) == {"front": True}:
            return _summary(store.load_dashboard(conn, dashboard_id), _titles(_locale(request)))
    d = _for_change(conn, dashboard_id, user)
    if body.title is not None:
        try:
            store.rename(conn, dashboard_id, body.title)
        except store.DashboardError as e:
            raise HTTPException(400, str(e))
    if body.order is not None:
        store.reorder(conn, d, body.order)
    ideas = d["settings"].get("suggestions")
    if body.drop_suggestion is not None and isinstance(ideas, list):
        store.update_settings(conn, dashboard_id,
                              {"suggestions": [s for s in ideas if s != body.drop_suggestion]})
    return _changed(conn, dashboard_id, user, _locale(request))


@router.delete("/api/simple/dashboards/{dashboard_id}")
def delete_dashboard(dashboard_id: str, request: Request, conn: DbConn) -> dict:
    """Remove the dashboard. The answers on it stay."""
    user = _user(request, "write")
    from havn.engine.dashboards import store

    _dashboard(conn, dashboard_id, user)
    store.delete(conn, dashboard_id)
    return {"deleted": dashboard_id}


@router.post("/api/simple/dashboards/{dashboard_id}/tiles")
def add_tile(dashboard_id: str, body: NewTile, request: Request, conn: DbConn) -> dict:
    user = _user(request, "write")
    from havn.engine.dashboards import store

    d, answer = _for_change(conn, dashboard_id, user), _answer_or_404(body.answer)
    try:
        added = store.add_answer(conn, d, answer, form=body.form, size=body.size, title=body.title.strip(), at=body.at,
                                 step=body.step)
    except store.DashboardError as e:
        raise HTTPException(400, str(e))
    return {**_changed(conn, dashboard_id, user, _locale(request)), "added": added}


def run_form(widget: dict, answer: dict) -> str | None:
    """The form a tile on ``answer`` is shown as now."""
    from havn.engine.dashboards import forms

    timed = bool((answer.get("spec") or {}).get("grain"))
    return forms.fit_form(answer, forms.form_of(widget, timed=timed), _metrics())


@router.patch("/api/simple/dashboards/{dashboard_id}/tiles/{tile_id}")
def change_tile(dashboard_id: str, tile_id: str, body: TileChange, request: Request, conn: DbConn) -> dict:
    """Form, length of time, number of rows, order, look, size and name. A widget with SQL of its own is changed where the SQL is."""
    user = _user(request, "write")
    from havn.engine.dashboards import forms, store

    d = _for_change(conn, dashboard_id, user)
    w = _tile(d, tile_id)
    changes: dict = {}
    config = w.get("config") or {}
    if body.form is not None:
        if store.source_of(w) != "answer" or body.form not in forms.forms_for(
                _answer_or_404(w["source_ref"]), _metrics()):
            raise HTTPException(400, "This tile cannot be shown that way")
        changes["widget_type"], changes["chart_type"] = forms.stored_as(body.form)
        config = forms.with_form(config, body.form)
    if body.step is not None:
        answer = _answer_or_404(w["source_ref"]) if store.source_of(w) == "answer" else {}
        if body.step not in forms.steps_for(answer):
            raise HTTPException(400, "This tile cannot be shown per that length of time")
        config = store.with_step(config, answer, body.step)
    if body.rows is not None:
        config = store.with_rows(config, body.rows)
    if body.along is not None:
        config = store.with_along(config, body.along)
    if body.rest is not None:
        if body.rest and body.rest not in forms.RESTS:
            raise HTTPException(400, "The rest is shown together or left out")
        config = forms.with_rest(config, body.rest)
    if body.order is not None:
        answer = _answer_or_404(w["source_ref"]) if store.source_of(w) == "answer" else {}
        form = body.form or run_form(w, answer)
        if body.order and body.order not in forms.orders_for(answer, form):
            raise HTTPException(400, "This tile cannot be put in that order")
        config = forms.with_order(config, body.order)
    if body.look is not None:
        if store.source_of(w) != "answer":
            raise HTTPException(400, "The look of this tile is changed where it was made")
        from havn.engine.dashboards import look

        answer = _answer_or_404(w["source_ref"])
        settings, unread = look.read(body.look, answer)
        if unread:
            raise HTTPException(400, f"Not a colour: {', '.join(unread)}")
        config = look.merged(config, look.spread(settings, body.form or run_form(w, answer), answer))
    if config != (w.get("config") or {}):
        changes["config"] = config
    if body.title is not None:
        changes["title"] = " ".join(body.title.split())[:store.MAX_TITLE]
    if changes:
        store.update_widget(conn, dashboard_id, tile_id, changes)
    if body.size is not None:
        if body.size not in forms.SIZES:
            raise HTTPException(400, "A tile is small or wide")
        if forms.size_of(w["position"]) != body.size:
            w["position"] = {**w["position"], "w": forms.WIDTH[body.size]}
            store.save_order(conn, dashboard_id, store.in_reading_order(d))
    return _changed(conn, dashboard_id, user, _locale(request))


@router.delete("/api/simple/dashboards/{dashboard_id}/tiles/{tile_id}")
def remove_tile(dashboard_id: str, tile_id: str, request: Request, conn: DbConn) -> dict:
    user = _user(request, "write")
    from havn.engine.dashboards import store

    d = _for_change(conn, dashboard_id, user)
    _tile(d, tile_id)
    # A page an engineer laid out keeps the places it has.
    store.take_away(conn, d, tile_id, close_up=bool(d["settings"].get("simple")))
    return _changed(conn, dashboard_id, user, _locale(request))


@router.post("/api/simple/dashboards/{dashboard_id}/tiles/{tile_id}/restore")
def restore_tile(dashboard_id: str, tile_id: str, request: Request, conn: DbConn) -> dict:
    """Put a removed tile back as it was: its form, order, look, name and place."""
    user = _user(request, "write")
    from havn.engine.dashboards import store

    d = _for_change(conn, dashboard_id, user)
    try:
        store.put_back(conn, d, tile_id, close_up=bool(d["settings"].get("simple")))
    except KeyError:
        raise HTTPException(404, "The tile can no longer be brought back. Add it again.")
    except store.DashboardError as e:
        raise HTTPException(400, str(e))
    return _changed(conn, dashboard_id, user, _locale(request))
