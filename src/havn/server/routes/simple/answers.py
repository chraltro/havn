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
from datetime import date
from functools import partial
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from havn.engine import clash, links
from havn.engine.account_names import in_text
from havn.engine.ai.spec import QuerySpec, spec_of
from havn.engine.audit import log_audit
from havn.engine.dashboards import forms, remembered
from havn.engine.governance.catalog import pinned
from havn.engine.governance.viewer import on_page, unmasked
from havn.engine.governed_query import QueryIdentity
from havn.engine.transform.discovery import discover_all_models
from havn.engine.wizard import warehouse
from havn.engine.wizard.copy import pick
from havn.engine.wizard.flows.question.result import explanation, summed_columns
from havn.engine.wizard.numbers import hidden, sample_data, share_of_table, shared_time, small_groups, statement
from havn.engine.wizard.numbers.periods import MONTHS_IN, add_months
from havn.engine.wizard.plans import splitting
from havn.engine.wizard.plans.fixed_dates import without_another_time
from havn.engine.wizard.plans.plan import caveat_now, real_steps, summary_of
from havn.engine.wizard.saved import answers, deleted_answers, front_page, last_opened, leftovers, shown_on, sql_line
from havn.engine.wizard.sources import tables
from havn.engine.wizard.texts import explain
from havn.server.deps import (
    DbConn,
    DbConnReadOnly,
    get_config,
    get_project_dir,
    get_shared_conn,
    invalidate_config_cache,
)
from havn.server.deps import require_simple_permission as _require_permission
from havn.server.routes.simple.base import (
    MAX_TITLE,
    answer_or_404,
    anything_running,
    can_explain,
    changed_since,
    company_name,
    has_all,
    headline_of,
    job_failed,
    job_is_running,
    jobs_of,
    last_built_of,
    last_sync_of,
    locale_of,
    may_send_mail,
    metrics_here,
    name_of_person,
    names_alike,
    other_uses_of_name,
    outside_this_view,
    over_time_of,
    read_for,
    require_enabled,
    run_jobs,
    sources_here,
    stamp_of,
    table_of,
)

logger = logging.getLogger("havn.server.simple")
router = APIRouter()


# ---------------------------------------------------------------------------
# Answers
# ---------------------------------------------------------------------------


@router.get("/api/simple/answers/{slug}")
def get_answer(slug: str, request: Request, conn: DbConnReadOnly) -> dict:
    require_enabled()
    user = _require_permission(request, "read")

    a = answer_or_404(slug)
    locale = locale_of(request)
    user, time = as_asked(request, user, slug), request.query_params.get("time")
    body = page_of(conn, a, user, locale, time)
    body["refresh"]["running"] = job_is_running(a)
    last_opened.note(get_project_dir(), user, "answer", slug)
    return {**body, "front": slug in front_page.answers_of(get_project_dir(), user)}


def page_of(conn, a: dict, user: dict, locale: str, time: str | None = None) -> dict:
    """:func:`answer_page`, from memory when nothing it is read from has changed."""
    from havn.engine.dashboards.windows import workspace_today

    with pinned():
        key = remembered.key_for(conn, get_project_dir(), QueryIdentity.from_user(user, source="simple view"),
                                 "answer", a["slug"],
                                 locale, workspace_today(get_config()), *filter(None, [time])) if remembered.enabled() else None
        return remembered.remembered(key, lambda: answer_page(conn, a, user, locale, time))


def as_asked(request: Request, user: dict, slug: str) -> dict:
    """``user`` as they read this one page: an administrator who asks for it (``reveal``) sees the hidden values.

    Every reading is written in the audit log first. What cannot be written there is not shown.
    """
    from havn.engine.wizard.copy import t

    if not request.query_params.get("reveal"):
        return user
    if not has_all(user, "manage_users"):
        raise HTTPException(403, t("refused.reveal", locale_of(request)))
    cursor = get_shared_conn().cursor()
    try:
        log_audit(cursor, user=str(user.get("username") or "local"), action="hidden_values_shown", resource=f"answer:{slug}",
                  detail=request.url.path, ip_address=request.client.host if request.client else None)
    finally:
        cursor.close()
    return unmasked(user)


