"""Rendering scheduled reports without a browser.

Every report gets an HTML body (KPI tiles plus a table of each widget's
rows, inline CSS only so mail clients render it), a plain-text alternative
and one CSV per widget. Images degrade gracefully:

* With matplotlib installed (``pip install "havn[reports]"``), chart widgets
  are drawn server-side: one PNG per chart (embedded in the email) and a
  composite PNG of the dashboard, and the PDF has a page per chart.
* Without it, the PDF is still produced by the small writer at the bottom
  of this module (text only: KPI values and tables), and PNG output is
  skipped with a note in the report.

All values from the warehouse are escaped before they reach HTML.
"""

from __future__ import annotations

import base64
import csv
import datetime as _dt
import html
import io
import logging
import math
import re
import textwrap
import unicodedata
from collections.abc import Callable
from typing import Any

from havn.engine import differences
from havn.engine.dashboards.naming import word_for
from havn.engine.dashboards.widget import config_of
from havn.engine.report_charts.draw import draw as draw_chart
from havn.engine.report_charts.draw import literal, rows_tall
from havn.engine.report_charts.rows import kpi_of, read
from havn.engine.report_charts.rules import GRID, INK, INK_SECONDARY, SERIES_COLORS, SURFACE
from havn.engine.report_charts.text import (
    SHARE,
    cell_colors,
    date_text,
    date_writer,
    day_in,
    decimals,
    grain_of,
    readable,
    text_of,
    units_note,
    value_text,
)
from havn.engine.report_charts.text import format_number as number_as
from havn.engine.rounding import places, rounded
from havn.engine.utils import number_in

logger = logging.getLogger("havn.engine.report_render")

INK_MUTED = "#6f6e6a"

HTML_TABLE_ROWS = 25
PDF_TABLE_ROWS = 40
PDF_LINE = 0.018  # of the page's height

TEXT = {
    "report": {"en": "havn report", "nb": "Rapport fra havn"},
    "generated": {"en": "Generated {at}", "nb": "Laget {at}"},
    "as_of": {"en": "data as of {at}", "nb": "tall per {at}"},
    "because": {"en": "Sent because {why}", "nb": "Sendt fordi {why}"},
    "unfiltered": {"en": "{title} (not filtered by {names})", "nb": "{title} (ikke filtrert p\u00e5 {names})"},
    "untitled": {"en": "Untitled", "nb": "Uten tittel"},
    "failed": {"en": "Could not load: {why}", "nb": "Kunne ikke hentes: {why}"},
    "no_rows": {"en": "No rows", "nb": "Ingen rader"},
    "no_chart": {"en": "Too few numbers for this chart", "nb": "For f\u00e5 tall til dette diagrammet"},
    "html_rows": {"en": "Showing {shown} of {total} rows (all rows in the CSV attachment)",
                  "nb": "Viser {shown} av {total} rader (alle radene er i CSV-vedlegget)"},
    "rows": {"en": "{shown} of {total} rows shown; see the CSV attachment", "nb": "Viser {shown} av {total} rader; resten er i CSV-vedlegget"},
    "columns": {"en": "{shown} of {total} columns shown; see the CSV attachment",
                "nb": "Viser {shown} av {total} kolonner; resten er i CSV-vedlegget"},
    "total": {"en": "Total", "nb": "Sum"},
    "total_of": {"en": "Total {name}", "nb": "Sum {name}"},
    "first_total": {"en": "Total of the first {count} rows", "nb": "Sum av de f\u00f8rste {count} radene"},
    "total_rows": {"en": "{total} rows in total", "nb": "{total} rader i alt"},
    "more_rows": {"en": "and {more} more rows", "nb": "og {more} rader til"},
    "attached": {"en": "Attachments: {count}", "nb": "Vedlegg: {count}"},
    "text_pdf": {"en": "The PDF is text-only: install havn[reports] (matplotlib) on the server for charts.",
                 "nb": "PDF-en har bare tekst: installer havn[reports] (matplotlib) p\u00e5 serveren for \u00e5 f\u00e5 diagrammer."},
    "no_png": {"en": "No PNG snapshot: install havn[reports] (matplotlib) on the server.",
               "nb": "Ikke noe PNG-bilde: installer havn[reports] (matplotlib) p\u00e5 serveren."},
    "nothing": {"en": "No PNG snapshot: nothing in this report can be drawn as a chart.",
                "nb": "Ikke noe PNG-bilde: ingenting i rapporten kan tegnes som et diagram."},
    "the_widget": {"en": "the widget", "nb": "diagrammet"},
    "gone": {"en": "the condition's widget no longer exists", "nb": "diagrammet vilk\u00e5ret gjelder, finnes ikke lenger"},
    "broken": {"en": "{title} failed: {why}", "nb": "{title} kunne ikke hentes: {why}"},
    "has_rows": {"en": "{title} returned {count} row(s)", "nb": "{title} har {count} rad(er)"},
    "has_none": {"en": "{title} returned no rows", "nb": "{title} har ingen rader"},
    "not_number": {"en": "{title} has no numeric value to compare", "nb": "{title} har ikke noe tall \u00e5 sammenligne"},
    "met": {"en": "{name} is {actual}, {how} {target}", "nb": "{name} er {actual}, {how} {target}"},
    "unmet": {"en": "{name} is {actual}, not {how} {target}", "nb": "{name} er {actual}, ikke {how} {target}"},
    "gt": {"en": "above", "nb": "over"},
    "gte": {"en": "at least", "nb": "minst"},
    "lt": {"en": "below", "nb": "under"},
    "lte": {"en": "at most", "nb": "h\u00f8yst"},
    "eq": {"en": "equal to", "nb": "lik"},
    "ne": {"en": "other than", "nb": "ulik"},
    "against": {"en": "vs {name}", "nb": "mot {name}"},
    "open": {"en": "Open the dashboard", "nb": "\u00c5pne dashbordet"},
    "sent": {"en": "Sent by havn", "nb": "Sendt av havn"},
}


def say(data: dict, name: str, /, **values: Any) -> str:
    """A text of a report in the language of its project."""
    return TEXT[name].get(language(data), TEXT[name]["en"]).format(**values)


def language(data: dict) -> str:
    return "nb" if data.get("locale") == "nb" else "en"


def charts_available(setting: str = "auto") -> bool:
    """True when server-side charts can be drawn (matplotlib importable and not switched off)."""
    if setting == "off":
        return False
    return _matplotlib_usable()


_MPL_USABLE: bool | None = None


def _matplotlib_usable() -> bool:
    """Import the pieces rendering needs; a half-installed matplotlib counts as absent."""
    global _MPL_USABLE
    if _MPL_USABLE is None:
        try:
            from matplotlib.backends import backend_pdf  # noqa: F401
            from matplotlib.figure import Figure

            # A trial render: a broken install can import and still fail on first use.
            fig = Figure(figsize=(1, 1))
            fig.add_subplot(1, 1, 1).bar([0], [1])
            fig.savefig(io.BytesIO(), format="png")
        except Exception as e:
            logger.info("Server-side charts unavailable (%s); reports use tables and text-only PDF", e)
            _MPL_USABLE = False
        else:
            _MPL_USABLE = True
    return _MPL_USABLE


