"""The simple view's meeting reports: write one, prepare it, share it.

Making, changing, preparing and sharing a report need ``write``; ``read``
opens a prepared one. Figures are read as the signed-in user when a draft is
opened and when it is prepared. ``GET /api/simple/shared/{key}`` is the one
endpoint here without a login: it returns the frozen content of the report
the key belongs to, and whether the numbers have changed since it was prepared.
"""

from __future__ import annotations

import logging
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from havn.engine import clash, links, locked_months, people
from havn.engine import meeting_store as store
from havn.engine.ai.config import AIConfigError
from havn.engine.ai.spec import spec_of
from havn.engine.dashboards import remembered
from havn.engine.dashboards.queries import runs_query
from havn.engine.dashboards.store import list_dashboards
from havn.engine.governed_query import QueryIdentity
from havn.engine.wizard import warehouse
from havn.engine.wizard.access import may_open_dashboard
from havn.engine.wizard.meetings import (
    behind_then,
    meeting,
    meeting_schedule,
    meeting_text,
    not_loaded,
    report_file,
    report_layout,
    report_tiles,
)
from havn.engine.wizard.meetings.meeting_text import SUMMARY
from havn.engine.wizard.numbers import past_balances, periods
from havn.engine.wizard.saved import answers, last_opened
from havn.server.deps import DbConn, DbConnReadOnly, audit, get_config, get_project_dir
from havn.server.deps import require_simple_permission as _require_permission
from havn.server.routes.reports import attachment_header
from havn.server.routes.simple.answers import as_asked
from havn.server.routes.simple.base import company_name, has_all, locale_of, metrics_here, require_enabled
from havn.server.routes.simple.dashboards import dashboard_or_404
from havn.server.routes.simple.rows import drill_payload
from havn.server.wizard_runtime import ServerRuntime

logger = logging.getLogger("havn.server.simple")
router = APIRouter()

TITLE_MAX, SUMMARY_MAX, COMMENT_MAX, ABOUT_MAX, NOTE_MAX = 120, 10_000, 5_000, 500, 300
#: Comments on single lines in one section.
NOTES_MAX = 500


class SectionChoice(BaseModel):
    """What one section shows. What is left out stays, and None gives the usual back."""

    model_config = {"extra": "forbid"}

    title: str | None = Field(default=None, max_length=TITLE_MAX)
    #: The line under the heading; an empty one leaves it out.
    about: str | None = Field(default=None, max_length=ABOUT_MAX)
    #: The figure itself, and what it is held against: earlier periods and a budget.
    figure: bool | None = None
    compared: bool | None = None
    caveat: bool | None = None
    chart: bool | None = None
    table: bool | None = None
    all_rows: bool | None = None
    #: Whether every line goes on paper, however many the page shows.
    paper_rows: bool | None = None
    #: The columns of the table that are left out.
    without: list[Annotated[str, Field(max_length=200)]] | None = Field(default=None, max_length=100)
    #: Amounts with two decimals.
    ore: bool | None = None
    checks: bool | None = None
    new_page: bool | None = None
    #: Whether there is a comment beside each line, and what they say, by the line's key.
    lines: bool | None = None
    notes: dict[Annotated[str, Field(pattern=r"^[0-9a-f]{12}$")], Annotated[str, Field(max_length=NOTE_MAX)] | None] | None = Field(default=None, max_length=NOTES_MAX)


class AppendixChoice(BaseModel):
    model_config = {"extra": "forbid"}

    figures: bool | None = None
    checks: bool | None = None


class Choices(BaseModel):
    model_config = {"extra": "forbid"}

    author: str | None = Field(default=None, max_length=TITLE_MAX)
    ore: bool | None = None
    appendix: AppendixChoice | None = None
    sections: dict[str, SectionChoice] | None = None

    def changed(self) -> dict:
        """Only what was sent, as typed, without control characters."""
        def clean(value: Any) -> Any:
            if isinstance(value, dict):
                return {k: clean(v) for k, v in value.items()}
            return _words(value).strip() if isinstance(value, str) else value

        got = clean(self.model_dump(exclude_unset=True))
        for s in (got.get("sections") or {}).values():
            if "title" in (s or {}):
                s["title"] = " ".join((s["title"] or "").split()) or None
        return got


