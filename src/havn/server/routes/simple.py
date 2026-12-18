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
from decimal import Decimal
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


def _table(got: dict) -> dict:
    return {
        "columns": [{"name": n, "type": t} for n, t in zip(got["columns"], got["column_types"])],
        "rows": [[_json(v) for v in row] for row in got["rows"]],
        "row_count": got["row_count"],
        "truncated": got["truncated"],
    }


def _read(conn, sql: str, user: dict, **kw) -> dict:
    """``answers.read_rows``, with a governance refusal answered as 403 in plain words."""
    from havn.engine.masking_rewriter import MaskedColumnAccessError
    from havn.engine.wizard import answers

    try:
        return answers.read_rows(conn, sql, user, **kw)
    except MaskedColumnAccessError as e:
        raise HTTPException(403, str(e))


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


def _has(user: dict, *permissions: str) -> bool:
    from havn.engine.auth import has_permission

    return all(has_permission(user.get("role", ""), p) for p in permissions)


def _last_built(conn, models: list[str]) -> Any:
    from havn.engine.wizard import warehouse

    stamps = [s for s in (warehouse.last_built(conn, m) for m in models) if s is not None]
    return max(stamps) if stamps else None


def _last_sync(conn, script: str) -> tuple[Any, str | None]:
    """When the ingest script last ran, and how it ended."""
    name = script.rsplit("/", 1)[-1]
    try:
        row = conn.execute(
            "SELECT coalesce(finished_at, started_at), status FROM _havn.run_log WHERE target IN (?, ?) "
            "ORDER BY started_at DESC LIMIT 1", [script, name]).fetchone()
    except Exception:  # noqa: BLE001 - no run log yet
        return None, None
    return (row[0], row[1]) if row else (None, None)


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
    from havn.engine.wizard import answers, library, sessions, warehouse
    from havn.engine.wizard.copy import pick
    from havn.engine.wizard.flows.new_source import connections

    project_dir = _get_project_dir()
    locale = _locale(request)
    sources = []
    for name, entry in sorted(connections(project_dir).items()):
        src = library.source(entry.get("connector") or "")
        rows = 0
        for table in entry.get("tables") or []:
            if warehouse.table_exists(conn, "landing", table):
                rows += warehouse.row_count(conn, "landing", table)
        synced, status = _last_sync(conn, str(entry.get("script") or ""))
        sources.append({
            "name": name,
            "connector": entry.get("connector"),
            "label": pick(src.label, locale) if src else name,
            "tables": list(entry.get("tables") or []),
            "rows": rows,
            "last_sync_at": _json(synced),
            "status": "ok" if status == "success" else ("failed" if status else "never"),
        })

    metrics = _metrics()
    items = []
    for a in answers.list_answers(project_dir):
        item = {"slug": a["slug"], "title": pick(a.get("title"), locale), "updated_at": a.get("created_at"),
                "status": "ok", "preview": None}
        stored = answers.load_checks(project_dir, a["slug"])
        try:
            got = _read(conn, answers.answer_sql(a, metrics), user, limit=PREVIEW_ROWS)
            item["preview"] = {"columns": got["columns"], "rows": [[_json(v) for v in r] for r in got["rows"]]}
        except Exception:  # noqa: BLE001 - shown as a failed answer, logged for the engineer
            logger.warning("Answer %s does not run", a["slug"], exc_info=True)
            item["status"] = "failed"
        if item["status"] == "ok":
            if any(c.get("status") == "fail" for c in stored.get("checks") or []):
                item["status"] = "failed"
            else:
                models = list(a.get("models") or [])
                if not stored.get("checked_at") or answers.built_at(conn, models) != stored.get("built_at"):
                    item["status"] = "stale"
                item["updated_at"] = _json(_last_built(conn, models)) or item["updated_at"]
        items.append(item)

    return {
        "workspace": {"name": getattr(_get_config(), "name", None) or project_dir.name},
        "can_connect": _has(user, "write", "execute", "manage_secrets", "manage_users"),
        "can_ask": _has(user, "write", "execute"),
        "sources": sources,
        "answers": items,
        "open_sessions": [
            {"id": s.id, "kind": s.kind, "state": s.state, "updated_at": s.updated_at}
            for s in sessions.list_open(project_dir, str(user.get("username")))
        ],
    }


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

    a = _answer_or_404(slug)
    locale = _locale(request)
    got = _read(conn, answers.answer_sql(a, _metrics()), user)
    stored = answers.load_checks(_get_project_dir(), slug)
    synced = []
    for entry in connections(_get_project_dir()).values():
        if any(f"landing.{t}".lower() in {s.lower() for s in a.get("sources") or []} for t in entry.get("tables") or []):
            synced.append(_last_sync(conn, str(entry.get("script") or ""))[0])
    synced = [s for s in synced if s is not None]
    return {
        "answer": {
            "slug": slug,
            "title": pick(a.get("title"), locale),
            "summary": pick(a.get("summary"), locale),
            "steps": list(pick(a.get("steps"), locale) or []),
            "assumptions": list(pick(a.get("assumptions"), locale) or []),
            "origin": a.get("origin"),
            "created_at": a.get("created_at"),
        },
        "table": _table(got),
        "chart": a.get("chart"),
        "checks": stored.get("checks") or [],
        "checked_at": stored.get("checked_at"),
        "freshness": {
            "last_built_at": _json(_last_built(conn, list(a.get("models") or []))),
            "last_sync_at": _json(max(synced)) if synced else None,
        },
    }


