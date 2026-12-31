"""A meeting report as an Excel file: an overview, and one sheet for each part of it.

It is made from what the page shows the same reader, after names are hidden
and parts are left out, and reads nothing itself.
"""

from __future__ import annotations

import datetime as _dt
import io
import re
from decimal import Decimal
from typing import Any

from havn.engine import differences
from havn.engine.rounding import exact
from havn.engine.wizard.copy import t
from havn.engine.wizard.meetings.report_layout import of_chart
from havn.engine.wizard.numbers.figures import say_period, say_span
from havn.files import SumAbove, write_xlsx


def _date(value: Any) -> _dt.date:
    return _dt.date.fromisoformat(str(value)[:10])


def _of(period: dict, locale: str) -> str:
    said = say_span(_date(period["start"]), _date(period["end"]), locale)
    return said[:1].upper() + said[1:]


def _called(shown: dict) -> str:
    """The title, with the period after it when it does not say it."""
    period = _of(shown["period"], shown["locale"])
    said = period.lower() if shown["locale"] == "nb" else period
    return shown["title"] if period.lower() in shown["title"].lower() else f"{shown['title']}, {said}"


def file_name(shown: dict) -> str:
    """The same words as the page is called by, without the signs a file system refuses."""
    title = shown["title"]
    said = _called(shown) if shown["locale"] == "nb" or title == _called(shown) else f"{title}, {_of(shown['period'], shown['locale']).lower()}"
    name = f"{said}, {shown['company']}"
    return " ".join(re.sub(r'[\\/:*?"<>|\x00-\x1f]', " ", name).split()).strip(". ")[:150] + ".xlsx"


def _table(table: dict | None, notes: list[str] | None, locale: str) -> list[list]:
    """The rows of a table with its column names first, without the columns the reader sees only as stars."""
    if not table or not table.get("rows"):
        return []
    kept = [(i, c) for i, c in enumerate(table["columns"]) if not c.get("hidden")]
    heads = [_word(c, locale) for _, c in kept]
    rows = [[_cell(row[i], c) for i, c in kept] for row in table["rows"]]
    sums = _sums(table, kept, rows, locale)
    stops = {s["after"]: s["name"] for s in table.get("stops") or []} if sums else {}
    held = list(rows)
    if notes:
        heads.append(t("report.file.comment", locale))
        rows = [[*row, note or None] for row, note in zip(rows, notes)]
    if stops:
        rows, sums = _with_stops(rows, held, sums, stops)
    return [heads, *rows, *sums] if kept else []


def _with_stops(
    rows: list[list], held: list[list], sums: list[list], stops: dict[int, str]
) -> tuple[list[list], list[list]]:
    """``rows`` with the sum so far after some of them, and the last sum under its own name.

    ``held`` is the rows without comments.
    """
    adds = [j for j, v in enumerate(sums[0]) if isinstance(v, SumAbove)]
    name = next((j for j in range(len(sums[0])) if j not in adds), None)
    out: list[list] = []
    at: list[int] = []

    def so_far(n: int) -> list:
        line: list = [None] * len(sums[0])
        for j in adds:
            line[j] = SumAbove(
                len(out),
                sum((exact(r[j]) for r in held[:n] if r[j] is not None), Decimal(0)),
                tuple(len(out) - i for i in at),
            )
        if name is not None:
            line[name] = stops.get(n) or sums[0][name]
        return line

    for n, row in enumerate(rows, 1):
        out.append(row)
        if n in stops and n < len(rows):
            out.append(so_far(n))
            at.append(len(out) - 1)
    return out, [so_far(len(rows)), *sums[1:]]


def _sums(table: dict, kept: list[tuple[int, dict]], rows: list[list], locale: str) -> list[list]:
    """The row the page has under the table: the columns whose numbers add up, over all of the rows."""
    if len(rows) < 2 or table.get("truncated") or not any(c.get("adds") for _, c in kept) or len(rows) < (table.get("row_count") or 0):
        return []
    totals, gaps = differences.of_payload(table)
    apart = {g["of"] for g in gaps}
    out = [SumAbove(len(rows), sum((exact(row[j]) for row in rows if row[j] is not None), Decimal(0))) if c.get("adds") and c["name"] not in apart else totals[i]
           for j, (i, c) in enumerate(kept)]
    if (free := next((j for j, x in enumerate(out) if x is None), None)) is not None:
        out[free] = t("report.file.sum", locale)
    return [out, *([[differences.said_of(table, gaps, locale)]] if gaps else [])]


