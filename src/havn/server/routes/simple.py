"""The simple view's API: the first page, answers, drill, visibility and usage.

The simple front end calls only ``/api/simple/``, ``/api/wizard/`` and the
auth routes. Answer rows and drill rows are read as the calling user through
the governed read path, so masking and row policies apply here exactly as
they do to ``/api/query``. Slugs, source names and drill parameter names are
checked against what exists before any SQL runs, and drill values are bound
as parameters.
"""

from __future__ import annotations

import logging
import re
from datetime import date, datetime, timezone
from functools import partial
from typing import Any, Iterable, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from havn.server.deps import (
    DbConn,
    DbConnReadOnly,
    _counts_withheld,
    _get_config,
    _get_project_dir,
    invalidate_config_cache,
)
from havn.server.deps import _require_simple_permission as _require_permission

logger = logging.getLogger("havn.server.simple")
router = APIRouter()

PREVIEW_ROWS = 5
#: The first rows a saved answer without a time in it shows as bars on the first page.
TILE_BARS = 3
#: Periods a card has room for: a year, and the month it is held against.
TILE_PERIODS = 13
#: How many ready questions stand under the field on the first page.
READY_QUESTIONS = 4
MAX_TITLE = 120


def _wizard_config():
    from havn.engine.wizard.config import load_wizard_config

    return load_wizard_config(_get_config())


def _require_enabled() -> None:
    if not _wizard_config().enabled:
        raise HTTPException(404, "Not found")


def _locale(request: Request) -> str:
    asked = request.query_params.get("locale")
    return asked if asked in ("nb", "en") else _wizard_config().locale


def _json(value: Any) -> Any:
    from havn.engine.wizard.flows.new_question import _json_value

    return _json_value(value)


def _called(user: dict) -> str:
    """The name a person goes by on the pages of others."""
    return str(user.get("display_name") or user.get("username") or "local").strip()


def _stamp(value: Any) -> str | None:
    """A run or build time with its offset. The warehouse stores these in the
    server's local time without one, and a browser would read that as its own."""
    if isinstance(value, datetime):
        return (value.astimezone() if value.tzinfo is None else value).isoformat(timespec="seconds")
    return _json(value)


def _table(got: dict, a: dict, locale: str, adds: Iterable[str] = (), words: dict[str, str] | None = None, units: dict[str, str] | None = None) -> dict:
    from havn.engine.wizard import money
    from havn.engine.wizard.flows.new_question import table_payload
    from havn.engine.wizard.plan import column_labels

    return table_payload(got, {**(words or {}), **column_labels(a, locale)}, a.get("numbered"), locale, adds,
                         {**(units or {}), **money.columns(a, _metrics(), locale, _get_project_dir())})


def _read(conn, sql: str, user: dict, locale: str, **kw) -> dict:
    """``answers.read_rows`` with the masked columns named, and a governance
    refusal answered as 403 in plain words."""
    from havn.engine.wizard.copy import t
    from havn.engine.masking_rewriter import MaskedColumnAccessError
    from havn.engine.wizard import answers

    try:
        got = answers.read_rows(conn, sql, user, **kw)
    except MaskedColumnAccessError as e:
        logger.info("Not shown on the simple view: %s", e)
        raise HTTPException(403, t("refused.hidden", locale))
    got["masked"] = answers.masked_columns(conn, _get_project_dir(), sql, got["columns"], user, got["rows"])
    return got


