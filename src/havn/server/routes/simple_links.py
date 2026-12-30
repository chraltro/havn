"""Links that show an answer, a dashboard or a prepared report to someone without a login.

The links to answers and dashboards are public shares of
:mod:`havn.engine.sharing`, made and taken back by those who may make public
links there. The links to reports are in :mod:`havn.engine.meeting_store`,
made by those who may prepare the report. All of them open at ``/r/<key>``,
stand on one page, and show the names a language model may not see only when
the sender chose so (:mod:`havn.engine.wizard.links`).
"""

from __future__ import annotations

import logging
from contextlib import nullcontext
from datetime import datetime, timedelta
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from havn.server.deps import DbConn, DbConnReadOnly, _get_config, _get_project_dir
from havn.server.deps import _require_simple_permission as _require_permission
from havn.server.routes.sharing import MANAGE_PUBLIC_LINKS_PERMISSION
from havn.server.routes.simple import _company, _has, _locale, _metrics, _require_enabled

logger = logging.getLogger("havn.server.simple")
router = APIRouter()

Kind = Literal["answer", "dashboard", "report"]
_NEEDS = {"answer": MANAGE_PUBLIC_LINKS_PERMISSION, "dashboard": MANAGE_PUBLIC_LINKS_PERMISSION, "report": "write"}


class NewLink(BaseModel):
    days: int = 30
    #: Show the names a language model may not see.
    names: bool = False
    #: The stretch of time an answer is shown for, when it is not its own.
    time: str | None = None
    #: Who it is for, for the list of links alone.
    sent_to: str | None = Field(default=None, max_length=80)
    #: Keep the numbers as they are now. Those of a report never move.
    frozen: bool = False


def _sender(request: Request, kind: str) -> dict:
    _require_enabled()
    return _require_permission(request, _NEEDS[kind])


# ---------------------------------------------------------------------------
# What a link shows
# ---------------------------------------------------------------------------


def _answer(conn, slug: str, user: dict, locale: str, texts: bool, time: str | None = None) -> dict:
    from havn.server.routes.simple import _answer_or_404, _answer_page

    page = _answer_page(conn, _answer_or_404(slug), user, locale, time)
    said = page["answer"]
    return {"title": said["title"], "caveat": said["caveat"], "explanation": page["explanation"] if texts else None,
            "time": (page["time"] or {}).get("label"), "headline": page["headline"], **{k: page[k] for k in ("table", "chart", "samples")}, "updated_at": page["freshness"]["last_built_at"], "waits": page["freshness"]["waits"]}


def _dashboard(conn, dashboard_id: str, user: dict, locale: str) -> dict:
    from havn.engine.dashboards.store import in_simple_view, load_dashboard
    from havn.engine.dashboards.tiles import DashboardRun
    from havn.engine.governed_query import QueryIdentity
    from havn.server.routes.simple_dashboards import _shown

    found = in_simple_view(load_dashboard(conn, dashboard_id))
    if found is None:
        raise HTTPException(404, "Dashboard not found")
    run = DashboardRun(conn, found, QueryIdentity.from_user(user, source="share"), _get_config(), period=None, locale=locale)
    page = _shown(conn, run, user)
    return {k: page[k] for k in ("title", "period", "tiles", "own_colours", "theme", "samples", "signed", "pages", "arranged", "places", "said", "waits")}


def _copy(conn, kind: str, about: str, locale: str, names: bool, sender: dict | None = None, time: str | None = None) -> tuple[dict, list[str]]:
    """What the reader gets, and the names left out of it. ``sender`` is who the names are looked for as."""
    from havn.engine.governance.catalog import pinned
    from havn.engine.governance.viewer import on_page
    from havn.engine.wizard import links

    def read(user: dict, texts: bool) -> dict:
        return _answer(conn, about, user, locale, texts, time) if kind == "answer" else _dashboard(conn, about, user, locale)

    with pinned():
        page = read(links.reader(names, sender), names)
        full = read(on_page(sender) if sender else links.reader(True), False)
    hidden = links.left_out(full, page)
    if kind == "dashboard":
        page = links.same_figures(page, full)
    # Whose numbers they are is said by the one who sends them, whatever is left out of the page.
    return {**links.without(page, hidden), "company": _company()}, hidden


