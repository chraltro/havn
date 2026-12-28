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
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from havn.server.deps import (
    DbConn,
    DbConnReadOnly,
    _counts_withheld,
    _get_config,
    _get_project_dir,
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


def _stamp(value: Any) -> str | None:
    """A run or build time with its offset. The warehouse stores these in the
    server's local time without one, and a browser would read that as its own."""
    if isinstance(value, datetime):
        return (value.astimezone() if value.tzinfo is None else value).isoformat(timespec="seconds")
    return _json(value)


def _table(got: dict, a: dict, locale: str) -> dict:
    from havn.engine.wizard.flows.new_question import table_payload
    from havn.engine.wizard.plan import column_labels

    return table_payload(got, column_labels(a, locale), a.get("numbered"))


def _read(conn, sql: str, user: dict, **kw) -> dict:
    """``answers.read_rows`` with the masked columns named, and a governance
    refusal answered as 403 in plain words."""
    from havn.engine.masking_rewriter import MaskedColumnAccessError
    from havn.engine.wizard import answers

    try:
        got = answers.read_rows(conn, sql, user, **kw)
    except MaskedColumnAccessError as e:
        raise HTTPException(403, str(e))
    got["masked"] = answers.masked_columns(conn, _get_project_dir(), sql, got["columns"], user)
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
        drawn = {k: v for k, v in drawn.items() if k != "left"}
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
    from havn.engine.wizard import answers
    from havn.engine.wizard.flows.new_question import headline_payload
    from havn.engine.wizard.plan import column_labels, unit

    try:
        return headline_payload(
            answers.headline(conn, a, metrics, user, got, locale, project_dir=_get_project_dir()), unit(a, locale), locale,
            column_labels(a, locale))
    except Exception:  # noqa: BLE001 - the rows still show; the reason is logged for the engineer
        logger.warning("No headline for answer %s", a.get("slug"), exc_info=True)
        return None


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
    from havn.engine.dashboards.windows import workspace_today
    from havn.engine.governance.catalog import pinned
    from havn.engine.governed_query import QueryIdentity
    from havn.engine.wizard import sessions
    from havn.server.routes.simple_reports import drafts_to_review

    project_dir = _get_project_dir()
    locale = _locale(request)
    with pinned():
        key = remembered.key_for(conn, project_dir, QueryIdentity.from_user(user, source="simple view"), "home", locale,
                                 workspace_today(_get_config())) if remembered.enabled() else None
        kept = remembered.get(key)
        if kept is None:
            kept = _home(conn, user, locale, numbers=not quick)
            if not kept.get("pending"):
                remembered.put(key, kept)
        return {
            "workspace": {"name": getattr(_get_config(), "name", None) or project_dir.name},
            "can_connect": _has(user, "write", "execute", "manage_secrets", "manage_users"),
            "can_ask": _has(user, "write", "execute"),
            "can_load": _has(user, "execute"),
            **kept,
            "ready": _ready_questions(conn, locale) if _has(user, "write", "execute") else [],
            "open_sessions": [
                {"id": s.id, "kind": s.kind, "state": s.state, "updated_at": s.updated_at, "about": _about(s)}
                for s in sessions.list_open(project_dir, str(user.get("username"))) if s.kind not in ("explain_answer", "draft_report")
            ],
            "review": drafts_to_review(conn, user),
        }


def _about(session) -> str | None:
    """The user's own words for what an unfinished piece of work is about, so two of a kind can be told apart."""
    words = " ".join(str(session.data.get("goal") or session.data.get("title") or "").split())
    return (words if len(words) <= 80 else words[:79].rstrip() + "…") or None


def _home(conn, user: dict, locale: str, numbers: bool = True) -> dict:
    """The sources and the answers with their numbers: what stays the same until the data or the rules change."""
    from havn.engine.wizard import answers, warehouse
    from havn.engine.wizard.copy import pick
    from havn.engine.wizard.flows import load_source, spreadsheet
    from havn.engine.wizard.flows.new_source import (
        company_text,
        connections,
        source_label,
    )
    from havn.engine.wizard.plan import caveat

    project_dir = _get_project_dir()
    showcase = _wizard_config().showcase
    sources = []
    withheld = _counts_withheld(user, conn)
    for name, entry in sorted(connections(project_dir).items()):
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
            "label": source_label(name, entry, locale),
            "tables": list(entry.get("tables") or []),
            "rows": rows,
            "last_sync_at": _stamp(ran),
            "status": "failed" if failed else "ok" if status else "never",
            "problem": load_source.why(project_dir, name, entry, warehouse.last_error(conn, script), locale) if failed else None,
            "replaceable": entry.get("connector") == spreadsheet.CONNECTOR,
            "has_login": load_source.has_login(entry),
            "has_tables": load_source.has_tables(entry),
            "test_server": bool(entry.get("test_server")) and not showcase,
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
            got = _read(conn, answers.answer_sql(a, metrics), user)
            item["preview"] = {"columns": got["columns"],
                               "rows": [[_json(v) for v in r] for r in got["rows"][:PREVIEW_ROWS]]}
            item["headline"], item["bars"] = _small(_headline(conn, a, metrics, user, got, locale))
            item["chart"] = a.get("chart")
        except Exception:  # noqa: BLE001 - shown as a failed answer, logged for the engineer
            logger.warning("Answer %s does not run", a["slug"], exc_info=True)
            item["status"] = "failed"
        item["checks"] = answers.shown_checks(conn, project_dir, stored.get("checks") or [], a, user, locale)
        if item["status"] == "ok":
            if any(c.get("status") == "fail" for c in stored.get("checks") or []):
                item["status"] = "failed"
            else:
                models = list(a.get("models") or [])
                if not stored.get("checked_at") or answers.built_at(conn, models) != stored.get("built_at"):
                    item["status"] = "stale"
                item["updated_at"] = _stamp(_last_built(conn, models)) or item["updated_at"]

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
    from havn.engine.dashboards import remembered
    from havn.engine.dashboards.windows import workspace_today
    from havn.engine.governance.catalog import pinned
    from havn.engine.governed_query import QueryIdentity

    a = _answer_or_404(slug)
    locale = _locale(request)
    with pinned():
        key = remembered.key_for(conn, _get_project_dir(), QueryIdentity.from_user(user, source="simple view"), "answer", slug,
                                 locale, workspace_today(_get_config())) if remembered.enabled() else None
        body = remembered.remembered(key, lambda: _answer_page(conn, a, user, locale))
    body["refresh"]["running"] = _job_running(a)
    return body


def _answer_page(conn, a: dict, user: dict, locale: str) -> dict:
    """The answer's page as it stays until the data, the rules or the answer change."""
    from havn.engine.dashboards import forms
    from havn.engine.wizard import answers
    from havn.engine.wizard.copy import pick
    from havn.engine.wizard.flows.new_question import explanation
    from havn.engine.wizard.flows.new_source import connections
    from havn.engine.wizard.plan import caveat

    slug = a["slug"]
    metrics = _metrics()
    got = _read(conn, answers.answer_sql(a, metrics), user)
    stored = answers.load_checks(_get_project_dir(), slug)
    synced = []
    for entry in connections(_get_project_dir()).values():
        if any(f"landing.{t}".lower() in {s.lower() for s in a.get("sources") or []} for t in entry.get("tables") or []):
            synced.append(_last_sync(conn, str(entry.get("script") or "")))
    loads = [loaded for loaded, _, _ in synced if loaded is not None]
    head, table = _headline(conn, a, metrics, user, got, locale), _table(got, a, locale)
    text = explanation(conn, _get_project_dir(), a, metrics, answers.explanation_in(stored, locale), user, locale, table, head)
    return {
        "answer": {
            "slug": slug,
            "title": pick(a.get("title"), locale),
            "summary": pick(a.get("summary"), locale),
            "caveat": caveat(a, locale),
            "steps": list(pick(a.get("steps"), locale) or []),
            "assumptions": list(pick(a.get("assumptions"), locale) or []),
            "sources": list(a.get("sources") or []),
            "outside": _outside(a, metrics, user),
            "origin": a.get("origin"),
            "created_at": a.get("created_at"),
        },
        "headline": head,
        "explanation": text,
        "table": table,
        "chart": a.get("chart"),
        "form": forms.default_form(a, metrics),
        "forms": forms.own_forms(a, metrics),
        "drill_params": list((a.get("drill") or {}).get("params") or []) if (a.get("drill") or {}).get("sql") else None,
        "checks": answers.shown_checks(conn, _get_project_dir(), stored.get("checks") or [], a, user, locale),
        "against": answers.checked_against(_get_project_dir(), a, stored.get("checks") or [], _sources(conn), locale),
        "checked_at": stored.get("checked_at"),
        "stale": not stored.get("checked_at")
        or answers.built_at(conn, list(a.get("models") or [])) != stored.get("built_at"),
        "freshness": {
            "last_built_at": _stamp(_last_built(conn, list(a.get("models") or []))),
            "last_sync_at": _stamp(max(loads)) if loads else None,
        },
        "refresh": {"running": False, "failed": _job_failed(conn, a)},
        "can": {"refresh": _has(user, "execute") and bool(_jobs(a)), "delete": _has(user, "write"), "rename": _has(user, "write"),
                "ask": _has(user, "write", "execute"),
                "explain": text is None and head is not None and _has(user, "write", "execute") and _can_explain(conn, a, user)},
    }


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


def _drill_params(a: dict, request: Request) -> dict:
    allowed = [str(p) for p in (a.get("drill") or {}).get("params") or []]
    given = dict(request.query_params)
    given.pop("locale", None)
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
    return {p: given[p] for p in allowed}


def _chain(conn, a: dict, locale: str, user: dict) -> list[dict]:
    """The answer's lineage, labelled for a person: sources by the source's name, models by @description."""
    from havn.engine.ai.catalog import lineage_for
    from havn.engine.transform.discovery import discover_all_models
    from havn.engine.wizard import warehouse
    from havn.engine.wizard.flows.new_source import connections, source_label

    project_dir = _get_project_dir()
    models = discover_all_models(project_dir, _get_config())
    by_name = {m.full_name.lower(): m for m in models}
    gold = [m for m in a.get("models") or [] if m.startswith("gold.")]
    if not gold:
        return []
    table_label = {}
    for name, entry in connections(project_dir).items():
        for t in entry.get("tables") or []:
            table_label[f"landing.{t}".lower()] = source_label(name, entry, locale)
    nodes: dict[str, dict] = {}
    for g in gold:
        for node in lineage_for(g, models)["nodes"]:
            nodes.setdefault(node["name"], node)
    out = []
    withheld = _counts_withheld(user, conn)
    for name, node in nodes.items():
        schema, _, table = name.partition(".")
        if node["kind"] == "model":
            m = by_name.get(name)
            label = (getattr(m, "description", None) or name) if m else name
        else:
            label = table_label.get(name, name)
        counted = warehouse.table_exists(conn, schema, table) and not withheld(name)
        count = warehouse.row_count(conn, schema, table) if counted else None
        out.append({"name": name, "kind": node["kind"], "label": label, "row_count": count,
                    "last_built_at": _stamp(warehouse.last_built(conn, name)) if node["kind"] == "model" else None})
    return out


@router.get("/api/simple/answers/{slug}/drill")
def drill_answer(slug: str, request: Request, conn: DbConnReadOnly) -> dict:
    _require_enabled()
    user = _require_permission(request, "read")
    return drill_payload(conn, _answer_or_404(slug), user, request)


def drill_payload(conn, a: dict, user: dict, request: Request) -> dict:
    """The rows behind one number of ``a``: a confirmed answer, or the one a wizard session shows."""
    from havn.engine.wizard import answers
    from havn.engine.wizard.reconcile import drill_value

    drill = a.get("drill") or {}
    if not drill.get("sql"):
        raise HTTPException(404, "This answer has no drill")
    params = _drill_params(a, request)
    got = _read(conn, str(drill["sql"]), user, params=params or None, limit=answers.DRILL_ROW_CAP)
    aggregate_value = None
    needs = [drill.get("measure_column")] + ([drill.get("denominator_column")] if drill.get("aggregate") == "ratio" else [])
    has_them = {str(n or "").lower() for n in needs} <= {c.lower() for c in got["columns"]}
    if drill.get("aggregate") not in (None, "none") and has_them and not got["truncated"]:
        # Summed in Decimal, like reconciliation; _json makes it a float on the way out.
        aggregate_value = drill_value(got["columns"], got["rows"], drill)
    locale = _locale(request)
    out = _table(got, a, locale)
    out["aggregate_value"] = _json(aggregate_value)
    out["chain"] = _chain(conn, a, locale, user)
    return out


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


class RenameRequest(BaseModel):
    title: str | None = Field(default=None, max_length=MAX_TITLE)
    #: What its own chart is: one of the forms its numbers can take.
    form: str | None = Field(default=None, max_length=20)


@router.patch("/api/simple/answers/{slug}")
def rename_answer(slug: str, body: RenameRequest, request: Request) -> dict:
    """Give the answer another name, or its chart another form. Its number stays as it is, and so do the tiles
    that show it in a form of their own."""
    _require_enabled()
    _require_permission(request, "write")
    from havn.engine.dashboards import forms
    from havn.engine.wizard import answers

    a = _answer_or_404(slug)
    title = " ".join((body.title or "").split())
    if body.title is not None and not title:
        raise HTTPException(400, "The answer needs a name")
    if body.form is not None:
        if body.form not in forms.own_forms(a, _metrics()):
            raise HTTPException(400, "This answer cannot be shown that way")
        answers.update_answer(_get_project_dir(), slug, chart=forms.chart_as(a, body.form))
    if title:
        answers.rename_answer(_get_project_dir(), slug, title, _locale(request))
    return {"slug": slug, **({"title": title} if title else {}), **({"form": body.form} if body.form else {})}


@router.delete("/api/simple/answers/{slug}")
def delete_answer(slug: str, request: Request) -> dict:
    """Remove the answer file only: models, metrics and jobs stay for the engineer view."""
    _require_enabled()
    _require_permission(request, "write")
    from havn.engine.wizard import answers

    _answer_or_404(slug)
    answers.delete_answer(_get_project_dir(), slug)
    answers.delete_checks(_get_project_dir(), slug)
    return {"deleted": slug}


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


def _by_hand(conn, body: ByHand, user: dict, locale: str) -> dict:
    from havn.engine.wizard import by_hand

    try:
        return by_hand.draft(conn, _get_project_dir(), _metrics(), user, metric=body.metric, split=body.split or None,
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


@router.post("/api/simple/numbers/preview")
def preview_number(body: ByHand, request: Request, conn: DbConnReadOnly) -> dict:
    """What the choices give, read as the one who chose: nothing is saved."""
    _require_enabled()
    user = _require_permission(request, "write")
    from havn.engine.governance.catalog import pinned
    from havn.engine.wizard import answers, by_hand

    locale = _locale(request)
    a = {"slug": "", **_by_hand(conn, body, user, locale)}
    metrics = _metrics()
    with pinned():
        got = _read(conn, answers.answer_sql(a, metrics), user)
        whole = {**a, "spec": {k: v for k, v in a["spec"].items() if k != "filters"}}
        return {"headline": _headline(conn, a, metrics, user, got, locale), "table": _table(got, a, locale),
                "names": by_hand.names(conn, whole, metrics, user)}


@router.post("/api/simple/numbers")
def save_number(body: ByHand, request: Request, conn: DbConnReadOnly) -> dict:
    """Keep the figure as an answer like any other: it can go on a dashboard, in a report and be changed by an engineer."""
    _require_enabled()
    user = _require_permission(request, "write")
    from havn.engine.wizard import by_hand

    a = _by_hand(conn, body, user, _locale(request))
    if not a["title"]:
        raise HTTPException(400, "The figure needs a name")
    return {"slug": by_hand.save(_get_project_dir(), a, user["username"])}


# ---------------------------------------------------------------------------
# Visibility and usage
# ---------------------------------------------------------------------------


def _source_tables(conn, name: str) -> tuple[dict, list[dict]]:
    from havn.engine.wizard import warehouse
    from havn.engine.wizard.flows.new_source import connections

    entry = connections(_get_project_dir()).get(name)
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
    from havn.engine.wizard.tables import source_tables

    return {"tables": source_tables(conn, _get_project_dir()), "can_decide": _has(user, "manage_users")}


@router.get("/api/simple/sources/{name}/visibility")
def get_visibility(name: str, request: Request, conn: DbConnReadOnly) -> dict:
    """The columns of a source's tables. ``name`` is the source's, or ``schema.table`` for a table without one."""
    _require_enabled()
    _require_permission(request, "manage_users")
    _, props = _visibility_props(conn, name, _locale(request))
    return props


class VisibilityRequest(BaseModel):
    decisions: dict[str, dict[str, Any]]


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
        values = validate_answer(step, "save", {"decisions": body.decisions}, None, locale)
    except FieldErrors as e:
        return JSONResponse(status_code=400, content={"field_errors": e.errors})
    username = str(user.get("username") or "local")
    reasons = {f"{t['schema']}.{t['name']}": {c["name"]: c.get("reason_code") for c in t["columns"]}
               for t in props["tables"]}
    fixed = {f"{t['schema']}.{t['name']}": {c["name"] for c in t["columns"] if c.get("fixed")} for t in props["tables"]}
    for key, decisions in values["decisions"].items():
        schema, table = key.split(".", 1)
        decisions = {c: v for c, v in decisions.items() if c not in fixed[key]}
        set_visibility(conn, schema, table, decisions, username, reasons=reasons.get(key), project_dir=_get_project_dir())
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
    from havn.engine.wizard.access import is_simple_only
    from havn.engine.wizard.config import provider_name

    may = {role: what for what, role in MAY.items()}
    people = [{"username": u["username"], "name": u["display_name"], "may": may.get(u["role"], "see"), "simple_only": is_simple_only(u)}
              for u in list_users(conn)]
    return {"can_manage": True, "logins": _get_auth_enabled(), "people": people,
            "model": provider_name(_get_config()), "usage": simple_usage(request, conn)}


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
    import secrets

    from fastapi.responses import JSONResponse

    from havn.engine.audit import log_audit
    from havn.engine.auth import create_user, list_users, set_user_attributes
    from havn.engine.wizard.access import ATTRIBUTE
    from havn.engine.wizard.copy import t

    username, locale = body.username.strip(), _locale(request)
    key = ("invite.no_username" if not username else "invite.bad_username" if not re.fullmatch(r"[a-zA-Z0-9_.-]+", username)
           else "invite.taken" if any(u["username"].lower() == username.lower() for u in list_users(conn)) else None)
    if key:
        return JSONResponse(status_code=400, content={"field_errors": {"username": t(key, locale, username=username)}})
    # Without the letters and digits people mix up: it is likely to be read aloud or typed from a phone.
    password = "-".join("".join(secrets.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(4)) for _ in range(4))
    conn.execute("BEGIN")
    try:
        # In one step, so there is never a moment when the login exists without its limit.
        create_user(conn, username, password, MAY[body.may], (body.name or "").strip() or None)
        if body.simple_only:
            set_user_attributes(conn, username, {ATTRIBUTE: True})
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    log_audit(conn, user=admin["username"], action="user_create", resource=username,
              detail=f"role={MAY[body.may]}" + (f" {ATTRIBUTE}=true" if body.simple_only else ""),
              ip_address=request.client.host if request.client else None)
    return {"username": username, "password": password}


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
    from havn.engine.auth import MIN_PASSWORD_LENGTH, is_password_of, update_user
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
        "cap": cap,
        "cap_reached": bool(cap and used >= cap),
    }

