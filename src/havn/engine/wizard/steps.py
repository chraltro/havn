"""The step components: what a step may carry and what an answer may say.

The registry is closed. The server refuses to emit a component outside it,
and every answer is checked against the component of the step it answers,
so a client can neither invent a screen nor send values its screen did not
ask for.
"""

from __future__ import annotations

import re
import secrets
from typing import Any

from havn.engine.wizard.copy import t

COMPONENTS = (
    "choice", "form", "progress", "column_review", "table_preview",
    "plan_review", "proposal", "result", "schedule", "message", "compose", "report_setup", "findings",
)
ACTION_KINDS = ("primary", "secondary", "quiet")
FIELD_TYPES = ("text", "secret", "number", "select", "url", "file")
TASK_STATUSES = ("waiting", "running", "done", "failed")
COMPOSE_KINDS = ("heading", "text", "note", "field", "table", "code", "view")
MAX_COMPOSE_CHILDREN = 30
MAX_TEXT = 2000

_REQUIRED_PROPS: dict[str, tuple[str, ...]] = {
    "choice": ("options",),
    "form": ("fields",),
    "progress": ("tasks",),
    "column_review": ("tables",),
    "table_preview": ("columns", "rows"),
    "plan_review": ("summary", "steps"),
    "proposal": ("what", "rows"),
    "result": ("table", "checks"),
    "schedule": ("options",),
    "message": ("tone", "text"),
    "compose": ("children",),
    "findings": ("turns",),
    "report_setup": ("title", "company", "period", "periods", "answers"),
}


class StepError(ValueError):
    """The server tried to emit a step that breaks the component contract."""


class FieldErrors(ValueError):
    """An answer the user can fix: ``{field: message}``."""

    def __init__(self, errors: dict[str, str]) -> None:
        super().__init__("; ".join(f"{k}: {v}" for k, v in errors.items()))
        self.errors = errors


def new_step_id() -> str:
    return "st_" + secrets.token_hex(4)


def action(id: str, label: str, kind: str = "secondary", href: str | None = None) -> dict:
    """An action button. ``href`` marks one the client follows itself (navigation)."""
    out = {"id": id, "label": label, "kind": kind}
    if href:
        out["href"] = href
    return out


def make_step(
    state: str,
    component: str,
    title: str,
    *,
    props: dict | None = None,
    body: str | None = None,
    actions: list[dict] | None = None,
    free_text: dict | None = None,
    progress: dict | None = None,
    error: str | None = None,
) -> dict:
    step = {
        "id": new_step_id(),
        "state": state,
        "component": component,
        "title": title,
        "body": body,
        "props": props or {},
        "actions": actions or [],
        "free_text": free_text or {"enabled": False, "placeholder": None},
        "progress": progress,
        "pending": False,
        "poll_ms": 0,
        "error": error,
    }
    check_step(step)
    return step


def check_step(step: dict) -> None:
    """Refuse a step whose component or props break the contract."""
    comp = step.get("component")
    if comp not in COMPONENTS:
        raise StepError(f"component {comp!r} is not in the registry")
    props = step.get("props") or {}
    missing = [k for k in _REQUIRED_PROPS[comp] if k not in props]
    if missing:
        raise StepError(f"{comp}: missing props {', '.join(missing)}")
    actions = step.get("actions") or []
    if sum(1 for a in actions if a.get("kind") == "primary") > 1:
        raise StepError("a step has at most one primary action")
    for a in actions:
        if a.get("kind") not in ACTION_KINDS:
            raise StepError(f"unknown action kind {a.get('kind')!r}")
    if comp == "form":
        for f in props["fields"]:
            if f.get("type") not in FIELD_TYPES:
                raise StepError(f"unknown field type {f.get('type')!r}")
            if f.get("type") == "secret" and f.get("value"):
                raise StepError("a secret field never carries a value")
    if comp == "progress":
        for task in props["tasks"]:
            if task.get("status") not in TASK_STATUSES:
                raise StepError(f"unknown task status {task.get('status')!r}")
    if comp == "compose":
        children = props["children"]
        if len(children) > MAX_COMPOSE_CHILDREN:
            raise StepError(f"compose holds at most {MAX_COMPOSE_CHILDREN} children")
        for child in children:
            if child.get("kind") not in COMPOSE_KINDS:
                raise StepError(f"unknown compose child {child.get('kind')!r}")
            if any(isinstance(v, dict) and "children" in v for v in child.values()):
                raise StepError("compose children do not nest")


