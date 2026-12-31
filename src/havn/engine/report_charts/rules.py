"""What the charts of a report and those in the browser have in common.

``rules.json`` has it once, and the browser reads the same file (``frontend/src/charts/shared.ts``).
"""
from __future__ import annotations

import json
from pathlib import Path

_RULES = json.loads(Path(__file__).with_name("rules.json").read_text(encoding="utf-8"))

#: The colours in the order they are given out. Paper is light.
SERIES_COLORS: list[str] = _RULES["light"]
PALETTES: dict[str, list[str]] = {"default": SERIES_COLORS, **_RULES["palettes"]}
REST_COLOR: str = _RULES["rest"]["light"]
INK = "#0b0b0b"
INK_SECONDARY = "#52514e"
GRID = "#e4e3df"
SURFACE = "#fcfcfb"
TRACK = "#e1e1df"
TOTAL_COLOR = "#333b45"

#: Every type a saved chart can have, and the names some had before.
KINDS: list[str] = _RULES["kinds"]
OLDER: dict[str, str] = _RULES["older"]
#: Those that can be divided by a name in the data.
BY_NAME = set(_RULES["by_name"])
OF_ONE = set(_RULES["of_one"])
#: Charts with a mark or a place per name, those that are a whole, and those that are piled up.
COUNTED = set(_RULES["counted"])
WHOLE = set(_RULES["whole"])
PILED = set(_RULES["piled"])
#: Drawn from the rows as the query gives them: a column that gave another type its series is one of theirs here.
AS_THEY_ARE = set(_RULES["as_they_are"])
#: These write the name of their one number at its axis.
TITLED = set(_RULES["titled"])

#: Names the parts of a whole have before the rest are added together: a slice per month of a year.
MOST_PARTS: int = _RULES["most_parts"]
#: Columns there is room for in the width of a report.
MOST_COLUMNS = 60

#: How a column is called that holds places, the country they are in, or how far north and east they are.
PLACES: dict[str, str] = _RULES["places"]

WORDS: dict[str, dict[str, str]] = _RULES["words"]
#: What is written behind a number cut to thousands, millions and so on: 12.3K.
SIZES: dict[str, list[str]] = _RULES["sizes"]
#: What the amounts of a chart can be written in: how much, with how many decimals, what a title adds, and when it says it already.
UNITS: dict[str, dict] = _RULES["units"]
SHORT_MONTHS = {
    "nb": ["jan.", "feb.", "mars", "apr.", "mai", "juni", "juli", "aug.", "sep.", "okt.", "nov.", "des."],
    "en": ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
}


class CannotDraw(Exception):
    """The rows hold too little for this type of chart. The report shows them as a table."""