def _caveat(conn, a: dict, metrics: dict, user: dict, locale: str, head: dict | None, table: dict) -> str | None:
    own = caveat_now(conn, a, metrics, user, locale, figure=_stretch(head))
    return " ".join(filter(None, [own, shared_time.said(spec_of(a).metrics, metrics, table, locale)])) or None


def _syncs_behind(conn, a: dict) -> list[tuple]:
    """The last load of each source the answer reads."""
    from havn.engine.ingest_sources import project_sources

    read = {s.lower() for s in a.get("sources") or []}
    return [last_sync_of(conn, str(entry.get("script") or "")) for entry in project_sources(get_project_dir()).values()
            if any(f"landing.{table}".lower() in read for table in entry.get("tables") or [])]


def answer_page(conn, a: dict, user: dict, locale: str, time: str | None = None) -> dict:
    """The answer's page as it stays until the data, the rules or the answer change."""
    slug = a["slug"]
    metrics = metrics_here()
    a = over_time_of(conn, small_groups.guard(conn, get_project_dir(), a, user), metrics, user, locale, time)
    got = answers.read_answer(conn, a, metrics, user, locale, partial(read_for, locale=locale))
    stored = answers.load_checks(get_project_dir(), slug)
    synced = _syncs_behind(conn, a)
    loads = [loaded for loaded, _, _ in synced if loaded is not None]
    head = headline_of(conn, a, metrics, user, got, locale)
    got["whole"] = share_of_table.shares(conn, a, metrics, user, QuerySpec.from_dict(a["spec"]), got)
    got["by"] = share_of_table.subtotals(a, got)
    got["stops"] = statement.stops(a, got, locale)
    table = table_of(got, a, locale, summed_columns(a, metrics))
    checks = answers.shown_checks(conn, get_project_dir(), stored.get("checks") or [], a, user, locale,
                                  (head or {}).get("period"))
    limited = bool(checks) and not answers.tell_figures(checks, locale)
    text = explanation(conn, get_project_dir(), a, metrics, answers.explanation_in(stored, locale), on_page(user),
                       locale, table, head)
    stars = hidden.labels(get_project_dir(), hidden.of_answer(conn, get_project_dir(), a, metrics))
    return {
        "names": other_uses_of_name(conn, a, metrics, user, locale, head),
        "changed": changed_since(a, metrics, locale, conn, user, head),
        "answer": {
            "slug": slug,
            "title": pick(a.get("title"), locale),
            "summary": in_text(without_another_time(summary_of(a, locale), a, *_stretch(head)) or "", locale),
            "caveat": _caveat(conn, a, metrics, user, locale, head, table),
            "steps": [in_text(s, locale) for s in real_steps(pick(a.get("steps"), locale))],
            "sql": _lines(a),
            "assumptions": [in_text(s, locale) for s in [*(pick(a.get("assumptions"), locale) or []), *splitting.said(a, locale)]],
            "sources": list(a.get("sources") or []),
            "read_from": tables.in_words(get_project_dir(), list(a.get("sources") or []), locale),
            "outside": outside_this_view(a, metrics, user),
            "origin": a.get("origin"),
            "created_at": a.get("created_at"),
            # A ready calculation is never rewritten: what stands there is about a number built before it.
            "put_right": [*answers.put_right(None if str(a.get("origin") or "").startswith("playbook:") else a.get("put_right"), locale, figures=bool(checks) and not limited),
                          *answers.mended(stored, locale, figures=bool(checks) and not limited)],
        },
        "time": a.get("over"),
        # Whose numbers they are, for the name of the file they are downloaded as.
        "company": company_name(),
        "headline": head,
        "hidden": stars,
        "unplaced": statement.leaves(a, got),
        "shut": hidden.shut(conn, get_project_dir(), a,
                            metrics) if stars and (head or {}).get("value") is None else None,
        "samples": sample_data.behind(get_project_dir(), [a], locale),
        "alike": names_alike(got, a, locale),
        "explanation": text,
        "table": table,
        "chart": a.get("chart"),
        "form": forms.own_way(a, metrics),
        "forms": forms.offered(forms.own_ways(a, metrics), a, forms.own_way(a, metrics), (head or {}).get("picture")),
        "drill_params": list((a.get("drill") or {}).get("params") or []) if (a.get("drill") or {}).get("sql") else None,
        "opens": answers.opens(a),
        "checks": checks,
        "against": answers.checked_against(get_project_dir(), a, stored.get("checks") or [], sources_here(conn), locale),
        "checked_at": stored.get("checked_at"),
        "stale": not stored.get("checked_at")
        or answers.built_at(conn, list(a.get("models") or [])) != stored.get("built_at"),
        "freshness": {
            "last_built_at": stamp_of(last_built_of(conn, list(a.get("models") or []))),
            "last_sync_at": stamp_of(max(loads)) if loads else None,
            "waits": warehouse.waits(conn, get_project_dir(), a),
        },
        "refresh": {"running": False, "failed": job_failed(conn, a)},
        "can": {"refresh": has_all(user, "execute") and bool(jobs_of(a)), "delete": has_all(user, "write"),
                "rename": has_all(user, "write"),
                "share": has_all(user, "write") and links.on(),
                "ask": has_all(user, "write", "execute"),
                # By e-mail: where it is set up, or to somebody who can set it up.
                "mail": has_all(user, "write") and may_send_mail(user),
                "reveal": bool(stars) and has_all(user, "manage_users"),
                "explain": text is None and head is not None and not time and has_all(user, "write", "execute") and can_explain(conn, a, user)},
    }