# ---------------------------------------------------------------------------
# Values
# ---------------------------------------------------------------------------


def format_number(v: Any, locale: str = "en") -> str:
    """Compact display of a headline number (1.2K, 3.4M), like the dashboard KPI tile."""
    return "\u2013" if v is None else number_as(v, "auto", None, None, locale)


# What says which row it is, and not how much of something there is: 20260114 is no amount. The same names as in
# frontend/src/table/totals.ts.
_IDENTIFIER = re.compile(r"(^|[_ ])(id|ids|no|nr|num|number|code|zip|zipcode|postal|postcode|sku|isbn|ean|gtin|imei|ssn|tin|cvr"
                         r"|orgnr|cprnr|phone|tlf)$|(nr|nummer|kode|number)$", re.IGNORECASE)
_YEAR = re.compile(r"(^|[_ ])(year|yr|\u00e5r|aar)$", re.IGNORECASE)


def is_code(name: str, numbers: list[float]) -> bool:
    return bool(_IDENTIFIER.search(name) or (_YEAR.search(name) and all(n.is_integer() and 1500 <= n < 2500 for n in numbers)))


def headings(w: dict) -> list[str]:
    """What the columns of a widget are called: the names it was given, else readable words for the ones in the query."""
    from havn.engine.dashboards.look import given_names

    given = {**((w.get("tile") or {}).get("labels") or {}), **given_names(w.get("config"))}
    return [str(given.get(c) or readable(str(c))) for c in w.get("columns") or []]


def _asked(w: dict, name: str) -> dict:
    """How somebody has asked for one column of a table to be written."""
    formats = config_of(w).get("columnFormats") if w.get("widget_type") == "table" else None
    found = formats.get(name) if isinstance(formats, dict) else None
    return found if isinstance(found, dict) else {}


def _asked_way(w: dict, name: str, locale: str) -> Callable[[Any], str | None] | None:
    """The cells of a column as somebody has asked for them, with None for one the format has nothing to say about."""
    asked = _asked(w, name)
    if on := date_writer(asked.get("date")):
        return lambda v: on(day, locale) if (day := day_in(v)) else None
    style, digits, units = asked.get("format"), asked.get("decimals"), asked.get("units")
    if style in (None, "", "auto") and digits is None and not units:
        return None
    currency = config_of(w).get("currency")
    plain = "plain" if style in (None, "", "auto") else style
    return lambda v: None if number_in(v) is None else number_as(v, plain, digits, currency, locale, units)


def told_line(w: dict, locale: str) -> list[str]:
    """The headings of a table on paper, with what the numbers of a column are written in."""
    out = []
    for name, heading in zip([str(c) for c in w.get("columns") or []], headings(w)):
        asked = _asked(w, name)
        note = units_note({"numberFormat": asked.get("format"), "displayUnits": asked.get("units")}, heading, locale)
        out.append(f"{heading} ({note})" if note else heading)
    return out


_NUMBER_TYPE = re.compile(r"U?(TINY|SMALL|BIG|HUGE)?INT(EGER)?\b|DECIMAL|NUMERIC|FLOAT|DOUBLE|REAL", re.IGNORECASE)


def column_numbers(w: dict, at: int, cells: list) -> list[float | None] | None:
    """The cells of a column as numbers, or None for a column of something else.

    A DECIMAL comes as text, with all its decimals, and a text column can hold nothing but digits: the type of the
    column says which of them it is.
    """
    types = w.get("column_types") or []
    if at < len(types):
        if not _NUMBER_TYPE.match(str(types[at])):
            return None
    elif any(isinstance(v, str) for v in cells):
        return None
    numbers = [None if v is None else number_in(v) for v in cells]
    if all(n is None for n in numbers) or any(n is None and v is not None for n, v in zip(numbers, cells)):
        return None
    return numbers


def table_cells(w: dict, rows: list[list], locale: str = "en") -> tuple[list[list[str]], list[bool]]:
    """``rows`` of a widget in words, and which of its columns are numbers. The cells of a column are all written the same way."""
    names = [str(c) for c in w.get("columns") or []]
    ways = [_way_of(w, i, name, [r[i] for r in rows], locale) for i, name in enumerate(names)]
    # Codes and years stand as text does, at the left.
    found = [column_numbers(w, i, [r[i] for r in rows]) for i in range(len(names))]
    numeric = [n is not None and not is_code(names[i], [x for x in n if x is not None]) for i, n in enumerate(found)]
    nothing = config_of(w).get("nullHandling") if w.get("widget_type") == "table" else None
    # A saved answer has its names first, and one that is missing has a word in the chart above.
    named = len(names) > 1 and (w.get("tile") or {}).get("form") not in (None, "figure")
    if named:
        numeric[0] = False

    def said(v: Any, i: int) -> str:
        if v is None and not i and named:
            return word_for(None, False, locale)
        if v is None:
            return "N/A" if nothing == "na" else ways[i](0) if nothing == "zero" and numeric[i] else ""
        return ways[i](v)

    return [[said(v, i) for i, v in enumerate(r)] for r in rows], numeric


def column_sums(w: dict) -> list[float | None]:
    """What each column of a table comes to: ``totals`` where they are worked out, else what adds up. None for words,
    codes, years and percentages."""
    return summed(w)[0]


def summed(w: dict) -> tuple[list[float | None], list[dict]]:
    """:func:`column_sums`, and which rows of a difference have only one of its two numbers (:mod:`havn.engine.differences`)."""
    if w.get("totals"):
        return [None if v is None else float(v) for v in w["totals"]], w.get("without") or []
    names, cells = [str(c) for c in w.get("columns") or []], [column_numbers(w, i, [r[i] for r in w["rows"]]) for i in range(len(w.get("columns") or []))]
    amounts = [None if n is None or is_code(names[i], [v for v in n if v is not None]) else n for i,
               n in enumerate(cells)]
    sums = [float(f"{math.fsum(v for v in n if v is not None):.15g}") if n and not SHARE.search(names[i]) else None for i, n in enumerate(amounts)]
    return differences.of_table(names, headings(w), w["rows"], amounts, sums)[:2]


def table_note(w: dict, data: dict) -> str:
    """What stands under a table: which names it has of all there are, or which rows have only one of the two numbers a
    difference is of."""
    if top := (w.get("tile") or {}).get("top"):
        return top
    if w.get("widget_type") != "table" or not (config_of(w).get("showSummary") or w.get("per")) or not w.get("rows"):
        return ""
    gaps = (w.get("without") or []) if w.get("per") or w.get("totals") else summed(w)[1]
    names, called, locale = [str(c) for c in w["columns"]], headings(w), language(data)

    def cell(name: str, value: Any) -> str:
        i = names.index(name)
        return "" if value is None else _way_of(w, i, name, [r[i] for r in w["rows"]], locale)(value)

    return differences.text([g for g in gaps if {g["of"], g["has"], g["lacks"], *g["by"]} <= set(names)], locale, lambda c: called[names.index(c)], cell)


