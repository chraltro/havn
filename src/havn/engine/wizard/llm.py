"""The one function that calls a language model for the simple view.

The purposes below and no others. Each call checks the monthly cap, sends one
JSON payload as one user message, records one row in ``_havn.ai_calls``
(tokens as the provider reports them, or estimated at four characters a
token), and returns the model's object after checking it against its JSON
schema. Whatever goes into ``payload`` was built by the flow from names,
the user's own text, the project's model and metric files,
:func:`havn.engine.ai.gate.table_context` and :func:`havn.engine.ai.gate.result_rows`.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from typing import Any, Callable, Iterable

from havn.engine import why
from havn.engine.ai.metering import billed_tokens
from havn.engine.ai.providers import EFFORTS, AgentMissing, AgentNotSignedIn, LLMProvider
from havn.engine.wizard import warehouse
from havn.engine.wizard.copy import t
from havn.engine.wizard.flows import WizardProblem

logger = logging.getLogger("havn.wizard.llm")

PURPOSES = ("route_source", "route_question", "route_reply", "build_plan", "repair_plan", "plan_dashboard", "explain_answer", "answer_about",
            "find_findings", "look_through_rows", "plan_report", "draft_report", "check_text", "check_hidden",
            "write_export", "merge_models")


class CapReached(WizardProblem):
    """This month's token cap for the wizard is used up."""


class InvalidModelOutput(WizardProblem):
    """The model's object does not fit its schema."""

    def __init__(self, message: str, errors: list[str]) -> None:
        super().__init__(message)
        self.errors = errors


def validate_json(value: Any, schema: dict, path: str = "$") -> list[str]:
    """The ways ``value`` breaks ``schema`` (the subset of JSON Schema the wizard uses)."""
    errors: list[str] = []
    types = schema.get("type")
    if types is not None:
        allowed = types if isinstance(types, list) else [types]
        if not any(_is_type(value, ty) for ty in allowed):
            return [f"{path}: expected {'/'.join(allowed)}"]
    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{path}: must be one of {schema['enum']}")
    if isinstance(value, str) and "maxLength" in schema and len(value) > schema["maxLength"]:
        errors.append(f"{path}: longer than {schema['maxLength']}")
    if isinstance(value, list):
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            errors.append(f"{path}: more than {schema['maxItems']} items")
        if "minItems" in schema and len(value) < schema["minItems"]:
            errors.append(f"{path}: fewer than {schema['minItems']} items")
        if isinstance(schema.get("items"), dict):
            for i, item in enumerate(value):
                errors += validate_json(item, schema["items"], f"{path}[{i}]")
    if isinstance(value, dict):
        props = schema.get("properties") or {}
        for key in schema.get("required") or []:
            if key not in value:
                errors.append(f"{path}.{key}: required")
        for key, sub in props.items():
            if key in value:
                errors += validate_json(value[key], sub, f"{path}.{key}")
        if schema.get("additionalProperties") is False:
            extra = sorted(set(value) - set(props))
            if extra:
                errors.append(f"{path}: unexpected keys {', '.join(extra)}")
        elif isinstance(schema.get("additionalProperties"), dict):
            for key in set(value) - set(props):
                errors += validate_json(value[key], schema["additionalProperties"], f"{path}.{key}")
    return errors


def _is_type(value: Any, ty: str) -> bool:
    if ty == "object":
        return isinstance(value, dict)
    if ty == "array":
        return isinstance(value, list)
    if ty == "string":
        return isinstance(value, str)
    if ty == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if ty == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if ty == "boolean":
        return isinstance(value, bool)
    if ty == "null":
        return value is None
    return False


def columns_sent(payload: Any) -> list[str]:
    """``table.column`` for every visible column whose samples or values are in ``payload``."""
    out: list[str] = []

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            if "table" in node and "columns" in node and "sample_rows" in node:
                out.extend(f"{node['table']}.{c['name']}" for c in node["columns"]
                           if c.get("visible") and (node["sample_rows"] or c.get("values")))
                return
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(payload)
    return out


def _setup_problem(e: Exception, locale: str) -> str | None:
    """What to say when the model cannot be reached because the server is not set up for it."""
    if isinstance(e, AgentMissing):
        return t("model_not_installed", locale)
    if isinstance(e, AgentNotSignedIn):
        return t("model_not_signed_in", locale)
    return None


def call(
    purpose: str,
    *,
    system: str,
    payload: dict,
    schema: dict,
    session,
    conn,
    tier: str,
    provider: Callable[[str], LLMProvider],
    cap: int = 0,
    columns: Iterable[str] = (),
    effort: str | None = None,
    heard: Callable[[str], None] | None = None,
) -> dict:
    """Ask the model for one object. Raises CapReached or a WizardProblem.

    ``conn`` is a cursor on the server's shared write path: the cap is read
    and the call is recorded through it. ``provider`` builds the provider for
    ``tier``. ``columns`` are those a result in ``payload`` came from; the ones
    with sample rows are found in it. ``effort`` is the least the model is to
    think, where the provider can be told. ``heard`` gets the answer piece by piece, where the provider can.
    """
    if purpose not in PURPOSES:
        raise ValueError(f"unknown model call purpose {purpose!r}")
    locale = getattr(session, "locale", "en")
    if cap and warehouse.month_tokens(conn) >= cap:
        raise CapReached(t("cap_reached", locale))

    message = json.dumps(payload, ensure_ascii=False, default=str, sort_keys=True)
    sha = hashlib.sha256((system + "\n" + message).encode("utf-8")).hexdigest()
    sent = [*columns_sent(payload), *columns]
    row: dict[str, Any] = {
        "username": getattr(session, "user", None),
        "session_id": getattr(session, "id", None),
        "purpose": purpose,
        "prompt_sha256": sha,
        "columns_sent": ",".join(sent) or None,
        "provider": "unknown",
        "model": "unknown",
    }
    began = time.monotonic()
    result: dict | None = None
    error: str | None = None
    told: str | None = None
    prov: LLMProvider | None = None
    try:
        prov = provider(tier)
        row["provider"] = getattr(prov, "name", "unknown")
        row["model"] = getattr(prov, "model", "") or "unknown"
        prov.last_usage, prov.heard = None, heard
        if effort and prov.effort and EFFORTS.index(prov.effort) < EFFORTS.index(effort):
            prov.effort = effort
        result = prov.complete_json(
            system=system, messages=[{"role": "user", "content": message}], schema=schema
        )
    except Exception as e:  # noqa: BLE001 - recorded, then raised as a WizardProblem
        from havn.engine.ai.gate import scrub_text

        error = scrub_text(str(e), [])
        told = _setup_problem(e, locale)
    # Also set when the call failed after the model had answered (an answer
    # cut off at max_tokens, a refusal): those tokens were billed.
    row.update(billed_tokens(prov, len(system) + len(message), result))
    row["ok"] = error is None
    row["error"] = error
    why.model(purpose, prov, began, result, error)
    try:
        warehouse.record_call(conn, row)
    except Exception:
        logger.exception("Could not record a language model call")
    if error is not None:
        raise WizardProblem(told or t("model_failed_because", locale, error=error))
    problems = validate_json(result, schema)
    if problems:
        raise InvalidModelOutput(t("model_failed", locale), problems)
    return result
