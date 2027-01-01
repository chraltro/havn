"""What the form for signing in to a source is made of: its fields, its guide and a second way in."""

from __future__ import annotations

from typing import Any

from havn.engine.wizard import library
from havn.engine.wizard.copy import pick
from havn.engine.wizard.steps import action


def field_for(p, locale: str, kept: dict) -> dict:
    if p.secret:
        ftype = "secret"
    elif p.param_type == "enum" or p.enum_values:
        ftype = "select"
    elif p.param_type == "integer":
        ftype = "number"
    elif p.param_type == "url":
        ftype = "url"
    else:
        ftype = "text"
    field = {
        "name": p.name,
        "label": p.name.replace("_", " ").capitalize(),
        "help": p.description,
        "type": ftype,
        "required": bool(p.required and p.default is None),
        "placeholder": p.example if isinstance(p.example, str) or p.example is None else str(p.example),
    }
    if ftype == "select":
        field["options"] = list(p.enum_values or [])
    if p.pattern:
        field["pattern"] = p.pattern
    if ftype != "secret":
        value = kept.get(p.name, p.default)
        if value is not None:
            field["value"] = value
    return field


def guide_of(src: library.SourceDef | None, locale: str) -> dict | None:
    if not src or not src.guide:
        return None
    steps = []
    for s in src.guide.get("steps") or []:
        step = {"text": pick(s.get("text"), locale)}
        if s.get("link"):
            step["link"] = {"label": pick(s["link"].get("label"), locale), "url": s["link"].get("url")}
        steps.append(step)
    return {"title": pick(src.guide.get("title"), locale), "steps": steps}


def other_login(ctx: Any, src: library.SourceDef | None) -> dict | None:
    """The source's second way to sign in, when that is the one in use: picked here, or what the connection has."""
    other = src.other_login if src else None
    if not other:
        return None
    kept = ctx.data.get("kept") or {}
    before = all(kept.get(k) == v for k, v in other["config"].items())
    return other if ctx.data.get("other_login", before) else None


def to_the_other(ctx: Any, src: library.SourceDef | None, now: dict | None) -> list[dict]:
    """The button to the way of signing in that is not shown."""
    if not src or not src.other_login:
        return []
    label = pick(src.other_login["back" if now else "label"], ctx.locale)
    return [{**action("other_login", label, "quiet"), "skip_values": True}]
