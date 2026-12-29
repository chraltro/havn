"""How a whole dashboard looks: a theme, a background colour and letters, in its settings under ``theme``.

What each name stands for is in the frontend (``simple/themes.ts``), where the
text gets a colour that can be read on the background. Under it lies the look
of the company, or another one that is saved (:mod:`havn.engine.looks`).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

KEY = "theme"
NAMES = ("sand", "forest", "sea", "night", "spring", "christmas")
FONTS = ("serif", "system", "round", "typewriter", "narrow")
_HEX = re.compile(r"#[0-9a-fA-F]{6}")


def read(raw: Any) -> dict | None:
    """What is chosen of ``name``, ``background`` and ``font``, of the saved ``look`` it stands on, and of ``colors``,
    ``face`` (a font by its name) and ``amounts`` of its own; None for nothing. ValueError for a word that is none."""
    from havn.engine import looks

    if not isinstance(raw, dict):
        return None
    out: dict[str, Any] = {}
    if raw.get("look") not in (None, ""):
        out["look"] = str(raw["look"])[:100]
    try:
        own = looks.checked({"name": "own", "colors": raw.get("colors"), "font": raw.get("face"), "amounts": raw.get("amounts")})
    except looks.LookError:
        raise ValueError("unknown look") from None
    out.update({("face" if k == "font" else k): v for k, v in own.items() if k != "name"})
    for key, fits in (("name", NAMES.__contains__), ("font", FONTS.__contains__),
                      ("background", lambda v: isinstance(v, str) and _HEX.fullmatch(v))):
        value = raw.get(key)
        if value in (None, ""):
            continue
        if not fits(value):
            raise ValueError(f"unknown {key}")
        out[key] = value.lower()
    return out or None


#: Where the engineer view kept the colour of the page before both views had one.
_CANVAS = "canvasBgColor"


def shown(settings: dict | None, project_dir: Path | None) -> dict | None:
    """The look of a dashboard as the pages draw it: what is chosen for it, and under ``base`` what it stands on."""
    from havn.engine import looks

    theme = of(settings)
    base = looks.of_theme(theme, project_dir)
    return {**(theme or {}), "base": base} if base else theme


def of(settings: dict | None) -> dict | None:
    """What is chosen for a dashboard, with the one colour its page has in both views. What makes no sense counts as absent."""
    settings = settings if isinstance(settings, dict) else {}
    try:
        theme = read(settings.get(KEY))
    except ValueError:
        theme = None
    canvas = settings.get(_CANVAS)
    if isinstance(canvas, str) and _HEX.fullmatch(canvas) and not (theme or {}).get("background"):
        theme = {**(theme or {}), "background": canvas.lower()}
    return theme


def kept(theme: dict | None) -> dict:
    """The settings that make ``theme`` the look of a dashboard."""
    return {KEY: theme, _CANVAS: None}


def with_page_colour(settings: dict, changes: dict) -> dict:
    """``changes`` to ``settings`` with the colour of the page where both views read it, however it was sent."""
    if _CANVAS not in changes:
        return changes
    colour = changes[_CANVAS]
    theme = {k: v for k, v in (of(settings) or {}).items() if k != "background"}
    if isinstance(colour, str) and _HEX.fullmatch(colour):
        theme["background"] = colour.lower()
    return {**changes, **kept(theme or None)}
