"""The charts of a report, drawn with matplotlib as the dashboard draws them in the browser.

A report has no browser, so every chart type a widget can have is drawn a
second time here. What is drawn follows ``frontend/src/charts``: which columns
are read, what an empty cell looks like, which colour a name gets and when a
number is written short. Change one and the other has to follow.
"""

from __future__ import annotations

import datetime as _dt
import math
import operator
import re
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from decimal import Decimal
from typing import Any

from havn.engine.dashboards.widget import config_of
from havn.engine.rounding import places, rounded

# The light half of the colours in frontend/src/charts/charts.css, in the order they are given out.
SERIES_COLORS = ["#17907a", "#d95a1a", "#257de0", "#a97a00", "#d8528f", "#4d8b12", "#7a4fd8", "#c93a3a"]
PALETTES = {
    "default": SERIES_COLORS,
    "colorblind": ["#0072B2", "#E69F00", "#56B4E9", "#009E73", "#D55E00", "#CC79A7", "#F0E442", "#000000"],
    "categorical": ["#4e79a7", "#f28e2b", "#e15759", "#76b7b2", "#59a14f", "#edc948", "#b07aa1", "#ff9da7", "#9c755f",
                    "#bab0ac"],
    "sequential": ["#08519c", "#1361a0", "#2171b5", "#4292c6", "#6baed6", "#9ecae1", "#c6dbef", "#deebf7"],
    "diverging": ["#b2182b", "#2166ac", "#d6604d", "#4393c3", "#f4a582", "#92c5de", "#fddbc7", "#d1e5f0"],
}
REST_COLOR = "#7b8088"
INK = "#0b0b0b"
INK_SECONDARY = "#52514e"
GRID = "#e4e3df"
SURFACE = "#fcfcfb"
TRACK = "#e1e1df"
TOTAL_COLOR = "#333b45"

#: Every type a saved chart can have, each with how it is drawn. ``CHART_TYPES`` in the browser is the same list.
BY_NAME = {"bar", "grouped", "hbar", "line", "area", "stacked", "stacked100", "stacked_area"}
OF_ONE = {"pie", "donut", "treemap", "funnel", "waterfall", "sparkline"}
#: Names from before the types had the ones they have now.
OLDER = {"column": "bar", "stacked_bar": "stacked", "grouped_bar": "grouped", "horizontal_bar": "hbar"}

#: Names the parts of a whole have before the rest are added together: a slice per month of a year.
MOST_PARTS = 12
#: Charts with a mark or a place per name, those that are a whole, and those that are piled up.
COUNTED = BY_NAME | {"pie", "donut", "treemap", "combo", "funnel", "radar"}
WHOLE = {"pie", "donut", "treemap"}
#: Drawn from the rows as the query gives them: a column that gave another type its series is one of theirs here.
AS_THEY_ARE = {*OF_ONE, "heatmap", "sankey", "bubble", "histogram", "gauge", "progress", "bullet"}
PILED = {"stacked", "stacked100", "stacked_area"}
#: Columns there is room for in the width of a report.
MOST_COLUMNS = 60

WORDS = {
    "total": {"nb": "Sum", "en": "Total"},
    "other": {"nb": "Andre", "en": "Other"},
    "none": {"nb": "tom", "en": "empty"},
    "count": {"nb": "Antall", "en": "Count"},
    "target": {"nb": "Mål", "en": "Target"},
    "beside": {"nb": "{first}. I grått: {others}.", "en": "{first}. In grey: {others}."},
    "left_out": {"nb": "{count} negative er ikke tegnet.", "en": "{count} negative left out."},
    "more_rows": {"nb": "{shown} av {total} rader er tegnet.", "en": "{shown} of {total} rows are drawn."},
}
SHORT_MONTHS = {
    "nb": ["jan.", "feb.", "mars", "apr.", "mai", "juni", "juli", "aug.", "sep.", "okt.", "nov.", "des."],
    "en": ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
}


class CannotDraw(Exception):
    """The rows hold too little for this type of chart. The report shows them as a table."""


# ---------------------------------------------------------------------------
# Numbers and dates
# ---------------------------------------------------------------------------


def number_in(v: Any) -> float | None:
    if isinstance(v, bool) or v is None or v == "":
        return None
    try:
        n = float(v)
    except (TypeError, ValueError):
        return None
    return n if math.isfinite(n) else None


def _grouped(v: float, digits: int, locale: str, least: int | None = None) -> str:
    """``v`` with at most ``digits`` decimals and at least ``least``, the same number of them when it is left out."""
    # Halves away from zero, as the browser rounds them.
    text = f"{rounded(float(v), digits):,.{digits}f}"
    if least is not None and digits > least:
        whole, _, rest = text.partition(".")
        rest = rest[:least] + rest[least:].rstrip("0")
        text = f"{whole}.{rest}" if rest else whole
    if not text.strip("-0.,"):
        text = text.lstrip("-")
    if locale == "nb":
        text = text.replace(",", " ").replace(".", ",").replace(" ", "\u00a0").replace("-", "\u2212")
    return text


def _is_whole(v: float) -> bool:
    return float(round(v, 2)).is_integer()


def _small(v: float, than: float) -> bool:
    return 1e-9 < abs(v) < than


_UNITS = {"en": ["", "K", "M", "B", "T"], "nb": ["", "k", "\u00a0mill.", "\u00a0mrd.", "\u00a0bill."]}


def compact(v: float, locale: str, digits: int | None = None, most: int | None = None) -> str:
    """12.3K, 1.5M; 12,3k and 1,5 mill. in Norwegian. Three digits, unless ``digits`` or at ``most`` so many decimals."""
    at = 0
    while at < 4 and abs(v) >= 1000 ** (at + 1):
        at += 1
    while True:
        size = abs(v) / 1000**at
        kept = digits if digits is not None else most if most is not None else 0 if size >= 99.95 else 1 if size >= 9.995 else 2
        if at == 4 or rounded(size, kept) < 1000:
            break
        at += 1
    return _grouped(math.copysign(size, v), kept, locale, digits if digits is not None else 0) + _UNITS[locale][at]


def _least(v: float, locale: str, digits: int = 2, power: bool | None = None) -> str:
    """The first digits of a number too small for decimals: 0.0012, 2.3E-6."""
    shown = f"{v:.{digits - 1}e}"
    front, _, back = shown.partition("e")
    if abs(v) < 0.0001 if power is None else power:
        text = f"{Decimal(front).normalize():f}E{int(back)}"
    else:
        text = f"{Decimal(shown).normalize():f}"
    return text.replace(".", ",").replace("-", "\u2212") if locale == "nb" else text


def decimals(values: list[float | None], unit: str | None = None) -> int:
    """The decimals for numbers read together, see :mod:`havn.engine.rounding`."""
    return places(values, unit)


def value_text(v: float, locale: str, unit: str | None = None, digits: int | None = None) -> str:
    """A number as a page writes it, with what it counts. Give ``digits`` for one that stands in a column with others."""
    text = _least(v, locale) if _small(v, 0.005) else _grouped(v, decimals([v], unit) if digits is None else digits, locale)
    return text + ("" if unit == "%" and locale == "en" else "\u00a0") + unit if unit else text


def _sized(v: float, step: float, top: float, locale: str) -> str | None:
    """A tick among others up to ``top``: all of an axis are in thousands, or all in millions, with the same number of decimals."""
    at = min(4, math.floor(math.log10(top) / 3 + 1e-9))
    size = 1000 ** at
    digits = next((d for d in range(4) if abs(round(step / size * 10**d) - step / size * 10**d) < 1e-6), None)
    if digits is None:
        return None
    return "0" if abs(v / size) < 1e-9 else _grouped(v / size, digits, locale) + _UNITS[locale][at]


def axis_text(v: float, step: float, locale: str, whole: bool = False, top: float = 0) -> str:
    """A tick: short, and with decimals only where the step needs them. ``whole`` writes thousands out. ``top`` is the
    largest number on the axis, so that all of it is written one way."""
    if not whole and step and top >= 1000:
        return _sized(v, step, top, locale) or _grouped(v, 0, locale)
    if whole and (abs(v) >= 1000 or step >= 1000):
        return _grouped(v, 0, locale)
    if abs(v) >= 1000 or step >= 1000:
        return compact(v, locale)
    if abs(v) <= 1e-9 and step < 0.0001:
        return "0"
    if (step < 0.0001 and abs(v) < 0.01) if step else _small(v, 0.0001):
        return _least(v, locale, 3, True)
    if not step and _small(v, 0.01):
        return _least(v, locale, 2, False)
    digits = min(6, math.ceil(-math.log10(step) - 1e-9)) if 0 < step < 1 else 0
    return _grouped(v, digits if step else 3, locale, digits)


def percent_text(v: float, locale: str, among: list[float] | None = None) -> str:
    """A share. The ones in ``among`` are read together with it, and all have a decimal where one of them needs it."""
    digits = int(any(n and abs(n) < 0.1 and (abs(n) < 0.0005 or not _is_whole(float(rounded(n * 100, 1)))) for n in (among or [v])))
    if 0 < v < 0.0005:
        return "<" + _grouped(0.1, 1, locale) + ("\u00a0%" if locale == "nb" else "%")
    return _grouped(v * 100, digits, locale) + ("\u00a0%" if locale == "nb" else "%")


_SIGNS = {"USD": "$", "EUR": "\u20ac", "GBP": "\u00a3"}


#: What one of the numbers stands for, and the decimals it has where nobody has chosen.
DISPLAY_UNITS = {"thousands": (1e3, 0), "millions": (1e6, 1), "billions": (1e9, 1)}
_IN_UNITS = {
    "thousands": ("i tusen", "in thousands", re.compile(r"tusen|thousand|1[\s.,]?000|\bT(NOK|SEK|DKK|EUR|USD|GBP)\b|\btkr\b", re.IGNORECASE)),
    "millions": ("i millioner", "in millions", re.compile(r"mill|\bM(NOK|SEK|DKK|EUR|USD|GBP)\b|\bmn\b", re.IGNORECASE)),
    "billions": ("i milliarder", "in billions", re.compile(r"milliard|billion|\bmrd\b|\bbn\b", re.IGNORECASE)),
}
_PATTERN = re.compile(r"([#0][#0,]*)(?:\.([#0]*))?(,*)")


def is_pattern(style: Any) -> bool:
    """Whether a number format is a pattern somebody has written, such as ``#,##0.0``."""
    return isinstance(style, str) and bool(re.search(r"[#0]", style))


def units_note(cfg: dict, title: Any, locale: str) -> str | None:
    """What a title has to add where the numbers are written in thousands and it does not say so itself."""
    units = _IN_UNITS.get(str(cfg.get("displayUnits") or ""))
    style = cfg.get("numberFormat") or cfg.get("kpiValueFormat")
    if not units or style == "percent" or is_pattern(style) or units[2].search(str(title or "")):
        return None
    return units[0 if locale == "nb" else 1]


def _patterned(v: float, pattern: str, locale: str) -> str:
    """A number by a pattern as in a spreadsheet. A comma among the digits groups them, and each one after them divides by a thousand."""
    above, _, below = pattern.partition(";")
    below = below.partition(";")[0]
    part = below if v < 0 and below else above
    # What stands in quotes is text, also when there is a nought in it.
    texts: list[str] = []

    def kept(m: re.Match) -> str:
        texts.append(m[1])
        return f"\x01{chr(0xE000 + len(texts) - 1)}"

    bare = re.sub(r'"([^"]*)"', kept, part)
    found = _PATTERN.search(bare)
    if not found:
        return _grouped(v, 3, locale, 0)
    whole, places = found[1], found[2] or ""
    trailing = found[3] + ("" if places else whole[len(whole.rstrip(",")):])
    n = v * (100 if "%" in bare else 1) / 1000 ** len(trailing)
    text = _grouped(abs(n) if v < 0 and below else n, len(places), locale, places.count("0"))
    if "," not in whole.rstrip(","):
        text = text.replace("\u00a0" if locale == "nb" else ",", "")
    first = re.search(r"\d+", text)
    if first and len(first[0]) < whole.count("0") and first[0] == re.sub(r"[^\d].*", "", text.lstrip("-\u2212")):
        text = text.replace(first[0], first[0].zfill(whole.count("0")), 1)
    said = bare[:found.start()] + text + bare[found.end():]
    return re.sub("\x01(.)", lambda m: texts[ord(m[1]) - 0xE000], said)


def _divided_by(pattern: str) -> float:
    """What one of the numbers in a pattern stands for: a comma at the end is a thousand, and a % a hundredth."""
    first = re.sub(r'"[^"]*"', "", pattern.split(";")[0])
    digits = re.search(r"[#0][#0,]*(?:\.[#0]*)?,*", first)
    commas = len(digits.group()) - len(digits.group().rstrip(",")) if digits else 0
    return 1000.0**commas / (100 if "%" in first else 1)


def format_number(v: Any, style: str | None, decimals: Any, currency: str | None, locale: str, units: str | None = None) -> str:
    """A number the way a widget asks for it: ``plain``, ``percent``, ``currency``, ``compact``, ``auto`` or a pattern."""
    n = number_in(v)
    if n is None:
        return "" if v is None else str(v)
    if is_pattern(style):
        return _patterned(n, str(style), locale)
    if units in DISPLAY_UNITS and style != "percent":
        size, usual = DISPLAY_UNITS[str(units)]
        return format_number(n / size, style if style == "currency" else "plain", usual if number_in(decimals) is None else decimals, currency, locale)
    asked = number_in(decimals)
    digits = None if asked is None else max(0, min(20, int(asked)))
    if style == "percent":
        text = _grouped(n * 100, 1, locale, 0) if digits is None else _grouped(n * 100, digits, locale)
        return text + ("\u00a0%" if locale == "nb" else "%")
    code = str(currency or "").upper()
    if style == "currency" and not code:
        return _grouped(n, digits if digits is not None else 0 if abs(n) >= 1000 else 2, locale)
    if style == "currency" and re.fullmatch(r"[A-Z]{3}", code):
        text = _grouped(n, digits if digits is not None else 0 if abs(n) >= 1000 else 2, locale)
        if locale == "nb":
            return text + "\u00a0" + {"NOK": "kr", "USD": "USD"}.get(code, _SIGNS.get(code, code))
        sign, text = ("-", text[1:]) if text.startswith("-") else ("", text)
        return sign + (_SIGNS.get(code) or code + "\u00a0") + text
    if style in ("plain", "currency"):
        return _grouped(n, 3, locale, 0) if digits is None else _grouped(n, digits, locale)
    if digits is None and _small(n, 0.005):
        return value_text(n, locale)
    if abs(n) < 1000 and style != "compact":
        return _grouped(n, 2, locale, 0) if digits is None else _grouped(n, digits, locale)
    return compact(n, locale, digits, 1)