@router.post("/api/simple/answers/{slug}/check")
def check_answer(slug: str, request: Request, conn: DbConnReadOnly) -> dict:
    """Re-run R1 to R3 as the system and keep the result next to the answer."""
    require_enabled()
    user = _require_permission(request, "read")
    from havn.engine.wizard.plans.reconcile import reconcile

    a = answer_or_404(slug)
    sources, locale = sources_here(conn), locale_of(request)
    checks = reconcile(conn, answers.as_plan(a), metrics_here(), seed=str(a.get("session_id") or slug), sources=sources)
    built = answers.built_at(conn, list(a.get("models") or []))
    saved = answers.save_checks(get_project_dir(), slug, checks, built=built)
    return {**saved, "checks": answers.shown_checks(conn, get_project_dir(), saved["checks"], a, user, locale),
            "against": answers.checked_against(get_project_dir(), a, saved["checks"], sources, locale)}


class Asked(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    #: The stretch of time the page is shown for, when it is not the answer's own.
    time: str | None = Field(default=None, max_length=20)


@router.post("/api/simple/answers/{slug}/reply")
def reply_to(slug: str, body: Asked, request: Request, conn: DbConnReadOnly) -> dict:
    """Nothing is decided here: a session of ``ask_about`` tells whether it is a question or a change. Kept for who calls it."""
    require_enabled()
    _require_permission(request, "read")
    answer_or_404(slug)
    return {"reply": None, "time": None, "change": False}


def _lines(a: dict) -> str | None:
    """:func:`line_of` for the number of an answer. One with several numbers has a line for each, with its name, the one it is sorted by first."""
    metrics = [m for m in spec_of(a).metrics if isinstance(m, str)]
    if len(metrics) < 2:
        return line_of(a, metrics[0]) if metrics else None
    first = str((a["spec"].get("order_by") or [""])[0]).split(" ")[0].lower()
    found = [(m, line_of(a, m)) for m in sorted(metrics, key=lambda m: m.lower() != first)]
    return "\n".join(f"{line} AS {m}" for m, line in found if line) or None


def line_of(a: dict, metric: str) -> str | None:
    """The SQL of the number in one line. Whoever may read may read the model files too."""
    m = metrics_here().get(metric)
    try:
        return sql_line.line(m.measure, m.model, discover_all_models(get_project_dir(), get_config())) if m else None
    except Exception:  # noqa: BLE001 - the number stands without it
        logger.warning("The SQL of %s could not be shown", metric, exc_info=True)
        return None


def _stretch(head: dict | None) -> tuple[date, date] | tuple[None, None]:
    """The first day the figure of a page is of and the day after the last one, where it is of one length of time."""
    grain, period = (head or {}).get("grain"), (head or {}).get("period")
    if grain not in ("month", "quarter", "year") or not period:
        return None, None
    first = date.fromisoformat(str(period)[:10])
    return first, add_months(first, MONTHS_IN[grain])


@router.get("/api/simple/answers/{slug}/refresh")
def answer_refresh_state(slug: str, request: Request, conn: DbConnReadOnly) -> dict:
    """Whether the update is still running, without reading the numbers."""
    require_enabled()
    _require_permission(request, "read")
    a = answer_or_404(slug)
    return {"running": job_is_running(a), "failed": job_failed(conn, a)}


@router.post("/api/simple/answers/{slug}/refresh")
def refresh_answer(slug: str, request: Request, conn: DbConn) -> dict:
    """Start the answer's job now, the way the job run endpoint does.

    An answer over several sources has one job per source. They run one after
    another as one operation, and stop at the first that fails.
    """
    require_enabled()
    user = _require_permission(request, "execute")
    a = answer_or_404(slug)
    names = jobs_of(a)
    if not names:
        raise HTTPException(409, "This answer has no job")
    # Not the job endpoint: it would run the job's scripts as somebody the simple view's masks apply to.
    return run_jobs(names, user)


class RenameRequest(BaseModel):
    title: str | None = Field(default=None, max_length=MAX_TITLE)
    #: What its own chart is: one of those its numbers can be shown as.
    form: str | None = Field(default=None, max_length=20)
    #: What the page says about the numbers, in the person's own words. Empty is the page's own sentence.
    text: str | None = Field(default=None, max_length=2000)
    #: What stood on the page in those of them that are changed (:mod:`havn.engine.clash`).
    was: dict[str, Any] | None = None


@router.patch("/api/simple/answers/{slug}")
def rename_answer(slug: str, body: RenameRequest, request: Request, conn: DbConn) -> dict:
    """Give the answer another name, its chart another form, or write what stands under its number. Its number stays as it is, and so do the tiles
    that show it in a form of their own."""
    require_enabled()
    user = _require_permission(request, "write")

    a = answer_or_404(slug)
    title = " ".join((body.title or "").split())
    if body.title is not None and not title:
        raise HTTPException(400, "The answer needs a name")
    if body.form is not None:
        if body.form not in forms.own_ways(a, metrics_here()):
            raise HTTPException(400, "This answer cannot be shown that way")
    locale = locale_of(request)

    def stored() -> dict:
        now = answer_or_404(slug)
        written = answer_page(conn, now, user, locale)["explanation"] if "text" in (body.was or {}) else None
        return {"title": pick(now.get("title"), locale), "form": forms.own_way(now, metrics_here()),
                "text": (written or {}).get("text")}

    new = {k: v for k, v in (("title", title or None), ("form", body.form), ("text", body.text)) if v is not None}
    with clash.saving(f"answer/{slug}/{locale}", name_of_person(user), body.was, stored, new):
        if body.form is not None:
            answers.update_answer(get_project_dir(), slug, chart=forms.chart_as(a, body.form))
        if body.text is not None:
            _own_text(conn, a, body.text.strip(), user, locale)
        if title:
            answers.rename_answer(get_project_dir(), slug, title, locale)
    return {"slug": slug, **({"title": title} if title else {}), **({"form": body.form} if body.form else {})}


class OnFront(BaseModel):
    on: bool


@router.put("/api/simple/answers/{slug}/front")
def put_on_front(slug: str, body: OnFront, request: Request) -> dict:
    """Put the answer on the caller's own front page, or take it off."""
    require_enabled()
    user = _require_permission(request, "read")

    answer_or_404(slug)
    front_page.put_answer(get_project_dir(), user, slug, body.on)
    return {"front": body.on}


class FrontOrder(BaseModel):
    answers: list[str] = Field(max_length=500)


@router.put("/api/simple/front/answers")
def put_front_order(body: FrontOrder, request: Request) -> dict:
    """The order of the answers on the caller's own front page."""
    require_enabled()
    user = _require_permission(request, "read")

    return {"answers": front_page.order_answers(get_project_dir(), user, body.answers)}


def _own_text(conn, a: dict, text: str, user: dict, locale: str) -> None:
    if not text:
        answers.drop_explanation(get_project_dir(), a["slug"], locale)
        return
    if answers.is_limited(conn, get_project_dir(), answers.relations_behind(a), user):
        raise HTTPException(403, "The text is about figures you see only a part of")
    page = answer_page(conn, a, user, locale)
    names = [v for row in page["table"]["rows"] for v in row if isinstance(v, str)]
    who = str(user.get("display_name") or user.get("username") or "")
    made = explain.by_person(conn, a, metrics_here(), text, None if who == "local" else who, user,
                             project_dir=get_project_dir(),
                             locale=locale, candidates=names)
    answers.save_explanation(get_project_dir(), a["slug"], made)


@router.get("/api/simple/answers/{slug}/uses")
def answer_uses(slug: str, request: Request, conn: DbConnReadOnly) -> dict:
    """What an answer is on, and what nothing uses when it is gone, to be said before it is deleted."""
    require_enabled()
    user = _require_permission(request, "write")

    answer_or_404(slug)
    unused = leftovers.plan(conn, get_project_dir(), get_config(), slug)
    return {**shown_on.places(conn, slug, user), "tables": unused.relations, "jobs": len(unused.jobs)}


@router.delete("/api/simple/answers/{slug}")
def delete_answer(slug: str, request: Request, conn: DbConn, all: bool = False, later: bool = False) -> dict:
    """Take the answer away and stop the links to it; it can be put back for a while. Models, metrics and jobs stay for
    the engineer view, unless ``all`` of what only this answer uses goes with it: at once, or with ``later`` when
    :func:`delete_what_is_left` is asked for."""
    require_enabled()
    user = _require_permission(request, "write")

    answer_or_404(slug)
    if all and anything_running():
        raise HTTPException(409, "Something is being updated. Try again when it is done")
    name = str(user.get("username") or "local")
    deleted_answers.put(get_project_dir(), slug, name, links=links.stop(conn, slug, name), rest=all)
    if all and not later:
        _tidy(conn, name, slug)
    try:
        warehouse.forget_seen_numbers(conn, [slug])
    except Exception:  # noqa: BLE001 - the answer is gone; what was seen of it is cleared when somebody looks next
        logger.info("Could not forget what was seen of %s", slug, exc_info=True)
    return {"deleted": slug}


def _tidy(conn, name: str, slug: str) -> None:
    if deleted_answers.tidy(conn, get_project_dir(), get_config(), name, slug):
        # The project's metrics and models are others from now on.
        invalidate_config_cache()


@router.delete("/api/simple/answers/{slug}/rest")
def delete_what_is_left(slug: str, request: Request, conn: DbConn) -> dict:
    """Take away what only the deleted answer used, when nobody wants it back."""
    require_enabled()
    user = _require_permission(request, "write")
    if anything_running():
        raise HTTPException(409, "Something is being updated. Try again when it is done")
    try:
        _tidy(conn, str(user.get("username") or "local"), slug)
    except KeyError:
        raise HTTPException(404, "Answer not found")
    return {"deleted": slug}


@router.post("/api/simple/answers/{slug}/put-back")
def put_answer_back(slug: str, request: Request, conn: DbConn) -> dict:
    """The answer that was deleted is there again, and so are the links to it."""
    require_enabled()
    _require_permission(request, "write")

    try:
        kept = deleted_answers.put_back(get_project_dir(), slug)
    except KeyError:
        raise HTTPException(404, "Answer not found")
    links.revive(conn, kept["links"])
    return {"slug": slug}
