"""Dashboards in the simple view: the ones in ``_havn.dashboards``, as tiles.

Reading takes ``read`` and changing takes ``write``. The dashboards are the
engineer view's own (:mod:`havn.engine.dashboards`), so one made here opens
there and the other way round. Every number is read as the calling user
through the governed read path, so masks and row policies apply to a tile as
they do to the answer behind it.
"""

from __future__ import annotations

import logging
from datetime import date, timedelta

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field, ValidationError

from havn.server.deps import (
    DbConn,
    DbConnReadOnly,
    _get_config,
    _get_project_dir,
)
from havn.server.deps import _require_simple_permission as _require_permission
from havn.server.routes.dashboards import Mark, behind_mark
from havn.server.routes.simple import (
    _answer_or_404,
    _has,
    _job_failed,
    _last_sync,
    _jobs,
    _links_on,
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


class Place(BaseModel):
    """A place in the grid of 24 columns, counted from 1."""

    x: int = Field(ge=1, le=24)
    y: int = Field(ge=1, le=10_000)
    w: int = Field(ge=1, le=24)
    h: int = Field(ge=1, le=200)


class Move(BaseModel):
    tile: str
    #: The column and the row it is put at, or its number in the reading order of its page.
    x: int | None = Field(default=None, ge=1, le=24)
    y: int | None = Field(default=None, ge=1, le=10_000)
    to: int | None = Field(default=None, ge=0)
    #: Another page it is put on.
    page: str | None = Field(default=None, max_length=100)


class DashboardChange(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    #: Tile ids in the order they are to stand.
    order: list[str] | None = Field(default=None, max_length=500)
    #: One tile that is put somewhere else.
    move: Move | None = None
    #: Where the screen has each tile, for a dashboard that nobody has arranged yet: ``{tile: {x, y, w, h}}``.
    shown: dict[str, Place] | None = Field(default=None, max_length=500)
    #: Whether the tiles have places of their own in the simple view.
    own_arrangement: bool | None = None
    #: The suggested question that is not to be shown any more, as it is written.
    drop_suggestion: str | None = Field(default=None, max_length=2000)
    #: Give up the places the tiles have here for the ones they have in the engineer view.
    as_engineer: bool = False
    #: Show this one on the front page, in place of what is there, or take it away from there.
    front: bool | None = None
    #: The first and the last day it is there instead of the usual one; an empty list takes the days away.
    front_dates: list[date] | None = Field(default=None, max_length=2)
    #: The period everybody meets who has not chosen one of their own.
    period: str | None = Field(default=None, max_length=30)
    #: What engine/dashboards/themes.py reads: a theme, a background, letters, a saved look, colours of its own; an empty one is how havn usually looks.
    theme: dict | None = None
    #: Put the caller's own name to the numbers of the page, or take the name away that stands there.
    checked: bool | None = None


class Press(BaseModel):
    """What was pressed in a chart. The other tiles follow it."""

    widget: str = Field(max_length=100)
    column: str = Field(max_length=200)
    value: str | int | float | bool


class Picked(BaseModel):
    """What the reader has chosen on the page: ``{column: value}``, the marks pressed, and the dashboard's own parameters.

    A filter that is not among them is as the dashboard starts, and one that is empty shows everything.
    """

    filters: dict = Field(default_factory=dict)
    clicks: list[Press] = Field(default_factory=list, max_length=20)
    parameters: dict = Field(default_factory=dict)


class MarkBehind(Picked):
    mark: Mark
    period: str | None = Field(default=None, max_length=30)


class Undo(BaseModel):
    #: The step was made in the other view or by somebody else, and is meant all the same.
    sure: bool = False


class NewCopy(BaseModel):
    title: str = Field(default="", max_length=200)


class NewTile(BaseModel):
    #: What it shows: a saved answer, a text or a picture (a ``data:`` address).
    answer: str | None = None
    text: str | None = Field(default=None, max_length=5000)
    picture: str | None = Field(default=None, max_length=1_500_000)
    form: str | None = None
    size: str | None = None
    step: str | None = None
    title: str = Field(default="", max_length=200)
    #: Position; last when it is left out.
    at: int | None = Field(default=None, ge=0)
    #: The page it is put on; the first when it is left out.
    page: str | None = Field(default=None, max_length=100)


class TileChange(BaseModel):
    form: str | None = None
    #: How wide it is: quarter, small (a third), half, wide (two thirds) or full.
    size: str | None = None
    #: How high it is: low or high; an empty one is the usual.
    height: str | None = Field(default=None, max_length=10)
    #: Its width and height in the grid, when it is dragged to a size of its own.
    w: int | None = Field(default=None, ge=1, le=24)
    h: int | None = Field(default=None, ge=1, le=200)
    #: See :class:`DashboardChange`.
    shown: dict[str, Place] | None = Field(default=None, max_length=500)
    #: What a tile that is a text says.
    text: str | None = Field(default=None, max_length=5000)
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
    from havn.engine.dashboards.store import in_simple_view, load_dashboard
    from havn.engine.wizard.access import may_open_dashboard

    d = in_simple_view(load_dashboard(conn, dashboard_id))
    if d is None or not may_open_dashboard(d, user):
        raise HTTPException(404, "Dashboard not found")
    return d


def _for_change(conn, dashboard_id: str, user: dict) -> dict:
    from havn.server.routes.dashboards import _guard_published_edit

    d = _dashboard(conn, dashboard_id, user)
    _guard_published_edit(conn, dashboard_id, user)
    return d


def _name(user: dict) -> str:
    return str(user.get("username") or "local")


def _step(conn, dashboard_id: str, user: dict):
    """What is written inside can be taken back with one press."""
    from havn.engine.dashboards import history

    return history.step(conn, dashboard_id, _name(user))


def _tile(d: dict, tile_id: str) -> dict:
    for w in d["widgets"]:
        if w["id"] == tile_id:
            return w
    raise HTTPException(404, "Tile not found")


def _summary(d: dict, titles: dict[str, str]) -> dict:
    from havn.engine.dashboards.queries import runs_query
    from havn.engine.dashboards.store import in_reading_order, in_simple_view, source_of

    tiles = [w for w in in_reading_order(in_simple_view(d)) if runs_query(w)]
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
    """The answer to every change: the dashboard's summary as it is now, and where each tile stands."""
    from havn.engine.dashboards import history, store

    store.touch(conn, dashboard_id, _name(user))
    d, titles = store.load_dashboard(conn, dashboard_id), _titles(locale)
    return {**_summary(d, titles), "steps": history.left(dashboard_id, locale, titles), **_arrangement(store.in_simple_view(d))}


def _arrangement(d: dict) -> dict:
    """``d``, from ``in_simple_view``: its pages, the place of each tile, and whether anybody has decided those."""
    from havn.engine.dashboards import layout

    pages = layout.pages_of(d)
    return {"pages": pages, "arranged": d["arranged"], "own_places": d["apart"],
            "places": {w["id"]: {**layout.box(w["position"]), "page": layout.page_of(w, pages)} for w in d["widgets"]}}


def _shown_places(places: dict[str, Place] | None) -> dict[str, dict] | None:
    return {k: p.model_dump() for k, p in places.items()} if places else None


@router.get("/api/simple/dashboards")
def list_dashboards(request: Request, conn: DbConnReadOnly) -> dict:
    """Names only: the dashboards, and the answers that can be put on one."""
    user = _user(request, "read")
    from havn.engine.dashboards import store
    from havn.engine.dashboards.windows import workspace_today
    from havn.engine.wizard.access import may_open_dashboard
    from havn.engine.wizard.warehouse import columns_in

    titles = _titles(_locale(request))
    found = [d for d in store.list_dashboards(conn) if may_open_dashboard(d, user)]
    return {
        "dashboards": [_summary(d, titles) for d in found],
        "front": (store.front_of(found, set(titles), workspace_today(_get_config())) or {}).get("id"),
        "bin": _bin(conn, user) if _has(user, "write") else [],
        "answers": [{"slug": slug, "title": title} for slug, title in titles.items()],
        # Without any there is nothing to make a dashboard of, and connecting a source comes first.
        "has_data": bool(titles) or bool(columns_in(conn, ("landing", "bronze", "silver", "gold"))),
        "can": {"change": _has(user, "write"), "build": _has(user, "write", "execute")},
    }


def _bin(conn, user: dict) -> list[dict]:
    from havn.engine.dashboards import bin as deleted
    from havn.engine.wizard.access import may_open_dashboard

    return [{"id": x["id"], "title": x["name"], "by": x["deleted_by"] or None, "deleted_at": _stamp(x["deleted_at"]),
             "until": _stamp(x["deleted_at"] + timedelta(days=deleted.KEEP_DAYS))}
            for x in deleted.content(conn) if may_open_dashboard(x["dashboard"], user)]


@router.post("/api/simple/dashboards/{dashboard_id}/take-out")
def take_out_of_bin(dashboard_id: str, request: Request, conn: DbConn) -> dict:
    """Put a deleted dashboard back."""
    user = _user(request, "write")
    from havn.engine.dashboards import bin as deleted
    from havn.engine.dashboards import store
    from havn.engine.wizard import answers

    if dashboard_id not in {x["id"] for x in _bin(conn, user)}:
        raise HTTPException(404, "Dashboard not found")
    answers.put_back(_get_project_dir(), deleted.take_out(conn, dashboard_id, _name(user)))
    return _summary(store.load_dashboard(conn, dashboard_id), _titles(_locale(request)))


@router.post("/api/simple/dashboards/{dashboard_id}/copy")
def copy_dashboard(dashboard_id: str, body: NewCopy, request: Request, conn: DbConn) -> dict:
    """Another one like it, to change without touching the first."""
    user = _user(request, "write")
    from havn.engine.dashboards import store
    from havn.engine.wizard.copy import t

    _dashboard(conn, dashboard_id, user)
    d = store.load_dashboard(conn, dashboard_id)
    made = store.copy(conn, d, body.title.strip() or t("dashboard.copy", _locale(request), title=d["name"]), user=_name(user))
    return _summary(store.load_dashboard(conn, made), _titles(_locale(request)))


@router.post("/api/simple/dashboards")
def create_dashboard(body: NewDashboard, request: Request, conn: DbConn) -> dict:
    user = _user(request, "write")
    from havn.engine.dashboards import store

    widgets = [store.answer_widget(_answer_or_404(body.answer))] if body.answer else []
    # The answers are what the front page has until somebody says that a dashboard is to be there.
    waits = store.NOT_ON_FRONT if (titles := _titles(_locale(request))) and not _front(conn, user, titles) else {}
    try:
        made = store.create_from_answers(conn, body.title, widgets, user=str(user.get("username") or "local"),
                                         settings={"simple": True, **waits})
    except store.DashboardError as e:
        raise HTTPException(400, str(e))
    return _summary(store.load_dashboard(conn, made), _titles(_locale(request)))


def _picked(request: Request) -> Picked:
    raw = request.query_params.get("picked")
    if not raw:
        return Picked()
    try:
        return Picked.model_validate_json(raw[:20_000])
    except ValidationError:
        raise HTTPException(400, "The filters could not be read")


@router.get("/api/simple/dashboards/{dashboard_id}/filters/{filter_id}/options")
def filter_options(dashboard_id: str, filter_id: str, request: Request, conn: DbConnReadOnly) -> dict:
    """The values a filter can be set to, read as the calling user."""
    user = _user(request, "read")
    from havn.engine.dashboards.filter_choices import extent, options
    from havn.engine.governed_query import GovernedQueryError, QueryIdentity

    d = _dashboard(conn, dashboard_id, user)
    chosen = next((f for f in d.get("filters") or [] if isinstance(f, dict) and f.get("id") == filter_id), None)
    if chosen is None:
        raise HTTPException(404, "Filter not found")
    identity = QueryIdentity.from_user(user, source="simple view")
    try:
        return {"options": options(conn, chosen, identity), **extent(conn, chosen, identity)}
    except GovernedQueryError as e:
        logger.info("The choices of a filter could not be read: %s", e)
        raise HTTPException(400, "The choices could not be read")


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
    picked = _picked(request)
    run = DashboardRun(conn, d, QueryIdentity.from_user(user, source="simple view"), _get_config(), period=period,
                       locale=locale, opens_rest=True, parameters=picked.parameters, clicks=[c.model_dump() for c in picked.clicks]).choosing(picked.filters)
    with pinned():
        key = remembered.key_for(conn, _get_project_dir(), run.identity, "dashboard", d, run.period_id, run.picking_counts, locale,
                                 run.today, run.filters, run.parameters, run.clicks) if remembered.enabled() else None
        body = remembered.remembered(key, lambda: _shown(conn, run, user))
    return _as_it_is_now(conn, body, user)


@router.post("/api/simple/dashboards/{dashboard_id}/tiles/{tile_id}/rows")
def rows_behind_mark(dashboard_id: str, tile_id: str, body: MarkBehind, request: Request, conn: DbConnReadOnly) -> dict:
    """The rows one mark of a tile was made from, for the page as the reader has it."""
    user = _user(request, "read")
    from havn.engine.dashboards.tiles import DashboardRun
    from havn.engine.dashboards.windows import valid_period
    from havn.engine.governed_query import QueryIdentity
    from havn.engine.wizard.flows.new_question import table_payload

    d = _dashboard(conn, dashboard_id, user)
    if body.period and not valid_period(body.period):
        raise HTTPException(400, "Unknown period")
    run = DashboardRun(conn, d, QueryIdentity.from_user(user, source="simple view"), _get_config(), period=body.period, locale=_locale(request),
                       opens_rest=True, parameters=body.parameters, clicks=[c.model_dump() for c in body.clicks]).choosing(body.filters)
    got = behind_mark(run, tile_id, body.mark)
    return table_payload(got, {}, None, run.locale, [])


def _shown(conn, run, user: dict) -> dict:
    """Everything the page shows that stays the same until the data, the rules or the dashboard change."""
    from havn.engine.dashboards import history, signed, store, themes
    from havn.engine.dashboards.windows import DEFAULT_PERIOD, valid_period
    from havn.engine.wizard import answers, definitions, samples
    from havn.engine.wizard.plan import caveat_now

    d, locale = run.dashboard, run.locale
    shown = run.view()
    jobs: dict[str, list[str]] = {}
    read: list[dict] = []
    for tile in shown["tiles"]:
        if not tile["trust"]:
            continue
        tile["trust"].update({k: _stamp(run.trust(_tile(d, tile["id"]))[k]) for k in ("updated_at", "built_at")})
        a = answers.load_answer(_get_project_dir(), tile["answer"]) if tile["answer"] else {}
        read.append(a)
        tile["caveat"] = caveat_now(conn, a, run.metrics, user, locale, run.period.range.start, run.period.range.end) if a else None
        tile["trust"]["refresh"] = {"running": False, "failed": _job_failed(conn, a)}
        jobs[tile["id"]] = _jobs(a)
    try:
        names = definitions.on_dashboard(run)
    except Exception:  # noqa: BLE001 - the tiles are what the page is for
        logger.warning("The numbers with one name were not compared", exc_info=True)
        names = []
    ideas = d["settings"].get("suggestions")
    behind = _jobs_behind(d)
    saved = d["settings"].get("period")
    return {"id": d["id"], "title": d["name"], "theme": themes.shown(d["settings"], _get_project_dir()), "front_dates": store.front_dates(d),
            "usual_period": saved if saved and valid_period(saved) else DEFAULT_PERIOD,
            "own_periods": not (saved and valid_period(saved)), "front": _front(conn, user, _titles(locale)) == d["id"],
            "own_colours": history.own_colours(d), **_arrangement(d), **_filters(run),
            "suggestions": [str(s) for s in ideas] if isinstance(ideas, list) else [], **shown, "names": names,
            "samples": samples.behind(_get_project_dir(), read, locale), "signed": signed.state(d, _get_project_dir(), run.metrics),
            "_locale": locale, "_jobs": {"tiles": jobs, "behind": behind, "failed": _failed_sources(conn, behind, locale)}}


def _filters(run) -> dict:
    """The filters of the dashboard, what they start with, and what has been saved of them, without any SQL.

    ``said`` is what those in the strip are set to, for a page that has no strip.
    """
    from havn.engine.dashboards.filter_choices import on_page
    from havn.engine.sharing import viewer_definition

    d = run.dashboard
    safe = viewer_definition({**d, "widgets": []}, today=run.today)
    drawn = {f["id"] for w in d["widgets"] if (f := on_page(d, w))}
    views = d["settings"].get("saved_views")
    return {"filters": safe["filters"], "starts": {**safe["starts"], **{c: None for c in run.unseen}},
            "said": run.said([f for f in d.get("filters") or [] if f.get("id") not in drawn]), "parameters": safe["settings"].get("parameters") or [],
            "saved_views": [{"id": str(v["id"]), "name": str(v.get("name") or ""), "filters": v.get("filters") or {}, "parameters": v.get("parameters") or {},
                             "clicks": [{"widget": c["sourceWidgetId"], "column": c["column"], "value": c["value"]} for c in v.get("clicks") or []
                                        if isinstance(c, dict) and {"sourceWidgetId", "column", "value"} <= set(c)],
                             "period": v.get("period")}
                            for v in (views if isinstance(views, list) else []) if isinstance(v, dict) and v.get("id")]}


def _as_it_is_now(conn, body: dict, user: dict) -> dict:
    """``body`` with what no stored copy can say: which jobs run this second, and what this user may do."""
    jobs = body.pop("_jobs")
    going = _running_jobs()
    for tile in body["tiles"]:
        if tile["trust"]:
            tile["trust"]["refresh"]["running"] = not set(jobs["tiles"].get(tile["id"]) or []).isdisjoint(going)
    running = [name for name in going if name in jobs["behind"]]
    from havn.engine.dashboards import history

    locale = body.pop("_locale", "en")
    return {**body, "steps": history.left(body["id"], locale, _titles(locale)),
            "refresh": {"jobs": len(jobs["behind"]), "running": bool(running), "done": _ended(conn, running),
                        "total": len(running), "failed": [] if running else jobs["failed"]},
            "can": {"change": _has(user, "write"), "ask": _has(user, "write", "execute"),
                    "refresh": _has(user, "execute"), "share": _has(user, "write") and _links_on()}}


def _front(conn, user: dict, titles: dict[str, str]) -> str | None:
    """The id of the dashboard ``user`` gets on the front page."""
    from havn.engine.dashboards import store
    from havn.engine.dashboards.windows import workspace_today
    from havn.engine.wizard.access import may_open_dashboard

    seen = [d for d in store.list_dashboards(conn) if may_open_dashboard(d, user)]
    return (store.front_of(seen, set(titles), workspace_today(_get_config())) or {}).get("id")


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
    """The names of what a failed job loads: those that stopped, or all of them when it was the building that did."""
    from havn.engine.ingest_sources import project_sources
    from havn.engine.orchestration import _find_job
    from havn.engine.wizard.flows.new_source import source_label

    project_dir = _get_project_dir()
    sources = {str(entry.get("script")): (name, entry) for name, entry in project_sources(project_dir).items()}
    out: list[str] = []
    for name in names:
        if _job_failed(conn, {"job": name}):
            job = _find_job(project_dir, name)
            loads = [t for t in (job.targets if job else []) if t in sources]
            stopped = [t for t in loads if _last_sync(conn, t)[2] not in ("success", None)]
            out += [source_label(*sources[t], locale) for t in stopped or loads] or [name]
    return list(dict.fromkeys(out))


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

    if body.front is not None or body.front_dates is not None:
        # Where it is shown is not what is on it: the guard on published ones is about their contents.
        _dashboard(conn, dashboard_id, user)
        dates = body.front_dates
        if dates and (len(dates) != 2 or dates[1] < dates[0]):
            from havn.engine.wizard.copy import t

            raise HTTPException(400, t("front.dates", _locale(request)))
        with _step(conn, dashboard_id, user):
            if body.front:
                store.show_on_front(conn, dashboard_id)
            elif body.front is False:
                store.take_off_front(conn, dashboard_id)
            if dates is not None:
                store.update_settings(conn, dashboard_id, {store.FRONT_DATES: [x.isoformat() for x in dates] or None})
        if not set(body.model_dump(exclude_defaults=True)) - {"front", "front_dates"}:
            return _summary(store.load_dashboard(conn, dashboard_id), _titles(_locale(request)))
    if body.checked is not None:
        # Whether somebody has checked the numbers is not what is on the page either.
        from havn.engine.dashboards import signed

        found = _dashboard(conn, dashboard_id, user)
        if body.checked:
            signed.sign(conn, found, _get_project_dir(), _metrics(), user)
        else:
            signed.take_back(conn, dashboard_id)
        if not set(body.model_dump(exclude_defaults=True)) - {"checked"}:
            return _changed(conn, dashboard_id, user, _locale(request))
    d = _for_change(conn, dashboard_id, user)
    from havn.engine.dashboards import themes
    from havn.engine.dashboards.windows import valid_period

    if body.period is not None and not valid_period(body.period):
        raise HTTPException(400, "Unknown period")
    try:
        theme = themes.read(body.theme)
    except ValueError as e:
        raise HTTPException(400, str(e))
    with _step(conn, dashboard_id, user):
        if body.period is not None:
            store.update_settings(conn, dashboard_id, {"period": body.period})
        if body.theme is not None:
            store.update_settings(conn, dashboard_id, themes.kept(theme))
        if body.title is not None:
            try:
                store.rename(conn, dashboard_id, body.title)
            except store.DashboardError as e:
                raise HTTPException(400, str(e))
        shown = _shown_places(body.shown)
        if body.order is not None:
            store.reorder(conn, d, body.order)
        if body.move is not None:
            _move(conn, d, body.move, shown)
        if body.as_engineer or body.own_arrangement is not None:
            store.own_arrangement(conn, d, bool(body.own_arrangement), shown)
        ideas = d["settings"].get("suggestions")
        if body.drop_suggestion is not None and isinstance(ideas, list):
            store.update_settings(conn, dashboard_id,
                                  {"suggestions": [s for s in ideas if s != body.drop_suggestion]})
    return _changed(conn, dashboard_id, user, _locale(request))


def _move(conn, d: dict, move: Move, shown: dict | None) -> None:
    from havn.engine.dashboards import store

    try:
        if move.page is not None:
            d = store.to_page(conn, d, move.tile, move.page, shown)
            shown = None
        if move.x is not None and move.y is not None:
            store.move(conn, d, move.tile, to={"x": move.x, "y": move.y}, shown=shown)
        elif move.to is not None:
            store.move(conn, d, move.tile, index=move.to, shown=shown)
    except KeyError:
        raise HTTPException(404, "Tile not found")


def _only_here(conn, d: dict, locale: str) -> list[dict]:
    """The answers on ``d`` that are on no other dashboard and in no report."""
    from havn.engine import meeting_store
    from havn.engine.dashboards import store
    from havn.engine.wizard import answers

    def on(widgets: list[dict]) -> set[str]:
        return {w["source_ref"] for w in widgets if store.source_of(w) == "answer"}

    left = on(d["widgets"]) - {x for other in store.list_dashboards(conn) if other["id"] != d["id"] for x in on(other["widgets"])}
    left -= {x for r in [*meeting_store.list_reports(conn), *meeting_store.list_schedules(conn)] for x in r["answers"] or []}
    titles = _titles(locale)
    return [{"slug": a["slug"], "title": titles.get(a["slug"], a["slug"])} for a in answers.list_answers(_get_project_dir()) if a["slug"] in left]


@router.get("/api/simple/dashboards/{dashboard_id}/only-here")
def only_here(dashboard_id: str, request: Request, conn: DbConnReadOnly) -> dict:
    """What is left on the front page when the dashboard is deleted, to be asked about first."""
    d = _dashboard(conn, dashboard_id, _user(request, "write"))
    return {"answers": [a["title"] for a in _only_here(conn, d, _locale(request))]}


@router.delete("/api/simple/dashboards/{dashboard_id}")
def delete_dashboard(dashboard_id: str, request: Request, conn: DbConn, answers: bool = False) -> dict:
    """Move the dashboard to the bin. The answers on it stay, or with ``answers`` those that are nowhere else go with it."""
    user = _user(request, "write")
    from havn.engine.dashboards import store

    from havn.engine.sharing import revoke_shares_for_answer
    from havn.engine.wizard import answers as saved

    d, project_dir = _dashboard(conn, dashboard_id, user), _get_project_dir()
    files = saved.take_files(project_dir, [a["slug"] for a in _only_here(conn, d, _locale(request))]) if answers else {}
    store.delete(conn, dashboard_id, _name(user), files)
    for slug in files:
        saved.delete_answer(project_dir, slug)
        saved.delete_checks(project_dir, slug)
        revoke_shares_for_answer(conn, slug, _name(user))
    return {"deleted": dashboard_id}


@router.post("/api/simple/dashboards/{dashboard_id}/tiles")
def add_tile(dashboard_id: str, body: NewTile, request: Request, conn: DbConn) -> dict:
    user = _user(request, "write")
    from havn.engine.dashboards import store

    from havn.engine.dashboards import stills
    from havn.engine.wizard.copy import t

    d = _for_change(conn, dashboard_id, user)
    if body.answer is None:
        text = (body.text or "").strip()
        try:
            picture = stills.cleaned(body.picture) if body.picture else None
        except stills.PictureError as e:
            raise HTTPException(400, t(str(e), _locale(request)))
        if not text and not picture:
            raise HTTPException(400, "A tile shows an answer, a text or a picture")
        with _step(conn, dashboard_id, user):
            added = store.add_widget(conn, d, store.still_widget(text, picture, body.title.strip()), body.at, page=body.page)
        return {**_changed(conn, dashboard_id, user, _locale(request)), "added": added}
    answer = _answer_or_404(body.answer)
    try:
        with _step(conn, dashboard_id, user):
            added = store.add_answer(conn, d, answer, form=body.form, size=body.size, title=body.title.strip(), at=body.at,
                                     step=body.step, page=body.page)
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
    """Form, length of time, number of rows, order, look, size, height, text and name. The query of a widget with SQL of its own is changed where the SQL is."""
    user = _user(request, "write")
    from havn.engine.dashboards import forms, layout, store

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
        from havn.engine.dashboards import look

        source = store.source_of(w)
        if source == "answer":
            answer = _answer_or_404(w["source_ref"])
            settings, unread = look.read(body.look, answer)
            changed = look.merged(config, look.spread(settings, body.form or run_form(w, answer), answer))
        elif source == "sql" and w["widget_type"] in ("chart", "table"):
            changed, unread = look.by_hand(config, body.look)
        else:
            raise HTTPException(400, "The look of this tile is changed where it was made")
        if unread:
            raise HTTPException(400, f"Not a colour: {', '.join(unread)}")
        config = changed
    height = body.h
    if body.height is not None:
        if body.height and body.height not in forms.HEIGHTS:
            raise HTTPException(400, "A tile is low or high")
        if d["arranged"]:
            height = height or layout.HEIGHTS[body.height]
        else:
            config = forms.with_height(config, body.height)
    if body.text is not None:
        if w["widget_type"] != "text" or not body.text.strip():
            raise HTTPException(400, "This tile has no text to change")
        config = {**config, "content": body.text.strip()}
    if config != (w.get("config") or {}):
        changes["config"] = config
    if body.title is not None:
        changes["title"] = " ".join(body.title.split())[:store.MAX_TITLE]
    if body.size is not None and body.size not in layout.WIDTHS:
        raise HTTPException(400, "A tile is a quarter, small, half, wide or full")
    width = body.w or (layout.WIDTHS[body.size] if body.size else None)
    with _step(conn, dashboard_id, user):
        if changes:
            store.update_widget(conn, dashboard_id, tile_id, changes)
        if width or height:
            store.resize(conn, store.in_simple_view(store.load_dashboard(conn, dashboard_id)), tile_id, w=width, h=height, shown=_shown_places(body.shown))
    return _changed(conn, dashboard_id, user, _locale(request))


@router.delete("/api/simple/dashboards/{dashboard_id}/tiles/{tile_id}")
def remove_tile(dashboard_id: str, tile_id: str, request: Request, conn: DbConn) -> dict:
    user = _user(request, "write")
    from havn.engine.dashboards import store

    d = _for_change(conn, dashboard_id, user)
    _tile(d, tile_id)
    with _step(conn, dashboard_id, user):
        store.take_away(conn, d, tile_id)
    return _changed(conn, dashboard_id, user, _locale(request))


@router.post("/api/simple/dashboards/{dashboard_id}/tiles/{tile_id}/restore")
def restore_tile(dashboard_id: str, tile_id: str, request: Request, conn: DbConn) -> dict:
    """Put a removed tile back as it was: its form, order, look, name and place."""
    user = _user(request, "write")
    from havn.engine.dashboards import store

    d = _for_change(conn, dashboard_id, user)
    try:
        with _step(conn, dashboard_id, user):
            store.put_back(conn, d, tile_id)
    except KeyError:
        raise HTTPException(404, "The tile can no longer be brought back. Add it again.")
    except store.DashboardError as e:
        raise HTTPException(400, str(e))
    return _changed(conn, dashboard_id, user, _locale(request))


@router.post("/api/simple/dashboards/{dashboard_id}/undo")
def undo(dashboard_id: str, request: Request, conn: DbConn, body: Undo | None = None) -> dict:
    """Take back the last thing that was done to the dashboard. When that was in the other view or by somebody else,
    nothing is taken back before the caller is ``sure``: ``ask`` says what it is."""
    return _back_or_forth(conn, dashboard_id, request, "undo", body)


@router.post("/api/simple/dashboards/{dashboard_id}/redo")
def redo(dashboard_id: str, request: Request, conn: DbConn, body: Undo | None = None) -> dict:
    return _back_or_forth(conn, dashboard_id, request, "redo", body)


def _back_or_forth(conn, dashboard_id: str, request: Request, way: str, body: Undo | None) -> dict:
    user, locale = _user(request, "write"), _locale(request)
    from havn.engine.dashboards import history

    _for_change(conn, dashboard_id, user)
    said = step_back_or_forth(conn, dashboard_id, _name(user), history.SIMPLE, way, bool(body and body.sure), locale, _titles(locale))
    return {**_changed(conn, dashboard_id, user, locale), **said}


def step_back_or_forth(conn, dashboard_id: str, user: str, view: str, way: str, sure: bool, locale: str, titles: dict[str, str]) -> dict:
    """``{"said"}`` when the step has been taken, or ``{"ask"}`` when it was made elsewhere and is still there."""
    from havn.engine.dashboards import history, store
    from havn.engine.wizard.copy import t

    try:
        step = (history.undo if way == "undo" else history.redo)(conn, dashboard_id, user, view, sure=sure)
    except history.Elsewhere as e:
        return {"ask": history.asked(e.step, way, user, locale, titles)}
    except store.DashboardError as e:
        raise HTTPException(400, str(e))
    if step is None:
        raise HTTPException(409, t(f"steps.no_{way}", locale))
    return {"said": history.told(step, way, locale, titles)}
