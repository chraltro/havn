"""Numbers, dates and the few words of a chart, written as the browser writes them."""
from __future__ import annotations

import datetime as _dt
import math
import operator
import re
from collections.abc import Callable
from decimal import Decimal
from typing import Any

from havn.engine.report_charts.rules import INK, SHORT_MONTHS, SIZES, UNITS, WORDS
from havn.engine.rounding import places, rounded
from havn.engine.utils import number_in


def in_groups(v: float, digits: int, locale: str, least: int | None = None) -> str:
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
    return in_groups(math.copysign(size, v), kept, locale, digits if digits is not None else 0) + (SIZES[locale][at - 1] if at else "")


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
    text = _least(v, locale) if _small(v, 0.005) else in_groups(v, decimals([v], unit) if digits is None else digits, locale)
    return text + ("" if unit == "%" and locale == "en" else "\u00a0") + unit if unit else text


def _sized(v: float, step: float, top: float, locale: str) -> str | None:
    """A tick among others up to ``top``: all of an axis are in thousands, or all in millions, with the same number of decimals."""
    at = min(4, math.floor(math.log10(top) / 3 + 1e-9))
    size = 1000 ** at
    digits = next((d for d in range(4) if abs(round(step / size * 10**d) - step / size * 10**d) < 1e-6), None)
    if digits is None:
        return None
    return "0" if abs(v / size) < 1e-9 else in_groups(v / size, digits, locale) + (SIZES[locale][at - 1] if at else "")


def axis_text(v: float, step: float, locale: str, whole: bool = False, top: float = 0) -> str:
    """A tick: short, and with decimals only where the step needs them. ``whole`` writes thousands out. ``top`` is the
    largest number on the axis, so that all of it is written one way."""
    if not whole and step and top >= 1000:
        return _sized(v, step, top, locale) or in_groups(v, 0, locale)
    if whole and (abs(v) >= 1000 or step >= 1000):
        return in_groups(v, 0, locale)
    if abs(v) >= 1000 or step >= 1000:
        return compact(v, locale)
    if abs(v) <= 1e-9 and step < 0.0001:
        return "0"
    if (step < 0.0001 and abs(v) < 0.01) if step else _small(v, 0.0001):
        return _least(v, locale, 3, True)
    if not step and _small(v, 0.01):
        return _least(v, locale, 2, False)
    digits = min(6, math.ceil(-math.log10(step) - 1e-9)) if 0 < step < 1 else 0
    return in_groups(v, digits if step else 3, locale, digits)


def percent_text(v: float, locale: str, among: list[float] | None = None) -> str:
    """A share. The ones in ``among`` are read together with it, and all have a decimal where one of them needs it."""
    digits = int(any(n and abs(n) < 0.1 and (abs(n) < 0.0005 or not _is_whole(float(rounded(n * 100, 1)))) for n in (among or [v])))
    if 0 < v < 0.0005:
        return "<" + in_groups(0.1, 1, locale) + ("\u00a0%" if locale == "nb" else "%")
    return in_groups(v * 100, digits, locale) + ("\u00a0%" if locale == "nb" else "%")


_SIGNS = {"USD": "$", "EUR": "\u20ac", "GBP": "\u00a3"}
#: What one of the numbers stands for, and the decimals it has where nobody has chosen.
_PATTERN = re.compile(r"([#0][#0,]*)(?:\.([#0]*))?(,*)")


def is_pattern(style: Any) -> bool:
    """Whether a number format is a pattern somebody has written, such as ``#,##0.0``."""
    return isinstance(style, str) and bool(re.search(r"[#0]", style))


def units_note(cfg: dict, title: Any, locale: str) -> str | None:
    """What a title has to add where the numbers are written in thousands and it does not say so itself."""
    units = UNITS.get(str(cfg.get("displayUnits") or ""))
    style = cfg.get("numberFormat") or cfg.get("kpiValueFormat")
    if not units or style == "percent" or is_pattern(style) or re.search(units["said"], str(title or ""), re.IGNORECASE):
        return None
    return units["nb" if locale == "nb" else "en"]


