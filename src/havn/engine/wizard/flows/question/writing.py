"""What the language model is writing right now, in the progress list: "Writing silver.customer"."""

from __future__ import annotations

import json
import re
from typing import Callable

from havn.engine.wizard.flows import Ctx
from havn.engine.wizard.plans import lookup

#: The line in the progress list that a plan is written under.
_TASK = {"build_plan": "plan", "repair_plan": "repair"}
_TEXT = r'"((?:[^"\\]|\\.)*)"'
_PATH = re.compile(rf'"path"\s*:\s*{_TEXT}')
_MODEL = re.compile(r"transform/(\w+)/(\w+)\.(?:sql|py)")
#: The parts of a plan after its files, in the order they are written.
_PART = re.compile(r'"(drill|controls|links)"\s*:\s*[{\[]')
#: The name of a control: a text, or one per language.
_LABEL = re.compile(rf'"label"\s*:\s*(?:\{{[^{{}}]*?"(?:nb|en)"\s*:\s*)?{_TEXT}')
LONGEST = 90


def follow(ctx: Ctx, purpose: str) -> Callable[[str], None] | None:
    """What hears each piece of a plan and tells of it, or None when nobody is waiting for one."""
    handle, task = ctx.handle, _TASK.get(purpose)
    if handle is None or task is None:
        return None
    text = ""
    # What it thinks about after a look in the data, or after a check that failed, is already there.
    told = ("writing.thinking", "") if task == "repair" or ctx.data.get("lookups") else None

    def heard(new: str) -> None:
        nonlocal text, told
        text += new
        if (now := doing(text)) and now != told:
            told = now
            key, name = now
            handle.task(task, "running", ctx.t(key, name=name))

    return heard


def doing(text: str) -> tuple[str, str] | None:
    """``(copy key, name)`` of what the last of ``text``, a plan that is not finished, is about."""
    if not text.strip():
        return "writing.thinking", ""
    parts = list(_PART.finditer(text))
    if parts and parts[-1][1] == "controls":
        labels = [_plain(m[1]) for m in _LABEL.finditer(text, parts[-1].end())]
        name = labels[-1] if labels else ""
        # A stand-in for a name that is hidden is no name to show.
        shown = name and len(name) <= LONGEST and not lookup.STAND_IN_RE.search(name)
        return ("writing.control", name) if shown else ("writing.controls", "")
    if parts:
        return f"writing.{parts[-1][1]}", ""
    if paths := _PATH.findall(text):
        model = _MODEL.fullmatch(_plain(paths[-1]))
        return ("writing.model", f"{model[1]}.{model[2]}") if model else ("writing.metric", "")
    return None if '"lookups"' in text else ("writing.steps", "")


def written(ctx: Ctx, plan: dict) -> str | None:
    """How much was written, once it is."""
    models = sum(bool(_MODEL.fullmatch(str(f.get("path")))) for f in plan.get("files") or [])
    return ctx.t("writing.done", models=models, controls=len(plan.get("controls") or [])) if models else None


def _plain(written: str) -> str:
    try:
        return str(json.loads(f'"{written}"')).strip()
    except ValueError:
        return ""
