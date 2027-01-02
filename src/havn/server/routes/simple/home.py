"""The simple view's front page, and what it says of the last load."""

from __future__ import annotations

import logging
import re
from contextlib import nullcontext
from functools import partial
from types import SimpleNamespace

from fastapi import APIRouter, HTTPException, Request

from havn import parts
from havn.engine.client_gone import gone
from havn.engine.ai.gate import speaks_of_people
from havn.engine.dashboards import numbered, remembered
from havn.engine.governance.catalog import pinned
from havn.engine.governed_query import QueryIdentity
from havn.engine.no_python import is_no_python
from havn.engine.wizard import asked_for, house, library, registry, sessions, warehouse
from havn.engine.wizard.access import is_own_file, may_connect
from havn.engine.wizard.copy import COPY, pick
from havn.engine.wizard.flows import load_source, spreadsheet
from havn.engine.wizard.flows.new_source import company_text, source_label
from havn.engine.wizard.numbers import first_number, hidden, small_groups, yesterday
from havn.engine.wizard.plans import plan
from havn.engine.wizard.plans.plan import caveat
from havn.engine.wizard.saved import answers, asked_before, front_page
from havn.engine.wizard.sources import loading_times, own_totals
from havn.server.deps import DbConnReadOnly, counts_withheld_from, get_config, get_project_dir
from havn.server.deps import require_simple_permission as _require_permission
from havn.server.routes import judgements
from havn.server.routes.simple.base import (
    PREVIEW_ROWS,
    as_json,
    has_all,
    headline_of,
    last_built_of,
    last_sync_of,
    locale_of,
    may_send_mail,
    metrics_here,
    on_a_card,
    over_time_of,
    read_for,
    require_enabled,
    run_jobs,
    running_jobs,
    stamp_of,
    what_exists,
    with_times,
    wizard_config,
    would_overwrite,
)
from havn.server.routes.simple.by_hand import ByHand, save_by_hand
from havn.server.wizard_runtime import ServerRuntime

logger = logging.getLogger("havn.server.simple")

router = APIRouter()

#: Work that has a page of its own to go back to.
_NOT_ON_HOME = ("explain_answer", "ask_about", "draft_report", "look_through", "tidy_models", "place_accounts")

#: How many ready questions stand under the field on the first page.
READY_QUESTIONS = 4


@router.get("/api/simple/config")
def simple_config() -> dict:
    return wizard_config().public()


@router.get("/api/simple/home")
def simple_home(request: Request, conn: DbConnReadOnly, quick: bool = False) -> dict:
    """The front page. With ``quick`` the answers come without their numbers, marked ``pending``, when those have to be worked out."""
    require_enabled()
    user = _require_permission(request, "read")
    from havn.engine.dashboards.windows import workspace_today
    from havn.engine.wizard.config import model_name
    from havn.server.routes.simple.reports import drafts_to_review

    project_dir = get_project_dir()
    locale = locale_of(request)
    about = _telling(conn, project_dir)
    with pinned():
        key = remembered.key_for(conn, project_dir, QueryIdentity.from_user(user, source="simple view"), "home", locale,
                                 workspace_today(get_config())) if remembered.enabled() else None
        kept = remembered.get(key)
        if kept is None:
            kept = _home(conn, user, locale, numbers=not quick)
            if not kept.get("pending"):
                remembered.put(key, kept)
        there = front_page.answers_of(project_dir, user)
        return {
            "workspace": {"name": getattr(get_config(), "name", None) or project_dir.name},
            "can_connect": may_connect(user),
            # Files of one's own; the flow says the rest when it is opened. What brings a file or a source in is a script.
            "can_upload": has_all(user, "write", "execute"),
            "asked": [{k: r.get(k) for k in ("id", "at", "name", "what", "share")} for r in asked_for.waiting(project_dir)] if may_connect(user) else [],
            "can_ask": has_all(user, "write", "execute"),
            "can_load": has_all(user, "execute") and not is_no_python(user),
            "can_mail": has_all(user, "write") and may_send_mail(user),
            # Who gets the question, for the line at somebody's first one.
            "claude": model_name(get_config()) == "Claude",
            **kept,
            "answers": [{**a, "front": there.get(a["slug"])} for a in kept["answers"]],
            "made": what_exists(conn, user),
            "sources": with_times(conn, kept["sources"]),
            "first_number": _first_number(conn, user, first=not kept["answers"], locale=locale),
            "late": _late(conn, has_all(user, "execute") and not is_no_python(user)),
            "ready": _ready_questions(conn, locale) if has_all(user, "write", "execute") else [],
            "open_sessions": [
                {"id": s.id, "kind": s.kind, "state": s.state, "updated_at": s.updated_at, **about(s)}
                for s in sessions.list_open(project_dir, str(user.get("username"))) if s.kind not in _NOT_ON_HOME
            ] if not user.get("viewed_by") else [],
            "recent": asked_before.asked(project_dir, str(user.get("username")), locale,
                                         about) if not user.get("viewed_by") else [],
            "review": drafts_to_review(conn, user),
            "judge": judgements.waiting(conn, user),
            **{k: v for more in parts.brought("on_front_page") for k, v in more(request, user).items()},
            # For those who have done it before, the way there is beside the question.
            "by_hand": any(a.get("origin") == "by_hand" and not a.get("followed") and a.get("created_by") == user.get("username") for a in answers.list_answers(project_dir)),
        }


