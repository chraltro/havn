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

from havn.server.deps import DbConn, DbConnReadOnly, _get_config, _get_project_dir
from havn.server.deps import _require_simple_permission as _require_permission
from havn.server.routes.simple import _has, _locale, _metrics, _require_enabled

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


class NewLink(BaseModel):
    days: int = 30
    #: Show the names a language model may not see.
    names: bool = False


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


def _known(slugs: list[str], conn, user: dict) -> list[str]:
    """``slugs`` without repeats; 400 when one is no saved answer and nothing on a dashboard ``user`` may open."""
    from havn.engine.wizard import answers, meeting, report_tiles

    chosen = list(dict.fromkeys(slugs))
    have = {a["slug"] for a in answers.list_answers(_get_project_dir())}
    have |= {s for s in chosen if report_tiles.is_tile(s) and report_tiles.may_use(conn, s, user)}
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


def _full_name(user: dict) -> str:
    """The name to put under a report, or nothing where only a user name is known."""
    username, name = str(user.get("username") or "local"), str(user.get("display_name") or "").strip()
    return "" if username == "local" or name == username else name[:TITLE_MAX]


def _maker(conn, report: dict, user: dict) -> str:
    """The name of who made the report, whoever reads it. ``user`` where that person is no longer here."""
    from havn.engine.database import meta_column_exists

    made_by = report.get("created_by")
    if made_by == user.get("username") or not meta_column_exists(conn, "users", "display_name"):
        return _full_name(user)
    found = conn.execute("SELECT display_name FROM _havn.users WHERE username = ?", [made_by]).fetchone()
    return _full_name({"username": made_by, "display_name": found[0]} if found else user)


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


def _shown(conn, report: dict, user: dict, locale: str, version: int | None = None) -> dict:
    """The report as ``user`` gets it: frozen when it is ready, else read now. ``version`` is one it was prepared in."""
    from havn.engine import locked_months
    from havn.engine import meeting_store as store
    from havn.engine.dashboards.windows import workspace_today
    from havn.engine.wizard import meeting, meeting_text, report_layout

    project_dir = _get_project_dir()
    can_edit = _has(user, "write")
    versions = store.list_versions(conn, report["id"])
    if version is not None:
        old = store.get_version(conn, report["id"], version)
        if old is None:
            raise HTTPException(404, "Report not found")
        report = {**report, **old, "state": store.READY}
    draft, metrics = report["state"] == store.DRAFT and can_edit, _metrics()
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
        "open_month": locked_months.still_open(conn, shown["period"], workspace_today(_get_config())) if draft else None,
        "newer_data": bool(not draft and version is None and _moved_since(conn, report)),
        "schedule": _schedule(conn, schedule) if schedule and can_edit else None,
        "links": store.list_links(conn, report["id"]) if can_edit else [],
        "sharing": _sharing(),
        "can": {"edit": can_edit, "schedule": _has(user, "write", "execute"),
                "draft": draft and meeting_text.available(_get_config())},
    }


def _moved_since(conn, report: dict) -> bool:
    """:func:`meeting.moved_since`, worked out once for as long as nothing it is read from changes."""
    from havn.engine.dashboards import remembered
    from havn.engine.dashboards.windows import workspace_today
    from havn.engine.governed_query import QueryIdentity
    from havn.engine.wizard import meeting

    try:
        key = remembered.key_for(conn, _get_project_dir(), QueryIdentity.from_user({"username": report["prepared_by"], "role": "viewer"}, source="simple view"),
                                 "report moved", report["id"], report["prepared_at"], workspace_today(_get_config())) if remembered.enabled() else None
        return remembered.remembered(key, lambda: meeting.moved_since(conn, _get_project_dir(), report, _metrics()))
    except Exception:  # noqa: BLE001 - the report itself is what the page is for
        logger.warning("A report could not be compared with the numbers of now", exc_info=True)
        return False


def _answer(slug: str) -> dict | None:
    from havn.engine.wizard import answers

    try:
        return answers.load_answer(_get_project_dir(), slug)
    except (KeyError, ValueError):
        return None


def _opens(section: dict, report: dict, metrics: dict) -> dict | None:
    from havn.engine.wizard import meeting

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
    _require_enabled()
    user = _require_permission(request, "read")
    from havn.engine.wizard import as_it_stood, meeting
    from havn.server.routes.simple import _as_asked, drill_payload

    report, project_dir = _report_or_404(conn, report_id), _get_project_dir()
    answer = _answer(slug) if slug in report["answers"] else None
    if answer is None:
        raise HTTPException(404, "Not in this report")
    p = meeting.report_period(report)
    if of_the_period := meeting.over_the_period(answer, _metrics(), p, _locale(request)):
        return drill_payload(conn, of_the_period, _as_asked(request, user, slug), request)
    with as_it_stood.on(project_dir, None if answer["spec"].get("grain") else meeting.stands_then(conn, project_dir, answer, p)):
        return drill_payload(conn, answer, _as_asked(request, user, slug), request)