def _time(kind: str, time: str | None) -> str | None:
    from havn.engine.wizard import within

    if time and (kind != "answer" or time not in within.CHOICES):
        raise HTTPException(400, "Not a time")
    return time or None


def _report_copy(conn, report: dict, names: bool | None) -> tuple[dict, list[str]]:
    from havn.engine import meeting_store as store
    from havn.engine.wizard import meeting, report_layout

    shown = report["content"]
    got = meeting.for_link(conn, _get_project_dir(), shown, _metrics(), names)
    hidden = got.pop("hidden")
    return {**{k: shown.get(k) for k in ("title", "company", "period", "locale", "later", "refresh_failed", "samples")}, **report_layout.public(shown), **got,
            "prepared_at": report["prepared_at"], "revised": meeting.revised(store.list_versions(conn, report["id"]))}, hidden


def _title(conn, kind: str, about: str, user: dict, locale: str) -> str:
    """The name of what the link is about, for someone who may open it themselves. 404 for anybody else."""
    from havn.engine.wizard.copy import pick
    from havn.server.routes import simple_dashboards, simple_reports
    from havn.server.routes.simple import _answer_or_404

    if kind == "answer":
        return pick(_answer_or_404(about).get("title"), locale)
    if kind == "dashboard":
        return simple_dashboards._dashboard(conn, about, user)["name"]
    return simple_reports.report_to_share(conn, about, user)["title"]


@router.get("/api/simple/share/{kind}/{about}")
def share_preview(kind: Kind, about: str, request: Request, conn: DbConnReadOnly, names: bool = False, time: str | None = None) -> dict:
    """What the reader of a link would get, and the names it leaves out, before there is a link.

    Whoever may change the thing may see this. ``may`` says whether they can make the link too, or have to ask.
    """
    _require_enabled()
    user = _require_permission(request, "write")
    from types import SimpleNamespace

    from havn.engine.wizard import asked, links
    from havn.server.routes.simple_reports import _sharing, report_to_share

    locale = _locale(request)
    title = _title(conn, kind, about, user, locale)
    if kind == "report":
        page, hidden = _report_copy(conn, report_to_share(conn, about, user), names)
    else:
        page, hidden = _copy(conn, kind, about, locale, names, user, _time(kind, time))
    may = _has(user, _NEEDS[kind])
    who = "" if may else asked.administrators(SimpleNamespace(read_cursor=lambda: nullcontext(conn)))
    return {"title": title, "sharing": _sharing(), "may": may, "administrators": who, "copy": {"kind": kind, **page}, "hidden": hidden[: links.SHOWN_NAMES],
            "written": links.written_with(page, hidden), "links": [link for link in _all(conn, user, locale)
                                                                 if (link["kind"], link["about"]) == (kind, about)]}


# ---------------------------------------------------------------------------
# Making, listing and taking back
# ---------------------------------------------------------------------------


@router.post("/api/simple/share/{kind}/{about}")
def make_link(kind: Kind, about: str, body: NewLink, request: Request, conn: DbConn) -> dict:
    """The key is in this response and nowhere else."""
    user = _sender(request, kind)
    from havn.engine.sharing import ShareError, create_share
    from havn.server.routes import simple_reports
    from havn.server.routes.sharing import _audit

    if kind == "report":
        return simple_reports.make_report_link(about, body.days, body.names, request, conn, user, (body.sent_to or "").strip())
    _title(conn, kind, about, user, _locale(request))
    simple_reports.check_days(body.days)
    time = _time(kind, body.time)
    frozen = {locale: _copy(conn, kind, about, locale, body.names, time=time) for locale in ("nb", "en")} if body.frozen else None
    try:
        share, key = create_share(
            conn, dashboard_id=about if kind == "dashboard" else "", answer=about if kind == "answer" else None, mode="public",
            created_by=str(user.get("username") or "local"), view_as_role="viewer", names=body.names, label=time or "",
            sent_to=(body.sent_to or "").strip(), frozen={k: {"page": page, "starred": bool(hidden)} for k, (page, hidden) in frozen.items()} if frozen else None,
            expires_at=(datetime.now() + timedelta(days=body.days)).replace(microsecond=0))
    except ShareError as e:
        raise HTTPException(e.status_code, str(e))
    _audit(conn, request, user, "dashboard_publish", f"{kind}={about}",
           f"share={share['id']} mode=public view_as=role:viewer names={'shown' if body.names else 'hidden'} "
           f"expires={share['expires_at']}{' numbers=frozen' if share['frozen'] else ''}")
    base = getattr(getattr(_get_config(), "reports", None), "base_url", None)
    return {"path": f"/r/{key}", "url": f"{base.rstrip('/')}/r/{key}" if base else None, "id": share["id"]}


