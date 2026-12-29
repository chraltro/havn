"""How a whole dashboard looks: a theme, a background colour and letters, in its settings under ``theme``.

What each name stands for is in the frontend (``simple/themes.ts``), where the
text gets a colour that can be read on the background.
"""

from __future__ import annotations

import re
from typing import Any

KEY = "theme"
NAMES = ("sand", "forest", "sea", "night", "spring", "christmas")
FONTS = ("serif", "system", "round", "typewriter", "narrow")
_HEX = re.compile(r"#[0-9a-fA-F]{6}")


def read(raw: Any) -> dict | None:
    """``{"name", "background", "font"}`` with what is chosen, or None for how havn usually looks. ValueError for a word
    that is none of them."""
    if not isinstance(raw, dict):
        return None
    out = {}
    for key, fits in (("name", NAMES.__contains__), ("font", FONTS.__contains__),
                      ("background", lambda v: isinstance(v, str) and _HEX.fullmatch(v))):
        value = raw.get(key)
        if value in (None, ""):
            continue
        if not fits(value):
            raise ValueError(f"unknown {key}")
        out[key] = value.lower()
    return out or None


def of(settings: dict | None) -> dict | None:
    """The look of a dashboard. What makes no sense counts as absent."""
    try:
        return read((settings or {}).get(KEY))
    except (ValueError, AttributeError):
        return None