class NewReport(BaseModel):
    title: str = Field(default="", max_length=TITLE_MAX)
    company: str = Field(default="", max_length=TITLE_MAX)
    period: str
    #: None is a report somebody starts with their own words and puts answers in later.
    answers: list[str] = []
    choices: Choices | None = None


class ReportChange(BaseModel):
    title: str | None = Field(default=None, max_length=TITLE_MAX)
    company: str | None = Field(default=None, max_length=TITLE_MAX)
    period: str | None = None
    answers: list[str] | None = None
    summary: str | None = Field(default=None, max_length=SUMMARY_MAX)
    comments: dict[str, str] | None = None
    #: The figures on the page while the words were written, as the report gave them: ``{slug: digest}``.
    figures: dict[str, str] | None = None
    #: What changed of how the report looks.
    choices: Choices | None = None
    #: What was on the page in those of them that are changed, a comment as ``comment:<answer>`` (:mod:`havn.engine.clash`).
    was: dict[str, Any] | None = None


class Prepare(BaseModel):
    #: The figures the person has looked at. Others are not frozen without them seeing it.
    digest: str


class NewSchedule(BaseModel):
    day: int = Field(default=10, ge=1, le=28)
    hour: int = Field(default=6, ge=0, le=23)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def report_or_404(conn, report_id: str) -> dict:
    report = store.get_report(conn, report_id)
    if report is None:
        raise HTTPException(404, "Report not found")
    return report


def _editor(request: Request) -> dict:
    require_enabled()
    return _require_permission(request, "write")


def _audit(conn, request: Request, user: dict, action: str, report_id: str, detail: str = "") -> None:
    audit(conn, request, user, action, f"meeting_report={report_id}", detail)


def _known(slugs: list[str], conn, user: dict) -> list[str]:
    """``slugs`` without repeats; 400 when one is no saved answer and nothing on a dashboard ``user`` may open."""
    chosen = list(dict.fromkeys(slugs))
    have = {a["slug"] for a in answers.list_answers(get_project_dir())}
    have |= {s for s in chosen if report_tiles.is_tile(s) and report_tiles.may_use(conn, s, user)}
    if unknown := [s for s in chosen if s not in have]:
        raise HTTPException(400, f"Unknown answer: {', '.join(unknown)}")
    if len(chosen) > meeting.MAX_ANSWERS:
        raise HTTPException(400, f"A report has at most {meeting.MAX_ANSWERS} answers")
    return chosen


def _closed_period(text: str):
    try:
        p = periods.parse_period(text)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if p.end > meeting.workspace_today(get_config()).replace(day=1):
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


def _full_name(user: dict) -> str:
    """The name to put under a report, or nothing where only a user name is known."""
    username, name = str(user.get("username") or "local"), str(user.get("display_name") or "").strip()
    return "" if username == "local" or name == username else name[:TITLE_MAX]


def _maker(conn, report: dict, user: dict) -> str:
    """The name of who made the report, whoever reads it. ``user`` where that person is no longer here."""
    made_by = report.get("created_by")
    if made_by == user.get("username"):
        return _full_name(user)
    return _full_name(people.person(conn, made_by) or user)


def _card(report: dict) -> dict:
    """A report in a list: what it is and how far it has come, no figures."""
    return {"id": report["id"], "title": report["title"], "company": report["company"],
            "period": meeting.report_period(report).to_dict(), "state": report["state"],
            "prepared_at": report["prepared_at"],
            # Only a job sets refresh_status, also on a draft a person had started for the period.
            "review": report["state"] == store.DRAFT and bool(report["refresh_status"]) and not report["prepared_at"]}


def drafts_to_review(conn, user: dict) -> list[dict]:
    """The drafts a schedule made that nobody has prepared yet, for the first page."""
    if not has_all(user, "write"):
        return []
    out = []
    for report in store.list_reports(conn):
        card = _card(report)
        if card["review"]:
            failed = meeting.refresh_failed(conn, get_project_dir(), report)
            out.append({**card, "refresh_failed": failed is not None})
    return out


