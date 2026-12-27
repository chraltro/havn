"""The simple view's meeting reports: write one, prepare it, share it.

Making, changing, preparing and sharing a report need ``write``; ``read``
opens a prepared one. Figures are read as the signed-in user when a draft is
opened and when it is prepared. ``GET /api/simple/shared/{key}`` is the one
endpoint here without a login: it returns the frozen content of the report
the key belongs to and reads no other table.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from havn.server.deps import DbConn, DbConnReadOnly, _get_config, _get_project_dir
from havn.server.deps import _require_simple_permission as _require_permission
from havn.server.routes.simple import _has, _locale, _metrics, _require_enabled

logger = logging.getLogger("havn.server.simple")
router = APIRouter()

TITLE_MAX, SUMMARY_MAX, COMMENT_MAX = 120, 10_000, 5_000


class NewReport(BaseModel):
    title: str = Field(default="", max_length=TITLE_MAX)
    company: str = Field(default="", max_length=TITLE_MAX)
    period: str
    answers: list[str] = Field(min_length=1)


class ReportChange(BaseModel):
    title: str | None = Field(default=None, max_length=TITLE_MAX)
    company: str | None = Field(default=None, max_length=TITLE_MAX)
    period: str | None = None
    answers: list[str] | None = Field(default=None, min_length=1)
    summary: str | None = Field(default=None, max_length=SUMMARY_MAX)
    comments: dict[str, str] | None = None
    #: The figures on the page while the words were written, as the report gave them: ``{slug: digest}``.
    figures: dict[str, str] | None = None


class Prepare(BaseModel):
    #: The figures the person has looked at. Others are not frozen without them seeing it.
    digest: str


class NewLink(BaseModel):
    days: int = 30


class NewSchedule(BaseModel):
    day: int = Field(default=10, ge=1, le=28)
    hour: int = Field(default=6, ge=0, le=23)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _company() -> str:
    from havn.engine.wizard.flows.new_report import report_company

    return report_company(_get_project_dir(), getattr(_get_config(), "name", None) or _get_project_dir().name)


def _report_or_404(conn, report_id: str) -> dict:
    from havn.engine import meeting_store as store

    report = store.get_report(conn, report_id)
    if report is None:
        raise HTTPException(404, "Report not found")
    return report


def _editor(request: Request) -> dict:
    _require_enabled()
    return _require_permission(request, "write")


def _audit(conn, request: Request, user: dict, action: str, report_id: str, detail: str = "") -> None:
    from havn.server.routes.sharing import _audit as write

    write(conn, request, user, action, f"meeting_report={report_id}", detail)


def _known(slugs: list[str]) -> list[str]:
    """``slugs`` without repeats; 400 when one is not a saved answer."""
    from havn.engine.wizard import answers, meeting

    chosen = list(dict.fromkeys(slugs))
    have = {a["slug"] for a in answers.list_answers(_get_project_dir())}
    if unknown := [s for s in chosen if s not in have]:
        raise HTTPException(400, f"Unknown answer: {', '.join(unknown)}")
    if len(chosen) > meeting.MAX_ANSWERS:
        raise HTTPException(400, f"A report has at most {meeting.MAX_ANSWERS} answers")
    return chosen


def _closed_period(text: str):
    from havn.engine.wizard import meeting, periods

    try:
        p = periods.parse_period(text)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if p.end > meeting.workspace_today(_get_config()).replace(day=1):
        raise HTTPException(400, "The period is not over yet")
    return p


def _words(text: str | None) -> str | None:
    """Plain text as it was typed, without the control characters a browser may send along."""
    if text is None:
        return None
    return "".join(ch for ch in text.replace("\r\n", "\n").replace("\r", "\n") if ch >= " " or ch in "\n\t")


def _title(text: str, locale: str) -> str:
    from havn.engine.wizard.copy import t

    return " ".join((_words(text) or "").split()) or t("report.title", locale)


def _card(report: dict) -> dict:
    """A report in a list: what it is and how far it has come, no figures."""
    from havn.engine import meeting_store as store
    from havn.engine.wizard import meeting

    return {"id": report["id"], "title": report["title"], "company": report["company"],
            "period": meeting.report_period(report).to_dict(), "state": report["state"],
            "prepared_at": report["prepared_at"],
            # Only a job sets refresh_status, also on a draft a person had started for the period.
            "review": report["state"] == store.DRAFT and bool(report["refresh_status"]) and not report["prepared_at"]}


def drafts_to_review(conn, user: dict) -> list[dict]:
    """The drafts a schedule made that nobody has prepared yet, for the first page."""
    from havn.engine import meeting_store as store
    from havn.engine.wizard import meeting

    if not _has(user, "write"):
        return []
    out = []
    for report in store.list_reports(conn):
        card = _card(report)
        if card["review"]:
            failed = meeting.refresh_failed(conn, _get_project_dir(), report)
            out.append({**card, "refresh_failed": failed is not None})
    return out


def _sharing() -> dict:
    from havn.engine import meeting_store as store
    from havn.server.routes.sharing import _sharing_config

    cfg = _sharing_config()
    cap = cfg.max_public_link_days
    days = [d for d in store.LINK_DAYS if not cap or d <= cap] or ([cap] if cap else [])
    return {"enabled": bool(cfg.public_links and days), "days": days}


def _shown(conn, report: dict, user: dict, locale: str) -> dict:
    """The report as ``user`` gets it: frozen when it is ready, else read now."""
    from havn.engine import meeting_store as store
    from havn.engine.wizard import meeting, meeting_text

    project_dir = _get_project_dir()
    can_edit = _has(user, "write")
    draft = report["state"] == store.DRAFT and can_edit
    if draft:
        shown = meeting.content(conn, project_dir, report, _metrics(), user, locale)
        hidden: set[str] = set()
    elif report["content"] is None:
        raise HTTPException(404, "Report not found")
    else:
        shown = report["content"]
        hidden = meeting.withheld(conn, project_dir, report, user)
    texts = meeting_text.shown(conn, project_dir, report, shown, _metrics(), user) if draft else {}
    figures = meeting_text.digests(shown) if draft else {}
    schedule = store.get_schedule(conn, report["schedule_id"]) if report["schedule_id"] else None
    return {
        **{k: shown.get(k) for k in ("title", "company", "period", "summary", "locale", "refresh_failed")},
        # A summary written from a section this reader does not get goes with it.
        **({"summary": ""} if hidden & set(shown.get("summary_from") or []) else {}),
        "id": report["id"],
        "state": store.DRAFT if draft else store.READY,
        "sections": [{**meeting.public_section(s, hide=s["slug"] in hidden), **texts.get(s["slug"], {})}
                     for s in shown["sections"]],
        "summary_text": texts.get(meeting_text.SUMMARY),
        "figures": figures,
        "digest": meeting.digest(shown) if draft else None,
        "prepared_at": report["prepared_at"],
        "prepared_by": report["prepared_by"],
        "newer_data": bool(not draft and can_edit and meeting.newer_data(conn, project_dir, report)),
        "schedule": _schedule(conn, schedule) if schedule and can_edit else None,
        "links": store.list_links(conn, report["id"]) if can_edit else [],
        "sharing": _sharing(),
        "can": {"edit": can_edit, "schedule": _has(user, "write", "execute"),
                "draft": draft and meeting_text.available(_get_config())},
    }


def check_can_draft(about: str) -> None:
    """404 unless ``about`` is a report that is a draft, or a box of one."""
    from havn.engine import meeting_store as store
    from havn.engine.wizard.meeting_text import SUMMARY
    from havn.server.wizard_runtime import ServerRuntime

    report_id, _, box = about.partition("/")
    with ServerRuntime().read_cursor() as conn:
        report = _report_or_404(conn, report_id)
    if report["state"] != store.DRAFT or box not in ("", SUMMARY, *report["answers"]):
        raise HTTPException(404, "Report not found")


def _schedule(conn, schedule: dict) -> dict:
    from havn.engine.wizard import meeting_schedule

    return {**{k: schedule[k] for k in ("id", "title", "period_kind", "day", "hour")},
            "next_run_at": meeting_schedule.next_run(_get_project_dir(), _get_config(), schedule),
            "scheduler_runs": meeting_schedule.scheduler_runs(conn)}


# ---------------------------------------------------------------------------
# Reports
# ---------------------------------------------------------------------------


@router.get("/api/simple/reports")
def list_reports(request: Request, conn: DbConnReadOnly) -> dict:
    _require_enabled()
    user = _require_permission(request, "read")
    from havn.engine import meeting_store as store
    from havn.engine.wizard import answers

    edit = _has(user, "write")
    return {
        "reports": [_card(r) for r in store.list_reports(conn) if edit or r["prepared_at"]],
        "schedules": [_schedule(conn, s) for s in store.list_schedules(conn)] if edit else [],
        "has_answers": bool(answers.list_answers(_get_project_dir())),
        "can": {"edit": edit, "schedule": _has(user, "write", "execute"), "describe": _can_describe(conn, user)},
    }


def _can_describe(conn, user: dict) -> bool:
    """Whether ``user`` can have a report suggested from a sentence: the right to build, a model, and data."""
    from havn.engine.ai.config import AIConfigError
    from havn.engine.wizard import warehouse
    from havn.engine.wizard.config import provider_for

    if not _has(user, "write", "execute"):
        return False
    try:
        provider_for("builder", _get_config())
    except (AIConfigError, ValueError):
        return False
    return bool(warehouse.source_columns(conn))


@router.get("/api/simple/reports/new")
def new_report_choices(request: Request, conn: DbConnReadOnly) -> dict:
    """What the form for a new report starts from."""
    user = _editor(request)
    from havn.engine.wizard import meeting, periods

    today = meeting.workspace_today(_get_config())
    locale = _locale(request)
    return {
        "title": _title("", locale),
        "company": _company(),
        "period": periods.last_closed("month", today).id,
        "periods": [p.to_dict() for p in periods.period_choices(today)],
        "answers": meeting.offered_answers(_get_project_dir(), locale),
        "can_describe": _can_describe(conn, user),
    }


@router.post("/api/simple/reports")
def create_report(body: NewReport, request: Request, conn: DbConn) -> dict:
    user = _editor(request)
    from havn.engine import meeting_store as store

    p = _closed_period(body.period)
    made = store.create_report(
        conn, title=_title(body.title, _locale(request)), company=" ".join(body.company.split()) or _company(),
        period_kind=p.kind, period_start=p.start, period_end=p.end, answers=_known(body.answers),
        created_by=str(user.get("username") or "local"))
    return {"id": made["id"]}


@router.get("/api/simple/reports/{report_id}")
def get_report(report_id: str, request: Request, conn: DbConnReadOnly) -> dict:
    _require_enabled()
    user = _require_permission(request, "read")
    return _shown(conn, _report_or_404(conn, report_id), user, _locale(request))


@router.patch("/api/simple/reports/{report_id}")
def change_report(report_id: str, body: ReportChange, request: Request, conn: DbConn) -> dict:
    """Change a draft. ``comments`` holds the ones that changed; the others stay."""
    _editor(request)
    from havn.engine import meeting_store as store
    from havn.engine.wizard import meeting_text

    report = _report_or_404(conn, report_id)
    changes: dict[str, Any] = {}
    if body.title is not None:
        changes["title"] = _title(body.title, _locale(request))
    if body.company is not None:
        changes["company"] = " ".join(body.company.split()) or _company()
    if body.period is not None:
        p = _closed_period(body.period)
        changes.update(period_kind=p.kind, period_start=p.start, period_end=p.end)
    if body.answers is not None:
        # One that has been deleted since may stay; the report says that it is gone.
        added = [s for s in body.answers if s not in report["answers"]]
        _known(added)
        changes["answers"] = list(dict.fromkeys(body.answers))
    if body.summary is not None:
        changes["summary"] = _words(body.summary)
    comments = {slug: _words(text) for slug, text in (body.comments or {}).items()}
    if unknown := sorted(set(comments) - set(changes.get("answers") or report["answers"])):
        raise HTTPException(400, f"Not in this report: {', '.join(unknown)}")
    if any(len(text) > COMMENT_MAX for text in comments.values()):
        raise HTTPException(400, f"A comment can be at most {COMMENT_MAX} characters")
    if not store.update_draft(conn, report_id, comments=comments or None, **changes):
        raise HTTPException(409, "The report has been prepared, and cannot be changed until it is opened again")
    saved = {**comments, **({meeting_text.SUMMARY: changes["summary"]} if "summary" in changes else {})}
    if saved and report["drafts"]:
        store.change_drafts(conn, report_id, lambda d: meeting_text.taken_over(d, saved, body.figures))
    return {"saved": True}


@router.post("/api/simple/reports/{report_id}/prepare")
def prepare_report(report_id: str, body: Prepare, request: Request, conn: DbConn) -> dict:
    """Freeze the figures and the words. 409 when the figures are not the ones the person saw.

    A draft by the language model that nobody took over is not part of the words, and is dropped.
    """
    user = _editor(request)
    from havn.engine import meeting_store as store
    from havn.engine.wizard import meeting, meeting_text

    report = _report_or_404(conn, report_id)
    if report["state"] != store.DRAFT:
        raise HTTPException(409, "The report has already been prepared")
    locale = _locale(request)
    shown = meeting.content(conn, _get_project_dir(), report, _metrics(), user, locale)
    if meeting.digest(shown) != body.digest:
        raise HTTPException(409, "The figures have changed since you opened the report")
    if report["drafts"]:
        store.change_drafts(conn, report_id, meeting_text.only_taken_over)
    shown = meeting_text.to_freeze(conn, _get_project_dir(), shown, report["drafts"], _metrics(), user)
    if not store.freeze(conn, report_id, shown, str(user.get("username") or "local")):
        raise HTTPException(409, "The report has already been prepared")
    _audit(conn, request, user, "meeting_report_prepare", report_id, meeting.report_period(report).id)
    return _shown(conn, _report_or_404(conn, report_id), user, locale)


@router.post("/api/simple/reports/{report_id}/reopen")
def reopen_report(report_id: str, request: Request, conn: DbConn) -> dict:
    user = _editor(request)
    from havn.engine import meeting_store as store

    _report_or_404(conn, report_id)
    store.reopen(conn, report_id)
    return _shown(conn, _report_or_404(conn, report_id), user, _locale(request))


@router.post("/api/simple/reports/{report_id}/restore")
def restore_report(report_id: str, request: Request, conn: DbConn) -> dict:
    """Leave a reopened report as it was when it was last prepared."""
    user = _editor(request)
    from havn.engine import meeting_store as store

    report = _report_or_404(conn, report_id)
    if report["content"] is None:
        raise HTTPException(409, "The report has never been prepared")
    store.restore(conn, report)
    return _shown(conn, _report_or_404(conn, report_id), user, _locale(request))


@router.delete("/api/simple/reports/{report_id}")
def delete_report(report_id: str, request: Request, conn: DbConn) -> dict:
    """Delete the report and its links."""
    user = _editor(request)
    from havn.engine import meeting_store as store

    _report_or_404(conn, report_id)
    store.delete_report(conn, report_id)
    _audit(conn, request, user, "meeting_report_delete", report_id)
    return {"deleted": report_id}


# ---------------------------------------------------------------------------
# Schedules
# ---------------------------------------------------------------------------


@router.post("/api/simple/reports/{report_id}/schedule")
def schedule_report(report_id: str, body: NewSchedule, request: Request, conn: DbConn) -> dict:
    """Draft a report like this one after each period of its kind."""
    _require_enabled()
    user = _require_permission(request, "write")
    _require_permission(request, "execute")
    from havn.engine import meeting_store as store
    from havn.engine.wizard import meeting_schedule

    report = _report_or_404(conn, report_id)
    if report["schedule_id"] and store.get_schedule(conn, report["schedule_id"]):
        raise HTTPException(409, "The report already has a schedule")
    try:
        made = meeting_schedule.create(
            conn, _get_project_dir(), _get_config(), title=report["title"], company=report["company"],
            period_kind=report["period_kind"], chosen=report["answers"], day=body.day, hour=body.hour,
            user=str(user.get("username") or "local"), locale=_locale(request))
    except ValueError as e:
        raise HTTPException(400, str(e))
    store.set_schedule(conn, report_id, made["id"])
    return _schedule(conn, made)


@router.delete("/api/simple/report-schedules/{schedule_id}")
def delete_schedule(schedule_id: str, request: Request, conn: DbConn) -> dict:
    _editor(request)
    from havn.engine import meeting_store as store
    from havn.engine.wizard import meeting_schedule

    schedule = store.get_schedule(conn, schedule_id)
    if schedule is None:
        raise HTTPException(404, "Schedule not found")
    meeting_schedule.delete(conn, _get_project_dir(), schedule)
    return {"deleted": schedule_id}


# ---------------------------------------------------------------------------
# Links
# ---------------------------------------------------------------------------


@router.post("/api/simple/reports/{report_id}/links")
def create_link(report_id: str, body: NewLink, request: Request, conn: DbConn) -> dict:
    """A link to the frozen report. The key is in this response and nowhere else."""
    user = _editor(request)
    from havn.engine import meeting_store as store
    from havn.engine.wizard import meeting

    report = _report_or_404(conn, report_id)
    sharing = _sharing()
    if not sharing["enabled"]:
        raise HTTPException(403, "Public links are disabled for this project (sharing.public_links)")
    if body.days not in sharing["days"]:
        raise HTTPException(400, f"A link lasts {', '.join(map(str, sharing['days']))} days")
    if report["content"] is None:
        raise HTTPException(409, "Prepare the report before you share it")
    if meeting.withheld(conn, _get_project_dir(), report, user):
        raise HTTPException(403, "The report holds figures you do not have access to, so you cannot share it")
    link, key = store.create_link(conn, report_id, days=body.days, created_by=str(user.get("username") or "local"))
    _audit(conn, request, user, "meeting_report_share", report_id, f"link={link['id']} expires={link['expires_at']}")
    base = getattr(getattr(_get_config(), "reports", None), "base_url", None)
    path = f"/r/{key}"
    return {"link": link, "path": path, "url": base.rstrip("/") + path if base else None}


@router.delete("/api/simple/reports/{report_id}/links/{link_id}")
def revoke_link(report_id: str, link_id: str, request: Request, conn: DbConn) -> dict:
    user = _editor(request)
    from havn.engine import meeting_store as store

    link = store.revoke_link(conn, report_id, link_id, str(user.get("username") or "local"))
    if link is None:
        raise HTTPException(404, "Link not found")
    _audit(conn, request, user, "meeting_report_unshare", report_id, f"link={link_id}")
    return {"link": link}


@router.get("/api/simple/shared/{key}")
def shared_report(key: str, request: Request, response: Response, conn: DbConnReadOnly) -> dict:
    """What a share link shows. Needs no login and does not look at one."""
    _require_enabled()
    from havn.engine import meeting_store as store
    from havn.engine.sharing import check_rate_limit
    from havn.engine.wizard import meeting
    from havn.server.routes.sharing import _no_store, _sharing_config, _write_cursor

    _no_store(response)
    headers = dict(response.headers)
    client = request.client.host if request.client else "unknown"
    if not _sharing_config().public_links:
        raise HTTPException(403, "Public links are disabled for this project", headers=headers)
    link = report = refused = None
    try:
        link, report = store.open_link(conn, key)
    except store.LinkError as e:
        refused = HTTPException(e.status_code, str(e), headers=headers)
    # Keys that open nothing share one budget per client, so trying them is slow.
    if not check_rate_limit(link["id"] if link else "meeting-report", client):
        raise HTTPException(429, "Too many requests. Try again in a minute.", headers=headers)
    if refused:
        raise refused
    cur = _write_cursor()
    try:
        store.record_view(cur, link["id"])
    except Exception:  # noqa: BLE001 - a counter must not stop a reader
        logger.debug("Failed to record a report view", exc_info=True)
    finally:
        cur.close()
    from havn.engine.semantic import load_metrics

    shown = report["content"]
    metrics, _ = load_metrics(_get_project_dir())
    return {
        **{k: shown.get(k) for k in ("title", "company", "period", "locale", "refresh_failed")},
        **meeting.for_link(conn, _get_project_dir(), shown, metrics),
        "prepared_at": report["prepared_at"],
        "expires_at": link["expires_at"],
    }