@router.post("/api/simple/answers/{slug}/check")
def check_answer(slug: str, request: Request, conn: DbConnReadOnly) -> dict:
    """Re-run R1 to R3 as the system and keep the result next to the answer."""
    _require_enabled()
    _require_permission(request, "read")
    from havn.engine.wizard import answers
    from havn.engine.wizard.reconcile import reconcile

    a = _answer_or_404(slug)
    checks = reconcile(conn, answers.as_plan(a), _metrics(), seed=str(a.get("session_id") or slug),
                       locale=_locale(request))
    built = answers.built_at(conn, list(a.get("models") or []))
    return answers.save_checks(_get_project_dir(), slug, checks, built=built)


def _drill_params(a: dict, request: Request) -> dict:
    allowed = [str(p) for p in (a.get("drill") or {}).get("params") or []]
    given = dict(request.query_params)
    given.pop("locale", None)
    unknown = sorted(set(given) - set(allowed))
    if unknown:
        raise HTTPException(400, f"Unknown drill parameter: {', '.join(unknown)}")
    missing = [p for p in allowed if p not in given]
    if missing:
        raise HTTPException(400, f"Missing drill parameter: {', '.join(missing)}")
    return {p: given[p] for p in allowed}


def _aggregate(values: list, how: str) -> Decimal | None:
    """Summed in Decimal, like reconciliation; ``_json`` makes it a float on the way out."""
    from havn.engine.wizard.reconcile import _aggregate as agg

    return agg(values, how)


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
                    "last_built_at": _json(warehouse.last_built(conn, name)) if node["kind"] == "model" else None})
    return out


@router.get("/api/simple/answers/{slug}/drill")
def drill_answer(slug: str, request: Request, conn: DbConnReadOnly) -> dict:
    _require_enabled()
    user = _require_permission(request, "read")
    from havn.engine.wizard import answers

    a = _answer_or_404(slug)
    drill = a.get("drill") or {}
    if not drill.get("sql"):
        raise HTTPException(404, "This answer has no drill")
    params = _drill_params(a, request)
    got = _read(conn, str(drill["sql"]), user, params=params or None, limit=answers.DRILL_ROW_CAP)
    measure = str(drill.get("measure_column") or "").lower()
    names = [c.lower() for c in got["columns"]]
    aggregate_value = None
    if drill.get("aggregate") not in (None, "none") and measure in names and not got["truncated"]:
        at = names.index(measure)
        aggregate_value = _aggregate([r[at] for r in got["rows"]], str(drill["aggregate"]))
    out = _table(got)
    out["aggregate_value"] = _json(aggregate_value)
    out["chain"] = _chain(conn, a, _locale(request))
    return out


@router.post("/api/simple/answers/{slug}/refresh")
def refresh_answer(slug: str, request: Request, conn: DbConn) -> dict:
    """Start the answer's job now, through the job run endpoint itself."""
    _require_enabled()
    _require_permission(request, "execute")
    from havn.server.routes.jobs import run_job

    a = _answer_or_404(slug)
    job = a.get("job")
    names = [job] if isinstance(job, str) else list(job or [])
    if not names:
        raise HTTPException(409, "This answer has no job")
    return run_job(names[0], request, conn)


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
        raise HTTPException(404, "Source not found")
    loaded = [{"schema": "landing", "name": t, "row_count": warehouse.row_count(conn, "landing", t)}
              for t in entry.get("tables") or [] if warehouse.table_exists(conn, "landing", t)]
    return entry, loaded


def _visibility_props(conn, name: str, locale: str) -> tuple[dict, dict]:
    from havn.engine.wizard.copy import t
    from havn.engine.wizard.flows.new_source import column_review_tables

    entry, loaded = _source_tables(conn, name)
    props = {"tables": column_review_tables(conn, loaded, locale),
             "labels": {"visible": t("visibility.visible", locale), "hidden": t("visibility.hidden", locale)}}
    return entry, props


@router.get("/api/simple/sources/{name}/visibility")
def get_visibility(name: str, request: Request, conn: DbConnReadOnly) -> dict:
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