@router.post("/api/simple/share/{kind}/{about}/ask")
def ask_for_link(kind: Kind, about: str, request: Request, conn: DbConnReadOnly) -> dict:
    """Someone who may not make a public link asks an administrator to, who gets it on the front page."""
    _require_enabled()
    user = _require_permission(request, "write")
    from havn.engine.wizard import asked

    title = _title(conn, kind, about, user, _locale(request))
    asked.add(_get_project_dir(), user, title, {"kind": kind, "about": about})
    return {"status": "ok"}


def _younger(answer: dict, share: dict) -> bool:
    """Whether the answer was made after the link, in the place of one that was deleted."""
    made = str(answer.get("created_at") or "")
    return bool(made) and datetime.fromisoformat(made).astimezone() > datetime.fromisoformat(share["created_at"]).astimezone() + timedelta(seconds=1)


def _all(conn, user: dict, locale: str) -> list[dict]:
    """Every link that works, the newest first."""
    from havn.engine import meeting_store
    from havn.engine.dashboards.store import list_dashboards
    from havn.engine.sharing import list_shares
    from havn.engine.wizard import answers
    from havn.engine.wizard.copy import pick
    from havn.server.routes.simple import _stamp

    def local(at: str | None) -> str | None:
        return _stamp(datetime.fromisoformat(at)) if at else None

    boards = {d["id"]: d["name"] for d in list_dashboards(conn)}
    kept = {a["slug"]: a for a in answers.list_answers(_get_project_dir())}
    titles = {slug: pick(a.get("title"), locale) for slug, a in kept.items()}
    out = []
    for s in list_shares(conn):
        if s["mode"] != "public" or s["status"] != "active":
            continue
        kind, about = ("answer", s["answer"]) if s["answer"] else ("dashboard", s["dashboard_id"])
        title = (titles if kind == "answer" else boards).get(about)
        if title is not None and not (kind == "answer" and _younger(kept[about], s)):
            out.append({"kind": kind, "about": about, "title": title, "created_at": local(s["created_at"]),
                        "expires_at": local(s["expires_at"]), "last_viewed_at": local(s["last_viewed_at"]),
                        **{k: s[k] for k in ("id", "token_hint", "names", "sent_to", "frozen", "created_by", "view_count")}})
    out += [{"kind": "report", "about": r["report_id"], "names": bool(r["names"]),
             **{k: r[k] for k in ("id", "title", "token_hint", "sent_to", "created_by", "created_at", "expires_at", "last_viewed_at", "view_count")}}
            for r in meeting_store.all_links(conn) if r["status"] == "active" and r["title"] is not None]
    out.sort(key=lambda link: datetime.fromisoformat(link["created_at"]), reverse=True)
    names = _names(conn)
    return [{**link, "made_by": names.get(link["created_by"], link["created_by"]), "can_revoke": _has(user, _NEEDS[link["kind"]])} for link in out]


@router.get("/api/simple/links")
def list_links(request: Request, conn: DbConnReadOnly) -> dict:
    _require_enabled()
    user = _require_permission(request, "write")
    return {"links": _all(conn, user, _locale(request)), "opened": _opened(conn, _locale(request)) if _has(user, "manage_users") else None}