def write_pattern(v: float, pattern: str, locale: str) -> str:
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
        return in_groups(v, 3, locale, 0)
    whole, places = found[1], found[2] or ""
    trailing = found[3] + ("" if places else whole[len(whole.rstrip(",")):])
    n = v * (100 if "%" in bare else 1) / 1000 ** len(trailing)
    text = in_groups(abs(n) if v < 0 and below else n, len(places), locale, places.count("0"))
    if "," not in whole.rstrip(","):
        text = text.replace("\u00a0" if locale == "nb" else ",", "")
    first = re.search(r"\d+", text)
    if first and len(first[0]) < whole.count("0") and first[0] == re.sub(r"[^\d].*", "", text.lstrip("-\u2212")):
        text = text.replace(first[0], first[0].zfill(whole.count("0")), 1)
    said = bare[:found.start()] + text + bare[found.end():]
    return re.sub("\x01(.)", lambda m: texts[ord(m[1]) - 0xE000], said)


def divided_by(pattern: str) -> float:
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
        return write_pattern(n, str(style), locale)
    if units in UNITS and style != "percent":
        size, usual = UNITS[str(units)]["size"], UNITS[str(units)]["digits"]
        return format_number(n / size, style if style == "currency" else "plain", usual if number_in(decimals) is None else decimals, currency, locale)
    asked = number_in(decimals)
    digits = None if asked is None else max(0, min(20, int(asked)))
    if style == "percent":
        text = in_groups(n * 100, 1, locale, 0) if digits is None else in_groups(n * 100, digits, locale)
        return text + ("\u00a0%" if locale == "nb" else "%")
    code = str(currency or "").upper()
    if style == "currency" and not code:
        return in_groups(n, digits if digits is not None else 0 if abs(n) >= 1000 else 2, locale)
    if style == "currency" and re.fullmatch(r"[A-Z]{3}", code):
        text = in_groups(n, digits if digits is not None else 0 if abs(n) >= 1000 else 2, locale)
        if locale == "nb":
            return text + "\u00a0" + {"NOK": "kr", "USD": "USD"}.get(code, _SIGNS.get(code, code))
        sign, text = ("-", text[1:]) if text.startswith("-") else ("", text)
        return sign + (_SIGNS.get(code) or code + "\u00a0") + text
    if style in ("plain", "currency"):
        return in_groups(n, 3, locale, 0) if digits is None else in_groups(n, digits, locale)
    if digits is None and _small(n, 0.005):
        return value_text(n, locale)
    if abs(n) < 1000 and style != "compact":
        return in_groups(n, 2, locale, 0) if digits is None else in_groups(n, digits, locale)
    return compact(n, locale, digits, 1)


_MET = {">": operator.gt, "<": operator.lt, ">=": operator.ge, "<=": operator.le, "=": operator.eq}
COLOR = re.compile(r"#[0-9a-fA-F]{6}")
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
    return color if COLOR.fullmatch(color) else None


def cell_colors(rules: Any, value: Any, names: tuple[str, ...]) -> tuple[str | None, str] | None:
    """The colour behind a number in a table and the number's own, as :file:`frontend/src/charts/rules.ts` gives them."""
    rule = rule_met(rules, value, names)
    if rule is None:
        return None
    behind = None if "bgColor" in rule and rule["bgColor"] is None else str(rule.get("bgColor") or RULE_COLOR)
    behind, own = (c if c and COLOR.fullmatch(c) else None for c in (behind, str(rule.get("color") or "")))
    return (behind, own or (readable_on(behind) if behind else INK)) if behind or own else None


def readable_on(color: str) -> str:
    """Black or white, whichever is easier to read on ``color``."""
    r, g, b = (v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in (int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)))
    return "#000000" if 0.2126 * r + 0.7152 * g + 0.0722 * b > 0.179 else "#ffffff"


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


def text_of(value: Any, locale: str) -> str:
    """What a value is called where it is a name. A yes or a no has a word, as ``textOf`` in charts/columns.ts."""
    return word(locale, "yes" if value else "no") if isinstance(value, bool) else str(value)


def readable(name: str) -> str:
    """Readable words for a column name: ``amount_ex_vat`` is "Amount ex vat"."""
    text = re.sub(r"[_\s]+", " ", re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", name)).strip()
    return text[:1].upper() + text[1:]
