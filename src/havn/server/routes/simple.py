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
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from havn.server.deps import (
    DbConn,
    DbConnReadOnly,
    _get_config,
    _get_project_dir,
    _require_permission,
)

logger = logging.getLogger("havn.server.simple")
router = APIRouter()

PREVIEW_ROWS = 5
#: The largest rows a saved answer without a time in it shows as bars on the first page.
TILE_BARS = 3
#: How many ready questions stand under the field on the first page.
READY_QUESTIONS = 4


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

    return table_payload(got, column_labels(a, locale))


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


def _bars(got: dict, chart: dict, headline: dict | None) -> list[list]:
    """The largest rows as [name, number], for an answer that is not a series over time."""
    names = [str(c["name"] if isinstance(c, dict) else c) for c in got["columns"]]
    if (headline or {}).get("grain") or chart.get("x") not in names or chart.get("y") not in names:
        return []
    x, y = names.index(chart["x"]), names.index(chart["y"])
    rows = [[None if r[x] is None else str(r[x]), _json(r[y])] for r in got["rows"]]
    # A masked number is text, and has no length to draw.
    rows = [r for r in rows if isinstance(r[1], (int, float)) and not isinstance(r[1], bool)]
    return sorted(rows, key=lambda r: -r[1])[:TILE_BARS] if len(rows) > 1 else []