def _shown(conn, report: dict, user: dict, locale: str, version: int | None = None) -> dict:
    """The report as ``user`` gets it: frozen when it is ready, else read now. ``version`` is one it was prepared in."""
    from havn.engine.dashboards.windows import workspace_today

    project_dir = get_project_dir()
    can_edit = has_all(user, "write")
    versions = store.list_versions(conn, report["id"])
    if version is not None:
        old = store.get_version(conn, report["id"], version)
        if old is None:
            raise HTTPException(404, "Report not found")
        report = {**report, **old, "state": store.READY}
    draft, metrics = report["state"] == store.DRAFT and can_edit, metrics_here()
    if draft:
        shown = meeting.content(conn, project_dir, report, metrics, user, locale)
        hidden: set[str] = set()
    elif report["content"] is None:
        raise HTTPException(404, "Report not found")
    else:
        shown = report["content"]
        hidden = meeting.withheld(conn, project_dir, report, user)
        if own := meeting.own_part(conn, project_dir, report, hidden, metrics, user, shown["locale"]) if hidden else {}:
            choices = {**(report["choices"] or {}), "sections": {
                slug: {k: v for k, v in s.items() if k not in ("about", "notes")} for slug, s in ((report["choices"] or {}).get("sections") or {}).items()}}
            laid = report_layout.laid_out({**shown, "sections": list(own.values())}, choices, draft=False)["sections"]
            own = {s["slug"]: s for s in laid}
            shown = {**shown, "sections": [own.get(s["slug"], s) for s in shown["sections"]]}
    texts = meeting_text.shown(conn, project_dir, report, shown, metrics, user) if draft else {}
    figures = meeting_text.digests(shown) if draft else {}
    digest = meeting.digest(shown) if draft else None
    if draft:
        shown = _laid_out(conn, shown, report, user, draft=True)
    schedule = store.get_schedule(conn, report["schedule_id"]) if report["schedule_id"] else None
    return {
        **report_layout.public(shown),
        **{k: shown.get(k) for k in ("title", "company", "period", "summary", "locale", "later", "refresh_failed", "samples")},
        # A summary written from a section this reader does not get goes with it.
        **({"summary": ""} if hidden & set(shown.get("summary_from") or []) else {}),
        "id": report["id"],
        "state": store.DRAFT if draft else store.READY,
        "sections": [{**meeting.public_section(report_layout.numbered(s, shown["locale"]), hide=s["slug"] in hidden and not s.get("yours")), **texts.get(s["slug"], {}),
                      "drill": None if s["slug"] in hidden and not s.get("yours") else _opens(s, report, metrics)}
                     for s in shown["sections"]],
        "summary_text": texts.get(meeting_text.SUMMARY),
        "figures": figures,
        "digest": digest,
        "prepared_at": report["prepared_at"],
        "prepared_by": report["prepared_by"],
        "versions": versions,
        "version": version,
        "revised": None if draft else meeting.revised(versions, version),
        "not_loaded": not_loaded.sources(conn, project_dir, report, locale) if draft else [],
        "open_month": locked_months.still_open(conn, shown["period"], workspace_today(get_config())) if draft else None,
        "newer_data": bool(not draft and version is None and moved_since(conn, report)),
        "schedule": _schedule(conn, schedule) if schedule and can_edit else None,
        "links": links.to_report(conn, report["id"]) if can_edit else [],
        "sharing": links.choices(),
        "can": {"edit": can_edit, "schedule": has_all(user, "write", "execute"),
                "draft": draft and meeting_text.available(get_config())},
    }


def moved_since(conn, report: dict) -> bool:
    """:func:`.meeting.moved_since`, worked out once for as long as nothing it is read from changes."""
    from havn.engine.dashboards.windows import workspace_today

    try:
        key = remembered.key_for(conn, get_project_dir(), QueryIdentity.from_user({"username": report["prepared_by"], "role": "viewer"}, source="simple view"),
                                 "report moved", report["id"], report["prepared_at"], workspace_today(get_config())) if remembered.enabled() else None
        return remembered.remembered(key, lambda: meeting.moved_since(conn, get_project_dir(), report, metrics_here()))
    except Exception:  # noqa: BLE001 - the report itself is what the page is for
        logger.warning("A report could not be compared with the numbers of now", exc_info=True)
        return False


def _answer(slug: str) -> dict | None:
    try:
        return answers.load_answer(get_project_dir(), slug)
    except (KeyError, ValueError):
        return None


def _opens(section: dict, report: dict, metrics: dict) -> dict | None:
    answer, p = _answer(section["slug"]), meeting.report_period(report)
    if answer is None:
        return None
    try:
        meeting.over_the_period(answer, metrics, p, "en")
    except ValueError:  # the rows have no date to cut them by
        return None
    return meeting.opens(answer, section, p)