# ---------------------------------------------------------------------------
# Answers
# ---------------------------------------------------------------------------


def _check_field(f: dict, value: Any, locale: str) -> tuple[Any, str | None]:
    ftype = f.get("type")
    blank = value is None or (isinstance(value, str) and not value.strip())
    if blank:
        if f.get("required"):
            return None, t({"file": "upload.missing", "select": "field.choose"}.get(ftype, "field.required"), locale)
        return None, None
    if ftype == "number":
        try:
            num = float(value)
        except (TypeError, ValueError):
            return None, t("field.number", locale)
        return int(num) if num.is_integer() else num, None
    value = str(value).strip() if ftype != "secret" else str(value)
    if len(value) > MAX_TEXT:
        return None, t("field.pattern", locale)
    if ftype == "select":
        allowed = {str(o.get("id", o)) if isinstance(o, dict) else str(o) for o in f.get("options") or []}
        if value not in allowed:
            return None, t("field.option", locale)
    if ftype == "url" and not value.startswith(("http://", "https://")):
        return None, t("field.url", locale)
    if f.get("pattern") and not re.search(f["pattern"], value):
        return None, t("field.pattern", locale)
    return value, None


def _form_values(fields: list[dict], values: dict, locale: str) -> dict:
    given = values.get("fields") if isinstance(values, dict) else None
    given = given if isinstance(given, dict) else {}
    out: dict[str, Any] = {}
    errors: dict[str, str] = {}
    for f in fields:
        name = f["name"]
        clean, err = _check_field(f, given.get(name), locale)
        if err:
            errors[name] = err
        elif clean is not None:
            out[name] = clean
    if errors:
        raise FieldErrors(errors)
    return {"fields": out}


def _preview_values(props: dict, action_id: str, values: dict, locale: str) -> dict:
    """The answer to a preview with choices: which sheet and header row, and what each column is."""
    out: dict[str, Any] = {}
    for name in ("sheet", "header"):
        if not props.get(name):
            continue
        given = values.get(name, props[name]["value"])
        if given not in [o["id"] for o in props[name]["options"]]:
            raise FieldErrors({name: t("field.option", locale)})
        out[name] = given
    if action_id == "reread":
        return out
    allowed = {k["id"] for k in props["kinds"]}
    given = values.get("kinds") if isinstance(values.get("kinds"), dict) else {}
    kinds = {c["key"]: given.get(c["key"], c["kind"]) for c in props["choices"]}
    wrong = {f"kinds.{k}": t("field.option", locale) for k, v in kinds.items() if v not in allowed}
    if wrong:
        raise FieldErrors(wrong)
    if all(v == "skip" for v in kinds.values()):
        raise FieldErrors({"kinds": t("preview.none_left", locale)})
    return {**out, "kinds": kinds}