def _headline(conn, a: dict, metrics: dict, user: dict, got: dict, locale: str) -> dict | None:
    """The answer's figure, or None when this user may not read it on its own."""
    from havn.engine.wizard import answers
    from havn.engine.wizard.flows.new_question import headline_payload
    from havn.engine.wizard.plan import column_labels, unit

    try:
        return headline_payload(answers.headline(conn, a, metrics, user, got), unit(a, locale), locale, column_labels(a, locale))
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
    from havn.engine.transform.discovery import discover_all_models
    from havn.engine.wizard import parts, warehouse

    project_dir = _get_project_dir()
    return parts.source_map(project_dir, discover_all_models(project_dir, _get_config()), warehouse.source_columns(conn))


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
def simple_home(request: Request, conn: DbConnReadOnly) -> dict:
    _require_enabled()
    user = _require_permission(request, "read")
    from havn.engine.wizard import answers, sessions, warehouse
    from havn.engine.wizard.copy import pick
    from havn.engine.wizard.flows import spreadsheet
    from havn.engine.wizard.flows.new_source import (
        company_text,
        connections,
        source_label,
    )
    from havn.engine.wizard.plan import caveat
    from havn.server.routes.simple_reports import drafts_to_review

    project_dir = _get_project_dir()
    locale = _locale(request)
    sources = []
    for name, entry in sorted(connections(project_dir).items()):
        rows = 0
        for table in entry.get("tables") or []:
            if warehouse.table_exists(conn, "landing", table):
                rows += warehouse.row_count(conn, "landing", table)
        _, ran, status = _last_sync(conn, str(entry.get("script") or ""))
        sources.append({
            "name": name,
            "connector": entry.get("connector"),
            "label": source_label(name, entry, locale),
            "tables": list(entry.get("tables") or []),
            "rows": rows,
            "last_sync_at": _stamp(ran),
            "status": "ok" if status == "success" else ("failed" if status else "never"),
            "replaceable": entry.get("connector") == spreadsheet.CONNECTOR,
            "test_server": bool(entry.get("test_server")),
            "company": company_text(entry.get("company"), locale),
        })

    metrics = _metrics()
    items = []
    for a in answers.list_answers(project_dir):
        item = {"slug": a["slug"], "title": pick(a.get("title"), locale), "updated_at": a.get("created_at"),
                "status": "ok", "preview": None, "headline": None, "caveat": caveat(a, locale), "checks": []}
        stored = answers.load_checks(project_dir, a["slug"])
        try:
            got = _read(conn, answers.answer_sql(a, metrics), user)
            item["preview"] = {"columns": got["columns"],
                               "rows": [[_json(v) for v in r] for r in got["rows"][:PREVIEW_ROWS]]}
            item["headline"] = _headline(conn, a, metrics, user, got, locale)
            item["chart"] = a.get("chart")
            item["bars"] = _bars(got, a.get("chart") or {}, item["headline"])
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
        items.append(item)

    return {
        "workspace": {"name": getattr(_get_config(), "name", None) or project_dir.name},
        "can_connect": _has(user, "write", "execute", "manage_secrets", "manage_users"),
        "can_ask": _has(user, "write", "execute"),
        "sources": sources,
        "ready": _ready_questions(conn, locale) if _has(user, "write", "execute") else [],
        "answers": items,
        "open_sessions": [
            {"id": s.id, "kind": s.kind, "state": s.state, "updated_at": s.updated_at}
            for s in sessions.list_open(project_dir, str(user.get("username")))
        ],
        "review": drafts_to_review(conn, user),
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
    from havn.engine.wizard import answers
    from havn.engine.wizard.copy import pick
    from havn.engine.wizard.flows.new_source import connections
    from havn.engine.wizard.plan import caveat

    a = _answer_or_404(slug)
    locale = _locale(request)
    metrics = _metrics()
    got = _read(conn, answers.answer_sql(a, metrics), user)
    stored = answers.load_checks(_get_project_dir(), slug)
    synced = []
    for entry in connections(_get_project_dir()).values():
        if any(f"landing.{t}".lower() in {s.lower() for s in a.get("sources") or []} for t in entry.get("tables") or []):
            synced.append(_last_sync(conn, str(entry.get("script") or "")))
    loads = [loaded for loaded, _, _ in synced if loaded is not None]
    return {
        "answer": {
            "slug": slug,
            "title": pick(a.get("title"), locale),
            "summary": pick(a.get("summary"), locale),
            "caveat": caveat(a, locale),
            "steps": list(pick(a.get("steps"), locale) or []),
            "assumptions": list(pick(a.get("assumptions"), locale) or []),
            "sources": list(a.get("sources") or []),
            "origin": a.get("origin"),
            "created_at": a.get("created_at"),
        },
        "headline": _headline(conn, a, metrics, user, got, locale),
        "table": _table(got, a, locale),
        "chart": a.get("chart"),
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
        "refresh": {"running": _job_running(a), "failed": _job_failed(conn, a)},
        "can": {"refresh": _has(user, "execute"), "delete": _has(user, "write")},
    }


def _jobs(a: dict) -> list[str]:
    job = a.get("job")
    return [job] if isinstance(job, str) else list(job or [])


def _job_running(a: dict) -> bool:
    """Whether the run going on now is this answer's job (the label ``run_job`` gives it)."""
    from havn.server.routes.pipeline import _pipeline_state

    names = _jobs(a)
    return bool(_pipeline_state["running"]) and _pipeline_state["operation_label"] in {
        _label(names), *(_label([name]) for name in names)}


def _label(names: list[str]) -> str:
    return f"Job: {', '.join(names)}"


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


def _chain(conn, a: dict, locale: str) -> list[dict]:
    """The answer's lineage, labelled for a person: sources by the source's name, models by @description."""
    from havn.engine.ai.catalog import lineage_for
    from havn.engine.transform.discovery import discover_all_models
    from havn.engine.wizard import library, warehouse
    from havn.engine.wizard.copy import pick
    from havn.engine.wizard.flows.new_source import connections

    project_dir = _get_project_dir()
    models = discover_all_models(project_dir, _get_config())
    by_name = {m.full_name.lower(): m for m in models}
    gold = [m for m in a.get("models") or [] if m.startswith("gold.")]
    if not gold:
        return []
    table_label = {}
    for entry in connections(project_dir).values():
        src = library.source(entry.get("connector") or "")
        for t in entry.get("tables") or []:
            table_label[f"landing.{t}".lower()] = pick(src.label, locale) if src else entry.get("connector")
    nodes: dict[str, dict] = {}
    for g in gold:
        for node in lineage_for(g, models)["nodes"]:
            nodes.setdefault(node["name"], node)
    out = []
    for name, node in nodes.items():
        schema, _, table = name.partition(".")
        if node["kind"] == "model":
            m = by_name.get(name)
            label = (getattr(m, "description", None) or name) if m else name
        else:
            label = table_label.get(name, name)
        count = warehouse.row_count(conn, schema, table) if warehouse.table_exists(conn, schema, table) else None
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
    out["chain"] = _chain(conn, a, locale)
    return out


@router.post("/api/simple/answers/{slug}/refresh")
def refresh_answer(slug: str, request: Request, conn: DbConn) -> dict:
    """Start the answer's job now, through the job run endpoint itself.

    An answer over several sources has one job per source. They run one after
    another as one operation, and stop at the first that fails.
    """
    _require_enabled()
    user = _require_permission(request, "execute")
    from havn.server.routes.jobs import run_job

    a = _answer_or_404(slug)
    names = _jobs(a)
    if not names:
        raise HTTPException(409, "This answer has no job")
    if len(names) == 1:
        return run_job(names[0], request, conn)
    return _run_jobs(names, user)


def _run_jobs(names: list[str], user: dict) -> dict:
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
                                   run_as=user).status != "success":
                        break
            finally:
                cursor.close()
        except Exception:  # noqa: BLE001 - the run log has the job's own error
            logger.exception("Updating the answer's sources failed")
        finally:
            _finish_operation()

    started = _start_operation("job", _label(names), work, ())
    if started.get("status") == "already_running":
        raise HTTPException(409, started.get("message") or "An operation is already running.")
    return {"status": "started", "job": names}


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

    entry, loaded = _source_tables(conn, name)
    props = {"tables": column_review_tables(conn, loaded, locale, entry),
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
    for key, decisions in values["decisions"].items():
        schema, table = key.split(".", 1)
        set_visibility(conn, schema, table, decisions, username, reasons=reasons.get(key))
    src = library.source(entry.get("connector") or "")
    if src and src.pack_visibility:
        apply_pack_visibility(conn, src, username)
    if entry.get("views"):
        spreadsheet.apply_view_visibility(conn, entry, username)
    _, saved = _visibility_props(conn, name, locale)
    return saved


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