@router.get("/api/simple/reports/{report_id}/drill/{slug}")
def report_drill(report_id: str, slug: str, request: Request, conn: DbConnReadOnly) -> dict:
    """The rows behind a number in the report, as they stood on the day the report has it from."""
    require_enabled()
    user = _require_permission(request, "read")

    report, project_dir = report_or_404(conn, report_id), get_project_dir()
    answer = _answer(slug) if slug in report["answers"] else None
    if answer is None:
        raise HTTPException(404, "Not in this report")
    p = meeting.report_period(report)
    if of_the_period := meeting.over_the_period(answer, metrics_here(), p, locale_of(request)):
        return drill_payload(conn, of_the_period, as_asked(request, user, slug), request)
    with past_balances.on(project_dir,
                          None if spec_of(answer).grain else meeting.stands_then(conn, project_dir, answer, p)):
        return drill_payload(conn, answer, as_asked(request, user, slug), request)


def _laid_out(conn, shown: dict, report: dict, user: dict, *, draft: bool) -> dict:
    """What of the figures the report shows, and in whose name."""
    choices = report["choices"] or {}
    author = choices["author"] if choices.get("author") is not None else _maker(conn, report, user)
    return {**report_layout.laid_out(shown, choices, draft=draft), "author": author or None}


def check_can_draft(about: str) -> None:
    """404 unless ``about`` is a report that is a draft, or a box of one."""
    report_id, _, box = about.partition("/")
    with ServerRuntime().read_cursor() as conn:
        report = report_or_404(conn, report_id)
    if report["state"] != store.DRAFT or box not in ("", SUMMARY, *report["answers"]):
        raise HTTPException(404, "Report not found")


def _schedule(conn, schedule: dict) -> dict:
    return {**{k: schedule[k] for k in ("id", "title", "period_kind", "day", "hour")},
            "next_run_at": meeting_schedule.next_run(get_project_dir(), get_config(), schedule),
            "scheduler_runs": meeting_schedule.scheduler_runs(conn)}


# ---------------------------------------------------------------------------
# Reports
# ---------------------------------------------------------------------------


@router.get("/api/simple/reports")
def list_reports(request: Request, conn: DbConnReadOnly) -> dict:
    require_enabled()
    user = _require_permission(request, "read")

    edit = has_all(user, "write")
    return {
        "reports": [_card(r) for r in store.list_reports(conn) if edit or r["prepared_at"]],
        "schedules": [_schedule(conn, s) for s in store.list_schedules(conn)] if edit else [],
        "has_answers": bool(answers.list_answers(get_project_dir())),
        "can": {"edit": edit, "schedule": has_all(user, "write", "execute"), "describe": _can_describe(conn, user)},
    }


def _can_describe(conn, user: dict) -> bool:
    """Whether ``user`` can have a report suggested from a sentence: the right to build, a model, and data."""
    from havn.engine.wizard.config import provider_for

    if not has_all(user, "write", "execute"):
        return False
    try:
        provider_for("builder", get_config())
    except (AIConfigError, ValueError):
        return False
    return bool(warehouse.source_columns(conn))


@router.get("/api/simple/reports/new")
def new_report_choices(request: Request, conn: DbConnReadOnly, board: str | None = None, period: str | None = None) -> dict:
    """What the form for a new report starts from: the usual, or the dashboard ``board`` as it stood on the screen."""
    user = _editor(request)

    today = meeting.workspace_today(get_config())
    locale = locale_of(request)
    offered = meeting.offered_answers(get_project_dir(), locale, conn)
    title, chosen = _title("", locale), periods.last_closed("month", today)
    if board:
        got = report_tiles.of_dashboard(dashboard_or_404(conn, board, user), today, period)
        title, chosen = got["title"][:TITLE_MAX], got["period"] or chosen
        known = {a["slug"]: a for a in offered}
        first = [{**known.pop(x["slug"], {"slug": x["slug"], "kind": "tile", "split": False, "failed": False}), "selected": True,
                  **({"title": x["title"]} if x["title"] else {}), **({"named": True} if x["title"] and x["slug"] in known else {})}
                 for x in got["answers"] if x["slug"] in known or report_tiles.is_tile(x["slug"])]
        for x in first:
            x.setdefault("title", got["title"])
        offered = [*first[: meeting.MAX_ANSWERS], *({**a, "selected": False} for a in known.values())]
    choices = [p.to_dict() for p in periods.period_choices(today)]
    return {
        "title": title,
        "company": company_name(),
        "period": chosen.id,
        "periods": choices if chosen.id in {p["id"] for p in choices} else [chosen.to_dict(), *choices],
        "answers": offered,
        "author": _full_name(user),
        "can_describe": _can_describe(conn, user),
        "boards": _boards(conn, user),
    }


