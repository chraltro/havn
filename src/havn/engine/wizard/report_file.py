"""A meeting report as an Excel file: an overview, and one sheet for each part of it.

It is made from what the page shows the same reader, after names are hidden
and parts are left out, and reads nothing itself.
"""

from __future__ import annotations

import datetime as _dt
import io
import re
from typing import Any

from havn.engine.wizard.copy import t
from havn.engine.wizard.figures import say_period, say_span


def _date(value: Any) -> _dt.date:
    return _dt.date.fromisoformat(str(value)[:10])


def _of(period: dict, locale: str) -> str:
    said = say_span(_date(period["start"]), _date(period["end"]), locale)
    return said[:1].upper() + said[1:]


def file_name(shown: dict) -> str:
    """The same words as the page is called by, without the signs a file system refuses."""
    name = f"{shown['title']}, {_of(shown['period'], shown['locale']).lower()}, {shown['company']}"
    return " ".join(re.sub(r'[\\/:*?"<>|\x00-\x1f]', " ", name).split()).strip(". ")[:150] + ".xlsx"


def _table(table: dict | None, notes: list[str] | None, locale: str) -> list[list]:
    """The rows of a table with its column names first, without the columns the reader sees only as stars."""
    if not table or not table.get("rows"):
        return []
    kept = [(i, c) for i, c in enumerate(table["columns"]) if not c.get("hidden")]
    heads = [_word(c, locale) for _, c in kept]
    rows = [[_cell(row[i], c) for i, c in kept] for row in table["rows"]]
    if notes:
        heads.append(t("report.file.comment", locale))
        rows = [[*row, note or None] for row, note in zip(rows, notes)]
    return [heads, *rows] if kept else []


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
    from havn.files import write_xlsx

    locale = shown["locale"]
    period = _of(shown["period"], locale)
    head = [f"{shown['company']}. {shown['title']}, {period.lower() if locale == 'nb' else period}"]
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
            against.append((t("report.file.budget", locale), s["budget"]))
        first = [f"{n}. {s['title']}", s.get("value"), s.get("unit"), when if s.get("value") is not None else None]
        problem = s.get("problem") and t("report.file.no_figure", locale)
        for i, (name, c) in enumerate(against or [(None, {})]):
            rows.append([*(first if not i else [first[0], None, None, None]), name, c.get("value"), c.get("difference"), None if s.get("unit") == "%" else c.get("percent"),
                         (problem or s.get("comment") or None) if not i else None])
        parts = [_table(s.get("table"), s.get("notes"), locale)] if s.get("table") else []
        if s.get("tile") and s["tile"].get("result"):
            got = s["tile"]["result"]
            parts.append(_table({"columns": [{"name": c, "type": k} for c, k in zip(got["columns"], got["column_types"])], "rows": got["rows"]},
                                None, locale))
        elif s.get("numbers"):
            parts.append(_table(s["numbers"], None, locale))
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
    write_xlsx(out, sheets, above=above)
    return out.getvalue()


def _lines(text: str | None) -> list[str]:
    return [line for line in str(text or "").splitlines() if line.strip()]