@router.get("/api/simple/menu")
def menu(request: Request, conn: DbConnReadOnly) -> dict:
    """What there is of each kind to look at, for the line at the top: it leads to nothing that is empty."""
    require_enabled()
    return what_exists(conn, _require_permission(request, "read"))


def _late(conn, may_load: bool = False) -> dict | None:
    """That yesterday is not loaded yet, for the line about it. None when it is, or nothing here goes by the day.

    ``loading`` is whether it is on its way now, and ``starts`` whether the page may set it going: it loads by itself,
    and has not been tried today because somebody opened the page.
    """
    from havn.engine.dashboards.windows import workspace_today

    project_dir, today = get_project_dir(), workspace_today(get_config())
    try:
        if (found := yesterday.missing(conn, project_dir, today)) is None:
            return None
        return {**found, "loading": _loading_yesterday(), "starts": may_load and bool(loading_times.on_opening(project_dir, found["sources"], today.isoformat()))}
    except Exception:  # noqa: BLE001 - the numbers are what the page is for
        logger.warning("Whether yesterday is loaded could not be told", exc_info=True)
        return None


def _loading_yesterday() -> bool:
    """Whether the sales of a day are being loaded now, by one of the jobs or because somebody asked for it."""
    project_dir = get_project_dir()
    if yesterday.loading_by_hand(project_dir):
        return True
    if not (running := running_jobs()):
        return False
    return any(yesterday.loading(project_dir, str(entry.get("script") or "")) & set(running) for _, entry, _ in yesterday.sources_of(project_dir))


@router.get("/api/simple/yesterday")
def yesterday_state(request: Request) -> dict:
    """Whether yesterday is on its way, for the page that waits for it."""
    require_enabled()
    _require_permission(request, "read")
    return {"loading": _loading_yesterday()}


@router.post("/api/simple/yesterday")
def load_yesterday(request: Request, conn: DbConnReadOnly) -> dict:
    """Load yesterday in the background, because somebody opened the front page before it was there. At most once a day for each source."""
    require_enabled()
    user = _require_permission(request, "execute")
    from havn.engine.dashboards.windows import workspace_today

    project_dir, today = get_project_dir(), workspace_today(get_config())
    late = None if is_no_python(user) else yesterday.missing(conn, project_dir, today)
    if not late or not (names := loading_times.on_opening(project_dir, late["sources"], today.isoformat())):
        return {"loading": _loading_yesterday()}
    # One source that is down does not hold the others.
    run_jobs(names, user, all_of_them=True)
    loading_times.was_opened(project_dir, late["sources"], today.isoformat())
    return {"loading": True}


def _first_number(conn, user: dict, first: bool, locale: str = "nb") -> dict | None:
    from havn.engine.dashboards.windows import workspace_today

    try:
        if not first_number.on_front(get_project_dir(), first):
            return None
        if got := first_number.shown(conn, get_project_dir(), user, workspace_today(get_config()), locale):
            first_number.stands(get_project_dir())
        return got
    except Exception:  # noqa: BLE001 - the page has a question field without it
        if not gone():
            logger.warning("No first number for the front page", exc_info=True)
        return None


@router.post("/api/simple/first-number")
def follow_first_number(request: Request) -> dict:
    """Keep the number havn chose as an answer: the same amount from the same place, with its days or months."""
    require_enabled()
    user = _require_permission(request, "write")

    with ServerRuntime().read_cursor() as conn:
        got = _first_number(conn, user, first=True) if conn is not None else None
    if got is None:
        raise HTTPException(404, "The number is not there any more")
    saved = save_by_hand(ByHand(**first_number.following(got["from"])), user, locale_of(request),
                          title=COPY[f"first.{got['from']}"], word=COPY["first.word"])
    # The answer stands there with the same number from now on.
    house.save(get_project_dir(), {"first_number": False})
    return {"slug": saved}


@router.delete("/api/simple/first-number")
def take_away_first_number(request: Request) -> dict:
    """The number havn chose for the front page is not wanted."""
    require_enabled()
    _require_permission(request, "write")

    house.save(get_project_dir(), {"first_number": False})
    return {"status": "ok"}


@router.delete("/api/simple/asked/{ask_id}")
def take_away_asked(ask_id: str, request: Request) -> dict:
    """An administrator is done with what somebody asked for."""
    require_enabled()
    _require_permission(request, "manage_secrets")

    if not asked_for.take_away(get_project_dir(), ask_id):
        raise HTTPException(404, "Not found")
    return {"status": "ok"}


