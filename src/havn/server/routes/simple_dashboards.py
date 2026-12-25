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
    _require_permission,
)
from havn.server.routes.simple import (
    _answer_or_404,
    _has,
    _job_failed,
    _job_running,
    _locale,
    _require_enabled,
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
    #: The suggested question, by position, that is not to be shown any more.
    drop_suggestion: int | None = None


class NewTile(BaseModel):
    answer: str
    form: str | None = None
    size: str | None = None
    title: str = Field(default="", max_length=200)
    #: Position; last when it is left out.
    at: int | None = Field(default=None, ge=0)


class TileChange(BaseModel):
    form: str | None = None
    size: str | None = None
    #: An empty title gives the tile its answer's own back.
    title: str | None = Field(default=None, max_length=200)


def _user(request: Request, permission: str) -> dict:
    _require_enabled()
    return _require_permission(request, permission)


def _open_to(d: dict, user: dict) -> bool:
    """Whether ``user`` sees ``d`` here. Someone locked to the simple view gets the dashboards that hold an
    answer or were made here, and not what engineers keep for themselves."""
    from havn.engine.dashboards.store import source_of
    from havn.engine.wizard.access import is_simple_only

    if d["is_template"]:
        return False
    return not is_simple_only(user) or bool(d["settings"].get("simple")) or any(
        source_of(w) == "answer" for w in d["widgets"])


def _dashboard(conn, dashboard_id: str, user: dict) -> dict:
    from havn.engine.dashboards.store import load_dashboard

    d = load_dashboard(conn, dashboard_id)
    if d is None or not _open_to(d, user):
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

    titles = _titles(_locale(request))
    found = [_summary(d, titles) for d in store.list_dashboards(conn) if _open_to(d, user)]
    return {
        "dashboards": found,
        # The front page shows the first one made that has an answer on it.
        "front": next((d["id"] for d in found if any(a in titles for a in d["answers"])), None),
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
    from havn.engine.dashboards.windows import valid_period
    from havn.engine.dashboards.tiles import DashboardRun
    from havn.engine.governed_query import QueryIdentity
    from havn.engine.wizard import answers
    from havn.engine.wizard.plan import caveat

    d = _dashboard(conn, dashboard_id, user)
    period = request.query_params.get("period") or None
    if period and not valid_period(period):
        raise HTTPException(400, "Unknown period")
    run = DashboardRun(conn, d, QueryIdentity.from_user(user, source="simple view"), _get_config(), period=period,
                       locale=_locale(request))
    shown = run.view()
    for tile in shown["tiles"]:
        if not tile["trust"]:
            continue
        tile["trust"]["updated_at"] = _stamp(run.trust(_tile(d, tile["id"]))["updated_at"])
        a = answers.load_answer(_get_project_dir(), tile["answer"]) if tile["answer"] else {}
        tile["caveat"] = caveat(a, _locale(request)) if a else None
        tile["trust"]["refresh"] = {"running": _job_running(a), "failed": _job_failed(conn, a)}
    ideas = d["settings"].get("suggestions")
    return {"id": d["id"], "title": d["name"], "suggestions": [str(s) for s in ideas] if isinstance(ideas, list) else [],
            **shown, "can": {"change": _has(user, "write"), "ask": _has(user, "write", "execute")}}


@router.patch("/api/simple/dashboards/{dashboard_id}")
def change_dashboard(dashboard_id: str, body: DashboardChange, request: Request, conn: DbConn) -> dict:
    user = _user(request, "write")
    from havn.engine.dashboards import store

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
                              {"suggestions": [s for i, s in enumerate(ideas) if i != body.drop_suggestion]})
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
        added = store.add_answer(conn, d, answer, form=body.form, size=body.size, title=body.title.strip(), at=body.at)
    except store.DashboardError as e:
        raise HTTPException(400, str(e))
    return {**_changed(conn, dashboard_id, user, _locale(request)), "added": added}


@router.patch("/api/simple/dashboards/{dashboard_id}/tiles/{tile_id}")
def change_tile(dashboard_id: str, tile_id: str, body: TileChange, request: Request, conn: DbConn) -> dict:
    """Form, size and name. The form of a widget with SQL of its own is changed where the SQL is."""
    user = _user(request, "write")
    from havn.engine.dashboards import forms, store

    d = _for_change(conn, dashboard_id, user)
    w = _tile(d, tile_id)
    changes: dict = {}
    if body.form is not None:
        if store.source_of(w) != "answer" or body.form not in forms.forms_for(_answer_or_404(w["source_ref"])):
            raise HTTPException(400, "This tile cannot be shown that way")
        changes["widget_type"], changes["chart_type"] = forms.stored_as(body.form)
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
    order = store.in_reading_order(d)
    store.delete_widget(conn, dashboard_id, tile_id)
    if d["settings"].get("simple"):
        # Close the gap. A page an engineer laid out keeps the places it has.
        store.save_order(conn, dashboard_id, [w for w in order if w["id"] != tile_id])
    return _changed(conn, dashboard_id, user, _locale(request))
