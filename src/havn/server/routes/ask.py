"""Ask the warehouse: questions answered through the semantic layer."""

from __future__ import annotations

import logging
import uuid

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from havn.engine import query_store, why
from havn.engine.ai import providers
from havn.engine.ai.ask import AskContext
from havn.engine.ai.config import AIConfigError, parse_ai_config
from havn.engine.ai.evaluate import expand_paths, load_cases, run_eval
from havn.engine.ai.metering import AskMeter, ask_month_tokens
from havn.engine.ai.service import accept_suggested_metric
from havn.engine.semantic import load_metrics
from havn.engine.write_queue import cursor_for
from havn.server.deps import (
    DbConnReadOnlyOptional,
    discover_models_cached,
    get_config,
    get_project_dir,
    get_shared_conn,
    require_permission,
)

logger = logging.getLogger("havn.server")

router = APIRouter()


class AskHistoryTurn(BaseModel):
    question: str = Field(..., min_length=1, max_length=2000)
    spec: dict | None = None


class AskRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=2000)
    history: list[AskHistoryTurn] = Field(default_factory=list, max_length=10)
    exploratory: bool = False
    summarize: bool = False
    #: The conversation it belongs to, which is kept for the person who asks. None keeps nothing.
    conversation: str | None = Field(default=None, pattern=r"^[A-Za-z0-9-]{8,64}$")


class AcceptMetricRequest(BaseModel):
    definition: dict
    path: str | None = None


class AskEvalRequest(BaseModel):
    paths: list[str] = Field(default_factory=lambda: ["tests/ask/*.yml"], max_length=50)


def _ai_config():
    config = get_config()
    try:
        return parse_ai_config((getattr(config, "_raw", None) or {}).get("ai"))
    except AIConfigError as e:
        raise HTTPException(400, str(e))


def _meter(user: dict, cap: int):
    """Records Ask's token use through cursors of the shared connection."""
    from havn.engine.wizard.warehouse import record_call

    def with_cursor(fn):
        cur = cursor_for(get_shared_conn())
        try:
            return fn(cur)
        finally:
            cur.close()

    return AskMeter(
        user=user.get("username"),
        cap=cap,
        used=lambda: with_cursor(ask_month_tokens),
        record=lambda row: with_cursor(lambda cur: record_call(cur, row)),
    )


def _context(request: Request, conn, user: dict):
    ai = _ai_config()
    try:
        provider = providers.provider_from_config(ai)
    except AIConfigError as e:
        raise HTTPException(400, str(e))
    project_dir = get_project_dir()
    try:
        models = discover_models_cached(project_dir / "transform")
    except Exception as e:
        logger.debug("Model discovery failed for ask: %s", e)
        models = []
    return AskContext(
        project_dir=project_dir,
        conn=conn,
        user=user,
        provider=provider,
        ai=ai,
        project_config=get_config(),
        models=list(models),
        meter=_meter(user, ai.ask_monthly_token_cap),
    )


def _examples(metrics: list) -> list[str]:
    """Questions to start from, made of this project's own metrics."""
    def words(name: str) -> str:
        # "revenue_total" and "costs_by_type_total" are names of files; what they count is said without the rest.
        return name.replace("_", " ").strip().split(" by ")[0].removesuffix(" total").removesuffix(" sum")

    def called(m) -> str:
        return m.label or words(m.name).capitalize()

    out: list[str] = []
    timed = next((m for m in metrics if m.time_dimension), None)
    split = next((m for m in metrics if m.dimensions), None)
    if timed:
        out.append(f"{called(timed)} by month this year")
    if split:
        out.append(f"{called(split)} by {words(split.dimensions[0])}")
    if timed:
        out.append(f"{called(timed)} by quarter this year")
    return out