def _boards(conn, user: dict) -> list[dict]:
    """The dashboards with something on them a report can start from."""
    return [{"id": d["id"], "title": d["name"]} for d in list_dashboards(conn)
            if may_open_dashboard(d, user) and any(runs_query(w) for w in d["widgets"])]


@router.post("/api/simple/reports")
def create_report(body: NewReport, request: Request, conn: DbConn) -> dict:
    user = _editor(request)

    p = _closed_period(body.period)
    made = store.create_report(
        conn, title=_title(body.title, locale_of(request)), company=" ".join(body.company.split()) or company_name(),
        period_kind=p.kind, period_start=p.start, period_end=p.end, answers=_known(body.answers, conn, user),
        created_by=str(user.get("username") or "local"), choices=_without_none(body.choices.changed()) if body.choices else None)
    return {"id": made["id"]}


def _without_none(value: Any) -> Any:
    return {k: _without_none(v) for k, v in value.items() if v is not None} if isinstance(value, dict) else value


@router.get("/api/simple/reports/{report_id}")
def get_report(report_id: str, request: Request, conn: DbConnReadOnly, version: int | None = None) -> dict:
    require_enabled()
    user = _require_permission(request, "read")

    page = _shown(conn, report_or_404(conn, report_id), user, locale_of(request), version)
    last_opened.note(get_project_dir(), user, "report", report_id)
    return page


@router.get("/api/simple/reports/{report_id}/excel")
def report_as_excel(report_id: str, request: Request, conn: DbConnReadOnly, version: int | None = None) -> Response:
    """The report as it is on the page, one sheet for each part of it."""
    require_enabled()
    user = _require_permission(request, "read")
    return as_excel(_shown(conn, report_or_404(conn, report_id), user, locale_of(request), version))


def as_excel(shown: dict) -> Response:
    return Response(report_file.workbook(shown), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": attachment_header(report_file.file_name(shown)),
                             "Cache-Control": "no-store"})


@router.patch("/api/simple/reports/{report_id}")
def change_report(report_id: str, body: ReportChange, request: Request, conn: DbConn) -> dict:
    """Change a draft. ``comments`` holds the ones that changed; the others stay."""
    user = _editor(request)

    report = report_or_404(conn, report_id)
    changes: dict[str, Any] = {}
    if body.title is not None:
        changes["title"] = _title(body.title, locale_of(request))
    if body.company is not None:
        changes["company"] = " ".join(body.company.split()) or company_name()
    if body.period is not None:
        p = _closed_period(body.period)
        changes.update(period_kind=p.kind, period_start=p.start, period_end=p.end)
    if body.answers is not None:
        # One that has been deleted since may stay; the report says that it is gone.
        added = [s for s in body.answers if s not in report["answers"]]
        _known(added, conn, user)
        changes["answers"] = list(dict.fromkeys(body.answers))
    if body.summary is not None:
        changes["summary"] = _words(body.summary)
    comments = {slug: _words(text) for slug, text in (body.comments or {}).items()}
    if unknown := sorted(set(comments) - set(changes.get("answers") or report["answers"])):
        raise HTTPException(400, f"Not in this report: {', '.join(unknown)}")
    if any(len(text) > COMMENT_MAX for text in comments.values()):
        raise HTTPException(400, f"A comment can be at most {COMMENT_MAX} characters")
    choices = body.choices.changed() if body.choices else {}
    if unknown := sorted(set(choices.get("sections") or {}) - set(changes.get("answers") or report["answers"])):
        raise HTTPException(400, f"Not in this report: {', '.join(unknown)}")

    def stored() -> dict:
        now = report_or_404(conn, report_id)
        return {**{k: now[k] for k in ("title", "company", "summary", "answers")},
                "period": meeting.report_period(now).to_dict()["id"],
                **{f"comment:{s}": c for s, c in (now.get("comments") or {}).items()}, **{f"comment:{s}": "" for s in comments if s not in (now.get("comments") or {})}}

    new = {**{k: changes[k] for k in ("title", "company", "summary", "answers") if k in changes}, **({"period": body.period} if body.period else {}),
           **{f"comment:{s}": c for s, c in comments.items()}}
    with clash.saving(f"report/{report_id}", str(user.get("display_name") or user.get("username") or "local"), body.was, stored, new):
        if not store.update_draft(conn, report_id, comments=comments or None, choices=choices or None, **changes):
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

    report = report_or_404(conn, report_id)
    if report["state"] != store.DRAFT:
        raise HTTPException(409, "The report has already been prepared")
    locale = locale_of(request)
    if failed := not_loaded.sources(conn, get_project_dir(), report, locale):
        names = ", ".join(s["label"] for s in failed)
        raise HTTPException(409, f"{names} was not loaded the last time")
    shown = meeting.content(conn, get_project_dir(), report, metrics_here(), user, locale)
    if meeting.digest(shown) != body.digest:
        raise HTTPException(409, "The figures have changed since you opened the report")
    shown = _laid_out(conn, shown, report, user, draft=False)
    if report["drafts"]:
        store.change_drafts(conn, report_id, meeting_text.only_taken_over)
    shown = meeting_text.to_freeze(conn, get_project_dir(), shown, report["drafts"], metrics_here(), user)
    made_of = behind_then.of_report(conn, get_project_dir(), report, shown["sections"], metrics_here(), user)
    if not store.freeze(conn, report_id, shown, str(user.get("username") or "local")):
        raise HTTPException(409, "The report has already been prepared")
    store.keep_vouchers(conn, report_id, made_of)
    _audit(conn, request, user, "meeting_report_prepare", report_id, meeting.report_period(report).id)
    return _shown(conn, report_or_404(conn, report_id), user, locale)