def table_totals(w: dict, data: dict) -> list[str] | None:
    """The last line of a table that adds up its columns, or None for one that does not. Codes, years and percentages add up to nothing."""
    rows, names = w.get("rows") or [], [str(c) for c in w.get("columns") or []]
    if w.get("widget_type") != "table" or not config_of(w).get("showSummary") or not rows:
        return None
    out = [_sum_text(w, i, name, total, language(data)) for i, (name, total) in enumerate(zip(names, column_sums(w)))]
    if out and not out[0]:
        out[0] = say(data, "first_total", count=len(rows)) if w.get("truncated") and not w.get("totals") else say(data, "total")
    return out


def _sum_text(w: dict, at: int, name: str, total: float | None, locale: str) -> str:
    if total is None:
        return ""
    if (way := _asked_way(w, name, locale)) and (said := way(total)):
        return said
    return value_text(total, locale, None, _digits(w, name, [number_in(r[at]) for r in w["rows"] if r[at] is not None]))


def _digits(w: dict, name: str, numbers: list[float]) -> int:
    """The decimals of a column where nobody has chosen: those of a percentage, else two or none (:mod:`havn.engine.rounding`)."""
    if all(float(n).is_integer() for n in numbers):
        return 0
    unit = next((s.get("unit") for s in (w.get("tile") or {}).get("series") or [] if s.get("name") == name), None)
    return places(numbers, unit) if unit == "%" else places(numbers, None, "ore")


def table_lines(w: dict, rows: list[list], data: dict) -> tuple[list[list[str]], list[bool], list[int | None]]:
    """The first ``rows`` of a table with the sums in it: every line in words, what columns are numbers, and which row a line is (None for a sum)."""
    locale = language(data)
    cells, numeric = table_cells(w, rows, locale)
    per = w.get("per")
    names = [str(c) for c in w.get("columns") or []]
    if not per or per["by"] not in names:
        return cells, numeric, list(range(len(cells)))
    by, sums, lines, which = names.index(per["by"]), {str(v): s for v, s in per["sums"]}, [], []
    for i, line in enumerate(cells):
        lines.append(line)
        which.append(i)
        if i + 1 < len(rows) and str(rows[i + 1][by]) == str(rows[i][by]):
            continue
        said = [_sum_text(w, j, n, v, locale) for j, (n, v) in enumerate(zip(names, sums.get(str(rows[i][by])) or []))]
        if said:
            said[by] = say(data, "total_of", name=line[by])
            lines.append(said)
            which.append(None)
    return lines, numeric, which


def _colors(w: dict, rows: list[list]) -> list[list[tuple[str | None, str] | None]]:
    """What the rules of a table colour its cells: behind the number, and the number."""
    rules = config_of(w).get("conditionalRules") if w.get("widget_type") == "table" else None
    called = headings(w)
    names = [(str(c), called[i]) for i, c in enumerate(w.get("columns") or [])]
    return [[cell_colors(rules, v, names[i]) for i, v in enumerate(r)] for r in rows]


def _way_of(w: dict, at: int, name: str, cells: list, locale: str) -> Callable[[Any], str]:
    """How the cells of one column are written: as somebody has asked for, else as they are read best."""
    usual, asked = _usual_way(w, at, name, cells, locale), _asked_way(w, name, locale)
    return (lambda v: asked(v) or usual(v)) if asked else usual


def _usual_way(w: dict, at: int, name: str, cells: list, locale: str) -> Callable[[Any], str]:
    known = [v for v in cells if v is not None]
    numbers = column_numbers(w, at, known)
    if numbers:
        if max(map(abs, numbers)) >= 2**53:
            return str
        whole = all(float(n).is_integer() for n in numbers)
        if is_code(name, numbers) or (whole and max(map(abs, numbers)) < 10000):
            return lambda v: str(int(number_in(v))) if float(number_in(v)).is_integer() else str(v)
        digits = _digits(w, name, numbers)
        return lambda v: value_text(number_in(v), locale, None, digits)
    days = [day_in(v) for v in known]
    if known and None not in days:
        grain = (w.get("tile") or {}).get("grain") if at == 0 else None
        if not grain and len(set(days)) > 2 and grain_of(days) == "month":
            grain = "month"
        if grain in ("month", "quarter", "year"):
            return lambda v: date_text(day_in(v), grain, locale)
        timed = any(d.hour or d.minute for d in days)
        return lambda v: _day(day_in(v), timed, locale)
    return lambda v: text_of(v, locale)


def _day(d: _dt.datetime, timed: bool, locale: str) -> str:
    day = f"{d.day}.{d.month}.{d.year}" if locale == "nb" else f"{d:%Y-%m-%d}"
    return f"{day} {'kl. ' if locale == 'nb' else ''}{d:%H:%M}" if timed else day


def kpi_display(widget: dict, locale: str = "en") -> dict | None:
    """Headline value of a KPI widget: {label, value, display, subtitle, comparison, delta_pct}."""
    return kpi_of(widget, locale)


def _delta(k: dict, locale: str) -> str | None:
    """How far a KPI is from what it is held against: "+4.2%"."""
    change = k.get("delta_pct")
    if change is None:
        return None
    if k.get("delta_points") is not None:
        digits = decimals([k["delta_points"]], "points")
        points = float(rounded(k["delta_points"], digits))
        return f"{'+' if points > 0 else ''}{value_text(points, locale, None, digits)} {'prosentpoeng' if locale == 'nb' else 'percentage points'}"
    return ("+" if change > 0 else "") + number_as(change / 100, "percent", None, None, locale)


def widget_csv(widget: dict) -> bytes:
    """CSV of a widget's rows (UTF-8 with BOM so spreadsheet apps detect the encoding)."""
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(widget.get("columns") or [])
    for row in widget.get("rows") or []:
        w.writerow(["" if v is None else v for v in row])
    return ("﻿" + buf.getvalue()).encode("utf-8")


def safe_filename(name: str, default: str = "widget") -> str:
    """``name`` without anything a file system or a header would read as more than text."""
    def ok(c: str) -> bool:
        return c.isalnum() or c in "-_ " or unicodedata.category(c)[0] == "M"

    keep = "".join(c if ok(c) else "_" for c in unicodedata.normalize("NFC", name or ""))
    keep = "_".join(keep.split())[:60].strip("_")
    return keep or default


# ---------------------------------------------------------------------------
# HTML and text
# ---------------------------------------------------------------------------

_e = html.escape