def _laid_out(conn, shown: dict, report: dict, user: dict, *, draft: bool) -> dict:
    """What of the figures the report shows, and in whose name."""
    from havn.engine.wizard import report_layout

    choices = report["choices"] or {}
    author = choices["author"] if choices.get("author") is not None else _maker(conn, report, user)
    return {**report_layout.laid_out(shown, choices, draft=draft), "author": author or None}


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
def new_report_choices(request: Request, conn: DbConnReadOnly, board: str | None = None, period: str | None = None) -> dict:
    """What the form for a new report starts from: the usual, or the dashboard ``board`` as it stood on the screen."""
    user = _editor(request)
    from havn.engine.wizard import meeting, periods, report_tiles

    today = meeting.workspace_today(_get_config())
    locale = _locale(request)
    offered = meeting.offered_answers(_get_project_dir(), locale, conn)
    title, chosen = _title("", locale), periods.last_closed("month", today)
    if board:
        from havn.server.routes.simple_dashboards import _dashboard

        got = report_tiles.of_dashboard(_dashboard(conn, board, user), today, period)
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
        "company": _company(),
        "period": chosen.id,
        "periods": choices if chosen.id in {p["id"] for p in choices} else [chosen.to_dict(), *choices],
        "answers": offered,
        "author": _full_name(user),
        "can_describe": _can_describe(conn, user),
        "boards": _boards(conn, user),
    }


def _boards(conn, user: dict) -> list[dict]:
    """The dashboards with something on them a report can start from."""
    from havn.engine.dashboards.queries import runs_query
    from havn.engine.dashboards.store import list_dashboards
    from havn.engine.wizard.access import may_open_dashboard

    return [{"id": d["id"], "title": d["name"]} for d in list_dashboards(conn)
            if may_open_dashboard(d, user) and any(runs_query(w) for w in d["widgets"])]


@router.post("/api/simple/reports")
def create_report(body: NewReport, request: Request, conn: DbConn) -> dict:
    user = _editor(request)
    from havn.engine import meeting_store as store

    p = _closed_period(body.period)
    made = store.create_report(
        conn, title=_title(body.title, _locale(request)), company=" ".join(body.company.split()) or _company(),
        period_kind=p.kind, period_start=p.start, period_end=p.end, answers=_known(body.answers, conn, user),
        created_by=str(user.get("username") or "local"), choices=_without_none(body.choices.changed()) if body.choices else None)
    return {"id": made["id"]}


def _without_none(value: Any) -> Any:
    return {k: _without_none(v) for k, v in value.items() if v is not None} if isinstance(value, dict) else value


@router.get("/api/simple/reports/{report_id}")
def get_report(report_id: str, request: Request, conn: DbConnReadOnly, version: int | None = None) -> dict:
    _require_enabled()
    user = _require_permission(request, "read")
    from havn.engine.wizard import opened

    page = _shown(conn, _report_or_404(conn, report_id), user, _locale(request), version)
    opened.note(_get_project_dir(), user, "report", report_id)
    return page


@router.get("/api/simple/reports/{report_id}/excel")
def report_as_excel(report_id: str, request: Request, conn: DbConnReadOnly, version: int | None = None) -> Response:
    """The report as it is on the page, one sheet for each part of it."""
    _require_enabled()
    user = _require_permission(request, "read")
    return _excel(_shown(conn, _report_or_404(conn, report_id), user, _locale(request), version))