@router.get("/api/ask/status")
def ask_status(request: Request) -> dict:
    """Whether Ask is configured, and with which provider (never the key)."""
    require_permission(request, "read")
    from havn.engine.ai.providers import provider_from_config

    metrics, errors = load_metrics(get_project_dir())
    out: dict = {"metrics": len(metrics), "metric_errors": errors, "examples": _examples(list(metrics.values()))}
    try:
        ai = parse_ai_config((getattr(get_config(), "_raw", None) or {}).get("ai"))
    except AIConfigError as e:
        return {**out, "configured": False, "error": str(e)}
    out.update(ai.public_dict())
    try:
        provider_from_config(ai)
        out["configured"] = True
        out["error"] = None
    except AIConfigError as e:
        out["configured"] = False
        out["error"] = str(e)
    return out


@router.post("/api/ask")
def ask_endpoint(request: Request, req: AskRequest, conn: DbConnReadOnlyOptional) -> dict:
    """Answer a question from the metric catalog, as the requesting user."""
    user = require_permission(request, "read")
    from havn.engine.ai.ask import ask

    ctx = _context(request, conn, user)
    try:
        from havn.server.deps import log_audit_shared

        log_audit_shared(
            user=user.get("username", "anonymous"),
            action="ask",
            resource=req.question[:500],
            ip_address=request.client.host if request.client else None,
        )
    except Exception:
        logger.debug("Failed to write audit log for ask", exc_info=True)

    with why.thread(get_project_dir(), f"ask_{req.conversation or uuid.uuid4().hex[:12]}", "ask", _person(user)):
        why.note(why.ASKED, "asked on the Ask page", text=req.question)
        answer = ask(
            req.question,
            ctx,
            history=[t.model_dump() for t in req.history],
            exploratory=req.exploratory,
            summarize=req.summarize,
        )
        found = {k: answer[k] for k in ("sql", "spec") if answer.get(k)}
        why.note(why.DID, f"the answer was {answer.get('status')}", more=found)
    if req.conversation and not user.get("agent") and answer.get("status") != "error":
        try:
            query_store.remember_turn(get_project_dir(), _person(user), req.conversation, req.question, answer)
        except (OSError, TypeError, ValueError):
            logger.warning("The conversation could not be kept", exc_info=True)
    return answer


def _person(user: dict) -> str:
    return str(user.get("username") or "anonymous")


@router.get("/api/ask/conversations")
def list_conversations(request: Request) -> dict:
    """What you asked in the last days, without the numbers. Nobody else's."""
    person = _person(require_permission(request, "read"))
    return {"conversations": query_store.conversations(get_project_dir(), person), "days": query_store.KEEP_DAYS}


@router.delete("/api/ask/conversations")
def clear_conversations(request: Request) -> dict:
    """Forget what you asked."""
    query_store.forget_conversations(get_project_dir(), _person(require_permission(request, "read")))
    return {"status": "cleared"}


@router.post("/api/ask/accept-metric")
def accept_metric(request: Request, req: AcceptMetricRequest) -> dict:
    """Save a suggested metric definition into metrics/."""
    require_permission(request, "write")

    try:
        path = accept_suggested_metric(get_project_dir(), req.definition, req.path)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"path": path}


@router.post("/api/ask/eval")
def ask_eval(request: Request, req: AskEvalRequest, conn: DbConnReadOnlyOptional) -> dict:
    """Run question -> spec eval cases from the project (planning only)."""
    user = require_permission(request, "read")

    project_dir = get_project_dir().resolve()
    files = []
    for f in expand_paths(req.paths, project_dir):
        try:
            inside = f.resolve().relative_to(project_dir)
        except ValueError:
            raise HTTPException(400, f"eval files must be inside the project: {f}")
        # What cannot be read as YAML is quoted in the answer, and .env must not be.
        if f.suffix not in (".yml", ".yaml") or any(part.startswith(".") for part in inside.parts):
            raise HTTPException(400, f"eval files are .yml files: {f.name}")
        files.append(f)
    cases, errors = load_cases(files)
    if not cases:
        raise HTTPException(400, "No eval cases found" + (f": {'; '.join(errors)}" if errors else ""))
    report = run_eval(cases, _context(request, conn, user))
    report["load_errors"] = errors
    report["files"] = [f.resolve().relative_to(project_dir).as_posix() for f in files]
    return report