_MET = {">": operator.gt, "<": operator.lt, ">=": operator.ge, "<=": operator.le, "=": operator.eq}
_COLOR = re.compile(r"#[0-9a-fA-F]{6}")
RULE_COLOR = "#22c55e"


def rule_met(rules: Any, value: Any, names: tuple[str, ...] = ()) -> dict | None:
    """The first rule ``value`` meets, in a column that goes by any of ``names``."""
    n = number_in(value)
    for r in rules if n is not None and isinstance(rules, list) else []:
        limit, met = number_in(r.get("value")), _MET.get(r.get("op") or "")
        if limit is not None and met and (not r.get("column") or r["column"] in names) and met(n, limit):
            return r
    return None


#: What a number that is a share of something is called.
SHARE = re.compile(r"%|(^|[_ ])(prosent|percent|pct)([_ ]|$)", re.IGNORECASE)


def rule_color(rules: Any, value: Any) -> str | None:
    """The colour of a number under the first rule it meets."""
    rule = rule_met(rules, value)
    color = str(rule.get("color") or RULE_COLOR) if rule else ""
    return color if _COLOR.fullmatch(color) else None


def cell_colors(rules: Any, value: Any, names: tuple[str, ...]) -> tuple[str | None, str] | None:
    """The colour behind a number in a table and the number's own, as :file:`frontend/src/charts/rules.ts` gives them."""
    rule = rule_met(rules, value, names)
    if rule is None:
        return None
    behind = None if "bgColor" in rule and rule["bgColor"] is None else str(rule.get("bgColor") or RULE_COLOR)
    behind, own = (c if c and _COLOR.fullmatch(c) else None for c in (behind, str(rule.get("color") or "")))
    return (behind, own or (readable_on(behind) if behind else INK)) if behind or own else None


def readable_on(color: str) -> str:
    """Black or white, whichever is easier to read on ``color``."""
    r, g, b = (v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in (int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)))
    return "#000000" if 0.2126 * r + 0.7152 * g + 0.0722 * b > 0.179 else "#ffffff"


def kpi_of(w: dict, locale: str = "en") -> dict | None:
    """The number a card shows, what it is held against and how far it is from it, as its card on the dashboard."""
    columns, rows = [str(c) for c in w.get("columns") or []], w.get("rows") or []
    if not columns or not rows:
        return None
    cfg, row, tile = config_of(w), rows[0], w.get("tile") or {}
    answer = "form" in tile
    asked = cfg.get("value_column")
    # Left alone, a card is about the first number there is, and not the date before it, also when the number is missing.
    missing = row.index(None) if None in row and day_in(row[0]) else 0
    about = columns.index(asked) if asked in columns else next((i for i, v in enumerate(row) if number_in(v) is not None), missing)
    against = cfg.get("comparison_column") if cfg.get("comparison_column") in columns else None
    if cfg.get("noComparison"):
        against = None
    elif against is None and not cfg.get("comparison_column") and not answer:
        against = next((columns[i] for i in range(about + 1, len(columns)) if number_in(row[i]) is not None), None)
    value, before = row[about], row[columns.index(against)] if against else None
    now, then = number_in(value), number_in(before)
    style, digits = cfg.get("kpiValueFormat"), cfg.get("kpiDecimals")

    def said(v: Any) -> str:
        if v is None:
            return "\u2013"
        if number_in(v) is None and (day := day_in(v)):
            return date_text(day, "hour" if day.hour or day.minute else "day", locale)
        if answer and not style and digits is None and not cfg.get("displayUnits") and number_in(v) is not None:
            unit = tile.get("unit")
            return value_text(number_in(v) or 0.0, locale) + (("" if unit == "%" and locale == "en" else "\u00a0") + unit if unit else "")
        return format_number(v, style or "auto", digits, cfg.get("currency"), locale, cfg.get("displayUnits"))

    names = (cfg.get("_visual") or {}).get("columnDisplayNames") or {}
    points = change = None
    if now is not None and then is not None:
        change = (now - then) / abs(then) * 100 if then else None
        if style == "percent":
            points = 100 * (now - then)
        elif "%" in (tile.get("unit"), str(cfg.get("suffix") or "").strip()):
            points = now - then
        elif SHARE.search(f"{columns[about]} {names.get(columns[about]) or ''}"):
            # 0.4 can be 40 % or 0.4 %. Nothing is said of how far it moved when the numbers do not show which.
            points = now - then if max(abs(now), abs(then)) > 1 else None
            change = change if points is not None else None
    return {
        "label": w.get("title") or names.get(columns[about]) or readable(columns[about]),
        "column": columns[about],
        "value": value,
        "display": f"{cfg.get('prefix') or ''}{said(value)}{cfg.get('suffix') or ''}",
        "color": rule_color(cfg.get("kpiConditionalRules"), value) or (cfg.get("kpiColor") if _COLOR.fullmatch(str(cfg.get("kpiColor"))) else None),
        "subtitle": cfg.get("kpiSubtitle") or None,
        "comparison_column": (names.get(against) or readable(against)) if against else None,
        "comparison": before,
        "delta_pct": change,
        # How far a percentage moved: 40.7 % to 34.5 % is 6.2 points down, and not 15 %.
        "delta_points": points,
    }


def day_in(v: Any) -> _dt.datetime | None:
    if isinstance(v, _dt.datetime):
        return v
    if isinstance(v, _dt.date):
        return _dt.datetime(v.year, v.month, v.day)
    if isinstance(v, str) and re.match(r"\d{4}-\d{2}-\d{2}", v):
        try:
            return _dt.datetime.fromisoformat(v.replace("Z", "+00:00"))
        except ValueError:
            try:
                return _dt.datetime.fromisoformat(v[:10])
            except ValueError:
                return None
    return None


def grain_of(days: list[_dt.datetime]) -> str:
    """What one step of a column of dates covers."""
    if any(d.hour or d.minute for d in days):
        return "hour"
    if any(d.day != 1 for d in days):
        return "day"
    months = sorted({d.year * 12 + d.month - 1 for d in days})
    if len(months) > 1 and all(m % 12 == 0 for m in months):
        return "year"
    if len(months) > 2 and all(m % 3 == 0 for m in months):
        return "quarter"
    return "month"


def date_text(d: _dt.datetime, grain: str, locale: str, before: _dt.datetime | None = None) -> str:
    """A period short enough for the axis; the year only where ``before``, the label to the left, has another."""
    year = "" if before is not None and before.year == d.year else f" {d.year}"
    if grain == "year":
        return str(d.year)
    if grain == "quarter":
        q = (d.month - 1) // 3 + 1
        return (f"{q}. kv." if locale == "nb" else f"Q{q}") + year
    month = SHORT_MONTHS[locale][d.month - 1]
    if locale == "nb" and not year and grain == "month":
        month = month[:3]
    if grain == "month":
        return month + year
    if grain == "hour" and before is not None and before.date() == d.date():
        return f"{d:%H:%M}"
    day = f"{d.day}. {month}{year}" if locale == "nb" else f"{d.day} {month}{year}"
    return f"{day} {d:%H:%M}" if grain == "hour" else day