def _fmt_time(value: str | None, locale: str = "en") -> str:
    if not value:
        return "ukjent tid" if locale == "nb" else "unknown"
    try:
        at = _dt.datetime.fromisoformat(value)
    except ValueError:
        return value
    return _day(at, True, locale)


def made_line(data: dict, between: str = " \u00b7 ") -> str:
    """What its filters are set to, when a report was made, and how new its data are."""
    fresh = (data.get("freshness") or {}).get("as_of")
    said = [say(data, "generated", at=_fmt_time(data.get("generated_at"), language(data)))]
    return between.join([*(data.get("chosen") or []), *said, *([say(data, "as_of", at=_fmt_time(fresh, language(data)))] if fresh else [])])


def render_html(data: dict, image_cids: dict[str, str] | None = None) -> str:
    """The email body: header, KPI tiles, then each widget (chart image or table)."""
    image_cids = image_cids or {}
    out: list[str] = []
    out.append(
        '<!doctype html><html><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1"></head>'
        f'<body style="margin:0;padding:0;background:#f3f2ef;color:{INK};'
        "font-family:-apple-system,'Segoe UI',Helvetica,Arial,sans-serif\">"
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        'style="background:#f3f2ef"><tr><td align="center" style="padding:24px 12px">'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        f'style="max-width:680px;background:{SURFACE};border:1px solid {GRID};border-radius:8px">'
    )
    # Header
    out.append('<tr><td style="padding:24px 24px 8px">')
    if "logo" in image_cids:
        out.append(f'<img src="cid:{image_cids["logo"]}" alt="" style="max-width:180px;max-height:48px;height:auto;display:block;margin:0 0 12px">')
    out.append(f'<div style="font-size:12px;letter-spacing:.06em;text-transform:uppercase;color:{INK_MUTED}">{_e(say(data, "report"))}</div>')
    out.append(f'<div style="font-size:22px;font-weight:600;margin-top:4px">{_e(data.get("title") or "")}</div>')
    if data.get("dashboard_name") and data.get("dashboard_name") != data.get("title"):
        out.append(f'<div style="font-size:14px;color:{INK_SECONDARY};margin-top:2px">{_e(data["dashboard_name"])}</div>')
    if data.get("message"):
        out.append(f'<p style="font-size:14px;line-height:1.5;margin:12px 0 0">{_e(data["message"])}</p>')
    out.append(f'<div style="font-size:12px;color:{INK_MUTED};margin-top:10px">{_e(made_line(data))}</div>')
    cond = data.get("condition")
    if cond and cond.get("description"):
        out.append(
            f'<div style="font-size:13px;margin-top:12px;padding:8px 12px;border-left:3px solid {SERIES_COLORS[1]};'
            f'background:#fbf1ec">{_e(say(data, "because", why=cond["description"]))}</div>'
        )
    out.append("</td></tr>")

    # KPI tiles
    kpis = [w["kpi"] for w in data.get("widgets", []) if w.get("kpi")]
    if kpis:
        out.append('<tr><td style="padding:8px 18px">')
        out.append('<table role="presentation" width="100%" cellpadding="0" cellspacing="6"><tr>')
        for i, k in enumerate(kpis):
            if i and i % 3 == 0:
                out.append("</tr><tr>")
            delta = ""
            if k.get("delta_pct") is not None:
                arrow = "\u25b2 " if k["delta_pct"] > 0 else "\u25bc " if k["delta_pct"] < 0 else ""
                against = say(data, "against", name=k.get("comparison_column") or "")
                delta = (
                    f'<div style="font-size:12px;color:{INK_SECONDARY};margin-top:2px">'
                    f"{arrow}{_e(_delta(k, language(data)) or '')} {_e(against)}</div>"
                )
            if k.get("subtitle"):
                delta += f'<div style="font-size:12px;color:{INK_SECONDARY};margin-top:2px">{_e(str(k["subtitle"]))}</div>'
            own = f";color:{k['color']}" if k.get("color") else ""
            out.append(
                f'<td valign="top" style="border:1px solid {GRID};border-radius:6px;padding:12px;width:33%">'
                f'<div style="font-size:12px;color:{INK_SECONDARY}">{_e(str(k["label"]))}</div>'
                f'<div style="font-size:26px;font-weight:600;margin-top:4px{own}">{_e(k["display"])}</div>'
                f"{delta}</td>"
            )
        out.append("</tr></table></td></tr>")

    # Widgets
    for w in data.get("widgets", []):
        picture = _html_picture(w, image_cids) if w.get("widget_type") == "image" else None
        if w.get("kpi") or w.get("widget_type") == "divider" or (w.get("widget_type") == "image" and not picture):
            continue
        out.append('<tr><td style="padding:16px 24px 4px">')
        if title := w.get("title") or (None if w.get("widget_type") in ("text", "image") else say(data, "untitled")):
            out.append(f'<div style="font-size:15px;font-weight:600">{_e(title)}</div>')
        if picture:
            out.append(picture)
        elif w.get("widget_type") == "text":
            text = config_of(w).get("content") or ""
            scale, align, color = note_look(w)
            look = f"text-align:{align}" + (f";color:{color}" if color else "")
            out.append(f'<div style="font-size:{round(14 * scale)}px;line-height:{1.5 if scale <= 1 else 1.3};margin:6px 0;{look}">{note_html(text)}</div>')
        elif w.get("error"):
            out.append(f'<div style="font-size:13px;color:#b42318;margin-top:6px">{_e(say(data, "failed", why=w["error"]))}</div>')
        elif w["id"] in image_cids:
            out.append(
                f'<img src="cid:{_e(image_cids[w["id"]])}" alt="{_e(w.get("title") or "chart")}" '
                'width="632" style="width:100%;max-width:632px;height:auto;margin-top:8px;display:block">'
            )
        else:
            out.append(_html_table(w, data))
        out.append("</td></tr>")

    if data.get("notes"):
        out.append(f'<tr><td style="padding:12px 24px;font-size:12px;color:{INK_MUTED}">')
        out.append("<br>".join(_e(n) for n in data["notes"]))
        out.append("</td></tr>")
    footer = []
    if data.get("link_url"):
        footer.append(
            f'<a href="{_e(data["link_url"], quote=True)}" style="color:{SERIES_COLORS[0]}">{_e(say(data, "open"))}</a>'
        )
    if data.get("attachments_note"):
        footer.append(_e(data["attachments_note"]))
    out.append(
        f'<tr><td style="padding:16px 24px 24px;font-size:12px;color:{INK_MUTED};border-top:1px solid {GRID}">'
        f'{" · ".join(footer) or _e(say(data, "sent"))}</td></tr>'
    )
    out.append("</table></td></tr></table></body></html>")
    return "".join(out)