def _small(headline: dict | None) -> tuple[dict | None, list[list]]:
    """``headline`` with no more in it than a card on the first page draws, and the card's bars as [name, number]."""
    from havn.engine.dashboards.forms import few

    if not headline:
        return headline, []
    periods, drawn, bars = headline["periods"], headline.get("picture"), []
    # Newest first, and as far back as the month the figure is about and the one before it.
    own = next((i for i, p in enumerate(periods) if p[0] == headline["period"]), 0)
    room = max(TILE_PERIODS, own + 2)
    if drawn:
        drawn = {k: v for k, v in drawn.items() if k not in ("left", "all", "beside")}
    if drawn and drawn["grain"]:
        drawn = {**drawn, "rows": drawn["rows"][-room:]}
    elif drawn and drawn["form"] == "bars":
        # One bar alone has nothing to be held against.
        rows = few(drawn["rows"], TILE_BARS, drawn["order"], drawn.get("ends")) if len(drawn["rows"]) > 1 else []
        both = [len(rows) - len(rows) // 2, len(rows) // 2] if drawn.get("ends") and len(rows) < len(drawn["rows"]) else drawn.get("ends")
        bars = [[None if r[0] is None else str(r[0]), r[1]] for r in rows]
        drawn = {**drawn, "rows": rows, "shown": len(rows), "ends": both}
    return {**headline, "periods": periods[:room], "picture": drawn}, bars


def _headline(conn, a: dict, metrics: dict, user: dict, got: dict, locale: str) -> dict | None:
    """The answer's figure, or None when this user may not read it on its own."""
    from havn.engine.wizard import answers, money
    from havn.engine.wizard.flows.new_question import headline_payload
    from havn.engine.wizard.plan import column_labels

    try:
        return headline_payload(
            answers.headline(conn, a, metrics, user, got, locale, project_dir=_get_project_dir()),
            money.first(a, metrics, locale, _get_project_dir()), locale, column_labels(a, locale))
    except Exception:  # noqa: BLE001 - the rows still show; the reason is logged for the engineer
        logger.warning("No headline for answer %s", a.get("slug"), exc_info=True)
        return None


def _over(conn, a: dict, metrics: dict, user: dict, locale: str, time: str | None = None) -> dict:
    """``a`` over the stretch of time it is shown for: its own, or the one the reader has picked."""
    from havn.engine.dashboards.windows import workspace_today
    from havn.engine.wizard import within

    if time and time not in (*within.CHOICES, *within.WINDOWS):
        raise HTTPException(400, "Not a time")
    return within.put_on(conn, a, metrics, user, locale, today=workspace_today(_get_config()), chosen=time)


def _answer_or_404(slug: str) -> dict:
    from havn.engine.wizard import answers

    if not answers.valid_slug(slug):
        raise HTTPException(404, "Answer not found")
    try:
        return answers.load_answer(_get_project_dir(), slug)
    except KeyError:
        raise HTTPException(404, "Answer not found")


def _metrics() -> dict:
    from havn.engine.semantic import load_metrics

    metrics, _ = load_metrics(_get_project_dir())
    return metrics


def _sources(conn) -> Any:
    from havn.engine.wizard.parts import sources_now

    return sources_now(conn, _get_project_dir(), _get_config())


def _links_on() -> bool:
    from havn.server.routes.sharing import _sharing_config

    return _sharing_config().public_links


def _has(user: dict, *permissions: str) -> bool:
    from havn.engine.auth import has_permission

    return all(has_permission(user.get("role", ""), p) for p in permissions)


def _last_built(conn, models: list[str]) -> Any:
    from havn.engine.wizard import warehouse

    stamps = [s for s in (warehouse.last_built(conn, m) for m in models) if s is not None]
    return max(stamps) if stamps else None


def _last_sync(conn, script: str) -> tuple[Any, Any, str | None]:
    from havn.engine.wizard import warehouse

    return warehouse.last_sync(conn, script)


# ---------------------------------------------------------------------------
# Config and the first page
# ---------------------------------------------------------------------------


@router.get("/api/simple/config")
def simple_config() -> dict:
    return _wizard_config().public()


@router.get("/api/simple/home")
def simple_home(request: Request, conn: DbConnReadOnly, quick: bool = False) -> dict:
    """The front page. With ``quick`` the answers come without their numbers, marked ``pending``, when those have to be worked out."""
    _require_enabled()
    user = _require_permission(request, "read")
    from havn.engine.dashboards import remembered
    from havn.engine.auth import GIVEN_PASSWORD
    from havn.engine.dashboards.windows import workspace_today
    from havn.engine.governance.catalog import pinned
    from havn.engine.governed_query import QueryIdentity
    from havn.engine.wizard import answers, asked, front, recent, sessions
    from havn.engine.no_python import is_no_python
    from havn.engine.wizard.access import may_connect
    from havn.engine.wizard.config import model_name
    from havn.server.routes.bi import reachable
    from havn.server.routes.simple_reports import drafts_to_review

    project_dir = _get_project_dir()
    locale = _locale(request)
    about = _telling(conn, project_dir)
    with pinned():
        key = remembered.key_for(conn, project_dir, QueryIdentity.from_user(user, source="simple view"), "home", locale,
                                 workspace_today(_get_config())) if remembered.enabled() else None
        kept = remembered.get(key)
        if kept is None:
            kept = _home(conn, user, locale, numbers=not quick)
            if not kept.get("pending"):
                remembered.put(key, kept)
        there = front.answers_of(project_dir, user)
        return {
            "workspace": {"name": getattr(_get_config(), "name", None) or project_dir.name},
            "can_connect": may_connect(user),
            # Files of one's own; the flow says the rest when it is opened. What brings a file or a source in is a script.
            "can_upload": _has(user, "write", "execute"),
            "asked": [{k: r.get(k) for k in ("id", "at", "name", "what", "share")} for r in asked.waiting(project_dir)] if may_connect(user) else [],
            "can_ask": _has(user, "write", "execute"),
            "can_load": _has(user, "execute") and not is_no_python(user),
            "can_mail": _has(user, "write") and _mails(user),
            # Who gets the question, for the line at somebody's first one.
            "claude": model_name(_get_config()) == "Claude",
            **kept,
            "answers": [{**a, "front": there.get(a["slug"])} for a in kept["answers"]],
            "made": _made(conn, user),
            "sources": _with_times(conn, kept["sources"]),
            "first_number": _first_number(conn, user, first=not kept["answers"], locale=locale),
            "late": _late(conn, _has(user, "execute") and not is_no_python(user)),
            "ready": _ready_questions(conn, locale) if _has(user, "write", "execute") else [],
            "open_sessions": [
                {"id": s.id, "kind": s.kind, "state": s.state, "updated_at": s.updated_at, **about(s)}
                for s in sessions.list_open(project_dir, str(user.get("username"))) if s.kind not in ("explain_answer", "ask_about", "draft_report")
            ] if not user.get("viewed_by") else [],
            "recent": recent.asked(project_dir, str(user.get("username")), locale, about) if not user.get("viewed_by") else [],
            "review": drafts_to_review(conn, user),
            **({"given_password": True} if (user.get("attributes") or {}).get(GIVEN_PASSWORD) else {}),
            # Whether Power BI and Tableau get in, or Excel alone.
            "bi": reachable(request),
            # For those who have done it before, the way there is beside the question.
            "by_hand": any(a.get("origin") == "by_hand" and not a.get("followed") and a.get("created_by") == user.get("username") for a in answers.list_answers(project_dir)),
        }


@router.get("/api/simple/menu")
def menu(request: Request, conn: DbConnReadOnly) -> dict:
    """What there is of each kind to look at, for the line at the top: it leads to nothing that is empty."""
    _require_enabled()
    return _made(conn, _require_permission(request, "read"))


def _made(conn, user: dict) -> dict:
    from havn.engine import meeting_store
    from havn.engine.dashboards import store
    from havn.engine.wizard import answers
    from havn.engine.wizard.access import may_open_dashboard

    edit = _has(user, "write")
    return {"answers": bool(answers.list_answers(_get_project_dir())),
            "dashboards": any(may_open_dashboard(d, user) for d in store.list_dashboards(conn)),
            "reports": any(edit or r["prepared_at"] for r in meeting_store.list_reports(conn)) or (edit and bool(meeting_store.list_schedules(conn)))}


def _with_times(conn, sources: list[dict]) -> list[dict]:
    """The sources with when each of them is loaded by itself."""
    from havn.engine.wizard import loading_times
    from havn.engine.wizard.meeting_schedule import scheduler_runs

    try:
        times = loading_times.of_sources(_get_project_dir())
        asleep = not scheduler_runs(conn)
    except Exception:  # noqa: BLE001 - the numbers are what the page is for
        logger.warning("When the sources are loaded could not be told", exc_info=True)
        return sources
    labels = {s["name"]: s["label"] for s in sources}
    return [{**s, "often": {**when, "asleep": asleep, "next": None if asleep else when["next"], "with": [labels[n] for n in when["with"] if n in labels]}} if (when := times.get(s["name"])) else s for s in sources]


def _late(conn, may_load: bool = False) -> dict | None:
    """That yesterday is not loaded yet, for the line about it. None when it is, or nothing here goes by the day.

    ``loading`` is whether it is on its way now, and ``starts`` whether the page may set it going: it loads by itself,
    and has not been tried today because somebody opened the page.
    """
    from havn.engine.dashboards.windows import workspace_today
    from havn.engine.wizard import loading_times, yesterday

    project_dir, today = _get_project_dir(), workspace_today(_get_config())
    try:
        if (found := yesterday.missing(conn, project_dir, today)) is None:
            return None
        return {**found, "loading": _loading_yesterday(), "starts": may_load and bool(loading_times.on_opening(project_dir, found["sources"], today.isoformat()))}
    except Exception:  # noqa: BLE001 - the numbers are what the page is for
        logger.warning("Whether yesterday is loaded could not be told", exc_info=True)
        return None


def _loading_yesterday() -> bool:
    """Whether one of the jobs that load the sales of a day runs now."""
    from havn.engine.wizard import yesterday

    if not (running := _running_jobs()):
        return False
    project_dir = _get_project_dir()
    return any(yesterday.loading(project_dir, str(entry.get("script") or "")) & set(running) for _, entry, _ in yesterday.sources_of(project_dir))


@router.get("/api/simple/yesterday")
def yesterday_state(request: Request) -> dict:
    """Whether yesterday is on its way, for the page that waits for it."""
    _require_enabled()
    _require_permission(request, "read")
    return {"loading": _loading_yesterday()}


@router.post("/api/simple/yesterday")
def load_yesterday(request: Request, conn: DbConnReadOnly) -> dict:
    """Load yesterday in the background, because somebody opened the front page before it was there. At most once a day for each source."""
    _require_enabled()
    user = _require_permission(request, "execute")
    from havn.engine.dashboards.windows import workspace_today
    from havn.engine.no_python import is_no_python
    from havn.engine.wizard import loading_times, yesterday

    project_dir, today = _get_project_dir(), workspace_today(_get_config())
    late = None if is_no_python(user) else yesterday.missing(conn, project_dir, today)
    if not late or not (names := loading_times.on_opening(project_dir, late["sources"], today.isoformat())):
        return {"loading": _loading_yesterday()}
    # One source that is down does not hold the others.
    _run_jobs(names, user, all_of_them=True)
    loading_times.was_opened(project_dir, late["sources"], today.isoformat())
    return {"loading": True}


def _first_number(conn, user: dict, first: bool, locale: str = "nb") -> dict | None:
    from havn.engine.dashboards.windows import workspace_today
    from havn.engine.wizard import first_number

    try:
        if not first_number.on_front(_get_project_dir(), first):
            return None
        if got := first_number.shown(conn, _get_project_dir(), user, workspace_today(_get_config()), locale):
            first_number.stands(_get_project_dir())
        return got
    except Exception:  # noqa: BLE001 - the page has a question field without it
        logger.warning("No first number for the front page", exc_info=True)
        return None


@router.post("/api/simple/first-number")
def follow_first_number(request: Request) -> dict:
    """Keep the number havn chose as an answer: the same amount from the same place, with its days or months."""
    _require_enabled()
    user = _require_permission(request, "write")
    from havn.engine.wizard import first_number, house
    from havn.engine.wizard.copy import COPY
    from havn.server.wizard_runtime import ServerRuntime

    with ServerRuntime().read_cursor() as conn:
        got = _first_number(conn, user, first=True) if conn is not None else None
    if got is None:
        raise HTTPException(404, "The number is not there any more")
    saved = _save_by_hand(ByHand(**first_number.following(got["from"])), user, _locale(request),
                          title=COPY[f"first.{got['from']}"], word=COPY["first.word"])
    # The answer stands there with the same number from now on.
    house.save(_get_project_dir(), {"first_number": False})
    return {"slug": saved}


@router.delete("/api/simple/first-number")
def take_away_first_number(request: Request) -> dict:
    """The number havn chose for the front page is not wanted."""
    _require_enabled()
    _require_permission(request, "write")
    from havn.engine.wizard import house

    house.save(_get_project_dir(), {"first_number": False})
    return {"status": "ok"}


@router.delete("/api/simple/asked/{ask_id}")
def take_away_asked(ask_id: str, request: Request) -> dict:
    """An administrator is done with what somebody asked for."""
    _require_enabled()
    _require_permission(request, "manage_secrets")
    from havn.engine.wizard import asked

    if not asked.take_away(_get_project_dir(), ask_id):
        raise HTTPException(404, "Not found")
    return {"status": "ok"}


@router.get("/api/simple/data-use")
def data_use(request: Request, conn: DbConnReadOnly) -> dict:
    """What a person needs to know about where the data is, who sees it and what the language model gets."""
    _require_enabled()
    _require_permission(request, "read")
    from contextlib import nullcontext
    from types import SimpleNamespace

    from havn.engine.wizard import asked
    from havn.engine.wizard.config import model_name

    config = _get_config()
    name = model_name(config)
    return {"model": name, "company": "Anthropic" if name == "Claude" else None, "results": _wizard_config().share_results,
            "administrators": asked.administrators(SimpleNamespace(read_cursor=lambda: nullcontext(conn)))}


def _telling(conn, project_dir):
    """What the front page says of an unfinished piece of work: ``{"about": words}``, or ``{"about": None, "private": True}``
    when it is about columns that are hidden there. The screen may be seen by others, and the work itself is a press away."""
    from havn.engine.wizard import hidden, plan

    try:
        away = hidden.columns(conn, project_dir)
        called = hidden.labels(project_dir, {(r, c) for r, cs in away.items() for c in cs})
    except Exception:  # noqa: BLE001 - then nothing is said about any of them
        logger.warning("The hidden columns could not be read for the front page", exc_info=True)
        return lambda session: {"about": None}

    def words(text) -> str:
        found = " ".join(re.findall(r"[^\W_]+", str(text or "").lower()))
        return f" {found} "

    def private(session) -> bool:
        goal = words(session.data.get("goal"))
        if any(words(name) in goal for name in called):
            return True
        files = (session.data.get("plan") or {}).get("files") or []
        return any(hidden.read_by(plan.sql_body(str(f.get("content") or "")), away)
                   for f in files if str(f.get("path")).endswith(".sql"))

    return lambda session: {"about": None, "private": True} if away and private(session) else {"about": _about(session)}


def _about(session) -> str | None:
    """The user's own words for what an unfinished piece of work is about, so two of a kind can be told apart."""
    from havn.engine.ai.gate import speaks_of_people

    words = " ".join(str(session.data.get("goal") or session.data.get("title") or "").split())
    # The front page is often open where others see it.
    if speaks_of_people(words):
        return None
    return (words if len(words) <= 80 else words[:79].rstrip() + "…") or None


def _home(conn, user: dict, locale: str, numbers: bool = True) -> dict:
    """The sources and the answers with their numbers: what stays the same until the data or the rules change."""
    from havn.engine.ingest_sources import project_sources
    from havn.engine.wizard import answers, library, small_groups, warehouse, yesterday
    from havn.engine.wizard.access import is_own_file
    from havn.engine.wizard.copy import pick
    from havn.engine.wizard.flows import load_source, spreadsheet
    from havn.engine.wizard.flows.new_source import company_text, source_label
    from havn.engine.wizard.plan import caveat

    project_dir = _get_project_dir()
    showcase = _wizard_config().showcase
    sources = []
    withheld = _counts_withheld(user, conn)
    for name, entry in sorted(project_sources(project_dir).items()):
        if entry.get("outside") and not any(warehouse.table_exists(conn, "landing", t) for t in entry["tables"]):
            continue  # a script that has loaded nothing is not a source yet
        rows: int | None = 0
        for table in entry.get("tables") or []:
            if withheld(f"landing.{table}"):
                rows = None  # a row policy filters what this reader sees of it
                break
            if warehouse.table_exists(conn, "landing", table):
                rows += warehouse.row_count(conn, "landing", table)
        script = str(entry.get("script") or "")
        _, ran, status = _last_sync(conn, script)
        failed = status and status != "success"
        sources.append({
            "name": name,
            "connector": entry.get("connector"),
            "outside": bool(entry.get("outside")),
            "label": source_label(name, entry, locale),
            "tables": list(entry.get("tables") or []),
            "rows": rows,
            "last_sync_at": _stamp(ran),
            "status": "failed" if failed else "ok" if status else "never",
            "problem": load_source.why(project_dir, name, entry, warehouse.last_error(conn, script), locale) if failed else None,
            "mine": is_own_file(entry, user),
            "replaceable": entry.get("connector") == spreadsheet.CONNECTOR,
            "has_login": load_source.has_login(entry),
            "has_tables": load_source.has_tables(entry),
            "test_server": bool(entry.get("test_server")) and not showcase,
            "sample": bool(getattr(library.source(entry.get("connector") or ""), "sample", False)) and not showcase,
            "company": company_text(entry.get("company"), locale),
        })

    metrics = _metrics()
    items = []
    for a in answers.list_answers(project_dir):
        item = {"slug": a["slug"], "title": pick(a.get("title"), locale), "updated_at": a.get("created_at"),
                "status": "ok", "preview": None, "headline": None, "caveat": caveat(a, locale), "checks": []}
        items.append(item)
        if not numbers:
            continue
        stored = answers.load_checks(project_dir, a["slug"])
        try:
            a = _over(conn, small_groups.guard(conn, project_dir, a, user), metrics, user, locale)
            item["time"] = (a.get("over") or {}).get("label")
            got = answers.read_answer(conn, a, metrics, user, locale, partial(_read, locale=locale))
            item["preview"] = {"columns": got["columns"],
                               "rows": [[_json(v) for v in r] for r in got["rows"][:PREVIEW_ROWS]]}
            item["headline"], item["bars"] = _small(_headline(conn, a, metrics, user, got, locale))
            item["chart"] = a.get("chart")
        except Exception:  # noqa: BLE001 - shown as a failed answer, logged for the engineer
            logger.warning("Answer %s does not run", a["slug"], exc_info=True)
            item["status"] = "failed"
        item["checks"] = answers.shown_checks(conn, project_dir, stored.get("checks") or [], a, user, locale)
        if item["status"] == "ok":
            models = list(a.get("models") or [])
            # Checks from before the last build are about another number. The page has them done again.
            stale = not stored.get("checked_at") or answers.built_at(conn, models) != stored.get("built_at")
            if stale:
                item["status"] = "stale"
            if not stale and any(c.get("status") == "fail" for c in item["checks"]):
                item["status"] = "failed"
            else:
                item["updated_at"] = _stamp(yesterday.loaded_at(conn, project_dir, a.get("sources") or []) or _last_built(conn, models)) or item["updated_at"]

    return {
        # Tables a script or an engineer made can be asked about without any source connected here.
        "has_data": bool(warehouse.columns_in(conn, ("landing", "bronze", "silver", "gold"))),
        "sources": sources,
        "answers": items,
        "pending": bool(items) and not numbers,
    }


def _name_taken(project_dir, plan: dict) -> bool:
    """Whether the plan writes a file that exists with other content, which its check would refuse."""
    from havn.engine.wizard.library import same_content

    files = [(project_dir / str(f["path"]), str(f.get("content") or "")) for f in plan.get("files") or []]
    return any(p.is_file() and not same_content(p.read_text(encoding="utf-8"), content) for p, content in files)


def _ready_questions(conn, locale: str) -> list[dict]:
    """Ready questions the data can answer and nobody has saved an answer to, the way a person asks them."""
    from havn.engine.wizard import answers, library, registry, warehouse
    from havn.engine.wizard.copy import pick

    project_dir = _get_project_dir()
    answered = {str(a.get("origin")) for a in answers.list_answers(project_dir)}
    columns = warehouse.source_columns(conn)
    out = []
    for pb in registry.all_playbooks(project_dir).values():
        if len(out) == READY_QUESTIONS:
            break
        if f"playbook:{pb.id}" in answered or not library.is_eligible(pb, columns) or _name_taken(project_dir, pb.plan):
            continue
        examples = pb.examples.get(locale) or pb.examples.get("en") or []
        out.append({"id": pb.id,
                    "text": next((e for e in examples if e.endswith("?")), None) or pick(pb.plan.get("title"), locale)})
    return out


# ---------------------------------------------------------------------------
# Answers
# ---------------------------------------------------------------------------


@router.get("/api/simple/answers/{slug}")
def get_answer(slug: str, request: Request, conn: DbConnReadOnly) -> dict:
    _require_enabled()
    user = _require_permission(request, "read")
    from havn.engine.wizard import front, opened

    a = _answer_or_404(slug)
    locale = _locale(request)
    user, time = _as_asked(request, user, slug), request.query_params.get("time")
    body = _page_of(conn, a, user, locale, time)
    body["refresh"]["running"] = _job_running(a)
    opened.note(_get_project_dir(), user, "answer", slug)
    return {**body, "front": slug in front.answers_of(_get_project_dir(), user)}


def _page_of(conn, a: dict, user: dict, locale: str, time: str | None = None) -> dict:
    """:func:`_answer_page`, from memory when nothing it is read from has changed."""
    from havn.engine.dashboards import remembered
    from havn.engine.dashboards.windows import workspace_today
    from havn.engine.governance.catalog import pinned
    from havn.engine.governed_query import QueryIdentity

    with pinned():
        key = remembered.key_for(conn, _get_project_dir(), QueryIdentity.from_user(user, source="simple view"), "answer", a["slug"],
                                 locale, workspace_today(_get_config()), *filter(None, [time])) if remembered.enabled() else None
        return remembered.remembered(key, lambda: _answer_page(conn, a, user, locale, time))


def _as_asked(request: Request, user: dict, slug: str) -> dict:
    """``user`` as they read this one page: an administrator who asks for it (``reveal``) sees the hidden values.

    Every reading is written in the audit log first. What cannot be written there is not shown.
    """
    from havn.engine.audit import log_audit
    from havn.engine.governance.viewer import unmasked
    from havn.engine.wizard.copy import t
    from havn.server.deps import _get_shared_conn

    if not request.query_params.get("reveal"):
        return user
    if not _has(user, "manage_users"):
        raise HTTPException(403, t("refused.reveal", _locale(request)))
    cursor = _get_shared_conn().cursor()
    try:
        log_audit(cursor, user=str(user.get("username") or "local"), action="hidden_values_shown", resource=f"answer:{slug}",
                  detail=request.url.path, ip_address=request.client.host if request.client else None)
    finally:
        cursor.close()
    return unmasked(user)


def _answer_page(conn, a: dict, user: dict, locale: str, time: str | None = None) -> dict:
    """The answer's page as it stays until the data, the rules or the answer change."""
    from havn.engine.account_names import in_text
    from havn.engine.dashboards import forms
    from havn.engine.governance.viewer import on_page
    from havn.engine.wizard import answers, hidden, samples, small_groups, splitting, tables
    from havn.engine.wizard.copy import pick
    from havn.engine.ingest_sources import project_sources
    from havn.engine.wizard.flows.new_question import explanation, summed_columns
    from havn.engine.ai.spec import QuerySpec
    from havn.engine.wizard import warehouse, whole
    from havn.engine.wizard.fixed_dates import without_another_time
    from havn.engine.wizard.plan import caveat_now, real_steps, summary_of

    slug = a["slug"]
    metrics = _metrics()
    a = _over(conn, small_groups.guard(conn, _get_project_dir(), a, user), metrics, user, locale, time)
    got = answers.read_answer(conn, a, metrics, user, locale, partial(_read, locale=locale))
    stored = answers.load_checks(_get_project_dir(), slug)
    synced = []
    for entry in project_sources(_get_project_dir()).values():
        if any(f"landing.{t}".lower() in {s.lower() for s in a.get("sources") or []} for t in entry.get("tables") or []):
            synced.append(_last_sync(conn, str(entry.get("script") or "")))
    loads = [loaded for loaded, _, _ in synced if loaded is not None]
    head = _headline(conn, a, metrics, user, got, locale)
    got["whole"] = whole.shares(conn, a, metrics, user, QuerySpec.from_dict(a["spec"]), got)
    got["by"] = whole.subtotals(a, got)
    table = _table(got, a, locale, summed_columns(a, metrics))
    checks = answers.shown_checks(conn, _get_project_dir(), stored.get("checks") or [], a, user, locale, (head or {}).get("period"))
    limited = bool(checks) and not answers.tell_figures(checks, locale)
    text = explanation(conn, _get_project_dir(), a, metrics, answers.explanation_in(stored, locale), on_page(user), locale, table, head)
    stars = hidden.labels(_get_project_dir(), hidden.of_answer(conn, _get_project_dir(), a, metrics))
    return {
        "names": _names(conn, a, metrics, user, locale, head),
        "changed": _changed_since(a, metrics, locale, conn, user, head),
        "answer": {
            "slug": slug,
            "title": pick(a.get("title"), locale),
            "summary": in_text(without_another_time(summary_of(a, locale), a, *_stretch(head)) or "", locale),
            "caveat": caveat_now(conn, a, metrics, user, locale, figure=_stretch(head)) or None,
            "steps": [in_text(s, locale) for s in real_steps(pick(a.get("steps"), locale))],
            "sql": _lines(a),
            "assumptions": [in_text(s, locale) for s in [*(pick(a.get("assumptions"), locale) or []), *splitting.said(a, locale)]],
            "sources": list(a.get("sources") or []),
            "read_from": tables.in_words(_get_project_dir(), list(a.get("sources") or []), locale),
            "outside": _outside(a, metrics, user),
            "origin": a.get("origin"),
            "created_at": a.get("created_at"),
            # A ready calculation is never rewritten: what stands there is about a number built before it.
            "put_right": [*answers.put_right(None if str(a.get("origin") or "").startswith("playbook:") else a.get("put_right"), locale, figures=bool(checks) and not limited),
                          *answers.mended(stored, locale, figures=bool(checks) and not limited)],
        },
        "time": a.get("over"),
        # Whose numbers they are, for the name of the file they are downloaded as.
        "company": _company(),
        "headline": head,
        "hidden": stars,
        "shut": hidden.shut(conn, _get_project_dir(), a, metrics) if stars and (head or {}).get("value") is None else None,
        "samples": samples.behind(_get_project_dir(), [a], locale),
        "alike": _alike(got, a, locale),
        "explanation": text,
        "table": table,
        "chart": a.get("chart"),
        "form": forms.default_form(a, metrics),
        "forms": forms.own_forms(a, metrics),
        "drill_params": list((a.get("drill") or {}).get("params") or []) if (a.get("drill") or {}).get("sql") else None,
        "opens": answers.opens(a),
        "checks": checks,
        "against": answers.checked_against(_get_project_dir(), a, stored.get("checks") or [], _sources(conn), locale),
        "checked_at": stored.get("checked_at"),
        "stale": not stored.get("checked_at")
        or answers.built_at(conn, list(a.get("models") or [])) != stored.get("built_at"),
        "freshness": {
            "last_built_at": _stamp(_last_built(conn, list(a.get("models") or []))),
            "last_sync_at": _stamp(max(loads)) if loads else None,
            "waits": warehouse.waits(conn, _get_project_dir(), a),
        },
        "refresh": {"running": False, "failed": _job_failed(conn, a)},
        "can": {"refresh": _has(user, "execute") and bool(_jobs(a)), "delete": _has(user, "write"), "rename": _has(user, "write"),
                "share": _has(user, "write") and _links_on(),
                "ask": _has(user, "write", "execute"),
                # By e-mail: where it is set up, or to somebody who can set it up.
                "mail": _has(user, "write") and _mails(user),
                "reveal": bool(stars) and _has(user, "manage_users"),
                "explain": text is None and head is not None and not time and _has(user, "write", "execute") and _can_explain(conn, a, user)},
    }


def _alike(got: dict, a: dict, locale: str) -> dict | None:
    """The names in the answer that may be one and the same: what to say of them, and what to ask to have them counted together."""
    from havn.engine.wizard import alike
    from havn.engine.wizard.copy import t

    found = alike.in_table(got["columns"], got["rows"], (a.get("spec") or {}).get("dimensions") or [])
    return {"text": alike.text(found, locale),
            "ask": "; ".join(t("alike.ask", locale, names=alike.listed(f["names"], locale)) for f in found[:alike.NAMED])} if found else None


def _mails(user: dict) -> bool:
    from havn.engine.wizard import morning

    return morning.is_set_up(_get_config()) or _has(user, "manage_users")


def _company() -> str:
    from havn.engine.wizard.flows.new_report import report_company

    return report_company(_get_project_dir(), getattr(_get_config(), "name", None) or _get_project_dir().name)


def _names(conn, a: dict, metrics: dict, user: dict, locale: str, head: dict | None) -> list[dict]:
    """Where else the name of the answer's number is used for something else."""
    from havn.engine.wizard import definitions

    try:
        return definitions.elsewhere(conn, _get_project_dir(), a, metrics, user, locale, definitions.period_of(head))
    except Exception:  # noqa: BLE001 - the answer is what the page is for
        logger.warning("The numbers with one name were not compared", exc_info=True)
        return []


def _changed_since(a: dict, metrics: dict, locale: str, conn, user: dict, head: dict | None) -> dict | None:
    """That the calculation is another than the one the page describes, and what it counts now. Or that the years in the text have passed."""
    from havn.engine.wizard import answers, definitions, written_for
    from havn.engine.wizard.copy import pick, t

    models = written_for.changed(_get_project_dir(), a)
    if not models:
        texts = [pick(a.get(k), locale) for k in ("title", "summary", "steps", "assumptions")]
        newest = definitions.period_of(head).start or answers.as_of(conn, a, user, _get_project_dir())
        if year := written_for.aged(_get_project_dir(), a, texts, newest):
            written = str(a.get("changed_at") or a.get("created_at"))[:4]
            return {"models": [], "now": None, "year": year, "ask": t("changed.ask_aged", locale, written=written, year=year)}
        return None
    return {"models": models, "now": definitions.counted(conn, _get_project_dir(), a, metrics, locale),
            "ask": t("changed.ask", locale)}


def _outside(a: dict, metrics: dict, user: dict) -> dict | None:
    """Where the answer is found outside this view: its table in Excel, Power BI and Tableau, and the file an engineer changes."""
    from havn.engine.transform.discovery import discover_all_models
    from havn.engine.wizard.access import is_simple_only

    names = (a.get("spec") or {}).get("metrics") or []
    metric = metrics.get(names[0]) if names else None
    table = getattr(metric, "model", None) or next(iter(reversed(a.get("models") or [])), None)
    if not table:
        return None
    file = None
    if _has(user, "write") and not is_simple_only(user):
        project_dir = _get_project_dir()
        model = next((m for m in discover_all_models(project_dir, _get_config()) if m.full_name.lower() == str(table).lower()), None)
        if model is not None and model.path.is_relative_to(project_dir):
            file = model.path.relative_to(project_dir).as_posix()
    return {"table": str(table), "file": file}


def _can_explain(conn, a: dict, user: dict) -> bool:
    """Whether ``user`` can have a text about the figures written: the setting, a model, tokens left, and the whole of the figures."""
    from havn.engine.ai.config import AIConfigError
    from havn.engine.wizard import answers, warehouse
    from havn.engine.wizard.config import load_wizard_config, provider_for
    from havn.engine.wizard.explain import TIER

    wizard = load_wizard_config(_get_config())
    if not wizard.share_results or answers.is_limited(conn, _get_project_dir(), answers.relations_behind(a), user):
        return False
    try:
        provider_for(TIER, _get_config(), wizard)
    except (AIConfigError, ValueError):
        return False
    return not wizard.monthly_token_cap or warehouse.month_tokens(conn) < wizard.monthly_token_cap


def _jobs(a: dict) -> list[str]:
    job = a.get("job")
    return [job] if isinstance(job, str) else list(job or [])


def _job_running(a: dict) -> bool:
    """Whether the run going on now is one of this answer's jobs (the label ``run_job`` gives it)."""
    return not set(_jobs(a)).isdisjoint(_running_jobs())


def _anything_running() -> bool:
    from havn.server.routes.pipeline import _pipeline_state

    return bool(_pipeline_state["running"])


def _label(names: list[str]) -> str:
    return f"Job: {', '.join(names)}"


def _running_jobs() -> list[str]:
    """The jobs of the operation going on now, in the order they run."""
    from havn.server.routes.pipeline import _pipeline_state

    label = str(_pipeline_state["operation_label"] or "")
    if not _pipeline_state["running"] or not label.startswith(_label([])):
        return []
    names = label.removeprefix(_label([]))
    # A job started by itself may have a comma in its name.
    return list(dict.fromkeys([*names.split(", "), names]))


def _job_failed(conn, a: dict) -> bool:
    """Whether the newest run of any of the answer's jobs ended without success."""
    names = _jobs(a)
    if not names:
        return False
    try:
        return bool(conn.execute(
            "SELECT count(*) FROM (SELECT arg_max(status, started_at) AS last FROM _havn.job_runs "
            f"WHERE job_name IN ({', '.join('?' for _ in names)}) AND status <> 'running' GROUP BY job_name) "
            "WHERE last <> 'success'", names).fetchone()[0])
    except Exception:  # noqa: BLE001 - no job has run yet
        return False


@router.post("/api/simple/answers/{slug}/check")
def check_answer(slug: str, request: Request, conn: DbConnReadOnly) -> dict:
    """Re-run R1 to R3 as the system and keep the result next to the answer."""
    _require_enabled()
    user = _require_permission(request, "read")
    from havn.engine.wizard import answers
    from havn.engine.wizard.reconcile import reconcile

    a = _answer_or_404(slug)
    sources, locale = _sources(conn), _locale(request)
    checks = reconcile(conn, answers.as_plan(a), _metrics(), seed=str(a.get("session_id") or slug), sources=sources)
    built = answers.built_at(conn, list(a.get("models") or []))
    saved = answers.save_checks(_get_project_dir(), slug, checks, built=built)
    return {**saved, "checks": answers.shown_checks(conn, _get_project_dir(), saved["checks"], a, user, locale),
            "against": answers.checked_against(_get_project_dir(), a, saved["checks"], sources, locale)}


class Asked(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    #: The stretch of time the page is shown for, when it is not the answer's own.
    time: str | None = Field(default=None, max_length=20)


@router.post("/api/simple/answers/{slug}/reply")
def reply_to(slug: str, body: Asked, request: Request, conn: DbConnReadOnly) -> dict:
    """Nothing is decided here: a session of ``ask_about`` tells whether it is a question or a change. Kept for who calls it."""
    _require_enabled()
    _require_permission(request, "read")
    _answer_or_404(slug)
    return {"reply": None, "time": None, "change": False}


def _drill_params(a: dict, request: Request) -> dict:
    allowed = [str(p) for p in (a.get("drill") or {}).get("params") or []]
    given = dict(request.query_params)
    given.pop("locale", None)
    given.pop("reveal", None)
    given.pop("skip", None)
    given.pop("of", None)
    given.pop("time", None)
    # A query string has no null: ``null=customer_name`` says that the row's own cell is empty.
    empty = request.query_params.getlist("null")
    given.pop("null", None)
    given.update({p: None for p in empty})
    unknown = sorted(set(given) - set(allowed))
    if unknown:
        raise HTTPException(400, f"Unknown drill parameter: {', '.join(unknown)}")
    missing = [p for p in allowed if p not in given]
    if missing:
        raise HTTPException(400, f"Missing drill parameter: {', '.join(missing)}")
    return {p: _as_day(given[p]) if p == "period" else given[p] for p in allowed}


def _as_day(value: str | None) -> date | str | None:
    """A period as the date it is: the month before it is worked out from a date and not from a text."""
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return value


def _skipped(request: Request) -> int:
    """How many of the rows the page has already."""
    given = request.query_params.get("skip") or "0"
    if not given.isdigit() or len(given) > 9:
        raise HTTPException(400, "Invalid skip")
    return int(given)


def _descriptions(models) -> dict[str, str]:
    return {m.full_name.lower(): getattr(m, "description", None) or "" for m in models}


def _chain(conn, a: dict, locale: str, user: dict) -> list[dict]:
    """The answer's lineage, labelled for a person: sources by the source's name, models by @description."""
    from havn.engine.ai.catalog import lineage_for
    from havn.engine.transform.discovery import discover_all_models
    from havn.engine.ingest_sources import project_sources
    from havn.engine.wizard import tables, warehouse
    from havn.engine.wizard.flows.new_source import source_label

    project_dir = _get_project_dir()
    models = discover_all_models(project_dir, _get_config())
    by_name = {m.full_name.lower(): m for m in models}
    gold = [m for m in a.get("models") or [] if m.startswith("gold.")]
    if not gold:
        return []
    table_label = {}
    for name, entry in project_sources(project_dir).items():
        for t in entry.get("tables") or []:
            table_label[f"landing.{t}".lower()] = source_label(name, entry, locale)
    nodes: dict[str, dict] = {}
    for g in gold:
        for node in lineage_for(g, models)["nodes"]:
            nodes.setdefault(node["name"], node)
    out = []
    withheld = _counts_withheld(user, conn)
    short = tables.on_the_way(project_dir, list(nodes), locale)
    said = tables.in_words(project_dir, list(nodes), locale, _descriptions(models), tidied=True)
    for (name, node), words, brief in zip(nodes.items(), said, short):
        schema, _, table = name.partition(".")
        if node["kind"] == "model":
            m = by_name.get(name)
            label = (getattr(m, "description", None) or name) if m else name
        else:
            label = table_label.get(name, name)
        counted = warehouse.table_exists(conn, schema, table) and not withheld(name)
        count = warehouse.row_count(conn, schema, table) if counted else None
        out.append({"name": name, "kind": node["kind"], "label": label, "words": words, "short": brief, "from": [d for d in node["depends_on"] if d in nodes], "row_count": count,
                    "last_built_at": _stamp(warehouse.last_built(conn, name)) if node["kind"] == "model" else None})
    return out


def _lines(a: dict) -> str | None:
    """:func:`_line` for the number of an answer. One with several numbers has a line for each, with its name, the one it is sorted by first."""
    metrics = [m for m in a["spec"].get("metrics") or [] if isinstance(m, str)]
    if len(metrics) < 2:
        return _line(a, metrics[0]) if metrics else None
    first = str((a["spec"].get("order_by") or [""])[0]).split(" ")[0].lower()
    found = [(m, _line(a, m)) for m in sorted(metrics, key=lambda m: m.lower() != first)]
    return "\n".join(f"{line} AS {m}" for m, line in found if line) or None


def _line(a: dict, metric: str) -> str | None:
    """The SQL of the number in one line. Whoever may read may read the model files too."""
    from havn.engine.transform.discovery import discover_all_models
    from havn.engine.wizard import code

    m = _metrics().get(metric)
    try:
        return code.line(m.measure, m.model, discover_all_models(_get_project_dir(), _get_config())) if m else None
    except Exception:  # noqa: BLE001 - the number stands without it
        logger.warning("The SQL of %s could not be shown", metric, exc_info=True)
        return None


def _stretch(head: dict | None) -> tuple[date, date] | tuple[None, None]:
    """The first day the figure of a page is of and the day after the last one, where it is of one length of time."""
    from havn.engine.wizard.periods import MONTHS_IN, add_months

    grain, period = (head or {}).get("grain"), (head or {}).get("period")
    if grain not in ("month", "quarter", "year") or not period:
        return None, None
    first = date.fromisoformat(str(period)[:10])
    return first, add_months(first, MONTHS_IN[grain])


@router.get("/api/simple/answers/{slug}/drill")
def drill_answer(slug: str, request: Request, conn: DbConnReadOnly) -> dict:
    _require_enabled()
    user = _require_permission(request, "read")
    return drill_payload(conn, _answer_or_404(slug), _as_asked(request, user, slug), request)


def _who_and_what(conn, got: dict, a: dict, user: dict, locale: str) -> dict[str, str]:
    """Adds the customer and the text to the rows of ``got``, as far as ``user`` may see them. Without them the rows still show."""
    from havn.engine.wizard import about, warehouse
    from havn.engine.wizard.plan import column_labels

    def read(sql: str) -> dict | None:
        try:
            return _read(conn, sql, user, locale, limit=20_000)
        except HTTPException:
            return None

    return about.tell(got, warehouse.source_columns(conn), read, column_labels(a, locale), locale)


def _as_named(a: dict, locale: str) -> dict[str, str]:
    """What the answer calls each of its numbers, by the column its rows have for it."""
    from havn.engine.wizard.plan import column_labels

    labels, drill = column_labels(a, locale), a["drill"]
    names = [(x.get("measure_column") or drill.get("measure_column"), x.get("metric")) for x in drill.get("also") or []]
    names.append((drill.get("measure_column"), (a["spec"].get("metrics") or [None])[0]))
    if drill.get("aggregate") != "sum":
        # The rows an average is of have one number each, and none of them is the average.
        return {}
    # A column more than one number is worked out from is none of them.
    used = [str(column).lower() for column, _ in names]
    return {str(column).lower(): labels[str(metric).lower()] for column, metric in names if used.count(str(column).lower()) == 1 and str(metric).lower() in labels}


def _how_made(drill: dict, got: dict) -> dict | None:
    """How the number comes from the rows: ``{"how", "column", "per"}``, for the sentence over them."""
    names = [c.lower() for c in got["columns"]]
    column, per, how = str(drill.get("measure_column") or "").lower(), str(drill.get("denominator_column") or "").lower(), str(drill.get("aggregate") or "")

    def only_ones(name: str) -> bool:
        return name in names and bool(got["rows"]) and all(r[names.index(name)] == 1 for r in got["rows"])

    if got["value"] is None or got.get("skipped"):
        return None
    if how == "ratio":
        how = "share" if (drill.get("scale") or 1) != 1 else "avg" if only_ones(per) else "ratio"
    elif how == "sum" and only_ones(column) and got["value"] == got["row_count"]:
        how = "count"
    if how != "count" and column not in names or how in ("ratio", "share") and per not in names:
        return None
    return {"how": how, "column": got["columns"][names.index(column)] if column in names else None,
            "per": got["columns"][names.index(per)] if how in ("ratio", "share") else None}


def drill_payload(conn, a: dict, user: dict, request: Request) -> dict:
    """The rows behind one number of ``a``: a confirmed answer, or the one a wizard session shows."""
    from functools import partial

    from havn.engine.wizard import answers, behind, money, repeated, same_name, small_groups
    from havn.engine import account_names
    from havn.engine.account_names import in_text
    from havn.engine.wizard.copy import pick, t
    from havn.engine.wizard.plan import column_labels, real_steps

    if not (a.get("drill") or {}).get("sql"):
        raise HTTPException(404, "This answer has no drill")
    locale = _locale(request)
    a = _over(conn, a, _metrics(), user, locale, request.query_params.get("time"))
    named = _as_named(a, locale)
    if of := request.query_params.get("of"):
        try:
            a = answers.drill_of(a, of)
        except KeyError:
            raise HTTPException(400, "Unknown number")
    drill = a["drill"]
    params = _drill_params(a, request)
    a = small_groups.guard(conn, _get_project_dir(), a, user)
    if limit := small_groups.few_behind(conn, a, params):
        raise HTTPException(403, t("few.rows", locale, limit=limit))
    skip = _skipped(request)

    def read(answer: dict) -> dict:
        return behind.read(partial(_read, conn, user=user, locale=locale), answer, params, locale, skip=skip,
                           today=lambda: answers.standing(conn, _get_project_dir(), a, user)["as_of"])

    under, saved = behind.under(conn, _get_project_dir(), a, partial(_read, conn, user=user, locale=locale), params, locale)
    if under and not small_groups.few_behind(conn, {**a, "drill": under}, params):
        a, drill, saved = {**a, "drill": under}, under, False
    # Several numbers can share their rows. One that is 0 keeps them all: they are why it is 0.
    own = behind.its_own(drill) if len(answers.opens(a)) > 1 else None
    got = read({**a, "drill": own}) if own else None
    if not got or not got["rows"]:
        got = read(a)
    out = _table(got, a, locale, [str(drill["measure_column"])] if drill.get("aggregate") == "sum" else [], {**_who_and_what(conn, got, a, user, locale), **named},
                 money.of_rows(got["columns"], got["column_types"], _get_project_dir()))
    out["made"] = _how_made(drill, got)
    out["aggregate_value"] = _json(got["value"])
    out["saved"] = saved
    out["repeated"] = repeated.in_rows(got["columns"], got["rows"], locale, got.get("masked") or [])
    out["opening"] = got["opening"]
    out["ages"] = got["ages"]
    if not skip and drill.get("aggregate") == "sum" and not got.get("few"):
        found = _beside(conn, a, of or a["spec"]["metrics"][0], params, got["value"], user)
        if len(found.get("parts") or []) > len(got["parts"]):
            got["parts"] = found["parts"]
    called = {**column_labels(a, locale), **{c["name"]: c.get("label") for c in out["columns"] if c.get("label")}}
    english = account_names.names([p.get("label") for p in got["parts"]], locale, "account_name")
    out["parts"] = [{**p, "label": called.get(p["name"]) if "name" in p else english.get(p.get("label"), p.get("label"))} for p in got["parts"]]
    if skip:
        return {**out, "chain": []}
    out["chain"] = _chain(conn, a, locale, user)
    out["sql"] = _line(a, of or a["spec"]["metrics"][0])
    out["about"] = same_name.told(_get_project_dir(), a, params, of or a["spec"]["metrics"][0], locale, lambda other: _page_of(conn, _answer_or_404(other["slug"]), user, locale))
    if behind.of_the_group(partial(_read, conn, user=user, locale=locale), a, _metrics(), got):
        # Its rows have nothing to do with how it came to be. How it is worked out does.
        out.update(rows=[], row_count=0, chain=[], made=None, truncated=False, parts=[], opening=None, ages=None, repeated=None,
                   steps=[in_text(step, locale) for step in real_steps(pick(a.get("steps"), locale)) or [pick(a.get("summary"), locale)] if step])
    return out


def _beside(conn, a: dict, metric: str, params: dict, value: Any, user: dict) -> dict:
    from havn.engine.wizard import answers, behind

    try:
        return behind.beside(lambda sql: answers.read_rows(conn, sql, user), a, _metrics(), metric, params, value)
    except Exception:  # noqa: BLE001 - the rows stand without it
        logger.debug("What %s is made of is not known for answer %s", metric, a.get("slug"), exc_info=True)
        return {}


@router.get("/api/simple/answers/{slug}/refresh")
def answer_refresh_state(slug: str, request: Request, conn: DbConnReadOnly) -> dict:
    """Whether the update is still running, without reading the numbers."""
    _require_enabled()
    _require_permission(request, "read")
    a = _answer_or_404(slug)
    return {"running": _job_running(a), "failed": _job_failed(conn, a)}


@router.post("/api/simple/answers/{slug}/refresh")
def refresh_answer(slug: str, request: Request, conn: DbConn) -> dict:
    """Start the answer's job now, the way the job run endpoint does.

    An answer over several sources has one job per source. They run one after
    another as one operation, and stop at the first that fails.
    """
    _require_enabled()
    user = _require_permission(request, "execute")
    a = _answer_or_404(slug)
    names = _jobs(a)
    if not names:
        raise HTTPException(409, "This answer has no job")
    # Not the job endpoint: it would run the job's scripts as somebody the simple view's masks apply to.
    return _run_jobs(names, user)


def _run_jobs(names: list[str], user: dict, *, all_of_them: bool = False) -> dict:
    """Run the jobs one after another as one operation. ``all_of_them``: also those after one that fails."""
    from havn.engine.orchestration import (
        _find_job,
        ensure_job_runs_table,
        execute_job,
        resolve_execution_plan,
    )
    from havn.engine.write_queue import cursor_for
    from havn.server.deps import _get_shared_conn
    from havn.server.routes.jobs import _get_dag
    from havn.server.routes.pipeline import _emit, _finish_operation, _start_operation

    project_dir = _get_project_dir()
    found = [_find_job(project_dir, name) for name in names]
    if None in found:
        raise HTTPException(404, f"Job '{names[found.index(None)]}' not found")

    def work() -> None:
        try:
            cursor = cursor_for(_get_shared_conn())
            try:
                ensure_job_runs_table(cursor)
                for job in found:
                    plan = resolve_execution_plan(job.targets or [job.target], _get_dag(project_dir), project_dir,
                                                  conn=cursor, resolve=job.resolve, exclude=job.exclude or None)
                    if execute_job(job, plan, cursor, project_dir, trigger="manual", emit=_emit,
                                   run_as=user).status != "success" and not all_of_them:
                        break
            finally:
                cursor.close()
        except Exception:  # noqa: BLE001 - the run log has the job's own error
            logger.exception("Updating the sources behind an answer or a dashboard failed")
        finally:
            _finish_operation()

    started = _start_operation("job", _label(names), work, ())
    if started.get("status") == "already_running":
        raise HTTPException(409, started.get("message") or "An operation is already running.")
    return {"status": "started", "job": names[0] if len(names) == 1 else names}


class MorningRequest(BaseModel):
    to: str = Field(min_length=3, max_length=254)


def _morning(slug: str, answer: dict | None, user: dict) -> dict:
    from havn.engine.wizard import mailing, morning

    config, project_dir = _get_config(), _get_project_dir()
    mine = [w for w in morning.wanted(project_dir) if w["user"] == str(user.get("username") or "local")]
    on = next((w for w in mine if w["slug"] == slug), None)
    # Somebody who has not had one before is offered the address there is reason to think is theirs.
    likely = str(user.get("username") or "")
    last = mine[-1]["to"] if mine else likely if "@" in likely else mailing.state(config).get("address") if _has(user, "manage_users") else None
    return {"mail": morning.is_set_up(config), "by_itself": morning.by_itself(project_dir, answer),
            "on": {k: on.get(k) for k in ("to", "sent", "problem")} if on else None, "last": last}


def _mailed(slug: str, request: Request) -> tuple[dict, dict | None]:
    """The user, and the answer with this slug or None for yesterday's sales."""
    from havn.engine.wizard import morning

    _require_enabled()
    user = _require_permission(request, "write")
    if slug != morning.YESTERDAY:
        return user, _answer_or_404(slug)
    if not morning.sells_by_the_day(_get_project_dir()):
        raise HTTPException(404, "Answer not found")
    return user, None


def _send_now(slug: str, to: str, request: Request, conn, user: dict) -> str:
    """Send it to ``to`` as it is now, and give the address as it was read."""
    from havn.engine.reports import ReportError, validate_recipients
    from havn.engine.wizard import morning

    config = _get_config()
    if not morning.is_set_up(config):
        raise HTTPException(409, "Email is not set up here")
    try:
        (to,) = validate_recipients({"email": [to]}, config.reports.allowed_recipient_domains)["email"]
    except (ReportError, ValueError) as e:
        raise HTTPException(400, str(e)) from None
    problem = morning.post(morning.letter(conn, _get_project_dir(), config, slug, user, _locale(request)), to, config)
    if problem:
        logger.warning("The first morning mail about %s was not sent: %s", slug, problem)
        raise HTTPException(502, "The mail server did not take the e-mail")
    return to


@router.get("/api/simple/answers/{slug}/morning")
def get_morning(slug: str, request: Request) -> dict:
    """Whether the person asking gets this answer by e-mail in the morning, and whether anybody can. ``@yesterday`` is yesterday's sales."""
    user, answer = _mailed(slug, request)
    return _morning(slug, answer, user)


@router.put("/api/simple/answers/{slug}/morning")
def ask_for_morning(slug: str, body: MorningRequest, request: Request, conn: DbConn) -> dict:
    """Send the answer to this address every morning. One is sent at once, which shows whether it arrives."""
    from havn.engine.audit import log_audit
    from havn.engine.wizard import morning

    user, answer = _mailed(slug, request)
    to, name = _send_now(slug, body.to, request, conn, user), str(user.get("username") or "local")
    morning.ask_for(_get_project_dir(), name, slug, to, _locale(request))
    log_audit(conn, user=name, action="answer_mailed", resource=f"answer:{slug}", detail=f"every morning to {to}",
              ip_address=request.client.host if request.client else None)
    return _morning(slug, answer, user)


@router.post("/api/simple/answers/{slug}/morning/now")
def send_morning_now(slug: str, body: MorningRequest, request: Request, conn: DbConn) -> dict:
    """Send the answer to this address once, as it would come in the morning."""
    from havn.engine.audit import log_audit

    user, _ = _mailed(slug, request)
    to = _send_now(slug, body.to, request, conn, user)
    log_audit(conn, user=str(user.get("username") or "local"), action="answer_mailed", resource=f"answer:{slug}", detail=f"once to {to}",
              ip_address=request.client.host if request.client else None)
    return {"to": to}


@router.delete("/api/simple/answers/{slug}/morning")
def stop_morning(slug: str, request: Request) -> dict:
    _require_enabled()
    user = _require_permission(request, "write")
    from havn.engine.wizard import answers, morning

    if slug != morning.YESTERDAY and not answers.valid_slug(slug):
        raise HTTPException(404, "Answer not found")
    morning.stop(_get_project_dir(), str(user.get("username") or "local"), slug)
    return {"on": None}


@router.get("/api/simple/morning")
def list_morning(request: Request) -> dict:
    """What the person asking gets by e-mail in the morning."""
    _require_enabled()
    user = _require_permission(request, "read")
    from havn.engine.wizard import answers, morning
    from havn.engine.wizard.copy import pick, t

    titles = {a["slug"]: pick(a.get("title"), _locale(request)) for a in answers.list_answers(_get_project_dir())}
    if morning.sells_by_the_day(_get_project_dir()):
        titles[morning.YESTERDAY] = t("morning.sales_shop", _locale(request))
    return {"set_up": morning.is_set_up(_get_config()) and _has(user, "write"), "yesterday": morning.YESTERDAY in titles,
            "mail": [{"slug": w["slug"], "title": titles[w["slug"]], "to": w["to"], "sent": w.get("sent"), "problem": w.get("problem")}
                     for w in morning.wanted(_get_project_dir()) if w["user"] == str(user.get("username") or "local") and w["slug"] in titles]}


class RenameRequest(BaseModel):
    title: str | None = Field(default=None, max_length=MAX_TITLE)
    #: What its own chart is: one of the forms its numbers can take.
    form: str | None = Field(default=None, max_length=20)
    #: What the page says about the numbers, in the person's own words. Empty is the page's own sentence.
    text: str | None = Field(default=None, max_length=2000)
    #: What stood on the page in those of them that are changed (:mod:`havn.engine.clash`).
    was: dict[str, Any] | None = None


@router.patch("/api/simple/answers/{slug}")
def rename_answer(slug: str, body: RenameRequest, request: Request, conn: DbConn) -> dict:
    """Give the answer another name, its chart another form, or write what stands under its number. Its number stays as it is, and so do the tiles
    that show it in a form of their own."""
    _require_enabled()
    user = _require_permission(request, "write")
    from havn.engine import clash
    from havn.engine.dashboards import forms
    from havn.engine.wizard import answers
    from havn.engine.wizard.copy import pick

    a = _answer_or_404(slug)
    title = " ".join((body.title or "").split())
    if body.title is not None and not title:
        raise HTTPException(400, "The answer needs a name")
    if body.form is not None:
        if body.form not in forms.own_forms(a, _metrics()):
            raise HTTPException(400, "This answer cannot be shown that way")
    locale = _locale(request)

    def stored() -> dict:
        now = _answer_or_404(slug)
        written = _answer_page(conn, now, user, locale)["explanation"] if "text" in (body.was or {}) else None
        return {"title": pick(now.get("title"), locale), "form": forms.default_form(now, _metrics()), "text": (written or {}).get("text")}

    new = {k: v for k, v in (("title", title or None), ("form", body.form), ("text", body.text)) if v is not None}
    with clash.saving(f"answer/{slug}/{locale}", _called(user), body.was, stored, new):
        if body.form is not None:
            answers.update_answer(_get_project_dir(), slug, chart=forms.chart_as(a, body.form))
        if body.text is not None:
            _own_text(conn, a, body.text.strip(), user, locale)
        if title:
            answers.rename_answer(_get_project_dir(), slug, title, locale)
    return {"slug": slug, **({"title": title} if title else {}), **({"form": body.form} if body.form else {})}


class OnFront(BaseModel):
    on: bool


@router.put("/api/simple/answers/{slug}/front")
def put_on_front(slug: str, body: OnFront, request: Request) -> dict:
    """Put the answer on the caller's own front page, or take it off."""
    _require_enabled()
    user = _require_permission(request, "read")
    from havn.engine.wizard import front

    _answer_or_404(slug)
    front.put_answer(_get_project_dir(), user, slug, body.on)
    return {"front": body.on}


def _own_text(conn, a: dict, text: str, user: dict, locale: str) -> None:
    from havn.engine.wizard import answers, explain

    if not text:
        answers.drop_explanation(_get_project_dir(), a["slug"], locale)
        return
    if answers.is_limited(conn, _get_project_dir(), answers.relations_behind(a), user):
        raise HTTPException(403, "The text is about figures you see only a part of")
    page = _answer_page(conn, a, user, locale)
    names = [v for row in page["table"]["rows"] for v in row if isinstance(v, str)]
    who = str(user.get("display_name") or user.get("username") or "")
    made = explain.by_person(conn, a, _metrics(), text, None if who == "local" else who, user, project_dir=_get_project_dir(),
                             locale=locale, candidates=names)
    answers.save_explanation(_get_project_dir(), a["slug"], made)


@router.get("/api/simple/answers/{slug}/uses")
def answer_uses(slug: str, request: Request, conn: DbConnReadOnly) -> dict:
    """What an answer is on, and what nothing uses when it is gone, to be said before it is deleted."""
    _require_enabled()
    user = _require_permission(request, "write")
    from havn.engine.wizard import leftovers, shown_on

    _answer_or_404(slug)
    unused = leftovers.plan(conn, _get_project_dir(), _get_config(), slug)
    return {**shown_on.places(conn, slug, user), "tables": unused.relations, "jobs": len(unused.jobs)}


@router.delete("/api/simple/answers/{slug}")
def delete_answer(slug: str, request: Request, conn: DbConn, all: bool = False, later: bool = False) -> dict:
    """Take the answer away and stop the links to it; it can be put back for a while. Models, metrics and jobs stay for
    the engineer view, unless ``all`` of what only this answer uses goes with it: at once, or with ``later`` when
    :func:`delete_what_is_left` is asked for."""
    _require_enabled()
    user = _require_permission(request, "write")
    from havn.engine.sharing import revoke_shares_for_answer
    from havn.engine.wizard import taken_away, warehouse

    _answer_or_404(slug)
    if all and _anything_running():
        raise HTTPException(409, "Something is being updated. Try again when it is done")
    name = str(user.get("username") or "local")
    taken_away.put(_get_project_dir(), slug, name, links=revoke_shares_for_answer(conn, slug, name), rest=all)
    if all and not later:
        _tidy(conn, name, slug)
    try:
        warehouse.forget_seen_numbers(conn, [slug])
    except Exception:  # noqa: BLE001 - the answer is gone; what was seen of it is cleared when somebody looks next
        logger.info("Could not forget what was seen of %s", slug, exc_info=True)
    return {"deleted": slug}


def _tidy(conn, name: str, slug: str) -> None:
    from havn.engine.wizard import taken_away

    if taken_away.tidy(conn, _get_project_dir(), _get_config(), name, slug):
        # The project's metrics and models are others from now on.
        invalidate_config_cache()


@router.delete("/api/simple/answers/{slug}/rest")
def delete_what_is_left(slug: str, request: Request, conn: DbConn) -> dict:
    """Take away what only the deleted answer used, when nobody wants it back."""
    _require_enabled()
    user = _require_permission(request, "write")
    if _anything_running():
        raise HTTPException(409, "Something is being updated. Try again when it is done")
    try:
        _tidy(conn, str(user.get("username") or "local"), slug)
    except KeyError:
        raise HTTPException(404, "Answer not found")
    return {"deleted": slug}


@router.post("/api/simple/answers/{slug}/put-back")
def put_answer_back(slug: str, request: Request, conn: DbConn) -> dict:
    """The answer that was deleted is there again, and so are the links to it."""
    _require_enabled()
    _require_permission(request, "write")
    from havn.engine.sharing import revive_shares
    from havn.engine.wizard import taken_away

    try:
        kept = taken_away.put_back(_get_project_dir(), slug)
    except KeyError:
        raise HTTPException(404, "Answer not found")
    revive_shares(conn, kept["links"])
    return {"slug": slug}


# ---------------------------------------------------------------------------
# A figure by hand
# ---------------------------------------------------------------------------


class ByHand(BaseModel):
    metric: str = Field(max_length=200)
    #: One of the number's dimensions, or nothing for the number as one.
    split: str | None = Field(default=None, max_length=200)
    #: The length of time it is shown per, or nothing for all of it added up.
    step: str | None = Field(default=None, max_length=10)
    #: The names of the split to keep; empty keeps them all.
    only: list[str | None] = Field(default_factory=list, max_length=200)
    title: str = Field(default="", max_length=MAX_TITLE)
    #: The date to go by, for a number from a table of a source that has several.
    day: str | None = Field(default=None, max_length=200)


def _by_hand(conn, body: ByHand, user: dict, locale: str) -> tuple[dict, dict, tuple | None]:
    """``(answer, metrics, table and metric)``, the last for a number straight from a table of a source."""
    from havn.engine.wizard import by_fields

    if not body.metric.startswith(by_fields.PREFIX):
        return _drafted(conn, body, user, locale, metrics := _metrics()), metrics, None
    try:
        table, metric, words = by_fields.chosen(conn, _get_project_dir(), user, body.metric, body.day, locale)
    except ValueError as e:
        raise HTTPException(400, str(e))
    metrics = {**_metrics(), metric.name: metric}
    a = _drafted(conn, body.model_copy(update={"metric": metric.name}), user, locale, metrics)
    behind = [table.full, *dict.fromkeys(other.full for _, other in table.borrowed.values())]
    return {**a, "labels": {locale: words}, "models": behind, "sources": []}, metrics, (table, metric)


def _drafted(conn, body: ByHand, user: dict, locale: str, metrics: dict) -> dict:
    from havn.engine.wizard import by_hand

    try:
        return by_hand.draft(conn, _get_project_dir(), metrics, user, metric=body.metric, split=body.split or None,
                             step=body.step or None, only=body.only, title=" ".join(body.title.split()), locale=locale)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/api/simple/numbers")
def list_numbers(request: Request, conn: DbConnReadOnly) -> dict:
    """The numbers a figure can be put together from by hand, with what each can be split by and shown per."""
    _require_enabled()
    user = _require_permission(request, "write")
    from havn.engine.wizard import by_hand

    return {"numbers": by_hand.numbers(conn, _get_project_dir(), _metrics(), user, _locale(request))}


@router.get("/api/simple/numbers/fields")
def list_fields(request: Request, conn: DbConnReadOnly) -> dict:
    """The amounts and columns of the connected sources, as more numbers to choose between."""
    _require_enabled()
    user = _require_permission(request, "write")
    from havn.engine.governance.catalog import pinned
    from havn.engine.governance.viewer import on_page
    from havn.engine.wizard import by_fields

    with pinned():
        return {"numbers": by_fields.numbers(conn, _get_project_dir(), on_page(user), _locale(request))}


@router.post("/api/simple/numbers/preview")
def preview_number(body: ByHand, request: Request, conn: DbConnReadOnly) -> dict:
    """What the choices give, read as the one who chose: nothing is saved."""
    _require_enabled()
    user = _require_permission(request, "write")
    from havn.engine.governance.catalog import pinned
    from havn.engine.wizard import answers, by_hand, small_groups

    locale = _locale(request)
    with pinned():
        drafted, metrics, _ = _by_hand(conn, body, user, locale)
        a = {"slug": "", **drafted}
        a = small_groups.guard(conn, _get_project_dir(), a, user)
        got = answers.read_answer(conn, a, metrics, user, locale, partial(_read, locale=locale))
        whole = {**a, "spec": {k: v for k, v in a["spec"].items() if k != "filters"}}
        return {"headline": _headline(conn, a, metrics, user, got, locale), "table": _table(got, a, locale),
                "names": by_hand.names(conn, whole, metrics, user)}


@router.post("/api/simple/numbers")
def save_number(body: ByHand, request: Request) -> dict:
    """Keep the figure as an answer like any other: it can go on a dashboard, in a report and be changed by an engineer."""
    _require_enabled()
    user = _require_permission(request, "write")
    return {"slug": _save_by_hand(body, user, _locale(request))}


def _save_by_hand(body: ByHand, user: dict, locale: str, title: dict | None = None, word: dict | None = None) -> str:
    """Write the figure as an answer and build what it reads. ``title`` and ``word`` for the number in both languages, when havn chose them."""
    from havn.engine.wizard import by_fields, by_hand
    from havn.server.wizard_runtime import ServerRuntime

    # A build ends with a checkpoint, which waits for every open read: this one is closed first.
    with ServerRuntime().read_cursor() as conn:
        if conn is None:
            raise HTTPException(404, "Warehouse not found. Run a pipeline first.")
        a, _, fields = _by_hand(conn, body, user, locale)
    if title:
        a.update(title=title, followed=True)
    if not a["title"]:
        raise HTTPException(400, "The figure needs a name")
    if fields:
        try:
            metric = by_fields.keep(_get_project_dir(), *fields, partial(_built, locale=locale))
        except ValueError as e:
            raise HTTPException(409, str(e))
        a["spec"], a["models"] = {**a["spec"], "metrics": [metric.name]}, [metric.model]
        a["sources"] = sorted(_landing_behind(metric.model))
        a |= by_fields.behind(fields[0], body.metric.partition(":")[2].partition(":")[2], metric, a, locale)
        if word:
            a["labels"] = {k: {**a["labels"].get(k, {}), metric.name: v} for k, v in word.items()}
    return by_hand.save(_get_project_dir(), a, user["username"])


def _built(model: str, locale: str) -> str | None:
    """Build one view that a figure needs now. What went wrong, in words, or None."""
    import time

    from havn.engine.wizard.copy import t
    from havn.server.wizard_runtime import ServerRuntime

    runtime = ServerRuntime()
    for _ in range(30):
        if (run := runtime.run_transform([model])) is not None:
            return None if run["status"] == "success" else t("figure.not_built", locale)
        # Something else is loading or being built.
        time.sleep(1)
    return t("figure.busy", locale)


def _landing_behind(model: str) -> set[str]:
    """The loaded tables a model is made from in the end."""
    from havn.engine.wizard.plan import table_refs

    out, seen, left = set(), set(), [model.lower()]
    while left:
        name = left.pop()
        if name in seen:
            continue
        seen.add(name)
        file = _get_project_dir() / "transform" / f"{name.replace('.', '/', 1)}.sql"
        if name.startswith("landing."):
            out.add(name)
        elif file.is_file():
            from havn.engine.wizard.by_fields import _query_of

            left += table_refs(_query_of(file))[0]
    return out


# ---------------------------------------------------------------------------
# Visibility and usage
# ---------------------------------------------------------------------------


def _source_tables(conn, name: str) -> tuple[dict, list[dict]]:
    from havn.engine.ingest_sources import project_sources
    from havn.engine.wizard import warehouse

    entry = project_sources(_get_project_dir()).get(name)
    if entry is None:
        return {}, _loose_table(conn, name)
    loaded = [{"schema": "landing", "name": t, "row_count": warehouse.row_count(conn, "landing", t)}
              for t in entry.get("tables") or [] if warehouse.table_exists(conn, "landing", t)]
    return entry, loaded


def _loose_table(conn, name: str) -> list[dict]:
    """A landing or bronze table named ``schema.table`` that no source of the wizard's made."""
    import duckdb

    from havn.engine.wizard import warehouse
    from havn.engine.wizard.tables import source_tables

    found = next((t for t in source_tables(conn, _get_project_dir())
                  if not t["source"] and f"{t['schema']}.{t['name']}".lower() == name.lower()), None)
    if found is None:
        raise HTTPException(404, "Source not found")
    try:
        rows = warehouse.row_count(conn, found["schema"], found["name"])
    except duckdb.Error:  # a view of something that is gone
        raise HTTPException(409, "The table cannot be read") from None
    return [{"schema": found["schema"], "name": found["name"], "row_count": rows}]


def _visibility_props(conn, name: str, locale: str) -> tuple[dict, dict]:
    from havn.engine.wizard.copy import t
    from havn.engine.wizard.flows.new_source import column_review_tables

    from havn.engine.ai.gate import hidden_columns

    entry, loaded = _source_tables(conn, name)
    tables = column_review_tables(conn, loaded, locale, entry)
    for table in tables:
        hidden = hidden_columns(conn, table["schema"], table["name"], _get_project_dir())
        for col in table["columns"]:
            why = hidden.get(col["name"].lower())
            if why != "undecided":
                col.pop("undecided", None)  # as the list of sources counts
            if why in ("masked", "behind"):
                # Not decided here: by a policy of an engineer's, or by the column it is made of.
                col.update(visible=False, fixed=True, reason=t(f"reason.{why}", locale), reason_code=why)
            elif why is None:
                col["visible"] = True
    props = {"tables": tables,
             "labels": {"visible": t("visibility.visible", locale), "hidden": t("visibility.hidden", locale)}}
    return entry, props


@router.get("/api/simple/tables")
def list_tables(request: Request, conn: DbConnReadOnly) -> dict:
    """Every table a question can read: its source, and how many columns have no choice yet."""
    _require_enabled()
    user = _require_permission(request, "read")
    from havn.engine.ingest_sources import project_sources
    from havn.engine.wizard.flows.new_source import source_label
    from havn.engine.wizard.tables import plain_name, source_tables

    known, locale = project_sources(_get_project_dir()), _locale(request)
    return {"tables": [{**t, "label": source_label(t["source"], known[t["source"]], locale) if t["source"] in known else plain_name(f"{t['schema']}.{t['name']}")}
                       for t in source_tables(conn, _get_project_dir())], "can_decide": _has(user, "manage_users")}


class SourceNameRequest(BaseModel):
    #: Empty: the name it came with.
    label: str = Field("", max_length=200)
    was: dict[str, Any] | None = None


@router.put("/api/simple/sources/{name}/name")
def rename_source(name: str, body: SourceNameRequest, request: Request, conn: DbConn) -> dict:
    """What the source is called on every page."""
    _require_enabled()
    user = _require_permission(request, "manage_users")
    from havn.engine import clash
    from havn.engine.audit import log_audit
    from havn.engine.wizard.flows.new_source import connections, rename_connection, source_label

    project_dir, locale = _get_project_dir(), _locale(request)
    if name not in connections(project_dir):
        raise HTTPException(404, "Source not found")
    with clash.saving(f"source/{name}", _called(user), body.was, lambda: {"label": source_label(name, connections(project_dir)[name], locale)},
                      {"label": body.label}):
        problem = rename_connection(project_dir, name, body.label, locale)
    if problem:
        raise HTTPException(409, problem)
    label = source_label(name, connections(project_dir)[name], locale)
    log_audit(conn, user=str(user.get("username") or "local"), action="source_renamed", resource=f"source:{name}", detail=label,
              ip_address=request.client.host if request.client else None)
    return {"label": label}


class OftenRequest(BaseModel):
    selected: Literal["daily", "weekly", "hourly", "manual"]


@router.put("/api/simple/sources/{name}/often")
def set_source_often(name: str, request: Request, req: OftenRequest) -> dict:
    """How often the source is loaded by itself. The sources that are loaded together with it follow."""
    _require_enabled()
    user = _require_permission(request, "execute")
    from havn.engine.ingest_sources import project_sources
    from havn.engine.wizard import loading_times
    from havn.engine.wizard.access import is_own_file, may_connect

    entry = project_sources(_get_project_dir()).get(name)
    if entry is None:
        raise HTTPException(404, "Source not found")
    if not may_connect(user) and not is_own_file(entry, user):
        raise HTTPException(403, "Only an administrator can change this source")
    try:
        loading_times.change(_get_project_dir(), _get_config(), name, req.selected)
    except ValueError:
        raise HTTPException(409, "Another job loads this source. Change the time there") from None
    return loading_times.of_sources(_get_project_dir())[name]


@router.get("/api/simple/sources/{name}/contents")
def get_source_contents(name: str, request: Request, conn: DbConnReadOnly) -> dict:
    """What came in from a source, table by table, to tick off against the system or the file it came from."""
    _require_enabled()
    user = _require_permission(request, "read")
    from havn.engine.wizard.contents import table_contents
    from havn.engine.wizard.flows import spreadsheet
    from havn.engine.wizard.flows.new_source import _table_label
    from havn.engine.wizard import answers, library

    entry, loaded = _source_tables(conn, name)
    if not entry:
        raise HTTPException(404, "Source not found")
    locale, withheld = _locale(request), _counts_withheld(user, conn)
    src = library.source(str(entry.get("connector") or ""))
    parts = {p["table"]: p for p in spreadsheet.parts_of(entry)}
    out = []
    for t in loaded:
        part = parts.get(t["name"]) or {}
        label = part.get("label") or (entry.get("label") if src and src.one_table else None) or _table_label(src, t["name"], locale)
        if withheld(f"{t['schema']}.{t['name']}"):
            out.append({"schema": t["schema"], "name": t["name"], "label": label, "withheld": True})
            continue
        got = table_contents(conn, t["schema"], t["name"], partial(answers.read_rows, conn, user=user), file=entry.get("connector") == spreadsheet.CONNECTOR)
        for s in got.get("sums") or []:
            s["label"] = (part.get("columns") or {}).get(s["column"]) or s["column"]
            s["sum"] = _json(s["sum"])
        out.append({k: _json(v) if k != "sums" else v for k, v in got.items()} | {"label": label})
    return {"tables": out}


@router.get("/api/simple/sources/{name}/visibility")
def get_visibility(name: str, request: Request, conn: DbConnReadOnly) -> dict:
    """The columns of a source's tables. ``name`` is the source's, or ``schema.table`` for a table without one."""
    _require_enabled()
    _require_permission(request, "manage_users")
    _, props = _visibility_props(conn, name, _locale(request))
    return props


class VisibilityRequest(BaseModel):
    decisions: dict[str, dict[str, Any]]
    #: By table, the hidden columns that people may still see on the simple view's pages.
    people: dict[str, list[str]] | None = None


@router.put("/api/simple/sources/{name}/visibility")
def put_visibility(name: str, body: VisibilityRequest, request: Request, conn: DbConn) -> dict:
    """Save decisions with the wizard step's validation; the pack's bronze views follow."""
    _require_enabled()
    user = _require_permission(request, "manage_users")
    from fastapi.responses import JSONResponse

    from havn.engine.ai.gate import set_visibility
    from havn.engine.wizard import library
    from havn.engine.wizard.flows import spreadsheet
    from havn.engine.wizard.flows.new_source import apply_pack_visibility
    from havn.engine.wizard.steps import FieldErrors, validate_answer

    locale = _locale(request)
    entry, props = _visibility_props(conn, name, locale)
    step = {"component": "column_review", "props": props, "actions": [{"id": "save", "kind": "primary"}]}
    try:
        values = validate_answer(step, "save", {"decisions": body.decisions, "people": body.people}, None, locale)
    except FieldErrors as e:
        return JSONResponse(status_code=400, content={"field_errors": e.errors})
    username = str(user.get("username") or "local")
    reasons = {f"{t['schema']}.{t['name']}": {c["name"]: c.get("reason_code") for c in t["columns"]}
               for t in props["tables"]}
    fixed = {f"{t['schema']}.{t['name']}": {c["name"] for c in t["columns"] if c.get("fixed")} for t in props["tables"]}
    for key, decisions in values["decisions"].items():
        schema, table = key.split(".", 1)
        decisions = {c: v for c, v in decisions.items() if c not in fixed[key]}
        set_visibility(conn, schema, table, decisions, username, reasons=reasons.get(key),
                       people=(values.get("people") or {}).get(key), project_dir=_get_project_dir())
    src = library.source(entry.get("connector") or "")
    if src and src.pack_visibility:
        apply_pack_visibility(conn, src, username)
    if entry.get("views"):
        spreadsheet.apply_view_visibility(conn, entry, username)
    _, saved = _visibility_props(conn, name, locale)
    return saved


# ---------------------------------------------------------------------------
# Settings: who may use this, and what the language model has cost
# ---------------------------------------------------------------------------

#: What a person may do here, and the role that is in the engineer view.
MAY = {"see": "viewer", "ask": "editor", "connect": "admin"}


@router.get("/api/simple/settings")
def simple_settings(request: Request, conn: DbConn) -> dict:
    """What the settings page shows. Anyone may open it; people and usage are for an administrator."""
    _require_enabled()
    user = _require_permission(request, "read")
    from havn.server.deps import _get_auth_enabled

    if not _has(user, "manage_users"):
        return {"can_manage": False, "logins": _get_auth_enabled()}
    from havn.engine.auth import list_users
    from havn.engine.no_python import is_no_python
    from havn.engine.wizard import who_sees
    from havn.engine.wizard.access import is_simple_only
    from havn.engine.wizard.config import provider_name

    may = {role: what for what, role in MAY.items()}
    limited = {u["username"] for u in who_sees.limited(conn)}
    people = [{"username": u["username"], "name": u["display_name"], "may": may.get(u["role"], "see"), "simple_only": is_simple_only(u),
               "code": not (is_simple_only(u) or is_no_python(u)),
               "limited": u["username"] in limited}
              for u in list_users(conn)]
    return {"can_manage": True, "logins": _get_auth_enabled(), "people": people,
            "model": provider_name(_get_config()), "usage": simple_usage(request, conn)}


class MailRequest(BaseModel):
    kind: str = Field(max_length=20)
    address: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=500)
    host: str | None = Field(default=None, max_length=253)
    port: int | None = Field(default=None, ge=1, le=65535)


@router.get("/api/simple/settings/mail")
def get_mail(request: Request) -> dict:
    """The mail account e-mail is sent from, without its password."""
    _require_enabled()
    _require_permission(request, "manage_users")
    from havn.engine.wizard import mailing

    return mailing.state(_get_config())


@router.put("/api/simple/settings/mail")
def set_mail(body: MailRequest, request: Request, conn: DbConn) -> dict:
    """Send e-mail from this account from now on. A trial goes to the account itself first, and nothing is kept when it is not taken."""
    _require_enabled()
    user = _require_permission(request, "manage_users")
    from havn.engine.audit import log_audit
    from havn.engine.reports import ReportError, validate_recipients
    from havn.engine.wizard import mailing
    from havn.server.deps import _clear_config_cache

    try:
        (address,) = validate_recipients({"email": [body.address.strip()]})["email"]
        # Google shows an app password in groups with spaces between them.
        smtp = mailing.account(body.kind, address, "".join(body.password.split()) if body.kind == "gmail" else body.password, body.host, body.port)
    except (ReportError, ValueError) as e:
        raise HTTPException(400, str(e)) from None
    if problem := mailing.trial(smtp, address, _company(), _locale(request)):
        raise HTTPException(502, problem)
    try:
        mailing.keep(_get_project_dir(), smtp)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    _clear_config_cache()
    log_audit(conn, user=str(user.get("username") or "local"), action="mail_account_set", resource="reports.smtp", detail=f"{address} at {smtp.host}",
              ip_address=request.client.host if request.client else None)
    return mailing.state(_get_config())


@router.post("/api/simple/settings/mail/trial")
def try_mail(request: Request) -> dict:
    """Send a trial to the account e-mail is sent from."""
    _require_enabled()
    _require_permission(request, "manage_users")
    from havn.engine.wizard import mailing

    config = _get_config()
    if not (now := mailing.state(config))["set_up"]:
        raise HTTPException(409, "Email is not set up here")
    if problem := mailing.trial(config.reports.smtp, now["address"], _company(), _locale(request)):
        raise HTTPException(502, problem)
    return {"to": now["address"]}


@router.delete("/api/simple/settings/mail")
def forget_mail(request: Request, conn: DbConn) -> dict:
    """Send no e-mail from here any more."""
    _require_enabled()
    user = _require_permission(request, "manage_users")
    from havn.engine.audit import log_audit
    from havn.engine.wizard import mailing
    from havn.server.deps import _clear_config_cache

    mailing.forget(_get_project_dir())
    _clear_config_cache()
    log_audit(conn, user=str(user.get("username") or "local"), action="mail_account_removed", resource="reports.smtp",
              ip_address=request.client.host if request.client else None)
    return mailing.state(_get_config())


class LogoRequest(BaseModel):
    #: A PNG or a JPEG as a ``data:`` address. None takes the logo away.
    picture: str | None = Field(default=None, max_length=2_000_000)


@router.get("/api/simple/logo")
def get_logo(request: Request) -> dict:
    """The company's logo, for the pages that show it."""
    _require_enabled()
    _require_permission(request, "read")
    from havn.engine import logo

    return {"logo": logo.load(_get_project_dir())}


@router.put("/api/simple/logo")
def put_logo(body: LogoRequest, request: Request, conn: DbConn) -> dict:
    _require_enabled()
    user = _require_permission(request, "manage_users")
    from havn.engine import logo
    from havn.engine.audit import log_audit
    from havn.engine.dashboards.stills import PictureError
    from havn.engine.wizard.copy import t

    try:
        kept = logo.save(_get_project_dir(), body.picture)
    except PictureError as e:
        raise HTTPException(400, t(str(e), _locale(request)))
    log_audit(conn, user=str(user.get("username") or "local"), action="logo_changed", resource="simple/logo", detail="set" if kept else "removed",
              ip_address=request.client.host if request.client else None)
    return {"logo": kept}


@router.get("/api/simple/rules")
def simple_rules(request: Request, conn: DbConn) -> dict:
    """What words mean here, which accounts a group holds, and what else is decided for every number. Anyone may read them."""
    _require_enabled()
    user = _require_permission(request, "read")
    from havn.engine import locked_months
    from havn.engine.dashboards.windows import workspace_today
    from havn.engine.governance.viewer import on_page
    from havn.engine.git import is_git_repo
    from havn.engine.wizard import house, rules

    project_dir = _get_project_dir()
    return {**rules.load(project_dir), "accounts": rules.accounts(conn, project_dir, on_page(user)),
            "can_change": _has(user, "write"), "can_manage": _has(user, "manage_users"), "house": house.load(project_dir), "in_git": is_git_repo(project_dir), "other_weeks": rules.other_weeks(project_dir, _locale(request)),
            "locked": locked_months.described(conn, workspace_today(_get_config()))}


class RulesRequest(BaseModel):
    words: list[dict[str, str]] = Field(max_length=200)
    groups: list[dict[str, str]] = Field(max_length=200)
    #: ``{"words", "groups"}`` as they were on the page. What others have changed since is kept, unless it is the same line.
    was: dict[str, list[dict[str, str]]] | None = None


@router.put("/api/simple/rules")
def save_rules(body: RulesRequest, request: Request):
    _require_enabled()
    user = _require_permission(request, "write")
    from fastapi.responses import JSONResponse

    from havn.engine import clash
    from havn.engine.audit import log_audit
    from havn.engine.wizard import rules
    from havn.engine.wizard.copy import t
    from havn.server.deps import _get_shared_conn

    try:
        was, wanted = body.was, {"words": body.words, "groups": body.groups}
        mine = rules.changed(was, wanted) if was else {}
        with clash.saving("rules", _called(user), {k: v[0] for k, v in mine.items()} if was else None, lambda: rules.by_line(rules.load(_get_project_dir()), mine),
                          {k: v[1] for k, v in mine.items()}):
            if was:
                wanted = rules.joined(was, wanted, rules.load(_get_project_dir()))
            kept = rules.save(_get_project_dir(), wanted["words"], wanted["groups"])
    except rules.RulesError as e:
        return JSONResponse(status_code=400, content={"field_errors": {at: t(key, _locale(request), **values) for at, (key, values) in e.fields.items()}})
    cursor = _get_shared_conn().cursor()
    try:
        log_audit(cursor, user=str(user.get("username") or "local"), action="rules_change", resource="simple/rules.yml",
                  detail=f"{len(kept['words'])} words, {len(kept['groups'])} groups")
    finally:
        cursor.close()
    return kept


class HouseRequest(BaseModel):
    #: A group of fewer people than this is not shown. 0 shows every group.
    smallest_group: int | None = None
    #: The day a week begins on, 0 for Monday.
    week_starts: int | None = None
    #: Every question shows how it will be calculated before it is.
    plan_first: bool | None = None
    #: The invoice a payment is counted against: the one it was posted on, or the customer's oldest.
    payments: str | None = Field(default=None, max_length=20)
    #: A saved answer is committed, where the project has a Git repository.
    commit_answers: bool | None = None
    #: What the page had in those of them that are changed.
    was: dict[str, Any] | None = None


@router.put("/api/simple/settings/house")
def save_house(body: HouseRequest, request: Request):
    """What the workspace has decided about its numbers. An administrator chooses, but for what is one of the rules."""
    _require_enabled()
    user = _require_permission(request, "write" if body.model_fields_set <= {"week_starts", "payments", "was"} else "manage_users")
    from fastapi.responses import JSONResponse

    from havn.engine import clash
    from havn.engine.audit import log_audit
    from havn.engine.wizard import house
    from havn.engine.wizard.copy import t
    from havn.server.deps import _get_shared_conn

    changes = body.model_dump(exclude_unset=True, exclude={"was"})
    asked = dict(changes)
    if not changes:
        # A setting there is no longer changes nothing.
        return house.load(_get_project_dir())
    before = house.load(_get_project_dir())["payments"]
    if changes.get("payments", before) != before:
        changes["payments_changed"] = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                       "by": str(user.get("display_name") or user.get("username") or "local").strip(), "before": before}
    try:
        with clash.saving("house", _called(user), body.was, lambda: house.load(_get_project_dir()), asked):
            kept = house.save(_get_project_dir(), changes)
    except house.HouseError as e:
        return JSONResponse(status_code=400, content={"field_errors": {str(e).partition(".")[2]: t(str(e), _locale(request))}})
    cursor = _get_shared_conn().cursor()
    try:
        log_audit(cursor, user=str(user.get("username") or "local"), action="numbers_settings_change", resource="simple/settings.yml",
                  detail=", ".join(f"{k}={v}" for k, v in changes.items())[:2000])
    finally:
        cursor.close()
    return kept