@router.post("/api/simple/reports/{report_id}/reopen")
def reopen_report(report_id: str, request: Request, conn: DbConn) -> dict:
    user = _editor(request)

    report_or_404(conn, report_id)
    store.reopen(conn, report_id)
    return _shown(conn, report_or_404(conn, report_id), user, locale_of(request))


@router.post("/api/simple/reports/{report_id}/restore")
def restore_report(report_id: str, request: Request, conn: DbConn) -> dict:
    """Leave a reopened report as it was when it was last prepared."""
    user = _editor(request)

    report = report_or_404(conn, report_id)
    if report["content"] is None:
        raise HTTPException(409, "The report has never been prepared")
    store.restore(conn, report)
    return _shown(conn, report_or_404(conn, report_id), user, locale_of(request))


@router.delete("/api/simple/reports/{report_id}")
def delete_report(report_id: str, request: Request, conn: DbConn) -> dict:
    """Delete the report and its links."""
    user = _editor(request)

    report_or_404(conn, report_id)
    store.delete_report(conn, report_id)
    _audit(conn, request, user, "meeting_report_delete", report_id)
    return {"deleted": report_id}


# ---------------------------------------------------------------------------
# Schedules
# ---------------------------------------------------------------------------


@router.post("/api/simple/reports/{report_id}/schedule")
def schedule_report(report_id: str, body: NewSchedule, request: Request, conn: DbConn) -> dict:
    """Draft a report like this one after each period of its kind."""
    require_enabled()
    user = _require_permission(request, "write")
    _require_permission(request, "execute")

    report = report_or_404(conn, report_id)
    if report["schedule_id"] and store.get_schedule(conn, report["schedule_id"]):
        raise HTTPException(409, "The report already has a schedule")
    try:
        made = meeting_schedule.create(
            conn, get_project_dir(), get_config(), title=report["title"], company=report["company"],
            period_kind=report["period_kind"], chosen=report["answers"], day=body.day, hour=body.hour,
            user=str(user.get("username") or "local"), locale=locale_of(request))
    except ValueError as e:
        raise HTTPException(400, str(e))
    store.set_schedule(conn, report_id, made["id"])
    return _schedule(conn, made)


@router.delete("/api/simple/report-schedules/{schedule_id}")
def delete_schedule(schedule_id: str, request: Request, conn: DbConn) -> dict:
    _editor(request)

    schedule = store.get_schedule(conn, schedule_id)
    if schedule is None:
        raise HTTPException(404, "Schedule not found")
    meeting_schedule.delete(conn, get_project_dir(), schedule)
    return {"deleted": schedule_id}