_NOTE = re.compile(r"\*\*(.+?)\*\*|\*(\S(?:.*?\S)?)\*(?!\w)|`(.+?)`|\[(.+?)\]\((.+?)\)")
_NOTE_LINK = re.compile(r"(https?://|mailto:)", re.IGNORECASE)
_NOTE_LINE = re.compile(r"(?P<heading>#{1,3})\s+(?P<title>.*)|\s*(?P<bullet>[-*])\s+(?P<item>.*)|\s*(?P<number>\d+)[.)]\s+(?P<numbered>.*)")


#: How large a note is written against the usual text, as in the frontend's Note.tsx.
_NOTE_SIZES = {"small": 0.85, "large": 1.45, "huge": 2.3}


def note_look(w: dict) -> tuple[float, str, str | None]:
    """How large a text widget is written, where on the line, and in which color of its own."""
    config = config_of(w)
    align, color = config.get("noteAlign"), config.get("noteColor")
    return (_NOTE_SIZES.get(str(config.get("noteSize")), 1), align if align in ("center", "right") else "left",
            color if isinstance(color, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", color) else None)


def note_html(text: str) -> str:
    """A note for a mail: the headings, lists, links, bold and code it has on the dashboard."""

    def part(m: re.Match) -> str:
        bold, stressed, code, label, url = (_e(g or "", quote=True) for g in m.groups())
        if bold:
            return f"<b>{bold}</b>"
        if label:
            return f'<a href="{url}" style="color:{SERIES_COLORS[0]}">{label}</a>' if _NOTE_LINK.match(url) else label
        return f"<code>{code}</code>" if code else stressed

    def inline(line: str) -> str:
        out, at = [], 0
        for m in _NOTE.finditer(line):
            out += [_e(line[at:m.start()]), part(m)]
            at = m.end()
        return "".join([*out, _e(line[at:])])

    out: list[str] = []
    for line in text.split("\n"):
        m = _NOTE_LINE.fullmatch(line)
        if m and m["heading"]:
            out.append(f'<div style="font-size:{ {1: 18, 2: 16, 3: 14}[len(m["heading"])]}px;font-weight:600;margin:8px 0 2px">{inline(m["title"])}</div>')
        elif m:
            mark, said = ("\u2022", m["item"]) if m["bullet"] else (f"{m['number']}.", m["numbered"])
            out.append(f'<div style="margin:2px 0 2px 8px">{mark} {inline(said)}</div>')
        elif line.strip():
            out.append(f'<div style="margin:6px 0">{inline(line)}</div>')
    return "".join(out)


def note_text(text: str) -> str:
    """The same note in words alone, for what has no bold and no links."""

    def part(m: re.Match) -> str:
        bold, stressed, code, label, url = m.groups()
        return bold or stressed or code or (f"{label} ({url})" if _NOTE_LINK.match(url) else label)

    out = []
    for line in text.split("\n"):
        m = _NOTE_LINE.fullmatch(line)
        if m:
            line = m["title"] if m["heading"] else f"\u2022 {m['item']}" if m["bullet"] else f"{m['number']}. {m['numbered']}"
        out.append(_NOTE.sub(part, line))
    return "\n".join(out)


_DATA_URL = re.compile(r"data:image/[\w.+-]+;base64,(?P<data>[A-Za-z0-9+/=\s]+)")
_PICTURE_SIDE = 1264


def picture_of(w: dict) -> bytes | None:
    """The file someone chose for a picture widget, as a PNG or a JPEG that every mail client and the PDF can show.

    An address is not looked up from here, and a drawing (SVG) is left out: nothing here can draw it.
    """
    return _picture(str(config_of(w).get("image_url") or ""), str(w.get("id"))) if w.get("widget_type") == "image" else None


def logo_of(data: dict) -> bytes | None:
    """The company's logo, as :func:`picture_of` has a picture."""
    return _picture(str(data.get("logo") or ""), "logo")


def _picture(url: str, name: str) -> bytes | None:
    m = _DATA_URL.fullmatch(url)
    if not m:
        return None
    raw = base64.b64decode(m["data"])
    try:
        from PIL import Image
    except ImportError:
        return raw if raw[:8] == b"\x89PNG\r\n\x1a\n" or raw[:3] == b"\xff\xd8\xff" else None
    try:
        with Image.open(io.BytesIO(raw)) as given:
            clear = "A" in given.getbands() or "transparency" in given.info
            img = given.convert("RGBA" if clear else "RGB")
            img.thumbnail((_PICTURE_SIDE, _PICTURE_SIDE))
            buf = io.BytesIO()
            img.save(buf, **({"format": "PNG"} if clear else {"format": "JPEG", "quality": 88}))
            return buf.getvalue()
    except Exception:
        logger.warning("The picture %s could not be read", name)
        return None


def picture_type(raw: bytes) -> str:
    return "jpeg" if raw[:3] == b"\xff\xd8\xff" else "png"


def _html_picture(w: dict, image_cids: dict[str, str]) -> str | None:
    """A picture by its address, or by the name its file has in the mail."""
    url = str(config_of(w).get("image_url") or "")
    src = f"cid:{image_cids[w['id']]}" if w["id"] in image_cids else url if re.match(r"https?://", url, re.IGNORECASE) else None
    return src and (f'<img src="{_e(src, quote=True)}" alt="{_e(w.get("title") or "", quote=True)}" '
                    'style="max-width:100%;max-height:360px;height:auto;margin:8px 0 12px;display:block">')


def _html_table(w: dict, data: dict) -> str:
    columns, rows = told_line(w, language(data)), (w.get("rows") or [])[:HTML_TABLE_ROWS]
    if not rows:
        return f'<div style="font-size:13px;color:{INK_MUTED};margin-top:6px">{_e(say(data, "no_rows"))}</div>'
    cells, numeric, which = table_lines(w, rows, data)
    parts = [
        '<table role="presentation" cellpadding="0" cellspacing="0" width="100%" '
        'style="border-collapse:collapse;font-size:13px;margin-top:8px">',
        "<tr>",
    ]
    for i, c in enumerate(columns):
        align = "right" if numeric[i] else "left"
        parts.append(
            f'<th align="{align}" style="padding:6px 8px;border-bottom:1px solid {INK_MUTED};'
            f'color:{INK_SECONDARY};font-weight:600">{_e(str(c))}</th>'
        )
    parts.append("</tr>")
    colors = _colors(w, rows)
    for r, at in zip(cells, which):
        parts.append("<tr>")
        for i, text in enumerate(r):
            align = "right" if numeric[i] else "left"
            behind, ink = (colors[at][i] if at is not None else None) or (None, None)
            own = (f";background:{behind}" if behind else "") + (f";color:{ink};font-weight:600" if ink else ";font-weight:600" if at is None else "")
            parts.append(
                f'<td align="{align}" style="padding:5px 8px;border-bottom:1px solid {GRID}{own}">{_e(text)}</td>'
            )
        parts.append("</tr>")
    if totals := table_totals(w, data):
        parts.append("<tr>")
        for i, text in enumerate(totals):
            align = "right" if numeric[i] else "left"
            parts.append(f'<td align="{align}" style="padding:6px 8px;border-top:1px solid {INK_MUTED};font-weight:600">{_e(text)}</td>')
        parts.append("</tr>")
    parts.append("</table>")
    if said := table_note(w, data):
        parts.append(f'<div style="font-size:12px;color:{INK_MUTED};margin-top:4px">{_e(said)}</div>')
    total = w.get("row_count", len(rows))
    if total > HTML_TABLE_ROWS:
        said = say(data, "html_rows", shown=HTML_TABLE_ROWS, total=f"{total}{'+' if w.get('truncated') else ''}")
        parts.append(f'<div style="font-size:12px;color:{INK_MUTED};margin-top:4px">{_e(said)}</div>')
    return "".join(parts)


def render_text(data: dict) -> str:
    """Plain-text alternative (and Slack/CLI summary)."""
    lines = [data.get("title") or say(data, "report")]
    if data.get("message"):
        lines += ["", data["message"]]
    lines.append(made_line(data, ", "))
    cond = data.get("condition")
    if cond and cond.get("description"):
        lines.append(say(data, "because", why=cond["description"]))
    lines.append("")
    for w in data.get("widgets", []):
        if w.get("kpi"):
            k = w["kpi"]
            delta = f" ({_delta(k, language(data))})" if k.get("delta_pct") is not None else ""
            lines.append(f"{k['label']}: {k['display']}{delta}")
    for w in data.get("widgets", []):
        if w.get("kpi") or w.get("widget_type") in ("divider", "image"):
            continue
        lines.append("")
        if w.get("widget_type") == "text":
            lines += [t for t in (w.get("title"), note_text(config_of(w).get("content") or "")) if t]
            continue
        lines.append(w.get("title") or say(data, "untitled"))
        if w.get("error"):
            lines.append("  " + say(data, "failed", why=w["error"]))
            continue
        lines.append("  " + " | ".join(told_line(w, language(data))))
        lines += ["  " + " | ".join(r) for r in table_cells(w, (w.get("rows") or [])[:10], language(data))[0]]
        if totals := table_totals(w, data):
            lines.append("  " + " | ".join(totals))
        if said := table_note(w, data):
            lines.append("  " + said)
        if w.get("row_count", 0) > 10:
            lines.append("  " + say(data, "total_rows", total=w["row_count"]))
    if data.get("link_url"):
        lines += ["", data["link_url"]]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Charts (matplotlib, optional)
# ---------------------------------------------------------------------------


def is_chartable(w: dict) -> bool:
    return w.get("widget_type") == "chart" and not w.get("error") and read(w) is not None


def _figure(width_in: float, height_in: float):
    # A bare Figure renders through its own Agg canvas: no pyplot, no GUI
    # backend and no global state shared with other threads.
    from matplotlib.figure import Figure

    fig = Figure(figsize=(width_in, height_in), dpi=110, facecolor=SURFACE)
    return fig


def render_widget_png(w: dict, locale: str = "en") -> bytes | None:
    """One chart widget as a PNG, or None when it cannot be drawn."""
    if not is_chartable(w):
        return None
    try:
        fig = _figure(6.4, min(12.0, max(3.2, 0.7 + rows_tall(w) * 0.2)))
        if not draw_chart(fig, w, (0.015, 0.02, 0.97, 0.95), locale):
            return None
        return _png(fig)
    except Exception:
        logger.warning("Chart rendering failed for widget %s", w.get("id"), exc_info=True)
        return None


def _png(fig) -> bytes:
    literal(fig)
    buf = io.BytesIO()
    fig.savefig(buf, format="png", facecolor=SURFACE)
    return buf.getvalue()


def render_dashboard_png(data: dict) -> bytes | None:
    """A single image of the report: KPIs on top, four to a row, then charts two per row."""
    charts = [w for w in data.get("widgets", []) if w.get("widget_type") == "chart"]
    kpis = [w["kpi"] for w in data.get("widgets", []) if w.get("kpi")]
    if not any(map(is_chartable, charts)) and not kpis:
        return None
    locale = language(data)
    try:
        each, kpi_h, top = 3.2, 1.15, 0.9
        height = top + math.ceil(len(kpis) / 4) * kpi_h + math.ceil(len(charts) / 2) * each + 0.1
        fig = _figure(10, height)
        fig.text(0.03, 1 - 0.35 / height, _fit(data.get("title") or "", 9.4, 15), fontsize=15, fontweight="bold", color=INK, va="top")
        fig.text(0.03, 1 - 0.68 / height, made_line(data), fontsize=8, color=INK_MUTED, va="top")
        for i, k in enumerate(kpis):
            row, at = divmod(i, 4)
            x, y = 0.03 + at * 0.94 / min(4, len(kpis)), top + row * kpi_h
            wide = 9.4 / min(4, len(kpis)) - 0.15
            fig.text(x, 1 - (y + 0.2) / height, _fit(str(k["label"]), wide, 8), fontsize=8, color=INK_SECONDARY, va="top")
            size = max(9, min(18, wide * 72 / max(1, len(k["display"])) / 0.62))
            fig.text(x, 1 - (y + 0.42) / height, k["display"], fontsize=size, fontweight="bold", color=k.get("color") or INK, va="top")
            fig.text(x, 1 - (y + 0.78) / height, _fit(_under(k, data), wide, 8), fontsize=8, color=INK_SECONDARY, va="top")
        top += math.ceil(len(kpis) / 4) * kpi_h
        for idx, w in enumerate(charts):
            r, c = divmod(idx, 2)
            left, bottom = 0.03 + c * 0.485, (height - top - (r + 1) * each + 0.15) / height
            fig.text(left, bottom + (each - 0.3) / height, _fit(w.get("title") or "", 4.5, 9.5), fontsize=9.5, fontweight="bold", color=INK, va="top")
            if w.get("error"):
                said = say(data, "failed", why=w["error"])
            elif not w.get("rows"):
                said = say(data, "no_rows")
            else:
                said = "" if draw_chart(fig, w, (left, bottom, 0.455, (each - 0.6) / height), locale) else say(data, "no_chart")
            fig.text(left, bottom + (each - 0.65) / height, _fit(said, 4.5, 8.5), fontsize=8.5, color=INK_SECONDARY, va="top")
        return _png(fig)
    except Exception:
        logger.warning("Dashboard image rendering failed", exc_info=True)
        return None


def _fit(text: str, inches: float, size: float) -> str:
    """``text`` cut where that many inches end."""
    most = max(3, int(inches * 72 / size / 0.55))
    text = " ".join(text.split())
    return text if len(text) <= most else text[: most - 1].rstrip() + "\u2026"


def _under(k: dict, data: dict) -> str:
    """The small print of a KPI: what it is held against, and what was written below it."""
    change = _delta(k, language(data))
    held = f"{change} {say(data, 'against', name=k.get('comparison_column') or '')}" if change else ""
    return ", ".join(t for t in (held, str(k.get("subtitle") or "")) if t)


def render_pdf(data: dict, use_charts: bool = True) -> bytes:
    """The report as a PDF: charts via matplotlib when available, text-only otherwise."""
    if use_charts and charts_available():
        try:
            return _render_pdf_matplotlib(data)
        except Exception:
            logger.warning("matplotlib PDF failed; falling back to text PDF", exc_info=True)
    return _render_pdf_text(data)


def _render_pdf_matplotlib(data: dict) -> bytes:
    from matplotlib.backends.backend_pdf import PdfPages

    buf, locale = io.BytesIO(), language(data)
    with PdfPages(buf) as pdf:

        def add(fig) -> None:
            literal(fig)
            pdf.savefig(fig)

        # Cover: title, freshness, message, KPIs
        fig, y = _figure(8.27, 11.69), 0.94
        if raw := logo_of(data):
            y = _pdf_logo(fig, raw)
        for line in _lines(data.get("title") or say(data, "report"), 6.9, 18):
            fig.text(0.08, y, line, fontsize=18, fontweight="bold", color=INK)
            y -= 0.028
        fig.text(0.08, y, made_line(data), fontsize=9, color=INK_MUTED)
        y -= 0.035
        said = [data["message"]] if data.get("message") else []
        if (data.get("condition") or {}).get("description"):
            said.append(say(data, "because", why=data["condition"]["description"]))
        for text in said:
            for line in _lines(text, 6.9, 10):
                fig.text(0.08, y, line, fontsize=10, color=INK)
                y -= 0.018
            y -= 0.012
        for k in [w["kpi"] for w in data.get("widgets", []) if w.get("kpi")]:
            if y < 0.08:
                add(fig)
                fig, y = _figure(8.27, 11.69), 0.94
            fig.text(0.08, y, _fit(str(k["label"]), 4.2, 10), fontsize=10, color=INK_SECONDARY)
            fig.text(0.62, y, k["display"], fontsize=min(14, 2.5 * 72 / max(1, len(k["display"])) / 0.62), fontweight="bold",
                     color=k.get("color") or INK)
            if _under(k, data):
                y -= 0.016
                fig.text(0.62, y, _fit(_under(k, data), 2.5, 8), fontsize=8, color=INK_SECONDARY)
            y -= 0.04
        y -= 0.02
        for w in data.get("widgets", []):
            raw = picture_of(w)
            if w.get("kpi") or w.get("widget_type") == "divider" or (w.get("widget_type") == "image" and not raw):
                continue
            if raw:
                y, fig = _pdf_picture(add, fig, w, raw, y)
                continue
            rows = 0 if w.get("error") else min(PDF_TABLE_ROWS, len(w.get("rows") or []))
            tall = min(0.55, max(0.26, (0.7 + rows_tall(w) * 0.2) / 11.69)) if is_chartable(w) else 0
            # A widget starts where the last one ended when there is room for the whole of it, and on a new page otherwise.
            if y < 0.9 and y - 0.05 - tall - (rows + 3) * PDF_LINE < 0.05:
                add(fig)
                fig, y = _figure(8.27, 11.69), 0.95
            title = w.get("title") or ("" if w.get("widget_type") == "text" else say(data, "untitled"))
            fig.text(0.08, y, _fit(title, 6.9, 13), fontsize=13, fontweight="bold", color=INK)
            y -= 0.025 if title else 0
            if w.get("widget_type") == "text" or w.get("error"):
                error = bool(w.get("error"))
                said = say(data, "failed", why=w["error"]) if error else note_text(config_of(w).get("content") or "")
                scale, align, color = (1, "left", "#b42318") if error else note_look(w)
                for line in _lines(said, 6.9, 10 * scale)[: 20 if error else None]:
                    if y < 0.05:
                        add(fig)
                        fig, y = _figure(8.27, 11.69), 0.95
                    fig.text({"left": 0.08, "center": 0.5, "right": 0.92}[align], y, line, fontsize=10 * scale, ha=align, color=color or INK)
                    y -= PDF_LINE * max(1, scale)
            else:
                if tall and draw_chart(fig, w, (0.08, y - tall, 0.84, tall), locale):
                    y -= tall + 0.03
                y = _pdf_table(fig, w, data, y, rows)
            y -= 0.045
        add(fig)
    return buf.getvalue()


def _pdf_logo(fig, raw: bytes) -> float:
    """Draw the logo at the top of the first page, half an inch high at most, and return where the title starts."""
    from matplotlib.image import imread

    img = imread(io.BytesIO(raw), format=picture_type(raw))
    tall, wide = img.shape[:2]
    inches = min(0.5 * wide / tall, 2.0)
    height = inches * tall / wide / 11.69
    ax = fig.add_axes((0.08, 0.96 - height, inches / 8.27, height))
    ax.imshow(img, aspect="auto", interpolation="antialiased")
    ax.axis("off")
    return 0.96 - height - 0.035


def _pdf_picture(add, fig, w: dict, raw: bytes, y: float) -> tuple[float, Any]:
    """Draw a picture as wide as it is, within the page, and return where it ends and on which page."""
    from matplotlib.image import imread

    img = imread(io.BytesIO(raw), format=picture_type(raw))
    tall, wide = img.shape[:2]
    inches = min(0.84 * 8.27, wide / 160, 4.0 * wide / tall)
    height = inches * tall / wide / 11.69
    if y < 0.9 and y - (0.015 if w.get("title") else 0) - height < 0.04:
        add(fig)
        fig, y = _figure(8.27, 11.69), 0.95
    if w.get("title"):
        fig.text(0.08, y, _fit(w["title"], 6.9, 13), fontsize=13, fontweight="bold", color=INK)
        y -= 0.015
    ax = fig.add_axes((0.08, y - height, inches / 8.27, height))
    ax.imshow(img, aspect="auto", interpolation="antialiased")
    ax.axis("off")
    return y - height - 0.045, fig


def _lines(text: str, inches: float, size: float) -> list[str]:
    """``text`` in lines of that width."""
    most = max(10, int(inches * 72 / size / 0.52))
    return [line for para in text.splitlines() for line in textwrap.wrap(para, most) or [""]]


def _pdf_table(fig, w: dict, data: dict, top: float, most: int) -> float:
    """Draw up to ``most`` rows from ``top`` and down, and return where they end."""
    columns, rows, size = told_line(w, language(data)), w.get("rows") or [], 8
    if not columns or not rows:
        fig.text(0.08, top, say(data, "no_rows"), fontsize=9, color=INK_MUTED)
        return top
    total = w.get("row_count", len(rows))
    totals = table_totals(w, data)
    rows = rows[: max(1, min(most, int((top - 0.05) / PDF_LINE) - (2 if totals else 1)))]
    cells, numeric, which = table_lines(w, rows, data)
    if len(cells) > len(rows):
        # The sums take room as well.
        cells, which = cells[: len(rows)], which[: len(rows)]
    own = _colors(w, rows)
    colors = [[None] * len(columns), *(own[at] if at is not None else [None] * len(columns) for at in which)]
    if totals:
        cells.append(totals)
        colors.append([None] * len(columns))
    # Each column as wide as what it holds, and as many of them as the page has room for.
    letters = [min(34, max(len(columns[i]), *(len(r[i]) for r in cells))) + 2 for i in range(len(columns))]
    room = 0.84 * 8.27 * 72 / size / 0.55
    shown = 1
    while shown < len(columns) and sum(letters[: shown + 1]) <= room:
        shown += 1
    each = 0.84 / max(room * 0.6, sum(letters[:shown]))
    y, x = top, [0.08 + sum(letters[:i]) * each for i in range(shown)]
    for at, line in enumerate([columns, *cells]):
        for i in range(shown):
            text = line[i] if len(line[i]) <= letters[i] else line[i][: letters[i] - 1] + "\u2026"
            right = x[i] + (letters[i] - 2) * each
            behind, ink = colors[at][i] or (None, None)
            fig.text(right if numeric[i] else x[i], y, text, fontsize=size, ha="right" if numeric[i] else "left",
                     fontweight="bold" if not at or ink or at > len(which) or which[at - 1] is None else "normal",
                     color=ink or (INK if at else INK_SECONDARY),
                     bbox={"facecolor": behind, "edgecolor": "none", "pad": 1.5} if behind else None)
        y -= PDF_LINE
    seen = sum(at is not None for at in which)
    for line in _lines(table_note(w, data), 6.9, 7) if y > 0.05 and w.get("rows") else []:
        fig.text(0.08, max(y, 0.03), line, fontsize=7, color=INK_SECONDARY)
        y -= PDF_LINE
    left = [say(data, "rows", shown=seen, total=total)] if total > seen else []
    if shown < len(columns):
        left.append(say(data, "columns", shown=shown, total=len(columns)))
    if left:
        fig.text(0.08, max(y, 0.03), ". ".join(left), fontsize=7, color=INK_MUTED)
        y -= PDF_LINE
    return y


# ---------------------------------------------------------------------------
# Minimal text-only PDF writer (no dependencies)
# ---------------------------------------------------------------------------


def _pdf_escape(text: str) -> str:
    text = text.replace("\u2212", "-").encode("cp1252", errors="replace").decode("cp1252")
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _render_pdf_text(data: dict) -> bytes:
    """A plain A4 PDF of the report's text (Helvetica, cp1252), one or more pages."""
    lines: list[tuple[int, bool, str]] = []  # (size, bold, text)
    lines.append((16, True, data.get("title") or say(data, "report")))
    lines.append((9, False, made_line(data, " - ")))
    if (data.get("condition") or {}).get("description"):
        lines.append((10, False, say(data, "because", why=data["condition"]["description"])))
    lines.append((9, False, ""))
    for w in data.get("widgets", []):
        if w.get("kpi"):
            k = w["kpi"]
            lines.append((11, False, f"{k['label']}: {k['display']}"))
    for w in data.get("widgets", []):
        if w.get("kpi") or w.get("widget_type") in ("divider", "image"):
            continue
        lines.append((9, False, ""))
        if title := w.get("title") or (None if w.get("widget_type") == "text" else say(data, "untitled")):
            lines.append((12, True, title))
        if w.get("widget_type") == "text":
            lines += [(9, False, line) for line in _lines(note_text(config_of(w).get("content") or ""), 6.9, 9)]
            continue
        if w.get("error"):
            lines.append((9, False, say(data, "failed", why=w["error"])[:110]))
            continue
        cols, cells = told_line(w, language(data)), table_lines(w, (w.get("rows") or [])[:PDF_TABLE_ROWS], data)[0]
        cells += [t for t in [table_totals(w, data)] if t]
        widths = [max(len(c), *(len(r[i]) for r in cells)) if cells else len(c) for i, c in enumerate(cols)]
        widths = [min(max(wd, 4), 24) for wd in widths]

        def _row(vals):
            return "  ".join(str(v)[: widths[i]].ljust(widths[i]) for i, v in enumerate(vals))[:110]

        lines.append((8, True, _row([str(c) for c in cols])))
        lines += [(8, False, _row(r)) for r in cells]
        lines += [(8, False, line) for line in _lines(table_note(w, data), 6.9, 9) if line]
        if w.get("row_count", 0) > PDF_TABLE_ROWS:
            lines.append((8, False, say(data, "rows", shown=PDF_TABLE_ROWS, total=w["row_count"])))

    page_w, page_h, margin = 595, 842, 50
    pages: list[list[str]] = [[]]
    y = page_h - margin
    for size, bold, text in lines:
        lead = size + 4
        if y - lead < margin:
            pages.append([])
            y = page_h - margin
        y -= lead
        font = "F2" if bold else "F1"
        # Courier for tables keeps columns aligned
        if size == 8:
            font = "F4" if bold else "F3"
        pages[-1].append(f"BT /{font} {size} Tf {margin} {y} Td ({_pdf_escape(text)}) Tj ET")

    objects: list[bytes] = []

    def add(obj: str | bytes) -> int:
        objects.append(obj.encode("latin-1") if isinstance(obj, str) else obj)
        return len(objects)

    catalog = add("")  # placeholder 1
    pages_obj = add("")  # placeholder 2
    fonts = [
        add("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"),
        add("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>"),
        add("<< /Type /Font /Subtype /Type1 /BaseFont /Courier /Encoding /WinAnsiEncoding >>"),
        add("<< /Type /Font /Subtype /Type1 /BaseFont /Courier-Bold /Encoding /WinAnsiEncoding >>"),
    ]
    font_res = " ".join(f"/F{i + 1} {n} 0 R" for i, n in enumerate(fonts))
    page_ids = []
    for content in pages:
        stream = "\n".join(content).encode("cp1252", errors="replace")
        cid = add(b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream")
        page_ids.append(add(
            f"<< /Type /Page /Parent {pages_obj} 0 R /MediaBox [0 0 {page_w} {page_h}] "
            f"/Resources << /Font << {font_res} >> >> /Contents {cid} 0 R >>"
        ))
    objects[catalog - 1] = f"<< /Type /Catalog /Pages {pages_obj} 0 R >>".encode()
    objects[pages_obj - 1] = (
        f"<< /Type /Pages /Kids [{' '.join(f'{p} 0 R' for p in page_ids)}] /Count {len(page_ids)} >>"
    ).encode()

    out = io.BytesIO()
    out.write(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for i, obj in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(f"{i} 0 obj\n".encode() + obj + b"\nendobj\n")
    xref = out.tell()
    out.write(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for off in offsets:
        out.write(f"{off:010d} 00000 n \n".encode())
    out.write(f"trailer\n<< /Size {len(objects) + 1} /Root {catalog} 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return out.getvalue()