class LockRequest(BaseModel):
    #: The last locked month, YYYY-MM. None locks nothing.
    month: str | None = Field(default=None, max_length=7)


@router.put("/api/simple/settings/locked")
def lock_months(body: LockRequest, request: Request):
    """Let the figures of the months up to one of them stand still in answers, dashboards and reports."""
    _require_enabled()
    user = _require_permission(request, "write")
    from fastapi.responses import JSONResponse

    from havn.engine import locked_months
    from havn.engine.audit import log_audit
    from havn.engine.dashboards.windows import workspace_today
    from havn.engine.wizard.copy import t
    from havn.server.deps import _get_shared_conn

    today, who = workspace_today(_get_config()), str(user.get("username") or "local")
    cursor = _get_shared_conn().cursor()
    try:
        if body.month is not None and body.month not in locked_months.described(cursor, today)["months"]:
            return JSONResponse(status_code=400, content={"field_errors": {"locked_month": t("house.locked_month", _locale(request))}})
        locked_months.lock(cursor, _get_project_dir(), _metrics(), body.month, who)
        log_audit(cursor, user=who, action="months_lock" if body.month else "months_unlock", resource="answers", detail=body.month or "")
        return locked_months.described(cursor, today)
    finally:
        cursor.close()


class InviteRequest(BaseModel):
    username: str = Field(default="", max_length=100)
    name: str | None = Field(default=None, max_length=200)
    may: Literal["see", "ask", "connect"] = "see"
    simple_only: bool = True