def _excel(shown: dict) -> Response:
    from havn.engine.wizard import report_file
    from havn.server.routes.reports import _attachment

    return Response(report_file.workbook(shown), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": _attachment(report_file.file_name(shown)), "Cache-Control": "no-store"})


@router.patch("/api/simple/reports/{report_id}")
def change_report(report_id: str, body: ReportChange, request: Request, conn: DbConn) -> dict:
    """Change a draft. ``comments`` holds the ones that changed; the others stay."""
    user = _editor(request)
    from havn.engine import clash
    from havn.engine import meeting_store as store
    from havn.engine.wizard import meeting, meeting_text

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
        now = _report_or_404(conn, report_id)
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
    from havn.engine import meeting_store as store
    from havn.engine.wizard import meeting, meeting_text

    report = _report_or_404(conn, report_id)
    if report["state"] != store.DRAFT:
        raise HTTPException(409, "The report has already been prepared")
    locale = _locale(request)
    shown = meeting.content(conn, _get_project_dir(), report, _metrics(), user, locale)
    if meeting.digest(shown) != body.digest:
        raise HTTPException(409, "The figures have changed since you opened the report")
    shown = _laid_out(conn, shown, report, user, draft=False)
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
    return make_report_link(report_id, body.days, body.names, request, conn, _editor(request))


def check_days(days: int) -> None:
    """Refuse a link where links are off, or for longer than they may last."""
    sharing = _sharing()
    if not sharing["enabled"]:
        raise HTTPException(403, "Public links are disabled for this project (sharing.public_links)")
    if days not in sharing["days"]:
        raise HTTPException(400, f"A link lasts {', '.join(map(str, sharing['days']))} days")


def report_to_share(conn, report_id: str, user: dict) -> dict:
    """The report, when it is prepared and ``user`` may see all of it."""
    from havn.engine.wizard import meeting

    report = _report_or_404(conn, report_id)
    if report["content"] is None:
        raise HTTPException(409, "Prepare the report before you share it")
    if meeting.withheld(conn, _get_project_dir(), report, user):
        raise HTTPException(403, "The report holds figures you do not have access to, so you cannot share it")
    return report


def make_report_link(report_id: str, days: int, names: bool, request: Request, conn, user: dict, sent_to: str | None = None) -> dict:
    from havn.engine import meeting_store as store

    _report_or_404(conn, report_id)
    check_days(days)
    report_to_share(conn, report_id, user)
    link, key = store.create_link(conn, report_id, days=days, created_by=str(user.get("username") or "local"), names=names, sent_to=sent_to)
    _audit(conn, request, user, "meeting_report_share", report_id,
           f"link={link['id']} names={'shown' if names else 'hidden'} expires={link['expires_at']}")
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
    """What a link shows: a report, an answer or a dashboard. Needs no login and does not look at one."""
    _require_enabled()
    return _open_shared(key, request, response, conn)


@router.get("/api/simple/shared/{key}/excel")
def shared_report_as_excel(key: str, request: Request, response: Response, conn: DbConnReadOnly) -> Response:
    """The report a link shows, as the same reader sees it, in Excel. Needs no login and does not look at one."""
    _require_enabled()
    page = _open_shared(key, request, response, conn)
    if page["kind"] != "report":
        raise HTTPException(404, "Link not found", headers=dict(response.headers))
    return _excel(page)


def _taken_back(conn, link: dict | None) -> dict | None:
    """What the reader of a link somebody took back is told: by whom, with a person's name only where the link showed names."""
    from havn.engine.auth import list_users

    if not link:
        return None
    by = None
    if link.get("names"):
        by = next((str(u["display_name"] or "").strip() for u in list_users(conn) if u["username"] == link["revoked_by"]), None)
    return {"said": "This link has been revoked", "by": by or _company()}


def _open_shared(key: str, request: Request, response: Response, conn) -> dict:
    from havn.engine import logo, looks
    from havn.engine import meeting_store as store
    from havn.engine.sharing import ShareError, check_rate_limit, record_view, resolve_share
    from havn.server.routes import simple_links
    from havn.server.routes.sharing import _no_store, _sharing_config, _write_cursor

    _no_store(response)
    headers = dict(response.headers)
    client = request.client.host if request.client else "unknown"
    if not _sharing_config().public_links:
        raise HTTPException(403, "Public links are disabled for this project", headers=headers)
    link = report = share = refused = None
    try:
        link, report = store.open_link(conn, key)
    except store.LinkError as e:
        refused = HTTPException(e.status_code, _taken_back(conn, e.link) or str(e), headers=headers)
        if e.status_code == 404:
            try:
                share = resolve_share(conn, key)
                link, refused = share.share, None
            except ShareError as err:
                refused = HTTPException(err.status_code, _taken_back(conn, err.share) or str(err), headers=headers)
    # Keys that open nothing share one budget per client, so trying them is slow.
    if not check_rate_limit(link["id"] if link else "meeting-report", client):
        raise HTTPException(429, "Too many requests. Try again in a minute.", headers=headers)
    if refused:
        raise refused
    # The sender's own look says nothing of whether it has been read.
    cur = None if request.query_params.get("own") else _write_cursor()
    try:
        if cur:
            (record_view if share else store.record_view)(cur, link["id"])
    except Exception:  # noqa: BLE001 - a counter must not stop a reader
        logger.debug("Failed to record a report view", exc_info=True)
    finally:
        if cur:
            cur.close()
    if share:
        try:
            return simple_links.open_share(conn, share, _locale(request))
        except (ShareError, HTTPException) as e:
            raise HTTPException(e.status_code, "Link not found" if e.status_code == 404 else "The page could not be shown",
                                headers=headers)
    page, hidden = simple_links._report_copy(conn, report, link["names"])
    return {"kind": "report", **page, "logo": logo.load(_get_project_dir()), "look": looks.company(_get_project_dir()), "starred": bool(hidden), "expires_at": link["expires_at"], "newer_data": _moved_since(conn, report)}