def validate_answer(step: dict, action_id: str, values: Any, text: str | None, locale: str) -> dict:
    """Check ``values`` against ``step``'s component; return them cleaned.

    Raises FieldErrors (HTTP 400) for anything the user can fix.
    """
    values = values if isinstance(values, dict) else {}
    comp = step["component"]
    props = step.get("props") or {}
    act = next((a for a in step.get("actions") or [] if a["id"] == action_id and not a.get("href")), None)
    if act is None:
        raise FieldErrors({"action": f"unknown action {action_id!r}"})
    if act.get("skip_values"):
        return {}

    if comp == "choice":
        ids = [o["id"] for o in props["options"]]
        selected = values.get("selected") or []
        if not isinstance(selected, list) or any(s not in ids for s in selected):
            raise FieldErrors({"selected": t("field.option", locale)})
        selected = list(dict.fromkeys(selected))
        if not selected and text:
            return {"selected": [], **({"look": True} if values.get("look") is True else {})}
        multiple = bool(props.get("multiple"))
        lo = int(props.get("min") or 1)
        hi = int(props.get("max") or (len(ids) if multiple else 1))
        if not selected:
            key = "field.choose_one" if (step.get("free_text") or {}).get("enabled") else "field.choose"
            raise FieldErrors({"selected": t(key, locale)})
        if not multiple and len(selected) != 1:
            raise FieldErrors({"selected": t("field.option", locale)})
        if len(selected) < lo:
            raise FieldErrors({"selected": t("field.choose", locale)})
        if len(selected) > hi:
            raise FieldErrors({"selected": t("field.choose_max", locale, max=hi)})
        toggle = props.get("toggle")
        if toggle:
            return {"selected": selected, toggle["name"]: bool(values.get(toggle["name"], toggle["value"]))}
        return {"selected": selected}

    if comp == "form":
        return _form_values(props["fields"], values, locale)

    if comp == "column_review":
        decisions = values.get("decisions")
        if not isinstance(decisions, dict):
            raise FieldErrors({"decisions": t("field.decisions", locale)})
        out: dict[str, dict[str, bool]] = {}
        missing: list[str] = []
        for table in props["tables"]:
            key = f"{table['schema']}.{table['name']}"
            given = decisions.get(key) if isinstance(decisions.get(key), dict) else {}
            out[key] = {}
            for col in table["columns"]:
                v = given.get(col["name"])
                if not isinstance(v, bool):
                    missing.append(f"{key}.{col['name']}")
                else:
                    out[key][col["name"]] = v
        if missing:
            raise FieldErrors({"decisions": t("field.decisions", locale) + " " + ", ".join(missing[:10])})
        answer: dict = {"decisions": out}
        if isinstance(values.get("leave_out"), dict):
            answer["leave_out"] = {
                f"{t['schema']}.{t['name']}": [c["name"] for c in t["columns"] if c.get("optional")
                                               and c["name"] in (values["leave_out"].get(f"{t['schema']}.{t['name']}") or [])]
                for t in props["tables"]}
        given = values.get("people")
        if not isinstance(given, dict):
            return answer
        # Hidden from the language model, and shown to people. Anything else that is hidden is hidden from everybody.
        return {**answer, "people": {
            key: [c for c in given.get(key) or [] if isinstance(c, str) and cols.get(c) is False] for key, cols in out.items()}}

    if comp == "table_preview" and props.get("choices"):
        return _preview_values(props, action_id, values, locale)

    if comp == "report_setup":
        chosen = values.get("answers")
        ids = {a["slug"] for a in props["answers"]}
        if not isinstance(chosen, list) or not chosen or any(c not in ids for c in chosen):
            raise FieldErrors({"answers": t("field.choose", locale)})
        if values.get("period") not in {p["id"] for p in props["periods"]}:
            raise FieldErrors({"period": t("field.option", locale)})
        words = {k: " ".join(str(values.get(k) or "").split())[:120] for k in ("title", "company")}
        return {**words, "period": values["period"], "answers": list(dict.fromkeys(chosen))}

    if comp == "result":
        out = {k: True for k in ("change", "redraw", "look") if values.get(k) is True}
        times = {c["id"] for c in (props.get("time") or {}).get("choices") or []}
        return {**out, "time": values["time"]} if values.get("time") in times else out

    if comp == "schedule":
        ids = [o["id"] for o in props["options"]]
        if values.get("selected") not in ids:
            raise FieldErrors({"selected": t("field.option", locale)})
        return {"selected": values["selected"]}

    if comp == "compose":
        fields = [
            {"name": c["name"], "type": c.get("type", "text"), "required": c.get("required", False)}
            for c in props["children"] if c.get("kind") == "field"
        ]
        if not fields:
            return {}
        return _form_values(fields, values, locale)

    return {}