@router.post("/api/simple/people")
def invite_person(body: InviteRequest, request: Request, conn: DbConn):
    """Make a login for a person. The password is made here and is in this one answer, and nowhere else."""
    _require_enabled()
    admin = _require_permission(request, "manage_users")
    from havn.server.deps import _get_auth_enabled

    if not _get_auth_enabled():
        # The first login of a server is made at setup, as its administrator. One made here would take that place.
        raise HTTPException(409, "This server runs without logins")
    import re

    from fastapi.responses import JSONResponse

    from havn.engine.audit import log_audit
    from havn.engine.auth import GIVEN_PASSWORD, create_user, list_users, make_password, set_user_attributes
    from havn.engine.wizard.access import ATTRIBUTE
    from havn.engine.wizard.copy import t

    username, locale = body.username.strip(), _locale(request)
    key = ("invite.no_username" if not username else "invite.bad_username" if not re.fullmatch(r"[a-zA-Z0-9_.-]+", username)
           else "invite.taken" if any(u["username"].lower() == username.lower() for u in list_users(conn)) else None)
    if key:
        return JSONResponse(status_code=400, content={"field_errors": {"username": t(key, locale, username=username)}})
    password = make_password()
    conn.execute("BEGIN")
    try:
        # In one step, so there is never a moment when the login exists without its limit.
        create_user(conn, username, password, MAY[body.may], (body.name or "").strip() or None)
        set_user_attributes(conn, username, {GIVEN_PASSWORD: True, **({ATTRIBUTE: True} if body.simple_only else {})})
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    log_audit(conn, user=admin["username"], action="user_create", resource=username,
              detail=f"role={MAY[body.may]}" + (f" {ATTRIBUTE}=true" if body.simple_only else ""),
              ip_address=request.client.host if request.client else None)
    return {"username": username, "password": password}