@router.get("/api/simple/data-use")
def data_use(request: Request, conn: DbConnReadOnly) -> dict:
    """What a person needs to know about where the data is, who sees it and what the language model gets."""
    require_enabled()
    _require_permission(request, "read")

    from havn.engine.wizard.config import model_name

    config = get_config()
    name = model_name(config)
    return {"model": name, "company": "Anthropic" if name == "Claude" else None, "results": wizard_config().share_results,
            "administrators": asked_for.administrators(SimpleNamespace(read_cursor=lambda: nullcontext(conn)))}


def _telling(conn, project_dir):
    """What the front page says of an unfinished piece of work: ``{"about": words}``, or ``{"about": None, "private": True}``
    when it is about columns that are hidden there. The screen may be seen by others, and the work itself is a press away."""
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
    words = " ".join(str(session.data.get("goal") or session.data.get("title") or "").split())
    # The front page is often open where others see it.
    if speaks_of_people(words):
        return None
    return (words if len(words) <= 80 else words[:79].rstrip() + "…") or None


def _preview(got: dict, a: dict, locale: str) -> dict:
    """The first rows, and how the names in the first column are shown where that is another way."""
    first, rows = got["columns"][:1], got["rows"][:PREVIEW_ROWS]
    called = {}
    if first and first[0] not in (got.get("masked") or []):
        texts = [r[0] for r in got["rows"] if isinstance(r[0], str)]
        called = numbered.names(texts, first[0] in (a.get("numbered") or []), locale, first[0])
    return {"columns": got["columns"], "rows": [[as_json(v) for v in r] for r in rows],
            "names": {r[0]: called[r[0]] for r in rows if r and r[0] in called}}


def _home(conn, user: dict, locale: str, numbers: bool = True) -> dict:
    """The sources and the answers with their numbers: what stays the same until the data or the rules change."""
    from havn.engine.ingest_sources import project_sources

    project_dir = get_project_dir()
    showcase = wizard_config().showcase
    sources = []
    withheld = counts_withheld_from(user, conn)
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
        _, ran, status = last_sync_of(conn, script)
        failed = status and status != "success"
        sources.append({
            "name": name,
            "connector": entry.get("connector"),
            "outside": bool(entry.get("outside")),
            "label": source_label(name, entry, locale),
            "tables": list(entry.get("tables") or []),
            "rows": rows,
            "last_sync_at": stamp_of(ran),
            "status": "failed" if failed else "ok" if status else "never",
            "problem": load_source.why(project_dir, name, entry, warehouse.last_error(conn, script), locale) if failed else None,
            "mine": is_own_file(entry, user),
            "replaceable": entry.get("connector") == spreadsheet.CONNECTOR,
            "has_login": load_source.has_login(entry),
            "has_tables": load_source.has_tables(entry),
            "test_server": bool(entry.get("test_server")) and not showcase,
            "sample": bool(getattr(library.source(entry.get("connector") or ""), "sample", False)) and not showcase,
            "company": company_text(entry.get("company"), locale),
            "books": own_totals.of_source(conn, list(entry.get("tables") or []), locale) if rows is not None else None,
        })

    metrics = metrics_here()
    items = []
    for a in answers.list_answers(project_dir):
        item = {"slug": a["slug"], "title": pick(a.get("title"), locale), "updated_at": a.get("created_at"),
                "status": "ok", "preview": None, "headline": None, "caveat": caveat(a, locale), "checks": []}
        items.append(item)
        if not numbers:
            continue
        stored = answers.load_checks(project_dir, a["slug"])
        try:
            a = over_time_of(conn, small_groups.guard(conn, project_dir, a, user), metrics, user, locale)
            item["time"] = (a.get("over") or {}).get("label")
            got = answers.read_answer(conn, a, metrics, user, locale, partial(read_for, locale=locale))
            item["preview"] = _preview(got, a, locale)
            item["headline"], item["bars"] = on_a_card(headline_of(conn, a, metrics, user, got, locale))
            item["chart"] = a.get("chart")
        except Exception:  # noqa: BLE001 - shown as a failed answer, logged for the engineer
            if not gone():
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
                item["updated_at"] = stamp_of(yesterday.loaded_at(conn, project_dir, a.get("sources") or []) or last_built_of(conn, models)) or item["updated_at"]

    return {
        # Tables a script or an engineer made can be asked about without any source connected here.
        "has_data": bool(warehouse.columns_in(conn, ("landing", "bronze", "silver", "gold"))),
        "sources": sources,
        "answers": items,
        "pending": bool(items) and not numbers,
    }


def _ready_questions(conn, locale: str) -> list[dict]:
    """Ready questions the data can answer and nobody has saved an answer to, the way a person asks them."""
    project_dir = get_project_dir()
    answered = {str(a.get("origin")) for a in answers.list_answers(project_dir)}
    columns = warehouse.source_columns(conn)
    out = []
    for pb in registry.all_playbooks(project_dir).values():
        if len(out) == READY_QUESTIONS:
            break
        if f"playbook:{pb.id}" in answered or not library.is_eligible(pb, columns) or would_overwrite(project_dir, pb.plan):
            continue
        examples = pb.examples.get(locale) or pb.examples.get("en") or []
        out.append({"id": pb.id,
                    "text": next((e for e in examples if e.endswith("?")), None) or pick(pb.plan.get("title"), locale)})
    return out