_SAVED_DATES: dict[str, Callable[[_dt.datetime, str], str]] = {
    "MMM DD": lambda d, loc: f"{d.day}. {SHORT_MONTHS[loc][d.month - 1]}" if loc == "nb" else f"{d.day} {SHORT_MONTHS[loc][d.month - 1]}",
    "MMM YYYY": lambda d, loc: f"{SHORT_MONTHS[loc][d.month - 1]} {d.year}",
    "Q YYYY": lambda d, _: f"Q{(d.month - 1) // 3 + 1} {d.year}",
}
LONG_MONTHS = {
    "nb": ("januar", "februar", "mars", "april", "mai", "juni", "juli", "august", "september", "oktober", "november", "desember"),
    "en": ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"),
}
_SPELLED: dict[str, Callable[[_dt.datetime, str], str]] = {
    "YYYY": lambda d, _: str(d.year), "YY": lambda d, _: f"{d:%y}",
    "MMMM": lambda d, loc: LONG_MONTHS[loc][d.month - 1], "MMM": lambda d, loc: SHORT_MONTHS[loc][d.month - 1].rstrip("."),
    "MM": lambda d, _: f"{d:%m}", "M": lambda d, _: str(d.month), "DD": lambda d, _: f"{d:%d}", "D": lambda d, _: str(d.day),
    "Q": lambda d, _: str((d.month - 1) // 3 + 1),
}


def date_writer(style: Any) -> Callable[[_dt.datetime, str], str] | None:
    """How a date is written where somebody has chosen it: one of the ready ways, or one spelled out as DD.MM.YYYY."""
    if not style or style == "auto":
        return None

    def write(d: _dt.datetime, locale: str) -> str:
        return re.sub(r'"([^"]*)"|YYYY|YY|M{1,4}|DD?|Q', lambda m: m[1] if m[0].startswith('"') else _SPELLED[m[0]](d, locale), str(style))

    return _SAVED_DATES.get(str(style)) or write


def word(locale: str, name: str, **values: Any) -> str:
    return WORDS[name][locale].format(**values)


# ---------------------------------------------------------------------------
# Colours
# ---------------------------------------------------------------------------


def mix(color: str, other: str, at: float) -> str:
    """``color`` that far on the way to ``other``."""
    def of(code: str) -> list[int]:
        return [int(code[i:i + 2], 16) for i in (1, 3, 5)]

    return "#" + "".join(f"{round(c + (t - c) * at):02x}" for c, t in zip(of(color), of(other)))


def _slots(names: list[str], settled: Any) -> list[int]:
    """Which colour in the row each name takes: its own from when the chart was saved, also when others are filtered away."""
    kept = [str(n) for n in settled or []][:len(SERIES_COLORS)] if isinstance(settled, list) else []
    out = {n: kept.index(n) for n in names if n in kept}
    new = [n for n in names if n not in out]
    away = set(range(len(kept))) if len(new) <= len(SERIES_COLORS) - len(kept) else set()
    free = (i for i in range(len(names) + len(kept)) if i not in away and i not in out.values())
    out.update(zip(new, list(free)))
    return [out[n] for n in names]


def colors_of(cfg: dict, names: list[str]) -> list[str]:
    """A colour for each name: the one the widget gives it, else the next of the palette."""
    from havn.engine.dashboards.look import on_paper

    own = {str(k).lower(): c for k, c in (cfg.get("seriesColors") or {}).items()}
    asked = cfg.get("palette")
    listed = [on_paper(c) for c in asked] if isinstance(asked, list) else []
    usual = PALETTES.get(asked, SERIES_COLORS) if isinstance(asked, str) else SERIES_COLORS
    out: list[str | None] = [on_paper(own.get(str(name).lower())) for name in names]
    left = [i for i, c in enumerate(out) if c is None]
    slot = _slots(names, cfg.get("colorNames"))
    if len(listed) == 1 and listed[0] and len(names) > 1:
        for at, i in enumerate(left):
            to = at / (len(left) - 1) * 0.9 - 0.4 if len(left) > 1 else 0
            out[i] = mix(listed[0], INK if to < 0 else SURFACE, abs(to))
        return [str(c) for c in out]
    # A colour someone gave one of them is not also what another happens to have.
    taken = {c.lower() for c in out if c}


    def next_of(at: int) -> str:
        if at >= len(listed) > 1 and all(listed):
            # Past the last of those somebody listed they come again, darker and lighter.
            into, share = ((INK, 0.38), (SURFACE, 0.4), (INK, 0.6), (SURFACE, 0.62))[(at // len(listed) - 1) % 4]
            return mix(listed[at % len(listed)], into, share)
        return (listed[at] if at < len(listed) else None) or (usual[at] if at < len(usual) else REST_COLOR)

    wanted = {i: next_of(slot[i]) for i in left}
    free = [c for c in SERIES_COLORS if c.lower() not in taken | {w.lower() for w in wanted.values()}]
    for i, color in wanted.items():
        out[i] = (free.pop(0) if free else REST_COLOR) if color != REST_COLOR and color.lower() in taken else color
    if cfg.get("_settled"):
        # Where someone chose how many to show, each of them is told apart: the same colours again, lighter and then darker.
        for past, i in enumerate(i for i in left if out[i] == REST_COLOR):
            into, at = ((SURFACE, 0.48), (INK, 0.38), (SURFACE, 0.7))[past // len(SERIES_COLORS) % 3]
            out[i] = mix(SERIES_COLORS[past % len(SERIES_COLORS)], into, at)
    return [str(c) for c in out]


def ink_on(color: str) -> str:
    from havn.engine.dashboards.look import contrast

    return "#ffffff" if contrast(color, "#ffffff") > contrast(color, INK) else INK


# ---------------------------------------------------------------------------
# From a widget's result to what is drawn
# ---------------------------------------------------------------------------


@dataclass
class Column:
    index: int
    numeric: bool
    temporal: bool


def columns_of(columns: list[str], rows: list[list], read_as: dict | None = None) -> list[Column]:
    """What each column holds, from the first hundred rows, or what somebody has said it is."""
    out = []
    for i in range(len(columns)):
        known = [r[i] for r in rows[:100] if r[i] is not None and r[i] != ""]
        most = len(known) * 0.7
        dates, numbers = sum(day_in(v) is not None for v in known), sum(number_in(v) is not None for v in known)
        said = (read_as or {}).get(columns[i])
        temporal = dates > (0 if said == "temporal" else most) and said not in ("category", "numeric")
        numeric = not temporal and numbers > (0 if said == "numeric" else most) and said != "category"
        out.append(Column(i, numeric, temporal))
    return out


def plotted(cols: list[Column]) -> tuple[int, list[int]]:
    """The column along the axis and the ones drawn over it."""
    numeric = [c.index for c in cols if c.numeric]
    along = next((c.index for c in cols if c.temporal), next((c.index for c in cols if not c.numeric), None))
    if along is not None and numeric:
        return along, numeric[:4]
    if len(numeric) >= 2:
        return numeric[0], numeric[1:5]
    return 0, numeric[:1]


def place_of(columns: list[str], name: str | None) -> int:
    """Where a named column stands. The query builder names a date column after how it is grouped: event_date_month."""
    if not name:
        return -1
    return next((i for i, c in enumerate(columns) if c == name), next((i for i, c in enumerate(columns) if c.startswith(f"{name}_")), -1))


def chosen_places(kind: str, columns: list[str], cols: list[Column], encoding: dict | None) -> tuple[int, list[int]] | None:
    """The columns somebody has put on the axes of a chart without a series per name, or None where nobody has."""
    x, y, size = (place_of(columns, (encoding or {}).get(role)) for role in ("x", "y", "size"))
    if kind == "bubble" and max(x, y, size) >= 0:
        left = [c.index for c in cols if c.numeric and c.index not in (x, y, size)]
        along, up, area = (i if i >= 0 else left.pop(0) if left else -1 for i in (x, y, size))
        return (along, [up, area]) if min(along, up, area) >= 0 else None
    if x < 0 and y < 0:
        return None
    usual = plotted(cols)
    along = x if x >= 0 else usual[0]
    over = [y] if y >= 0 else [i for i in usual[1] if i != along]
    return (along, over) if over and along not in over else None


def split_by(kind: str, columns: list[str], rows: list[list], encoding: dict | None, read_as: dict | None = None, known: list | None = None) -> dict | None:
    """The encoding with the column that names a series filled in, where the rows can only be read that way. The names in
    ``known`` have been series here before, so a filter that leaves one of them does not make it something else."""
    given = None if kind in AS_THEY_ARE else encoding or None
    if (given or {}).get("color") or kind not in BY_NAME or len(columns) < 3:
        return given
    cols, given_ = columns_of(columns, rows, read_as), given or {}
    x = place_of(columns, given_["x"]) if given_.get("x") else plotted(cols)[0]
    numbers = [c.index for c in cols if c.numeric and c.index != x]
    y = place_of(columns, given_["y"]) if given_.get("y") else numbers[0] if len(numbers) == 1 else -1
    names = [c.index for c in cols if not c.numeric and c.index not in (x, y)]
    if x < 0 or y < 0 or len(names) != 1 or cols[x].numeric:
        return given
    pairs = {(str(r[x]), str(r[names[0]] or "")) for r in rows}
    before = bool(known) and all(str(r[names[0]] or "") in (known or []) for r in rows)
    if (len({str(r[x]) for r in rows}) == len(rows) and not before) or len(pairs) < len(rows):
        return given
    return {**given_, "x": columns[x], "y": columns[y], "color": columns[names[0]]}


def pivot(columns: list[str], rows: list[list], encoding: dict | None) -> tuple[list[str], list[list]] | None:
    """One column per value of the ``color`` column, or None when the encoding does not fit the result."""
    if not (encoding or {}).get("color"):
        return None
    color = place_of(columns, encoding["color"])
    if color < 0:
        return None
    x = place_of(columns, encoding["x"]) if encoding.get("x") else next((i for i in range(len(columns)) if i != color), -1)
    y = place_of(columns, encoding["y"]) if encoding.get("y") else next((i for i in range(len(columns)) if i not in (color, x)), -1)
    if x < 0 or y < 0:
        return None
    sizes: dict[str, float] = {}
    found: dict[str, tuple[Any, dict[str, Any]]] = {}
    for r in rows:
        name = "" if r[color] is None else str(r[color])
        sizes[name] = sizes.get(name, 0) + abs(number_in(r[y]) or 0)
        found.setdefault(str(r[x]), (r[x], {}))[1][name] = r[y]
    names = sorted(sizes, key=lambda n: [int(p) if p.isdigit() else p.lower() for p in re.split(r"(\d+)", n)])
    if len(names) > len(SERIES_COLORS):
        names.sort(key=lambda n: -sizes[n])
    places = list(found.values())
    if all(day_in(at) for at, _ in places):
        order = [str(at) for at, _ in places]
        if order not in (sorted(order), sorted(order, reverse=True)):
            places.sort(key=lambda p: str(p[0]))
    return [columns[x], *names], [[at, *(values.get(n) for n in names)] for at, values in places]


def _largest(sizes: list[float], most: int) -> list[int]:
    """The places of the ``most`` largest, in the order they stand."""
    return sorted(sorted(range(len(sizes)), key=lambda i: -sizes[i])[:most])


def folded(kind: str, columns: list[str], rows: list[list], split: bool, cfg: dict, locale: str) -> tuple[list[str], list[list], str | None]:
    """The rows with as many names as someone has chosen, and the word for the piece the others are added together in.

    As frontend/src/charts/fold.ts does it on a screen. With ``split`` every column after the first is a name.
    """
    def chosen(key: str) -> int | None:
        v = cfg.get(key)
        return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0 else None

    def size(cells: list) -> float:
        return sum(abs(number_in(v) or 0.0) for v in cells)

    def total(cells: list) -> float | None:
        known = [n for v in cells if (n := number_in(v)) is not None]
        return sum(known) if known else None

    places = chosen("along")
    most = chosen("rows") or (MOST_PARTS if kind in ("pie", "donut") and not split and len(rows) > MOST_PARTS + 1 else None)
    if not (most or places) or kind not in COUNTED or not rows:
        return columns, rows, None
    other, rest, word_ = word(locale, "other"), cfg.get("rest"), None
    cols = columns_of(columns, rows, (cfg.get("_visual") or {}).get("readAs"))
    x, drawn = (0, list(range(1, len(columns)))) if split else plotted(cols)
    if split and most and len(drawn) > most:
        kept = [drawn[i] for i in _largest([size([r[c] for r in rows]) for c in drawn], most)]
        gone = [c for c in drawn if c not in kept]
        together = rest == "together" if rest else kind in PILED
        columns = [columns[0], *(columns[c] for c in kept), *([other] if together else [])]
        rows = [[r[0], *(r[c] for c in kept), *([total([r[c] for c in gone])] if together else [])] for r in rows]
        drawn, word_ = list(range(1, len(columns))), other if together else None
    along = places if split else most
    if not along or cols[x].numeric or cols[x].temporal or len(rows) <= along:
        return columns, rows, word_
    by = drawn if split else drawn[:1]
    kept = list(range(along)) if kind == "funnel" else _largest([size([r[c] for c in by]) for r in rows], along)
    shown = [rows[i] for i in kept]
    if split or kind == "funnel" or not (rest == "together" if rest else kind in WHOLE):
        return columns, shown, word_
    gone = [r for i, r in enumerate(rows) if i not in set(kept)]
    return columns, [*shown, [other if c == x else total([r[c] for r in gone]) if c in drawn else None for c in range(len(columns))]], other


def readable(name: str) -> str:
    """Readable words for a column name: ``amount_ex_vat`` is "Amount ex vat"."""
    text = re.sub(r"[_\s]+", " ", re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", name)).strip()
    return text[:1].upper() + text[1:]


def without_order(names: list[str], rest: str | None = None) -> list[str]:
    """Groups that carry a number to be sorted by ("1 Not yet due", "2 1–30 days") without it, as ``withoutOrder`` in charts/columns.ts."""
    found = {n: re.match(r"(\d{1,2})[.):]?\s+(\S.*)$", n) for n in names if n != rest}
    numbers = sorted(int(m[1]) for m in found.values() if m)
    if len(numbers) < max(3, len(found)) or numbers[0] > 1 or numbers != list(range(numbers[0], numbers[0] + len(numbers))):
        return names
    if len({m[2] for m in found.values() if m}) < len(found):
        return names
    return [m[2] if (m := found.get(n)) else n for n in names]


@dataclass
class Series:
    name: str
    values: list[float | None]
    color: str = REST_COLOR
    panel: int = 0
    line: bool = False
    right: bool = False
    unit: str | None = None


@dataclass
class Input:
    """A widget's result with its settings, ready to draw."""

    kind: str
    columns: list[str]
    rows: list[list]
    cols: list[Column]
    x: int
    y: list[int]
    cfg: dict
    locale: str
    #: Of an answer: which of its series share a panel, are lines, or have a scale of their own.
    about: list[dict] = field(default_factory=list)
    #: Inches the plot has, and the width of the plot with its labels.
    size: tuple[float, float] = (6.0, 2.6)
    full: float = 6.4
    grain: str | None = None
    notes: list[str] = field(default_factory=list)

    def value(self, v: float) -> str:
        style = self.cfg.get("numberFormat")
        digits = self.cfg.get("decimalPrecision")
        if style in (None, "", "auto") and digits is None and not self.units:
            return value_text(v, self.locale)
        return format_number(v, "plain" if style in (None, "", "auto") else style, digits, self.cfg.get("currency"), self.locale, self.units)

    @property
    def units(self) -> str | None:
        """What one of the numbers stands for, where they are written in thousands or more."""
        units, style = self.cfg.get("displayUnits"), self.cfg.get("numberFormat")
        return units if units in DISPLAY_UNITS and style != "percent" and not is_pattern(style) else None

    def value_of(self, s: Series, digits: int | None = None) -> Callable[[float], str]:
        """How a number of ``s`` is written: a percentage stays one, whatever is chosen for the amounts beside it."""
        chosen = self.cfg.get("decimalPrecision")
        if s.unit == "%" or (s.unit and self.cfg.get("numberFormat") in (None, "", "auto") and not self.units):
            return lambda v: value_text(v, self.locale, s.unit, digits if chosen is None else int(chosen))
        return self.value

    def tick(self, v: float, step: float = 0, top: float = 0) -> str:
        style = self.cfg.get("numberFormat")
        if self.units:
            size = DISPLAY_UNITS[self.units][0]
            return axis_text(v / size, step / size, self.locale, True)
        if style in (None, "", "auto", "currency", "compact"):
            return axis_text(v, step, self.locale, top=top)
        return self.value(v)

    def ticks(self, values: list[float], step: float) -> list[str]:
        """The numbers of the value axis, in the format it may have of its own. Of two that read the same, the nearest one is written."""
        own = self.cfg.get("axisFormat")
        own = own if is_pattern(own) else None
        top = max(map(abs, values), default=0)
        log = self.cfg.get("logScale")
        said = [_patterned(v, own, self.locale) if own else self.tick(v, v if log else step, v if log else top) for v in values]
        size = 1.0
        if style := own or (str(self.cfg["numberFormat"]) if is_pattern(self.cfg.get("numberFormat")) else None):
            size = _divided_by(style)
        elif self.units:
            size = DISPLAY_UNITS[self.units][0]
        off = [abs(v / size - round(v / size)) for v in values]
        return ["" if any(o == t and (off[j], j) < (off[i], i) for j, o in enumerate(said) if j != i) else t for i, t in enumerate(said)]

    def labelled(self, s: Series) -> bool:
        """Whether the numbers of ``s`` are written on it: all of them, or those somebody has picked."""
        return not self.cfg.get("labelSeries") or s.name in self.cfg["labelSeries"]

    @property
    def text(self) -> float:
        """Points of the text of a chart."""
        size = self.cfg.get("textSize")
        if isinstance(size, (int, float)) and not isinstance(size, bool) and size > 0:
            return float(min(size, 40))
        return {"small": 7.0, "large": 9.5, "huge": 12.0}.get(size or "", 8.0)

    @property
    def beside(self) -> int:
        """Letters there is room for in a name to the left of the plot: a third of the width."""
        return max(8, int(self.full * 0.34 * 72 / (self.text * 0.56)))

    @property
    def numeric(self) -> list[int]:
        return [c.index for c in self.cols if c.numeric]

    @property
    def other(self) -> list[int]:
        return [c.index for c in self.cols if not c.numeric]

    def names(self, column: int, rows: list[list] | None = None) -> list[str]:
        """The cells of a column in full."""
        cells = [r[column] for r in (self.rows if rows is None else rows)]
        days = [day_in(v) for v in cells]
        if self.cols[column].temporal:
            saved = date_writer(self.cfg.get("dateFormat"))
            grain = self.grain if self.grain and column == self.x else grain_of([d for d in days if d])
            return [(saved(d, self.locale) if saved else date_text(d, grain, self.locale)) if d else str(v if v is not None else word(self.locale, "none"))
                    for d, v in zip(days, cells)]
        shown = without_order([str(v) for v in cells if v is not None and v != ""], self.cfg.get("_rest"))
        return [word(self.locale, "none") if v is None or v == "" else shown.pop(0) for v in cells]

    def series(self, columns: list[int] | None = None) -> list[Series]:
        columns = self.y if columns is None else columns
        colors = colors_of(self.cfg, [self.columns[i] for i in columns])
        out = []
        for i, color in zip(columns, colors):
            about = next((s for s in self.about if s.get("name") == self.columns[i]), {})
            own = {str(k).lower() for k in (self.cfg.get("seriesColors") or {})}
            out.append(Series(self.columns[i], [number_in(r[i]) for r in self.rows],
                              REST_COLOR if about.get("rest") and self.columns[i].lower() not in own else color,
                              int(about.get("panel") or 0), about.get("mark") in ("line", "area"), about.get("axis") == "right", about.get("unit")))
        return out

    def one(self) -> tuple[int, int]:
        """The column of names and the column of numbers, for a chart of one number per name."""
        if not self.numeric:
            raise CannotDraw
        y = next((i for i in self.y if i != self.x), self.numeric[0])
        return self.x, y


def read(w: dict, locale: str = "en") -> Input | None:
    """What a chart widget is drawn from, or None when it has no rows with a number."""
    columns, rows = [str(c) for c in w.get("columns") or []], [list(r) for r in w.get("rows") or []]
    if not columns or not rows:
        return None
    cfg = dict(config_of(w))
    tile = w.get("tile") or {}
    # Said in the box at a mark, and not drawn. Paper has no such box.
    tips = {str(c) for c in cfg.get("tipColumns") or []}
    kept = [i for i, c in enumerate(columns) if c not in tips]
    if 1 < len(kept) < len(columns):
        columns, rows = [columns[i] for i in kept], [[r[i] for i in kept] for r in rows]
    kind = str(w.get("chart_type") or "bar").lower()
    kind = OLDER.get(kind, kind)
    kind = kind if kind in DRAW else "bar"
    about = [dict(s) for s in tile.get("series") or []]
    if about and kind in OF_ONE and (len({s.get("panel") for s in about}) > 1 or any(s.get("axis") for s in about)):
        columns, rows, about = columns[:2], [r[:2] for r in rows], about[:1]
    read_as = (cfg.get("_visual") or {}).get("readAs")
    by = None if about else split_by(kind, columns, rows, cfg.get("columnEncoding"), read_as, cfg.get("colorNames"))
    turned = pivot(columns, rows, by)
    counted = None
    if turned:
        counted = (by or {}).get("y") or next((c for c in columns if c not in ((by or {}).get("x"), (by or {}).get("color"))), None)
        columns, rows = turned
    rest = tile.get("rest")
    if not about:
        columns, rows, rest = folded(kind, columns, rows, bool(turned), cfg, locale)
    if cfg.get("nullHandling") == "zero":
        rows = [[0 if v is None else v for v in r] for r in rows]
    visual = cfg.get("_visual") or {}
    given = {**(tile.get("labels") or {}), **(visual.get("columnDisplayNames") or {})}
    names = [given.get(c) or (c if about or (turned and i) else readable(c)) for i, c in enumerate(columns)]
    # Colours and columns are saved under the names the query gives.
    called = {c.lower(): n for c, n in zip(columns, names)}
    cfg["seriesColors"] = {called.get(str(k).lower(), k): v for k, v in (cfg.get("seriesColors") or {}).items()}
    if rest:
        own = {str(k).lower(): v for k, v in cfg["seriesColors"].items()}
        cfg["seriesColors"][rest] = next((own[k] for k in (rest.lower(), "other", "andre") if own.get(k)), REST_COLOR)
    # The series are names here, so none of them says what the numbers are.
    cfg["_measure"] = (given.get(counted) or readable(counted)) if counted else None
    cfg["_rest"] = rest
    cfg["_by_name"] = bool(turned)
    cfg["_settled"] = bool((tile.get("chosen") or {}).get("rows") or (not about and cfg.get("rows")))
    for key in ("comboBarColumns", "rightColumns", "labelSeries"):
        cfg[key] = [called.get(str(c).lower(), c) for c in cfg.get(key) or []]
    for s in about:
        s["name"] = called.get(str(s.get("name")).lower(), s.get("name"))
    cols = columns_of(columns, rows, read_as)
    if not any(c.numeric for c in cols):
        return None
    for c in cols:
        whole = [] if c.numeric or c.temporal else [str(r[c.index]) for r in rows if r[c.index] is not None and r[c.index] != ""]
        own = {str(k).lower(): v for k, v in cfg["seriesColors"].items()}
        cfg["seriesColors"].update({n: own[w.lower()] for n, w in zip(without_order(whole, rest), whole) if n != w and w.lower() in own})
    x, y = (0, list(range(1, len(columns)))) if about or turned else chosen_places(kind, columns, cols, cfg.get("columnEncoding")) or plotted(cols)
    if not y or (len(columns) < 2 and kind not in ("histogram", "gauge", "progress", "bullet", "boxplot")):
        return None
    if kind == "scatter" and not (turned or about):
        y = y[:1]
    return Input(kind, names, rows, cols, x, y, cfg, locale if locale in ("nb", "en") else "en", about, grain=tile.get("grain"))


#: These write the name of their one number at its axis.
_TITLED = {"bar", "grouped", "line", "area", "stacked", "stacked100", "stacked_area", "combo", "histogram", "boxplot", "scatter", "bubble"}


def measure_of(c: Input, w: dict) -> str | None:
    """What the numbers of a chart are, where neither its title nor an axis says it. Of several, the key says it."""
    from havn.engine.dashboards.naming import said_in

    tile, cfg = w.get("tile") or {}, c.cfg
    lying = c.kind in ("hbar", "waterfall")
    if cfg.get("yAxisLabel") or (lying and cfg.get("xAxisLabel")):
        return None
    if cfg.get("_measure") or tile.get("split"):
        name = cfg.get("_measure") or tile.get("label")
    elif c.kind in _TITLED or (lying or c.kind == "radar") and len(c.y) > 1:
        return None
    else:
        at = next((i for i in c.y if c.cols[i].numeric and (i != c.x or len(c.columns) == 1)), None)
        name = c.columns[at] if at is not None else None
    if not name:
        return None
    unit = _coin(c) or tile.get("unit")
    bare = str(name).removesuffix(f"({unit})").strip() if unit else str(name)
    counted = unit if unit and unit != "%" and not said_in(bare, unit) else None
    said = _coin(c) or not counted or said_in(w.get("title"), counted)
    if said_in(w.get("title"), bare) and said:
        return None
    return f"{bare} ({counted})" if counted else bare


def draw(fig: Any, w: dict, room: tuple[float, float, float, float], locale: str = "en") -> bool:
    """Draw a chart widget with its labels, key and notes inside ``room``: left, bottom, width and height as parts of
    ``fig``. False when its rows hold too little, and nothing is drawn then."""
    found = read(w, locale)
    if found is None:
        return False
    from matplotlib.backends.backend_agg import FigureCanvasAgg

    measure = FigureCanvasAgg(fig).get_renderer()
    wide, tall = fig.get_size_inches()
    left, bottom, width, height = room
    if said := measure_of(found, w):
        height -= (found.text + 5) / 72 / tall
    # How much the labels take is known once they stand there, so the first is drawn to measure and the second to keep.
    inner = [left + width * 0.1, bottom + height * 0.16, width * 0.85, height * 0.72]
    for last in (False, False, True):
        given = replace(found, rows=list(found.rows), cfg=dict(found.cfg), notes=[], size=(inner[2] * wide, inner[3] * tall), full=width * wide)
        before = list(fig.axes)
        ax = fig.add_axes(tuple(inner))
        try:
            DRAW[given.kind](ax, given)
        except CannotDraw:
            for new in [a for a in fig.axes if a not in before]:
                fig.delaxes(new)
            return False
        if given.notes:
            ax.annotate(" ".join(given.notes), (left * wide * 72, bottom * tall * 72 + 1), xycoords="figure points", fontsize=given.text - 1,
                        color=INK_SECONDARY, va="bottom", annotation_clip=False).set_in_layout(False)
        if last:
            break
        mine = [a for a in fig.axes if a not in before]
        literal(fig)
        boxes = [b.transformed(fig.transFigure.inverted()) for a in mine if (b := a.get_tightbbox(measure)) is not None]
        foot = (given.text + 5) / 72 / tall if given.notes else 0
        over = (left - min(b.x0 for b in boxes), bottom + foot - min(b.y0 for b in boxes),
                max(b.x1 for b in boxes) - left - width, max(b.y1 for b in boxes) - bottom - height)
        x0, y0 = inner[0] + over[0], inner[1] + over[1]
        x1, y1 = inner[0] + inner[2] - over[2], inner[1] + inner[3] - over[3]
        # A chart with labels longer than its room keeps a third of it for what they are about.
        if x1 - x0 < width / 3:
            x0 = x1 - width / 3
        if y1 - y0 < height / 3:
            y0 = y1 - height / 3
        inner = [x0, y0, x1 - x0, y1 - y0]
        for new in mine:
            fig.delaxes(new)
    if said:
        fig.text(left, bottom + height + (found.text + 4) / 72 / tall, _cut(said, int(width * wide * 72 / found.text / 0.54)), fontsize=found.text, color=INK_SECONDARY, va="top")
    literal(fig)
    return True


def literal(fig: Any) -> None:
    """Text is what it says: "$5 / $10" is two amounts and not a formula."""
    from matplotlib.text import Text

    for text in fig.findobj(Text):
        text.set_parse_math(False)


def rows_tall(w: dict) -> int:
    """Rows a chart draws under each other, for a picture that can be as tall as it needs."""
    kind = OLDER.get(str(w.get("chart_type") or ""), str(w.get("chart_type") or ""))
    return len(w.get("rows") or []) if kind in ("hbar", "funnel") else 0


# ---------------------------------------------------------------------------
# Axes
# ---------------------------------------------------------------------------


def nice_steps(low: float, high: float, wanted: int = 4) -> list[float]:
    """Ticks in steps of 1, 2 or 5 times a power of ten that hold both ends."""
    if low == high:
        low, high = (0.0, 1.0) if not low else (0.0, high) if high > 0 else (low, 0.0)
    rough = (high - low) / wanted
    size = 10 ** math.floor(math.log10(rough))
    share = rough / size
    step = size * (1 if share <= 1.5 else 2 if share <= 3 else 5 if share <= 7 else 10)
    first, last = math.floor(low / step + 1e-9), math.ceil(high / step - 1e-9)
    return [float(f"{i * step:.12g}") for i in range(first, last + 1)]


def _style(ax: Any, c: Input, lying: bool = False) -> None:
    ax.set_facecolor(SURFACE)
    for side in ("top", "right", "left" if not lying else "bottom"):
        ax.spines[side].set_visible(False)
    for side in ("bottom", "left"):
        ax.spines[side].set_color("#b9b8b3")
    ax.tick_params(colors=INK_SECONDARY, labelsize=c.text, length=0)
    ax.set_axisbelow(True)


def _blank(ax: Any) -> None:
    ax.set_axis_off()


def _ends_set(c: Input) -> bool:
    """Whether someone chose where the value axis ends: what lies outside is cut off then, and a point on its edge is whole otherwise."""
    return c.cfg.get("yMin") is not None or c.cfg.get("yMax") is not None


def _values(ax: Any, c: Input, held: list[float], *, zero: bool = True, lying: bool = False, settings: bool = True,
            percent: bool = False, room: float = 0.0) -> None:
    """The value axis: its ends, ticks and grid, and the lines and bands someone set across it."""
    from havn.engine.dashboards.look import on_paper

    cfg = c.cfg if settings else {k: v for k, v in c.cfg.items() if k not in ("referenceLines", "referenceBands", "yMin", "yMax", "yAxisLabel")}
    lines = [(n, line) for line in cfg.get("referenceLines") or [] if (n := number_in(line.get("value"))) is not None]
    bands = [(a, b, band) for band in cfg.get("referenceBands") or []
             if (a := number_in(band.get("from"))) is not None and (b := number_in(band.get("to"))) is not None]
    reach = [*held, *(n for n, _ in lines), *(v for a, b, _ in bands for v in (a, b))] or [0.0]
    low, high = min(reach), max(reach)
    # A line that never leaves a narrow band far from zero is flat on an axis that starts there.
    flat = high - low < high * 0.25 if low > 0 else high < 0 and high - low < -low * 0.25
    if zero or not flat:
        low, high = min(0, low), max(0, high)
    ticks = [float(v) for v in ([0, 25, 50, 75, 100] if percent and low >= 0 else nice_steps(low, high))]
    step = ticks[1] - ticks[0] if len(ticks) > 1 else 0
    start, end = number_in(cfg.get("yMin")), number_in(cfg.get("yMax"))
    ends = [ticks[0] if start is None else start, ticks[-1] if end is None else end]
    if ends[0] >= ends[1]:
        ends = [ticks[0], ticks[-1]]
    elif start is not None or end is not None:
        ticks = [v for v in nice_steps(ends[0], ends[1]) if ends[0] <= v <= ends[1]]
        step = ticks[1] - ticks[0] if len(ticks) > 1 else step
    span = ends[1] - ends[0]
    axis, limits = (ax.xaxis, ax.set_xlim) if lying else (ax.yaxis, ax.set_ylim)
    log = bool(cfg.get("logScale")) and bool(held) and min(held) > 0 and not lying and not percent
    if log:
        low, high = min(held) if (start or 0) <= 0 else start, max(held) if (end or 0) <= 0 else end
        first = math.floor(math.log10(low) + 1e-9)
        last = max(first + 1, math.ceil(math.log10(high) - 1e-9))
        ticks = [m * 10.0**p for p in range(first, last) for m in ((1, 2, 5) if last - first < 3 else (1,))] + [10.0**last]
        ends, room = [ticks[0], ticks[-1]], 0
        ax.set_yscale("log")
        ax.minorticks_off()
        span = ends[1] - ends[0]
    limits(ends[0] - (room * span if min([*held, 0]) < 0 and start is None else 0), ends[1] + (room * span if end is None else 0))
    axis.set_ticks(ticks, [percent_text(v / 100, c.locale) for v in ticks] if percent else c.ticks(ticks, step))
    if cfg.get("showGridlines") is not False:
        dash = {"dashed": (0, (4, 3)), "dotted": (0, (1, 3))}.get(str(cfg.get("gridlineStyle")), "-")
        ax.grid(axis="x" if lying else "y", color=on_paper(cfg.get("gridlineColor")) or GRID, linewidth=0.8, linestyle=dash)
    if c.cfg.get("hideXLabels" if lying else "hideYLabels"):
        ax.tick_params(axis="x" if lying else "y", labelbottom=False, labelleft=False)
    if ends[0] < 0 < ends[1]:
        (ax.axvline if lying else ax.axhline)(0, color="#8a8984", linewidth=0.9, zorder=1.5)
    for a, b, band in bands:
        color = on_paper(band.get("color")) or INK_SECONDARY
        (ax.axvspan if lying else ax.axhspan)(min(a, b), max(a, b), color=color, alpha=0.18, linewidth=0, zorder=0.5)
        if band.get("label"):
            ax.annotate(str(band["label"]), (max(a, b), 1) if lying else (0.01, max(a, b)),
                        xycoords=("data", "axes fraction") if lying else ("axes fraction", "data"), xytext=(-2, -2) if lying else (0, -2),
                        textcoords="offset points", fontsize=c.text, color=INK_SECONDARY, ha="right" if lying else "left", va="top")
    for n, line in lines:
        (ax.axvline if lying else ax.axhline)(n, color=on_paper(line.get("color")) or INK_SECONDARY, linewidth=1.3, zorder=4,
                                              linestyle={"solid": "-", "dotted": ":"}.get(str(line.get("style")), "--"))
        if line.get("label"):
            ax.annotate(str(line["label"]), (n, 1) if lying else (1, n), xycoords=("data", "axes fraction") if lying else ("axes fraction", "data"),
                        xytext=(0, 2), textcoords="offset points", fontsize=c.text, color=INK_SECONDARY, ha="right", va="bottom", zorder=5)


def _coin(c: Input) -> str | None:
    """The currency someone chose for the numbers. The ticks leave it out, so the title of the axis says it."""
    return str(c.cfg.get("currency") or "") or None if c.cfg.get("numberFormat") == "currency" else None


def _named(c: Input, name: str) -> str:
    return f"{name} ({coin})" if (coin := _coin(c)) else name


def _counted(c: Input, series: list[Series]) -> str:
    """The names on one of several axes, with the currency of those that are amounts."""
    return ", ".join(s.name if s.unit == "%" else _named(c, s.name) for s in series)


def _titles(ax: Any, c: Input, up: str | None = None, along: str | None = None) -> None:
    up, along = c.cfg.get("yAxisLabel") or up, c.cfg.get("xAxisLabel") or along
    if up:
        ax.set_ylabel(str(up), fontsize=c.text, color=INK_SECONDARY)
    if along:
        ax.set_xlabel(str(along), fontsize=c.text, color=INK_SECONDARY)


def _places(ax: Any, c: Input, n: int, column: int | None = None, extra: list[str] | None = None) -> None:
    """The names below: as many as there is room for, slanted when they are long, the year only where it is news."""
    column = c.x if column is None else column
    cells = [r[column] for r in c.rows[:n]]
    names = [*c.names(column)[:n], *(extra or [])]
    total = len(names)
    ax.set_xlim(-0.6, total - 0.4)
    if c.cfg.get("hideXLabels"):
        ax.set_xticks([])
        return
    days = [day_in(v) for v in cells]
    dated = c.cols[column].temporal and all(days) and not date_writer(c.cfg.get("dateFormat"))
    each = c.text * 0.56 / 72
    angle = c.cfg.get("labelAngle") if c.cfg.get("labelAngle") in ("level", "lean", "upright") else None
    if dated and angle in (None, "level"):
        grain = c.grain if c.grain and column == c.x else grain_of([d for d in days if d])
        every = max(1, math.ceil((9 if grain != "hour" else 15) * each * total / c.size[0]))
        shown = list(range(0, len(days), every))
        labels = [date_text(days[i], grain, c.locale, days[shown[k - 1]] if k else None) for k, i in enumerate(shown)]
        if extra:
            shown, labels = [i for i in shown if i < len(days) - every / 2] + [total - 1], [t for i, t in zip(shown, labels) if i < len(days) - every / 2] + extra
        ax.set_xticks(shown, labels)
        return
    longest = max((len(t) for t in names), default=1) * each
    if angle == "level":
        ax.set_xticks(range(total), [_cut(t, max(2, int(c.size[0] / total / each))) for t in names])
        return
    if not angle and longest * 1.1 < c.size[0] / total:
        ax.set_xticks(range(total), names)
        return
    # Slanted, so each takes the height of its text along the axis.
    every = 1 if not (c.cols[column].numeric or total * c.text * 1.5 / 72 > c.size[0]) else math.ceil(total * c.text * 1.5 / 72 / c.size[0])
    ax.set_xticks(range(0, total, every), [_cut(names[i], 18) for i in range(0, total, every)],
                  **({"rotation": 90, "ha": "center"} if angle == "upright" else {"rotation": 40, "ha": "right", "rotation_mode": "anchor"}))


def _cut(text: str, most: int) -> str:
    return text if len(text) <= most else text[: max(1, most - 1)].rstrip() + "\u2026"


def _key(ax: Any, c: Input, series: list[Series], lines: set[str] | None = None) -> None:
    """The key to the colours, above the plot and to the left."""
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch

    if len(series) < 2 or c.cfg.get("showLegend") is False:
        return
    drawn = lines or set()
    named = [s for s in series if s.color != REST_COLOR]
    rest = [s for s in series if s.color == REST_COLOR]
    if len(rest) > 1 and not c.cfg.get("_rest"):
        rest = [Series(word(c.locale, "other"), [])]
    marks = [Line2D([], [], color=s.color, linewidth=2.5, label=_cut(s.name, 28)) if s.name in drawn else Patch(color=s.color, label=_cut(s.name, 28)) for s in [*named, *rest]]
    per = max(1, int(c.size[0] / (max(len(_cut(s.name, 28)) for s in [*named, *rest]) * c.text * 0.56 / 72 + 0.45)))
    at = c.cfg.get("legendPosition")
    if at in ("left", "right"):
        if c.kind in ("stacked", "stacked100", "stacked_area"):
            # The names stand as the pieces do.
            marks.reverse()
        # Past the numbers on the axis, which are as wide as they are.
        ax.legend(handles=marks, frameon=False, fontsize=c.text, labelcolor=INK_SECONDARY, loc="center left" if at == "right" else "center right",
                  bbox_to_anchor=(1.02, 0.5) if at == "right" else (-(6 * c.text * 0.56 / 72 + 0.1) / c.size[0], 0.5), handlelength=1.1, handleheight=0.9, borderaxespad=0.1)
        return
    if at == "bottom":
        foot = (c.text * (3.6 if c.cfg.get("xAxisLabel") else 2.2) / 72) / c.size[1]
        ax.legend(handles=marks, frameon=False, fontsize=c.text, labelcolor=INK_SECONDARY, loc="upper left", bbox_to_anchor=(-0.02, -foot),
                  ncol=min(per, len(marks)), handlelength=1.1, handleheight=0.9, columnspacing=1.2, borderaxespad=0.1)
        return
    ax.legend(handles=marks, frameon=False, fontsize=c.text, labelcolor=INK_SECONDARY, loc="lower left", bbox_to_anchor=(-0.02, 1.0),
              ncol=min(per, len(marks)), handlelength=1.1, handleheight=0.9, columnspacing=1.2, borderaxespad=0.1)


def _known(series: list[Series]) -> list[float]:
    known = [v for s in series for v in s.values if v is not None]
    if not known:
        raise CannotDraw
    return known


def _holes(values: list[float | None]) -> list[float]:
    return [math.nan if v is None else v for v in values]


# ---------------------------------------------------------------------------
# Columns, lines and areas
# ---------------------------------------------------------------------------


def _cut_rows(c: Input, series: list[Series], most: int) -> int:
    n = len(c.rows)
    if n <= most:
        return n
    c.notes.append(word(c.locale, "more_rows", shown=most, total=n))
    for s in series:
        s.values = s.values[:most]
    return most


def _label(c: Input, series: list[Series], s: Series, i: int, said: Callable[[float], str]) -> str | None:
    """What is written at mark ``i``. A percentage is of the marks at the same place, or of all marks where there is one at each."""
    v = s.values[i]
    if v is None:
        return None
    style = c.cfg.get("dataLabelFormat")
    if style not in ("percent", "both") or s.unit == "%":
        return said(v)
    whole = sum(abs(o.values[i] or 0) for o in series) if len(series) > 1 else sum(abs(o or 0) for o in s.values)
    part = percent_text(abs(v) / whole, c.locale) if whole else ""
    return part if style == "percent" else f"{said(v)} ({part})"


def _write(ax: Any, c: Input, places: list[float], series: list[Series], s: Series, width: float, n: int, columns: bool = False) -> None:
    """The numbers over the marks, or inside columns wide enough for them: across where they fit, else upright."""
    if not c.cfg.get("showDataLabels") or not c.labelled(s):
        return
    values = s.values
    said = [_label(c, series, s, i, c.value_of(s)) for i in range(len(values))]
    longest = max((len(t) for t in said if t), default=1)
    if longest > 7:
        said = [_label(c, series, s, i, c.tick) for i in range(len(values))]
        longest = max((len(t) for t in said if t), default=1)
    room = c.size[0] / n * width
    upright = longest * c.text * 0.52 / 72 > room
    size = min(c.text, room * 72 / 1.1) if upright else c.text
    if size < 5:
        return
    place = c.cfg.get("dataLabelPosition")
    if place in ("center", "below") and (not columns or room * 72 >= size):
        deep = (longest * size * 0.55 if upright else size) * 1.4 / (c.size[1] * 72)
        far = max((abs(v) for v in values if v is not None), default=0) or 1
        for x, v, t in zip(places, values, said):
            if t is not None and v is not None:
                fits = columns and abs(v) / far > deep
                ax.annotate(t, (x, v / 2 if place == "center" and columns else v), xytext=(0, 0 if place == "center" else -3 if v >= 0 else 3), textcoords="offset points",
                            fontsize=size - 0.5, color=ink_on(s.color) if fits else INK_SECONDARY, ha="center",
                            va="center" if place == "center" else "top" if v >= 0 else "bottom", rotation=90 if upright else 0, zorder=6)
        return
    for x, v, t in zip(places, values, said):
        if t is not None and v is not None:
            ax.annotate(t, (x, v), xytext=(0, 3 if v >= 0 else -3), textcoords="offset points", fontsize=size - 0.5, color=INK_SECONDARY,
                        ha="center", va="bottom" if v >= 0 else "top", rotation=90 if upright else 0, zorder=6)


def _bars(ax: Any, c: Input, series: list[Series], n: int) -> None:
    from havn.engine.dashboards.look import on_paper

    whole = min(0.76, 0.16 * n)
    width = whole / len(series)
    given = {str(k).lower(): v for k, v in (c.cfg.get("seriesColors") or {}).items()} if len(series) == 1 and not c.cfg.get("_by_name") else {}
    for i, s in enumerate(series):
        # One that stands out among columns of one colour.
        colors = [on_paper(given.get(t.lower())) or s.color for t in c.names(c.x)[:n]] if given else s.color
        at = [x - whole / 2 + width * (i + 0.5) for x in range(n)]
        ax.bar(at, _holes(s.values), width=width * (0.92 if len(series) > 1 else 1), color=colors, zorder=2)
        _write(ax, c, at, series, s, width, n, columns=True)


def _lines(ax: Any, c: Input, series: list[Series], n: int, area: bool = False) -> None:
    for s in series:
        values = _holes(s.values)
        ax.plot(range(n), values, color=s.color, linewidth=2, solid_capstyle="round", zorder=3)
        if area:
            ax.fill_between(range(n), values, 0, color=s.color, alpha=0.14 if len(series) > 1 else 0.18, linewidth=0, zorder=1.8)
        # One with nothing on either side has no line to be seen by.
        alone = [i for i, v in enumerate(s.values) if v is not None and (i == 0 or s.values[i - 1] is None) and (i == n - 1 or s.values[i + 1] is None)]
        last = max((i for i, v in enumerate(s.values) if v is not None), default=None)
        dots = sorted({*alone, *([] if last is None else [last])})
        ax.plot(dots, [s.values[i] for i in dots], linestyle="", marker="o", markersize=5, color=s.color, markeredgecolor=SURFACE, zorder=3.5)
        if n <= 40:
            _write(ax, c, list(range(n)), series, s, 1, n)


def _plain(kind: str) -> Callable[[Any, Input], None]:
    def go(ax: Any, c: Input) -> None:
        series = c.series()
        if c.about and (len({s.panel for s in series}) > 1 or any(s.right for s in series)):
            _panels(ax, c, series, kind if kind in ("line", "area") else None)
            return
        if kind == "line" and _to_the_right(c, series, series):
            _known(series)
            _panels(ax, c, series, kind)
            return
        known = _known(series)
        line = kind != "bar" or (bool(c.grain) and len(c.rows) > MOST_COLUMNS)
        n = len(c.rows) if line else _cut_rows(c, series, max(1, MOST_COLUMNS // max(1, len(series) // 2)))
        _style(ax, c)
        (_lines(ax, c, series, n, kind == "area") if line else _bars(ax, c, series, n))
        _values(ax, c, known, zero=kind != "line" or bool(c.grain), room=0.12 if c.cfg.get("showDataLabels") else 0.04)
        _places(ax, c, n)
        _titles(ax, c, _named(c, series[0].name) if len(series) == 1 else _coin(c))
        _key(ax, c, series, {s.name for s in series} if line else None)

    return go


def _stacks(kind: str) -> Callable[[Any, Input], None]:
    def go(ax: Any, c: Input) -> None:
        series = c.series()
        _known(series)
        whole = kind == "stacked100"
        area = kind == "stacked_area" and len(c.rows) > 1
        area = area or (bool(c.grain) and len(c.rows) > MOST_COLUMNS)
        n = len(c.rows) if area else _cut_rows(c, series, MOST_COLUMNS)
        sums = [sum(abs(s.values[i] or 0) for s in series) for i in range(n)]
        up, down = [0.0] * n, [0.0] * n
        held = [0.0]
        _style(ax, c)
        for s in series:
            size = [((s.values[i] or 0) / sums[i] * 100 if sums[i] else 0.0) if whole else s.values[i] or 0.0 for i in range(n)]
            base = [down[i] if v < 0 else up[i] for i, v in enumerate(size)]
            top = [b + v for b, v in zip(base, size)]
            if area:
                ax.fill_between(range(n), base, top, color=s.color, linewidth=0.8, edgecolor=SURFACE, zorder=2)
            else:
                thick = min(0.72, 0.16 * n)
                ax.bar(range(n), size, bottom=base, width=thick, color=s.color, edgecolor=SURFACE, linewidth=0.8, zorder=2)
                if c.cfg.get("showDataLabels") and c.labelled(s):
                    _inside(ax, c, series, s, size, base, top, thick, n, whole)
            for i, v in enumerate(size):
                if v < 0:
                    down[i] = top[i]
                else:
                    up[i] = top[i]
            held += [min(top), max(top)]
        totals = kind == "stacked" and not area and len(series) > 1 and bool(c.cfg.get("stackTotals"))
        if totals:
            for i in range(n):
                if up[i] and not down[i]:
                    ax.annotate(c.tick(up[i]), (i, up[i]), xytext=(0, 3), textcoords="offset points", fontsize=c.text, color=INK, ha="center", va="bottom", zorder=6)
        _values(ax, c, held, percent=whole, room=0.08 if totals else 0.0)
        _places(ax, c, n)
        _titles(ax, c, _named(c, series[0].name) if len(series) == 1 else _coin(c))
        _key(ax, c, series)

    return go


def _inside(ax: Any, c: Input, series: list[Series], s: Series, size: list[float], base: list[float], top: list[float], thick: float, n: int, whole: bool) -> None:
    """The number of a piece in its middle, where the piece is large enough."""
    reach = 100 if whole else max(1e-12, max(abs(v) for v in top))
    for i, v in enumerate(size):
        said = _label(c, series, s, i, c.tick) or ""
        if abs(v) / reach * c.size[1] * 72 > c.text * 1.4 and len(said) * c.text * 0.52 / 72 < c.size[0] / n * thick:
            ax.text(i, (base[i] + top[i]) / 2, said, ha="center", va="center", fontsize=c.text - 0.5, color=ink_on(s.color), zorder=5)


def _panels(ax: Any, c: Input, series: list[Series], only: str | None = None, areas: bool = False) -> None:
    """Numbers of different kinds, in a panel each above the other, or against a scale of their own on the right."""
    numbers = sorted({s.panel for s in series})
    n = len(c.rows)
    for s in series:
        s.line = True if only else s.line or n > MOST_COLUMNS
    if len(numbers) == 1:
        rooms, boxes = [1], [ax]
    else:
        _blank(ax)
        rooms = [3, *[2] * (len(numbers) - 1)]
        gap = 0.3 / c.size[1]
        free, top, boxes = 1 - gap * (len(numbers) - 1), 1.0, []
        for r in rooms:
            tall = free * r / sum(rooms)
            boxes.append(ax.inset_axes([0, top - tall, 1, tall]))
            top -= tall + gap
    for at, (panel, box) in enumerate(zip(numbers, boxes)):
        mine = [s for s in series if s.panel == panel]
        right = [s for s in mine if s.right] if any(not s.right for s in mine) else []
        own = [s for s in mine if s not in right]
        bars, lines = [s for s in own if not s.line], [s for s in own if s.line]
        _style(box, c)
        if bars:
            _bars(box, c, bars, n)
        if lines:
            _lines(box, c, lines, n, only == "area")
        held = [v for s in own for v in s.values if v is not None] or [0.0]
        _values(box, c, held, settings=at == 0, room=0.06)
        if right:
            beside = box.twinx()
            _style(beside, c)
            _lines(beside, c, right, n)
            _values(beside, c, [v for s in right for v in s.values if v is not None] or [0.0], settings=False)
            beside.grid(visible=False)
            for side in beside.spines.values():
                side.set_visible(False)
            beside.set_ylabel(_counted(c, right), fontsize=c.text, color=INK_SECONDARY)
        if at == 0 and len(numbers) == 1 and not right and (alone := c.cfg.get("yAxisLabel") or _coin(c)):
            box.set_ylabel(str(alone), fontsize=c.text, color=INK_SECONDARY)
        if len(numbers) > 1 or right:
            box.set_ylabel(_counted(c, own) if not (at == 0 and c.cfg.get("yAxisLabel")) else str(c.cfg["yAxisLabel"]), fontsize=c.text, color=INK_SECONDARY)
        if at == len(numbers) - 1:
            _places(box, c, n)
        else:
            box.set_xlim(-0.6, n - 0.4)
            box.set_xticks([])
    if c.cfg.get("xAxisLabel"):
        boxes[-1].set_xlabel(str(c.cfg["xAxisLabel"]), fontsize=c.text, color=INK_SECONDARY)
    _key(boxes[0], c, series, {s.name for s in series if s.line})


def _to_the_right(c: Input, series: list[Series], lines: list[Series]) -> bool:
    """Gives the lines someone has asked for a scale of their own on the right, if there is anything left to read on the left."""
    asked = [s for s in lines if not c.about and s.name in (c.cfg.get("rightColumns") or [])]
    if not asked or len(asked) == len(series):
        return False
    for s in series:
        s.right = s in asked
        s.unit = "%" if "%" in s.name else s.unit
    return True


def _combo(ax: Any, c: Input) -> None:
    numeric = [i for i in c.numeric if i != c.x]
    if len(numeric) < 2:
        raise CannotDraw
    series = c.series(numeric)
    _known(series)
    asked = [s for s in series if s.name in (c.cfg.get("comboBarColumns") or [])]
    bars = asked if asked and len(asked) < len(series) else series[:1]

    def size(of: list[Series]) -> float:
        return max((abs(v) for s in of for v in s.values if v is not None), default=0)

    lines = [s for s in series if s not in bars]
    small, big = sorted((size(bars), size(lines)))
    n = _cut_rows(c, series, MOST_COLUMNS)
    c.rows = c.rows[:n]
    for s in series:
        s.line = s in lines
        s.panel = int(s in lines and big > small * 4)
    if _to_the_right(c, series, lines):
        for s in series:
            s.panel = 0
    _panels(ax, c, series)


def _lying(ax: Any, c: Input) -> None:
    series, beside = c.series(), []
    # A percentage has no length next to an amount: the amounts are the bars, and the rest stands after them in grey.
    if len({s.panel for s in series}) > 1 or any(s.right for s in series):
        # Five more numbers after every name are a table, which the answer has.
        series, beside = series[:1], series[1:2] if len(series) > 5 else series[1:]
        said = word(c.locale, "beside", first=c.columns[c.y[0]], others=", ".join(s.name for s in beside))
        ax.set_title(said, fontsize=c.text, color=INK_SECONDARY, loc="left", pad=4)
    _known(series)
    n = _cut_rows(c, series, max(3, int(c.size[1] * 72 / (c.text * 1.45 * max(1, len(series) * 0.6)))))
    known = _known(series)
    names = c.names(c.x)[:n]
    one = len(series) == 1
    # One number per name is written at its bar, and then there is no need for an axis.
    bare = one and c.cfg.get("showDataLabels") is not False
    _style(ax, c, lying=True)
    whole = 0.68 if one else 0.8
    thick = whole / len(series)
    own = {str(k).lower(): v for k, v in (c.cfg.get("seriesColors") or {}).items()}
    from havn.engine.dashboards.look import on_paper

    for i, s in enumerate(series):
        colors = [on_paper(own.get(t.lower())) or s.color for t in names] if one else s.color
        ax.barh([y - whole / 2 + thick * (i + 0.5) for y in range(n)], [v or 0 for v in s.values], height=thick * (1 if one else 0.9), color=colors, zorder=2)
    if bare:
        plain = c.cfg.get("numberFormat") in (None, "", "auto") and c.cfg.get("decimalPrecision") is None
        unit, digits = "%" if series[0].unit == "%" else None, decimals(series[0].values)
        said = ["\u2013" if v is None else value_text(v, c.locale, unit, digits) if plain else (c.value_of(series[0]) if unit else c.value)(v) for v in series[0].values]
        if max(len(t) for t in said) > 12:
            said = ["\u2013" if v is None else c.tick(v) for v in series[0].values]
        for y, (v, t) in enumerate(zip(series[0].values, said)):
            below = (v or 0) < 0
            ax.annotate(t, (v or 0, y), xytext=(-4 if below else 4, 0), textcoords="offset points", ha="right" if below else "left", va="center",
                        fontsize=c.text, color=INK)
        def part(texts: list[str]) -> float:
            """How much of the width the longest of ``texts`` takes."""
            return max(map(len, texts), default=0) * c.text * 0.58 / 72 / c.size[0] + 0.02

        # The lines and bands someone set are on the chart too, past the longest bar as well.
        marks = [number_in(line.get("value")) for line in c.cfg.get("referenceLines") or []]
        marks += [number_in(band.get(end)) for band in c.cfg.get("referenceBands") or [] for end in ("from", "to")]
        reached = [*known, *(v for v in marks if v is not None)]
        low, high = min([0, *reached]), max([0, *reached])
        before = part([t for t, v in zip(said, series[0].values) if (v or 0) < 0]) if low < 0 else 0
        after = part([t for t, v in zip(said, series[0].values) if (v or 0) >= 0]) if high > 0 or low == 0 else 0
        if beside:
            each = [[None if v is None else c.value_of(s, decimals(s.values, s.unit))(v) for v in s.values[:n]] for s in beside]
            greys = [", ".join(t for t in row if t) for row in zip(*each)]
            for y, t in enumerate(greys):
                ax.annotate(t, (1, y), xycoords=("axes fraction", "data"), ha="right", va="center", fontsize=c.text, color=INK_SECONDARY)
            after += part(greys)
        _values(ax, c, known, lying=True)
        # The numbers stand past the ends of the bars, which are as long as leaves room for them.
        per = (high - low or 1) / max(0.2, 1 - before - after)
        ax.set_xlim(low - before * per, high + after * per)
        ax.grid(visible=False)
        ax.set_xticks([])
    else:
        _values(ax, c, known, lying=True)
    ax.set_yticks(range(n), [_cut(t, c.beside) for t in names])
    ax.set_ylim(n - 0.4, -0.6)
    if min(known) < 0:
        ax.spines["left"].set_visible(False)
        ax.axvline(0, color="#8a8984", linewidth=0.9)
    _titles(ax, c, None, None if bare else _coin(c))
    _key(ax, c, series)


_TOTAL = re.compile(r"^(total|totalt|sum|i alt|result|resultat)\b", re.IGNORECASE)


def _waterfall(ax: Any, c: Input) -> None:
    from havn.engine.dashboards.look import on_paper

    label, value = c.one()
    own = [number_in(r[value]) or 0.0 for r in c.rows]
    names = c.names(label)
    marked = {str(b) for b in c.cfg.get("totalBars") or []}
    total = [len(own) > 1 and (str(r[label]) in marked or (i in (0, len(own) - 1) and bool(_TOTAL.match(names[i].strip()))))
             for i, r in enumerate(c.rows)]
    last, before = own[-1], 0.0
    for v, stands in zip(own[:-1], total):
        before = v if stands else before + v
    summed = len(own) > 1 and (total[-1] or abs(last - before) <= abs(before) * 0.005)
    values = own if summed else [*own, before + last]
    extra = [] if summed else [word(c.locale, "total")]
    n, at, steps = len(values), 0.0, []
    stands = [i == n - 1 or total[i] for i in range(n)]
    for i, v in enumerate(values):
        steps.append((0.0, v) if stands[i] else (at, at + v))
        at = steps[-1][1]
    chosen, listed = c.cfg.get("stepColors") or {}, c.cfg.get("palette")
    first = [on_paper(x) for x in listed[:2]] if isinstance(listed, list) else []
    up, down = (on_paper(chosen.get(k)) or (first[i] if i < len(first) else None) or SERIES_COLORS[i] for i, k in enumerate(("up", "down")))
    colors = [on_paper(chosen.get("total")) or TOTAL_COLOR if stands[i] else down if v < 0 else up for i, v in enumerate(values)]
    given = {str(k).lower(): v for k, v in (c.cfg.get("seriesColors") or {}).items()}
    colors = [on_paper(given.get(t.lower())) or color for t, color in zip([*names, *extra], colors)]
    _style(ax, c)
    ax.bar(range(n), [b - a for a, b in steps], bottom=[a for a, _ in steps], width=0.7, color=colors, zorder=2)
    for i in range(n - 1):
        ax.plot([i - 0.35, i + 1.35], [steps[i][1]] * 2, color="#8a8984", linewidth=0.7, zorder=1.7)
    said = [("+" if not stands[i] and v > 0 else "") + c.value(v) for i, v in enumerate(values)]
    if max(len(t) for t in said) * c.text * 0.56 / 72 > c.size[0] / n:
        said = [("+" if not stands[i] and v > 0 else "") + c.tick(v) for i, v in enumerate(values)]
    if max(len(t) for t in said) * c.text * 0.56 / 72 < c.size[0] / n:
        for i, t in enumerate(said):
            ax.annotate(t, (i, max(steps[i])), xytext=(0, 2), textcoords="offset points", ha="center", va="bottom", fontsize=c.text, color=INK, zorder=6)
    _values(ax, c, [v for s in steps for v in s], room=0.08)
    _places(ax, c, len(names), label, extra)
    _titles(ax, c)


def _histogram(ax: Any, c: Input) -> None:
    column = c.numeric[0]
    values = [v for r in c.rows if (v := number_in(r[column])) is not None]
    if not values:
        raise CannotDraw
    low, high = min(values), max(values)
    edges = [low - 0.5, low + 0.5] if low == high else nice_steps(low, high, max(5, min(24, math.ceil(math.sqrt(len(values))))))
    step = 0.5 if low == high else edges[1] - edges[0]
    count = [0] * (len(edges) - 1)
    for v in values:
        count[min(len(count) - 1, max(0, math.floor((v - edges[0]) / (edges[1] - edges[0]) + 1e-9)))] += 1
    _style(ax, c)
    ax.bar(range(len(count)), count, width=0.96, align="edge", color=colors_of(c.cfg, [c.columns[column]])[0], zorder=2)
    _values(ax, c, [float(n) for n in count], settings=False)
    ax.set_yticks([v for v in ax.get_yticks() if float(v).is_integer()], [_grouped(v, 0, c.locale) for v in ax.get_yticks() if float(v).is_integer()])
    labels = [c.tick(v, step, max(map(abs, edges))) for v in edges]
    every = max(1, math.ceil((max(len(t) for t in labels) + 2) * c.text * 0.56 / 72 * len(count) / c.size[0]))
    ax.set_xticks(range(0, len(edges), every), labels[::every])
    ax.set_xlim(-0.1, len(count) + 0.1)
    _titles(ax, c, word(c.locale, "count"), _named(c, c.columns[column]))


def _boxes(ax: Any, c: Input) -> None:
    column = c.numeric[0]
    groups: dict[str, list[float]] = {}
    keys = c.names(c.other[0]) if c.other else [c.columns[column]] * len(c.rows)
    firsts: dict[str, list] = {}
    for key, r in zip(keys, c.rows):
        if (v := number_in(r[column])) is not None:
            groups.setdefault(key, []).append(v)
            firsts.setdefault(key, r)
    if not groups:
        raise CannotDraw
    color = colors_of(c.cfg, [c.columns[column]])[0]
    held: list[float] = []
    _style(ax, c)
    for i, values in enumerate(groups.values()):
        values.sort()
        q1, median, q3 = (_quantile(values, p) for p in (0.25, 0.5, 0.75))
        reach = 1.5 * (q3 - q1)
        near = [v for v in values if q1 - reach <= v <= q3 + reach]
        ax.plot([i, i], [near[0], q1], color=color, linewidth=1.4)
        ax.plot([i, i], [q3, near[-1]], color=color, linewidth=1.4)
        ax.bar([i], [q3 - q1], bottom=[q1], width=0.5, color=mix(color, SURFACE, 0.72), edgecolor=color, linewidth=1.2, zorder=2)
        ax.plot([i - 0.25, i + 0.25], [median] * 2, color=color, linewidth=2.4, zorder=3)
        far = [v for v in values if v not in near]
        ax.plot([i] * len(far), far, linestyle="", marker="o", markersize=3, color=color)
        held += values
    _values(ax, c, held, zero=False)
    if c.other:
        c.rows = list(firsts.values())
        _places(ax, c, len(groups), c.other[0])
    else:
        ax.set_xticks([])
        ax.set_xlim(-1.5, 1.5)
    _titles(ax, c, _named(c, c.columns[column]))


def _quantile(values: list[float], p: float) -> float:
    at = (len(values) - 1) * p
    low = math.floor(at)
    return values[low] + (values[min(low + 1, len(values) - 1)] - values[low]) * (at - low)


# ---------------------------------------------------------------------------
# Points
# ---------------------------------------------------------------------------


def _scatter(ax: Any, c: Input) -> None:
    if not c.cols[c.x].numeric:
        series = c.series()
        known = _known(series)
        _style(ax, c)
        for s in series:
            ax.scatter(range(len(s.values)), _holes(s.values), s=26, color=s.color, alpha=0.75, linewidths=0, zorder=3, clip_on=_ends_set(c))
        _values(ax, c, known, zero=False)
        _places(ax, c, len(c.rows))
        _titles(ax, c, _named(c, series[0].name) if len(series) == 1 else _coin(c))
        _key(ax, c, series)
        return
    ys = [i for i in c.y if i != c.x and c.cols[i].numeric]
    if not ys:
        raise CannotDraw
    series = c.series(ys)
    along = [number_in(r[c.x]) for r in c.rows]
    _known(series)
    held = []
    _style(ax, c)
    for s in series:
        dots = [(x, y) for x, y in zip(along, s.values) if x is not None and y is not None]
        ax.scatter([x for x, _ in dots], [y for _, y in dots], s=26, color=s.color, alpha=0.7, linewidths=0, zorder=3, clip_on=_ends_set(c))
        held += dots
    _plane(ax, c, held, series[0].name)
    _key(ax, c, series)


def _plane(ax: Any, c: Input, dots: list[tuple[float, float]], up: str, column: int | None = None) -> None:
    if not dots:
        raise CannotDraw
    _values(ax, c, [y for _, y in dots], zero=False, room=0.04)
    low, high = min(x for x, _ in dots), max(x for x, _ in dots)
    if not (high - low < high * 0.25 if low > 0 else high < 0 and high - low < -low * 0.25):
        low, high = min(0, low), max(0, high)
    ticks = nice_steps(low, high, 5)
    pad = (ticks[-1] - ticks[0]) * 0.03
    ax.set_xlim(ticks[0] - pad, ticks[-1] + pad)
    ax.set_xticks([] if c.cfg.get("hideXLabels") else ticks, [] if c.cfg.get("hideXLabels") else [c.tick(v, ticks[1] - ticks[0], max(map(abs, ticks))) for v in ticks])
    if c.cfg.get("showGridlines") is not False:
        ax.grid(axis="x", color=GRID, linewidth=0.8)
    _titles(ax, c, up and _named(c, up), _named(c, c.columns[c.x if column is None else column]))


def _bubble(ax: Any, c: Input) -> None:
    from havn.engine.dashboards.look import on_paper

    if len(c.numeric) < 3:
        if len(c.numeric) < 2:
            raise CannotDraw
        c.x, c.y = c.numeric[0], [c.numeric[1]]
        _scatter(ax, c)
        return
    xi, yi, si = (c.x, *c.y) if len(c.y) == 2 and len({c.x, *c.y} & set(c.numeric)) == 3 else c.numeric[:3]
    label = c.other[0] if c.other else c.numeric[3] if len(c.numeric) > 3 else None
    names = c.names(label) if label is not None else [""] * len(c.rows)
    own = {str(k).lower(): v for k, v in (c.cfg.get("seriesColors") or {}).items()}
    color = colors_of(c.cfg, [c.columns[yi]])[0]
    dots = [(x, y, abs(number_in(r[si]) or 0), on_paper(own.get(t.lower())) or color, t) for r, t in zip(c.rows, names)
            if (x := number_in(r[xi])) is not None and (y := number_in(r[yi])) is not None]
    # The largest first, so a small one is not hidden behind it.
    dots.sort(key=lambda d: -d[2])
    most = dots[0][2] if dots else 1
    _style(ax, c)
    ax.scatter([d[0] for d in dots], [d[1] for d in dots], s=[12 + 500 * d[2] / (most or 1) for d in dots], color=[d[3] for d in dots], alpha=0.55, linewidths=0, zorder=3)
    _plane(ax, c, [(d[0], d[1]) for d in dots], c.columns[yi], xi)
    if label is not None and len(dots) <= 15:
        _tag(ax, c, [(d[0], d[1], ((12 + 500 * d[2] / (most or 1)) / math.pi) ** 0.5, _cut(d[4], 18)) for d in dots])


def _tag(ax: Any, c: Input, dots: list[tuple[float, float, float, str]]) -> None:
    """Names beside ``(x, y, radius in points, name)``, the first ones first. One with no free side goes without, as on the page."""
    size = c.text - 1
    (left, right), (low, high) = ax.get_xlim(), ax.get_ylim()
    # In points, and somewhat less than now: the numbers along the axes take their part later.
    room = ax.get_window_extent()
    wide, tall = (0.88 * 72 * pixels / ax.figure.dpi for pixels in (room.width, room.height))
    taken: list[tuple[float, float, float, float]] = []
    for x, y, r, name in dots:
        px, py = wide * (x - left) / ((right - left) or 1), tall * (y - low) / ((high - low) or 1)
        long, half, away = 0.56 * size * len(name), 0.65 * size, r + 3
        for dx, dy, ha in ((away, 0, "left"), (-away, 0, "right"), (0, r + 2 + half, "center"), (0, -r - 2 - half, "center")):
            start = px + dx - {"left": 0, "right": long, "center": long / 2}[ha]
            box = (start, py + dy - half, start + long, py + dy + half)
            if box[0] < 0 or box[2] > wide or box[1] < 0 or box[3] > tall:
                continue
            if any(box[0] < b[2] and box[2] > b[0] and box[1] < b[3] and box[3] > b[1] for b in taken):
                continue
            taken.append(box)
            ax.annotate(name, (x, y), xytext=(dx, dy), textcoords="offset points", ha=ha, va="center", fontsize=size, color=INK, zorder=5)
            break


# ---------------------------------------------------------------------------
# Parts of a whole, and grids
# ---------------------------------------------------------------------------


def _parts(c: Input) -> tuple[list[tuple[str, float]], int]:
    """One number per name, and the column it is from. A number below zero is no part of a whole."""
    label, value = c.one()
    held: dict[str, float] = {}
    names = c.names(label) if label != value else [c.columns[value]] * len(c.rows)
    for name, r in zip(names, c.rows):
        held[name] = held.get(name, 0.0) + (number_in(r[value]) or 0.0)
    list_ = [(t, v) for t, v in held.items() if v > 0]
    if not list_:
        raise CannotDraw
    if below := sum(1 for v in held.values() if v < 0):
        c.notes.append(word(c.locale, "left_out", count=below))
    return list_, value


def _pie(hole: bool) -> Callable[[Any, Input], None]:
    def go(ax: Any, c: Input) -> None:
        parts, _ = _parts(c)
        colors = colors_of(c.cfg, [t for t, _ in parts]) if len(parts) > 1 else [colors_of(c.cfg, [parts[0][0]])[0]]
        past = 0
        for i, color in enumerate(colors):
            # Past the colours there are, the same again and lighter. Grey is for what the rest come to.
            if color == REST_COLOR and parts[i][0] != c.cfg.get("_rest"):
                colors[i], past = mix(SERIES_COLORS[past % len(SERIES_COLORS)], SURFACE, 0.5), past + 1
        total = sum(v for _, v in parts)
        shares = [v / total for _, v in parts]
        style = c.cfg.get("dataLabelFormat")

        def said(v: float) -> str:
            share = percent_text(v / total, c.locale, shares)
            return c.value(v) if style == "value" else share if style == "percent" else f"{c.value(v)} ({share})"

        wedges, *_ = ax.pie([v for _, v in parts], colors=colors, startangle=90, counterclock=False, center=(0, 0), radius=1,
                            wedgeprops={"linewidth": 1.2 if len(parts) > 1 else 0, "edgecolor": SURFACE, "width": 0.36 if hole else 1})
        ax.set_aspect("equal", anchor="W")
        if c.cfg.get("showLegend") is not False:
            each = max(8, int(((c.size[0] - min(c.size)) * 72 - c.text * 4) / (c.text * 0.6)))
            told = [f"{_cut(t, max(6, min(34, each - len(said(v)) - 2)))}  {said(v)}" for t, v in parts]
            ax.legend(wedges, told, frameon=False, fontsize=min(c.text, c.size[1] * 72 / (len(parts) + 1) / 1.3), labelcolor=INK, loc="center left",
                      bbox_to_anchor=(1.02, 0.5), handlelength=0.9, handleheight=0.9, labelspacing=0.35, borderpad=0).set_in_layout(False)
        if c.cfg.get("showDataLabels"):
            at = 0.0
            for (_, v), color in zip(parts, colors):
                turn, at = (at + v / total / 2) * 2 * math.pi, at + v / total
                if v / total > 0.05:
                    ax.text(math.sin(turn) * (0.82 if hole else 0.68), math.cos(turn) * (0.82 if hole else 0.68), percent_text(v / total, c.locale, shares) if hole else said(v),
                            ha="center", va="center", fontsize=c.text - 0.5, color=ink_on(color))
        if hole:
            ax.text(0, 0.04, c.tick(total), ha="center", va="center", fontsize=c.text + 5, fontweight="bold", color=INK)
            ax.text(0, -0.2, word(c.locale, "total"), ha="center", va="center", fontsize=c.text, color=INK_SECONDARY)

    return go


def _treemap(ax: Any, c: Input) -> None:
    from havn.engine.dashboards.look import on_paper

    parts, value = _parts(c)
    parts.sort(key=lambda p: -p[1])
    wide, tall = c.size[0] * 72, c.size[1] * 72
    _blank(ax)
    ax.set_xlim(0, wide)
    ax.set_ylim(tall, 0)
    base = colors_of(c.cfg, [c.columns[value]])[0]
    several = c.cfg.get("palette") not in (None, "", "default")
    named = colors_of(c.cfg, [t for t, _ in parts]) if several else []
    own = {str(k).lower(): v for k, v in (c.cfg.get("seriesColors") or {}).items()}
    for i, ((name, v), (left, top, w, h)) in enumerate(zip(parts, _squares([v for _, v in parts], wide, tall))):
        color = on_paper(own.get(name.lower())) or (named[i] if several else mix(base, SURFACE, 0.65 - 0.65 * math.sqrt(v / parts[0][1])))
        ax.bar([left + 0.7], [max(0, h - 1.4)], bottom=[top + 0.7], width=max(0, w - 1.4), align="edge", color=color)
        most = int((w - 10) / (c.text * 0.56))
        if h > c.text * 1.8 and (most > 4 or len(name) <= most):
            ax.text(left + 5, top + 4, _cut(name, most), fontsize=c.text, color=ink_on(color), va="top")
            if h > c.text * 3.2 and len(c.tick(v)) <= most:
                ax.text(left + 5, top + 5 + c.text * 1.3, c.tick(v), fontsize=c.text, fontweight="bold", color=ink_on(color), va="top")


def _squares(values: list[float], w: float, h: float) -> list[tuple[float, float, float, float]]:
    """Rectangles as near to squares as they can be, each as large as its number."""
    total = sum(values) or 1
    areas = [v / total * w * h for v in values]
    out: list[tuple[float, float, float, float]] = []
    left = top = 0.0
    i = 0

    def worst(row: list[float], side: float) -> float:
        s = sum(row)
        return max(side * side * row[0] / (s * s), s * s / (side * side * row[-1]))

    while i < len(areas):
        side = min(w, h) or 1e-9
        row = [areas[i]]
        i += 1
        while i < len(areas) and worst([*row, areas[i]], side) <= worst(row, side):
            row.append(areas[i])
            i += 1
        thick, along = sum(row) / side, 0.0
        for a in row:
            long = a / (thick or 1)
            out.append((left, top + along, thick, long) if w >= h else (left + along, top, long, thick))
            along += long
        if w >= h:
            left, w = left + thick, w - thick
        else:
            top, h = top + thick, h - thick
    return out


def _funnel(ax: Any, c: Input) -> None:
    from havn.engine.dashboards.look import on_paper

    parts, value = _parts(c)
    room = max(1, int(c.size[1] * 72 / (c.text * 1.5)))
    if len(parts) > room:
        c.notes.append(word(c.locale, "more_rows", shown=room, total=len(parts)))
        parts = parts[:room]
    most = max(v for _, v in parts)
    color = colors_of(c.cfg, [c.columns[value]])[0]
    own = {str(k).lower(): v for k, v in (c.cfg.get("seriesColors") or {}).items()}
    _style(ax, c, lying=True)
    ax.spines["left"].set_visible(False)
    said = [c.value(v) for _, v in parts]
    if max(len(t) for t in said) > 14:
        said = [c.tick(v) for _, v in parts]
    for i, (name, v) in enumerate(parts):
        fill = on_paper(own.get(name.lower())) or color
        ax.barh([i], [v / most], left=[-v / most / 2], height=0.72, color=fill, zorder=2)
        if i < len(parts) - 1:
            after = parts[i + 1][1] / most / 2
            ax.fill([-v / most / 2, v / most / 2, after, -after], [i + 0.36, i + 0.36, i + 0.64, i + 0.64], color=TRACK, linewidth=0, zorder=1.5)
        fits = len(said[i]) * c.text * 0.6 / 72 < v / most * c.size[0] * 0.8
        ax.text(0 if fits else v / most / 2 + 0.02, i, said[i], ha="center" if fits else "left", va="center", fontsize=c.text, fontweight="bold",
                color=ink_on(fill) if fits else INK, zorder=5)
    of_first = [v / parts[0][1] for _, v in parts]
    shares = [percent_text(v, c.locale, of_first) for v in of_first]
    beside = min(0.45, max(map(len, shares)) * c.text * 0.58 / 72 / c.size[0] + 0.03)
    for i, t in enumerate(shares):
        ax.annotate(t, (1, i), xycoords=("axes fraction", "data"), ha="right", va="center", fontsize=c.text, color=INK_SECONDARY)
    ax.set_xlim(-0.5, -0.5 + 1 / (1 - max(0.2, beside)))
    ax.set_ylim(len(parts) - 0.5, -0.5)
    ax.set_xticks([])
    ax.set_yticks(range(len(parts)), [_cut(t, c.beside) for t, _ in parts])


def _flow(c: Input) -> tuple[int, int, int]:
    """The column that counts, and the two before it that say what."""
    if len(c.columns) < 3 or not c.numeric:
        raise CannotDraw
    value = 2 if 2 in c.numeric else c.numeric[-1]
    from_, to = [i for i in range(len(c.columns)) if i != value][:2]
    for i in (from_, to):
        if c.cols[i].numeric and any(not (number_in(r[i]) or 0.0).is_integer() for r in c.rows):
            raise CannotDraw
    return from_, to, value


def _heatmap(ax: Any, c: Input) -> None:
    up, over, value = _flow(c)
    rows, across = list(dict.fromkeys(c.names(up))), list(dict.fromkeys(c.names(over)))
    held = {(y, x): v for y, x, r in zip(c.names(up), c.names(over), c.rows) if (v := number_in(r[value])) is not None}
    if not held:
        raise CannotDraw
    low, high = min(held.values()), max(held.values())
    both, far = low < 0 < high, max(abs(low), abs(high))
    base = colors_of(c.cfg, [c.columns[value]])[0]
    h, w = c.size[1] * 72 / len(rows), c.size[0] * 72 / len(across)
    written = h > c.text * 1.5 and max(len(c.tick(v)) for v in held.values()) * c.text * 0.56 + 5 < w
    ax.set_facecolor(SURFACE)
    for side in ax.spines.values():
        side.set_visible(False)
    for y, name in enumerate(rows):
        for x, beside in enumerate(across):
            v = held.get((name, beside))
            share = 0 if v is None else abs(v) / far if both else 1 if high == low else (v - low) / (high - low)
            color = SURFACE if v is None else mix(SERIES_COLORS[1] if both and v < 0 else base, SURFACE, 0.88 - 0.88 * share)
            ax.bar([x], [0.92], bottom=[y - 0.46], width=0.94, color=color, edgecolor=GRID if v is None else color, linewidth=0.6)
            if written and v is not None:
                ax.text(x, y, c.tick(v), ha="center", va="center", fontsize=c.text - 0.5, color=ink_on(color))
    ax.tick_params(colors=INK_SECONDARY, labelsize=c.text, length=0, top=False, labeltop=True, labelbottom=False)
    each = max(1, math.ceil(min(12, max(len(t) for t in across) + 1) * c.text * 0.58 / w))
    ax.set_xticks(range(0, len(across), each), [_cut(t, 12 if each > 1 else max(3, int(w / (c.text * 0.56)))) for t in across[::each]])
    down = max(1, math.ceil(c.text * 1.15 / h))
    ax.set_yticks(range(0, len(rows), down), [_cut(t, c.beside) for t in rows[::down]])
    ax.set_xlim(-0.5, len(across) - 0.5)
    ax.set_ylim(len(rows) - 0.5, -0.5)


def _sankey(ax: Any, c: Input) -> None:
    from matplotlib.patches import PathPatch
    from matplotlib.path import Path

    from_, to, value = _flow(c)
    links = [(a, b, v) for a, b, r in zip(c.names(from_), c.names(to), c.rows) if (v := number_in(r[value]) or 0) > 0]
    if not links:
        raise CannotDraw
    depth = {n: 0 for a, b, _ in links for n in (a, b)}
    circle = True
    for _ in range(len(depth) + 1):
        moved = False
        for a, b, _v in links:
            if depth[b] <= depth[a]:
                depth[b], moved = depth[a] + 1, True
        if not moved:
            circle = False
            break
    # Going round in a circle has no first step, so each name stands on both sides.
    ends = [((0, a), (1, b), v) if circle else ((depth[a], a), (depth[b], b), v) for a, b, v in links]
    out: dict[tuple, float] = {}
    into: dict[tuple, float] = {}
    for a, b, v in ends:
        out[a], into[b] = out.get(a, 0) + v, into.get(b, 0) + v
    size = {n: max(out.get(n, 0), into.get(n, 0)) for a, b, _ in ends for n in (a, b)}
    last = max(d for d, _ in size)
    layers = [[n for n in size if n[0] == d] for d in range(last + 1)]
    wide, tall = c.size[0] * 72, c.size[1] * 72
    gap = min(9, tall / (3 * max(len(layer) for layer in layers)))
    scale = min((tall - gap * (len(layer) - 1)) / sum(size[n] for n in layer) for layer in layers if layer)
    each = c.text * 0.56

    def room(layer: list) -> float:
        return min(max(len(n[1]) for n in layer) * each, wide * 0.26) + 8

    left, right, thick = room(layers[0]), room(layers[-1]), 8
    top: dict[tuple, float] = {}
    xs = {d: left + (wide - left - right - thick) * d / (last or 1) for d in range(last + 1)}
    for layer in layers:
        y = (tall - sum(size[n] for n in layer) * scale - gap * (len(layer) - 1)) / 2
        for n in layer:
            top[n], y = y, y + size[n] * scale + gap
    starts = list(dict.fromkeys(a[1] for a, _, _ in ends))
    colors = dict(zip(starts, colors_of(c.cfg, starts)))
    _blank(ax)
    ax.set_xlim(0, wide)
    ax.set_ylim(tall, 0)
    used_out: dict[tuple, float] = {}
    y1: dict[int, float] = {}
    for i in sorted(range(len(ends)), key=lambda i: top[ends[i][1]]):
        a, _, v = ends[i]
        y1[i] = top[a] + used_out.get(a, 0)
        used_out[a] = used_out.get(a, 0) + v * scale
    used_in: dict[tuple, float] = {}
    for i in sorted(range(len(ends)), key=lambda i: top[ends[i][0]]):
        a, b, v = ends[i]
        y2, h = top[b] + used_in.get(b, 0), v * scale
        used_in[b] = used_in.get(b, 0) + h
        x1, x2 = xs[a[0]] + thick, xs[b[0]]
        mid = (x1 + x2) / 2
        points = [(x1, y1[i]), (mid, y1[i]), (mid, y2), (x2, y2), (x2, y2 + h), (mid, y2 + h), (mid, y1[i] + h), (x1, y1[i] + h), (x1, y1[i])]
        codes = [Path.MOVETO, Path.CURVE4, Path.CURVE4, Path.CURVE4, Path.LINETO, Path.CURVE4, Path.CURVE4, Path.CURVE4, Path.CLOSEPOLY]
        ax.add_patch(PathPatch(Path(points, codes), facecolor=colors[a[1]], alpha=0.35, linewidth=0))
    for layer in layers:
        written: list[float] = []
        for n in sorted(layer, key=lambda n: -size[n]):
            d, name = n
            tall_ = max(0.8, size[n] * scale)
            ax.bar([xs[d]], [tall_], bottom=[top[n]], width=thick, align="edge", color=colors.get(name, TOTAL_COLOR) if n in out else TOTAL_COLOR)
            middle = top[n] + tall_ / 2
            if any(abs(middle - m) < c.text * 1.15 for m in written):
                continue
            written.append(middle)
            most = int(((left if not d else right if d == last else wide) - 6) / each)
            ax.text(xs[d] - 4 if not d else xs[d] + thick + 4, middle, _cut(name, most), ha="left" if d else "right", va="center", fontsize=c.text, color=INK)


# ---------------------------------------------------------------------------
# One number
# ---------------------------------------------------------------------------


def _first(c: Input) -> tuple[int, float, list[float]]:
    """The number a card is about: the first there is, in the first row."""
    for i in c.numeric:
        if (v := number_in(c.rows[0][i])) is not None:
            return i, v, [number_in(r[i]) or 0.0 for r in c.rows]
    raise CannotDraw


def _canvas(ax: Any, c: Input) -> tuple[float, float]:
    """A plain sheet measured in points."""
    wide, tall = c.size[0] * 72, c.size[1] * 72
    _blank(ax)
    ax.set_xlim(0, wide)
    ax.set_ylim(tall, 0)
    return wide, tall


def _gauge(ax: Any, c: Input) -> None:
    from matplotlib.patches import Wedge

    column, value, every = _first(c)
    wide, tall = _canvas(ax, c)
    most = max(abs(v) for v in every)
    low = number_in(c.cfg.get("min"))
    low = min(0.0, value) if low is None else low
    high = number_in(c.cfg.get("max"))
    high = nice_steps(low, 1 if most and most <= 1 else max(100, most))[-1] if high is None else high
    outer = max(12.0, min(wide / 2 - 4, tall - c.text * 2))
    thick, cx, cy = outer * 0.2, wide / 2, (tall + outer - c.text * 1.5) / 2
    share = max(0.0, min(1.0, (value - low) / ((high - low) or 1)))
    # The sheet counts downwards, so the upper half goes from 180 to 360 degrees.
    ax.add_patch(Wedge((cx, cy), outer, 180, 360, width=thick, color=TRACK, linewidth=0))
    if share:
        ax.add_patch(Wedge((cx, cy), outer, 180, 180 + 180 * share, width=thick, color=colors_of(c.cfg, [c.columns[column]])[0], linewidth=0))
    said = c.value(value)
    ax.text(cx, cy - 2, said, ha="center", va="bottom", fontweight="bold", fontsize=min(24, (outer - thick) * 1.7 / max(2.4, len(said) * 0.6)), color=INK)
    for x, v in ((cx - outer + thick / 2, low), (cx + outer - thick / 2, high)):
        ax.text(x, cy + 3, c.tick(v), ha="center", va="top", fontsize=c.text, color=INK_SECONDARY)


def _progress(ax: Any, c: Input) -> None:
    column, value, every = _first(c)
    second = next((i for i in c.numeric if i > column and number_in(c.rows[0][i])), None) if len(c.rows) == 1 else None
    goal = next((n for n in (number_in(c.cfg.get("max")), number_in(c.cfg.get("target"))) if n is not None), None)
    if goal is None:
        goal = number_in(c.rows[0][second]) if second is not None else max(every, key=abs) or 100.0
    share = value / goal if goal else 0.0
    wide, tall = _canvas(ax, c)
    y, thick = tall / 2, 10.0
    label = c.names(c.other[0])[0] if c.other else c.columns[column]
    # It is 100 % when it is there and 0 % when nothing is, and not a little before.
    said = "<" + percent_text(0.01, c.locale) if 0 < share < 0.005 else percent_text(0.99 if 0.99 < share < 1 else float(rounded(share, 2)), c.locale)
    ax.text(0, y - 6, said, ha="left", va="bottom", fontsize=20, fontweight="bold", color=INK)
    beside = f"{c.value(value)} / {c.value(goal or 0)}"
    if len(beside) * c.text * 0.56 > wide * 0.6:
        beside = f"{c.tick(value)} / {c.tick(goal or 0)}"
    ax.text(wide, y - 6, beside, ha="right", va="bottom", fontsize=c.text, color=INK_SECONDARY)
    ax.bar([0], [thick], bottom=[y], width=wide, align="edge", color=TRACK)
    ax.bar([0], [thick], bottom=[y], width=wide * max(0.0, min(1.0, share)), align="edge", color=colors_of(c.cfg, [c.columns[column]])[0])
    ax.text(0, y + thick + 5, _cut(label, int(wide / c.text / 0.54)), ha="left", va="top", fontsize=c.text, color=INK_SECONDARY)


def _bullet(ax: Any, c: Input) -> None:
    column, value, _ = _first(c)
    second = next((i for i in c.numeric if i > column), None)
    own = number_in(c.cfg.get("target"))
    target = own if own is not None else number_in(c.rows[0][second]) if second is not None else None
    high = number_in(c.cfg.get("max"))
    # The bar starts at zero, which is at the right end when all of it is below.
    least, most = min(0, value, target or 0) * 1.05, max(0, value, target or 0) * 1.05
    steps = nice_steps(least, most or (0 if least else 100))
    low = number_in(c.cfg.get("min"))
    low = (steps[0] if least else 0.0) if low is None else low
    high = steps[-1] if high is None else high
    wide, tall = _canvas(ax, c)
    y, thick = tall / 2, 16.0

    def x(v: float) -> float:
        return wide * max(0.0, min(1.0, (v - low) / ((high - low) or 1)))

    start = x(max(0.0, low))
    ax.text(0, y - 6, c.value(value), ha="left", va="bottom", fontsize=20, fontweight="bold", color=INK)
    ax.bar([0], [thick], bottom=[y], width=wide, align="edge", color=TRACK)
    ax.bar([min(start, x(value), wide - 1)], [thick / 2], bottom=[y + thick / 4], width=max(1, abs(x(value) - start)), align="edge", color=colors_of(c.cfg, [c.columns[column]])[0])
    if target is not None:
        ax.plot([x(target)] * 2, [y - 3, y + thick + 3], color=INK, linewidth=2)
        said = f"{word(c.locale, 'target') if own is not None or second is None else c.columns[second]} {c.value(target)}"
        half = len(said) * c.text * 0.28
        ax.text(max(half, min(wide - half, x(target))), y + thick + 5, said, ha="center", va="top", fontsize=c.text, color=INK_SECONDARY)


def _sparkline(ax: Any, c: Input) -> None:
    column = 1 if 1 in c.numeric else c.numeric[0]
    s = c.series([column])[0]
    known = [(i, v) for i, v in enumerate(s.values) if v is not None]
    if not known:
        raise CannotDraw
    from havn.engine.dashboards.look import on_paper

    color = on_paper(c.cfg.get("color")) or s.color
    _blank(ax)
    ax.plot(range(len(s.values)), _holes(s.values), color=color, linewidth=2)
    ax.plot([known[-1][0]], [known[-1][1]], marker="o", markersize=6, color=color)
    ax.annotate(c.tick(known[-1][1]), known[-1], xytext=(8, 0), textcoords="offset points", va="center", fontsize=c.text + 1, fontweight="bold", color=INK)
    low, high = min(v for _, v in known), max(v for _, v in known)
    ax.set_xlim(-0.5, len(s.values) - 0.5)
    ax.set_ylim(low - ((high - low) or 1) * 0.15, high + ((high - low) or 1) * 0.15)


def _radar(ax: Any, c: Input) -> None:
    if len(c.numeric) < 3:
        raise CannotDraw
    n = len(c.numeric)
    rows = c.rows[: 5 if c.other else 1]
    names = c.names(c.other[0], rows) if c.other else [c.columns[c.numeric[0]]]
    values = [[number_in(r[i]) or 0.0 for i in c.numeric] for r in rows]
    below = sum(1 for vs in values for v in vs if v < 0)
    if below:
        c.notes.append(word(c.locale, "left_out", count=below))
    if len(rows) < len(c.rows):
        c.notes.append(word(c.locale, "more_rows", shown=len(rows), total=len(c.rows)))
    ticks = nice_steps(0, max(max(vs) for vs in values) if max(max(vs) for vs in values) > 0 else 1)
    colors = colors_of(c.cfg, names)

    def ring(share: Callable[[int], float]) -> tuple[list[float], list[float]]:
        at = [(share(i % n), i / n * 2 * math.pi) for i in range(n + 1)]
        return [r * math.sin(t) for r, t in at], [r * math.cos(t) for r, t in at]

    _blank(ax)
    ax.set_aspect("equal")
    for v in ticks[1:]:
        ax.plot(*ring(lambda _i, v=v: v / ticks[-1]), color=GRID, linewidth=0.8)
    for i, column in enumerate(c.numeric):
        x, y = math.sin(i / n * 2 * math.pi), math.cos(i / n * 2 * math.pi)
        ax.plot([0, x], [0, y], color=GRID, linewidth=0.8)
        ax.text(x * 1.08, y * 1.08, _cut(c.columns[column], 20), fontsize=c.text, color=INK_SECONDARY, va="bottom" if y > 0.5 else "top" if y < -0.5 else "center",
                ha="center" if abs(x) < 0.05 else "left" if x > 0 else "right")
    for vs, color in zip(values, colors):
        xs, ys = ring(lambda i, vs=vs: max(0.0, vs[i]) / ticks[-1])
        ax.fill(xs, ys, color=color, alpha=0.15, linewidth=0)
        ax.plot(xs, ys, color=color, linewidth=2)
    ax.set_xlim(-1.2, 1.2)
    ax.set_ylim(-1.2, 1.2)
    if len(rows) > 1:
        _key(ax, c, [Series(t, [], color) for t, color in zip(names, colors)], set(names))


DRAW: dict[str, Callable[[Any, Input], None]] = {
    "bar": _plain("bar"), "grouped": _plain("bar"), "line": _plain("line"), "area": _plain("area"),
    "stacked": _stacks("stacked"), "stacked100": _stacks("stacked100"), "stacked_area": _stacks("stacked_area"),
    "hbar": _lying, "combo": _combo, "waterfall": _waterfall, "histogram": _histogram, "boxplot": _boxes,
    "scatter": _scatter, "bubble": _bubble, "pie": _pie(False), "donut": _pie(True), "treemap": _treemap,
    "heatmap": _heatmap, "funnel": _funnel, "sankey": _sankey, "gauge": _gauge, "progress": _progress,
    "bullet": _bullet, "sparkline": _sparkline, "radar": _radar,
}