@router.post("/api/simple/people/{username}/password-link")
def make_password_link(username: str, request: Request, conn: DbConn) -> dict:
    """A link for somebody who has forgotten their password. The key is in this one answer, and nowhere else."""
    _require_enabled()
    admin = _require_permission(request, "manage_users")
    from havn.engine import password_links
    from havn.engine.audit import log_audit
    from havn.server.deps import _get_auth_enabled

    if not _get_auth_enabled():
        raise HTTPException(409, "This server runs without logins")
    made = password_links.make(conn, username, admin["username"])
    if made is None:
        raise HTTPException(404, "There is no such person here")
    log_audit(conn, user=admin["username"], action="user_update", resource=username, detail="password link made",
              ip_address=request.client.host if request.client else None)
    # After the "#", where a browser keeps it to itself: it is in no log of a server on the way.
    return {"path": f"/simple/new-password#{made[0]}", "hours": password_links.HOURS}


class MayRequest(BaseModel):
    may: Literal["see", "ask", "connect"] | None = None
    #: Only the simple view, where nobody runs code of their own.
    simple_only: bool | None = None


@router.put("/api/simple/people/{username}")
def change_what_a_person_may(username: str, body: MayRequest, request: Request, conn: DbConn) -> dict:
    """What another person may do here. Your own access is changed by somebody else, so nobody locks themselves out."""
    _require_enabled()
    admin = _require_permission(request, "manage_users")
    from havn.server.routes.auth import UpdateUserRequest, update_user_endpoint

    if username == admin["username"]:
        raise HTTPException(409, "Another administrator has to change what you may do")
    if body.simple_only is not None:
        from havn.engine.wizard.access import ATTRIBUTE
        from havn.server.routes.governance import AttributesUpdate, set_user_attributes_endpoint

        kept = {k: v for k, v in (_limited_person(conn, username).get("attributes") or {}).items() if k != ATTRIBUTE}
        set_user_attributes_endpoint(request, username, AttributesUpdate(attributes={**kept, **({ATTRIBUTE: True} if body.simple_only else {})}), conn)
    if body.may is None:
        return {"status": "updated"}
    return update_user_endpoint(request, username, UpdateUserRequest(role=MAY[body.may]), conn)