def _word(column: dict, locale: str) -> str:
    name = str(column["name"])
    said = column.get("label") or {"month": t("report.file.month", locale), "quarter": t("report.file.quarter", locale),
                                   "year": t("report.file.year", locale)}.get(name.lower()) or name.replace("_", " ").strip()
    return said[:1].upper() + said[1:]


def _cell(value: Any, column: dict) -> Any:
    if isinstance(value, str) and str(column.get("type") or "").upper().startswith(("DATE", "TIMESTAMP")):
        try:
            return _date(value)
        except ValueError:
            return value
    return value


def workbook(shown: dict) -> bytes:
    locale = shown["locale"]
    head = [f"{shown['company']}. {_called(shown)}"]
    made = []
    if shown.get("prepared_at"):
        at = say_period(_date(shown["prepared_at"]), "day", locale)
        made = [t("report.file.prepared_by", locale, when=at, who=shown["author"]) if shown.get("author") else
                t("report.file.prepared", locale, when=at)]
    sheets: dict[str, tuple[list, list]] = {}
    above: dict[str, list[str]] = {}
    overview = t("report.file.overview", locale)
    heads = [t(f"report.file.{k}", locale) for k in ("part", "value", "unit", "about", "against", "was", "change", "percent", "comment")]
    rows: list[list] = []
    sheets[overview], above[overview] = (heads, rows), [*head, *made, *_lines(shown.get("summary"))]
    for n, s in enumerate(shown["sections"], start=1):
        about = s.get("period") or shown["period"]
        when = say_period(s.get("as_of"), "day", locale) if s.get("as_of") else _of(about, locale)
        against = [(_of(c["period"], locale), c) for c in s.get("changes") or []]
        if s.get("budget"):
            if s["budget"].get("deviates"):
                # The figure is the difference already: what it is the difference between stands beside it.
                against.append((s["budget"].get("label"), {"value": s["budget"]["actual"]}))
            against.append((t("report.file.budget", locale), s["budget"]))
        value = None if s.get("figure_off") else s.get("value")
        first = [f"{n}. {s['title']}", value, s.get("unit"), when if value is not None else None]
        problem = s.get("problem") and t("report.file.no_figure", locale)
        for i, (name, c) in enumerate(against or [(None, {})]):
            rows.append([*(first if not i else [first[0], None, None, None]), name, c.get("value"), c.get("difference"), None if s.get("unit") == "%" else c.get("percent"),
                         (problem or s.get("comment") or None) if not i else None])
        parts = [_table(s.get("table"), s.get("notes"), locale)] if s.get("table") else []
        if s.get("tile") and s["tile"].get("result"):
            got = s["tile"]["result"]
            whole = {"columns": [{"name": c, "type": k} for c, k in zip(got["columns"], got["column_types"])], "rows": got["rows"]}
            # The report shows the first lines of a long table, and has the rest at its end.
            parts.append(_table(s.get("numbers") if got.get("row_count", 0) > len(got["rows"]) and s.get("numbers") else whole, None, locale))
        elif s.get("chart") or s.get("picture"):
            # A file has them whether or not the paper has them at its end.
            parts.append(_table(s.get("numbers") or of_chart(s, locale), None, locale))
        parts = [p for p in parts if p]
        if not parts:
            continue
        name = f"{n}. {s['title']}"
        lines: list[list] = parts[0][1:]
        for more in parts[1:]:
            lines += [[], *more]
        sheets[name] = (parts[0][0], lines)
        above[name] = [*head, f"{n}. {s['title']}", *_lines(s.get("about")), *_lines(s.get("caveat")), *_lines(s.get("comment"))]
    if (shown.get("appendix") or {}).get("checks"):
        checks = [[f"{n}. {s['title']}", c["label"], t(f"report.file.check_{c['status']}", locale), c.get("detail")]
                  for n, s in enumerate(shown["sections"], start=1) for c in s.get("checks") or []]
        if checks:
            name = t("report.file.checks", locale)
            sheets[name] = ([t("report.file.part", locale), t("report.file.check", locale), t("report.file.result", locale), ""], checks)
            above[name] = head
    out = io.BytesIO()
    write_xlsx(out, sheets, above=above, filters=True)
    return out.getvalue()


def _lines(text: str | None) -> list[str]:
    return [line for line in str(text or "").splitlines() if line.strip()]