def _opened(conn, locale: str) -> list[dict]:
    """What people with a login have opened in the last days, by the page. What is not there any more is left out."""
    from havn.engine import meeting_store
    from havn.engine.dashboards.store import list_dashboards
    from havn.engine.wizard import answers, opened
    from havn.engine.wizard.copy import pick

    titles = {**{("dashboard", d["id"]): d["name"] for d in list_dashboards(conn)},
              **{("answer", a["slug"]): pick(a.get("title"), locale) for a in answers.list_answers(_get_project_dir())},
              **{("report", r["id"]): r["title"] for r in meeting_store.list_reports(conn)}}
    names = _names(conn)
    return [{**page, "title": titles[(page["kind"], page["about"])], "people": [{"name": names.get(p["username"], p["username"]), "at": p["at"]} for p in page["people"]]}
            for page in opened.lately(_get_project_dir()) if titles.get((page["kind"], page["about"]))]


def _names(conn) -> dict[str, str]:
    from havn.engine.auth import list_users

    return {u["username"]: u["display_name"] or u["username"] for u in list_users(conn)}


@router.delete("/api/simple/links/{kind}/{link_id}")
def take_back(kind: Kind, link_id: str, request: Request, conn: DbConn) -> dict:
    user = _sender(request, kind)
    from havn.engine import meeting_store
    from havn.engine.sharing import get_share, revoke_share
    from havn.server.routes import simple_reports
    from havn.server.routes.sharing import _audit

    if kind == "report":
        link = next((x for x in meeting_store.all_links(conn) if x["id"] == link_id), None)
        if link is None:
            raise HTTPException(404, "Link not found")
        return simple_reports.revoke_link(link["report_id"], link_id, request, conn)
    share = get_share(conn, link_id)
    if share is None or share["mode"] != "public" or bool(share["answer"]) != (kind == "answer"):
        raise HTTPException(404, "Link not found")
    revoke_share(conn, link_id, str(user.get("username") or "local"))
    _audit(conn, request, user, "dashboard_unpublish", f"{kind}={share['answer'] or share['dashboard_id']}", f"share={link_id}")
    return {"link": {"id": link_id}}


def _time_of(kind: str, share: dict) -> str | None:
    from havn.engine.wizard import within

    return share["label"] if kind == "answer" and share["label"] in within.CHOICES else None


def _moved_since(conn, kind: str, about: str, locale: str, share: dict, kept: dict) -> bool:
    """Whether the numbers a link keeps are others now."""
    from havn.engine.wizard.meeting import same_figures

    def numbers(page: dict) -> list[dict]:
        return page["tiles"] if kind == "dashboard" else [{"value": (page["headline"] or {}).get("value"), "rows": page["table"]["rows"]}]

    try:
        now, _ = _copy(conn, kind, about, locale, share["names"], time=_time_of(kind, share))
    except Exception:  # noqa: BLE001 - what was kept is shown either way
        logger.warning("A link could not be compared with the numbers of now", exc_info=True)
        return False
    was, now = numbers(kept), numbers(now)
    return len(was) != len(now) or any(not same_figures(a, b) for a, b in zip(was, now))


def open_share(conn, resolved, locale: str) -> dict:
    """What a link to an answer or a dashboard shows its reader."""
    from havn.engine import logo, looks
    from havn.engine.sharing import ShareError, frozen_page
    from havn.server.routes.simple import _answer_or_404

    share = resolved.share
    kind, about = ("answer", share["answer"]) if share["answer"] else ("dashboard", share["dashboard_id"])
    if resolved.identity is None:  # a link for people with a login opens at /p/
        raise ShareError(404, "Link not found")
    if kind == "answer" and _younger(_answer_or_404(about), share):
        raise ShareError(404, "Link not found")
    if kept := frozen_page(conn, share["id"], locale) if share["frozen"] else None:
        page, starred = kept["page"], kept["starred"]
        page = {**page, "waits": False, "moved": _moved_since(conn, kind, about, locale, share, page)}
    else:
        page, hidden = _copy(conn, kind, about, locale, share["names"], time=_time_of(kind, share))
        starred = bool(hidden)
    from havn.server.routes.simple import _stamp

    return {"kind": kind, **page, "locale": locale, "logo": logo.load(_get_project_dir()), "look": looks.company(_get_project_dir()), "starred": starred,
            "kept_from": _stamp(datetime.fromisoformat(share["created_at"])) if kept else None,
            "expires_at": _stamp(datetime.fromisoformat(share["expires_at"])) if share["expires_at"] else None}