class SeesRequest(BaseModel):
    table: str = Field(max_length=400)
    rows: Literal["all", "some", "none"]
    column: str | None = Field(default=None, max_length=200)
    #: As :func:`person_choices` labels them.
    values: list[str] = Field(default_factory=list, max_length=300)


def _limited_person(conn, username: str) -> dict:
    from havn.engine.auth import list_users

    person = next((u for u in list_users(conn) if u["username"] == username), None)
    if person is None:
        raise HTTPException(404, "User not found")
    return person


def _sees_page(conn, person: dict, locale: str) -> dict:
    from havn.engine.no_python import is_no_python
    from havn.engine.wizard import who_sees
    from havn.engine.wizard.access import is_simple_only

    # Whoever runs code on the server reads its files, and an administrator is not limited by any policy.
    free = "connect" if person["role"] == "admin" else "code" if person["role"] == "editor" and not (is_simple_only(person) or is_no_python(person)) else None
    return {"username": person["username"], "name": person["display_name"] or person["username"], "free": free,
            **who_sees.page(conn, _get_project_dir(), person, locale)}


@router.get("/api/simple/people/{username}/sees")
def what_a_person_sees(username: str, request: Request, conn: DbConn) -> dict:
    """Which rows of each source somebody sees."""
    _require_enabled()
    _require_permission(request, "manage_users")
    return _sees_page(conn, _limited_person(conn, username), _locale(request))


@router.get("/api/simple/people/{username}/sees/choices")
def person_choices(username: str, table: str, request: Request, conn: DbConn) -> dict:
    """The columns, with their values, that somebody's rows of ``table`` can be picked by."""
    _require_enabled()
    _require_permission(request, "manage_users")
    from havn.engine.wizard import who_sees

    known = who_sees.tables(conn, _get_project_dir(), _locale(request))
    if table not in known:
        raise HTTPException(404, "Table not found")
    return {"columns": [{**c, "values": [{"label": v["label"], "rows": v["rows"]} for v in c["values"]]}
                        for c in who_sees.choices(conn, table, known[table]["columns"])]}


@router.put("/api/simple/people/{username}/sees")
def decide_what_a_person_sees(username: str, body: SeesRequest, request: Request, conn: DbConn) -> dict:
    """Every row of a source, none of them, or those with one of some values. It holds in every place the person can read."""
    _require_enabled()
    admin = _require_permission(request, "manage_users")
    from havn.engine.audit import log_audit
    from havn.engine.wizard import who_sees

    person, locale = _limited_person(conn, username), _locale(request)
    if person["role"] == "admin":
        raise HTTPException(409, "An administrator sees everything")
    known = who_sees.tables(conn, _get_project_dir(), locale)
    if body.table not in known:
        raise HTTPException(404, "Table not found")
    rule: dict[str, Any] = {"rows": body.rows}
    if body.rows == "some":
        column = next((c for c in who_sees.choices(conn, body.table, known[body.table]["columns"]) if c["name"] == body.column), None)
        spelled = [s for v in (column or {}).get("values", []) if v["label"] in body.values for s in v["spelled"]]
        if not spelled:
            raise HTTPException(400, "Choose at least one value")
        rule.update(column=column["name"], values=spelled)
    who_sees.decide(conn, username, person["role"], body.table, rule, known, admin["username"])
    log_audit(conn, user=admin["username"], action="row_policy_person", resource=username,
              detail=f"{body.table}: {body.rows}{f' of {body.column}' if body.rows == 'some' else ''}")
    return _sees_page(conn, person, locale)


@router.delete("/api/simple/people/{username}")
def remove_a_person(username: str, request: Request, conn: DbConn) -> dict:
    """Take away somebody else's login. The answers and dashboards that person made stay."""
    _require_enabled()
    admin = _require_permission(request, "manage_users")
    from havn.server.routes.auth import delete_user_endpoint

    if username == admin["username"]:
        raise HTTPException(409, "Another administrator has to remove your login")
    return delete_user_endpoint(request, username, conn)


class PasswordRequest(BaseModel):
    current: str = Field(default="", max_length=500)
    new: str = Field(default="", max_length=500)


@router.put("/api/simple/password")
def change_own_password(body: PasswordRequest, request: Request, conn: DbConn):
    """A new password for whoever is signed in. Their other sessions end, and this one goes on."""
    _require_enabled()
    user = _require_permission(request, "read")
    from fastapi.responses import JSONResponse

    from havn.engine.audit import log_audit
    from havn.engine.auth import MIN_PASSWORD_LENGTH, chose_own_password, is_password_of, update_user
    from havn.engine.wizard.copy import t
    from havn.server.deps import (
        _check_login_user_limit,
        _get_auth_enabled,
        _release_rate_limit,
        invalidate_token_cache,
    )

    if not _get_auth_enabled():
        raise HTTPException(409, "This server runs without logins")
    username, locale = user["username"], _locale(request)
    if len(body.new) < MIN_PASSWORD_LENGTH:
        return JSONResponse(status_code=400, content={"field_errors": {
            "new": t("password.short", locale, least=MIN_PASSWORD_LENGTH)}})
    guesses = _check_login_user_limit(username, request.client.host if request.client else None)
    if not is_password_of(conn, username, body.current):
        return JSONResponse(status_code=400, content={"field_errors": {"current": t("password.wrong", locale)}})
    _release_rate_limit(guesses)
    token = request.headers.get("authorization", "").removeprefix("Bearer ") or None
    update_user(conn, username, password=body.new, keep_token=token)
    chose_own_password(conn, username)
    invalidate_token_cache()
    log_audit(conn, user=username, action="user_update", resource=username, detail="password=changed",
              ip_address=request.client.host if request.client else None)
    return {"status": "updated"}


@router.get("/api/simple/usage")
def simple_usage(request: Request, conn: DbConn) -> dict:
    _require_enabled()
    _require_permission(request, "manage_users")
    from havn.engine.wizard import warehouse

    cap = _wizard_config().monthly_token_cap
    used = warehouse.month_tokens(conn)
    return {
        "month": warehouse.month_start().strftime("%Y-%m"),
        "models": warehouse.usage_by(conn),
        "tokens": used,
        "questions": warehouse.month_questions(conn),
        "cap": cap,
        "cap_reached": bool(cap and used >= cap),
    }

