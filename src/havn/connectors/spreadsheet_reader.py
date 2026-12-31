"""Reads a spreadsheet as a person made it: .csv as Excel writes it, and .xlsx.

Standard library only. The three questions about a file are answered here:
which row holds the headers, what each column is (text, number or date), and
what each value is as that type. A generated ingest script calls
:func:`read_rows` with the answers written down, so a later load reads the
file the way it was confirmed.
"""

from __future__ import annotations

import csv
import io
import json
import re
import unicodedata
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Callable, Collection
from xml.parsers import expat

MAX_BYTES = 20 * 1024 * 1024
MAX_ROWS = 200_000
MAX_COLUMNS = 200
MAX_CELL = 32_767
#: An .xlsx is a zip: how many parts it may have, and how much they may unpack to.
MAX_PARTS = 2_000
MAX_UNPACKED = 300 * 1024 * 1024
KINDS = ("text", "number", "date", "skip")


class SheetError(ValueError):
    """The file cannot be read. ``reason`` is a stable word, the message is for a log."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason


@dataclass
class Sheet:
    """The cells of one sheet. A cell is text, Decimal, date or datetime, or None when it is empty."""

    rows: list[list[Any]]
    #: The row number of each of ``rows`` in the file, counted from 1. Empty rows are left out.
    numbers: list[int]
    #: Every sheet of the file; empty for a .csv.
    sheets: list[str] = field(default_factory=list)
    sheet: str | None = None
    #: Which mark a number without other evidence has before its decimals.
    decimal: str = ","
    #: How many lines of totals were left out when sheets were put together.
    totals: int = 0
    #: The rows that got a value from a merged cell above them.
    merged: int = 0
    #: How many merged cells hold a number, which stays on their first row: on each of them it would be added up again.
    merged_numbers: int = 0
    #: Which sheet and row each of ``rows`` came from, when sheets were put together.
    places: list[tuple[str | None, int]] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Files
# ---------------------------------------------------------------------------


def read_sheet(path: str | Path, sheet: str | None = None) -> Sheet:
    path = Path(path)
    if path.stat().st_size > MAX_BYTES:
        raise SheetError("too_big", f"the file is larger than {MAX_BYTES // 1024 // 1024} MB")
    data = path.read_bytes()
    if data[:4] == b"PK\x03\x04":
        return _read_xlsx(data, sheet)
    if data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        raise SheetError("old_excel", "an .xls file, or an Excel file with a password")
    return _read_csv(data)


def read_sheets(path: str | Path) -> list[Sheet]:
    """Every sheet of the file that has something in it."""
    path = Path(path)
    if path.stat().st_size > MAX_BYTES:
        raise SheetError("too_big", f"the file is larger than {MAX_BYTES // 1024 // 1024} MB")
    data = path.read_bytes()
    if data[:4] != b"PK\x03\x04":
        return [read_sheet(path)]
    names, cells = _open_xlsx(data)
    found = []
    for name in names:
        rows, numbers, merged, held = cells(name)
        if rows:
            found.append(Sheet(rows, numbers, sheets=names, sheet=name, merged=merged, merged_numbers=held))
    if not found:
        raise SheetError("empty", "the sheet is empty")
    return found


def sheet_names(data: bytes) -> list[str]:
    """The visible sheets of an .xlsx file, in their order."""
    if len(data) > MAX_BYTES:
        raise SheetError("too_big", f"the file is larger than {MAX_BYTES // 1024 // 1024} MB")
    return _open_xlsx(data)[0]


def joined(sheets: list[Sheet], headers: list[int]) -> Sheet:
    """Sheets with the same headers as one: a header row and the rows of each, without their lines of totals."""
    head = next(r for n, r in zip(sheets[0].numbers, sheets[0].rows) if n == headers[0])
    rows, totals, places = [head], 0, [(sheets[0].sheet, headers[0])]
    for sheet, header in zip(sheets, headers):
        found, left = body(sheet, header)
        rows += found
        places += [(sheet.sheet, n) for n in sheet.numbers if n > header][:len(found)]
        totals += left
    return Sheet(rows, list(range(1, len(rows) + 1)), sheets=sheets[0].sheets, sheet=sheets[0].sheet, decimal=sheets[0].decimal,
                 totals=totals, merged=sum(s.merged for s in sheets), merged_numbers=sum(s.merged_numbers for s in sheets), places=places)


def _decode(data: bytes) -> str:
    if data[:3] == b"\xef\xbb\xbf":
        return data.decode("utf-8-sig", errors="replace")
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", errors="replace")
    if b"\x00" in data[:4096]:
        raise SheetError("not_a_table", "not a text file")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def _read_csv(data: bytes) -> Sheet:
    text = _decode(data)
    if not text.strip():
        raise SheetError("empty", "the file is empty")
    if re.match(r"\s*<(!doctype|html|table|\?xml)\b", text[:200], re.IGNORECASE):
        raise SheetError("not_a_table", "a web page or XML, not a spreadsheet")
    first = re.match(r"\ufeff?sep=(.)\r?\n", text)  # Excel's own way to name the delimiter
    if first:
        text, delimiter = text[first.end():], first.group(1)
    else:
        delimiter = _delimiter(text)
    rows, numbers = [], []
    # The module's own limit is lower than a cell of Excel can be long.
    csv.field_size_limit(max(csv.field_size_limit(), 4 * MAX_CELL))
    try:
        for n, raw in enumerate(csv.reader(io.StringIO(text, newline=""), delimiter=delimiter), start=1):
            _keep(rows, numbers, n, [_text(v) for v in raw])
    except csv.Error as e:
        raise SheetError("not_a_table", f"not a table: {e}") from None
    if not rows:
        raise SheetError("empty", "the file is empty")
    return Sheet(rows, numbers, decimal="." if delimiter == "," else ",")


def _text(value: str) -> str | None:
    value = value.replace("\r\n", "\n").strip().strip("\u00a0").strip()
    return value or None


def _keep(rows: list, numbers: list, n: int, row: list) -> None:
    while row and row[-1] is None:
        row.pop()
    if not row:
        return
    if len(rows) >= MAX_ROWS:
        raise SheetError("too_many_rows", f"more than {MAX_ROWS} rows")
    if len(row) > MAX_COLUMNS:
        raise SheetError("too_many_columns", f"more than {MAX_COLUMNS} columns")
    if any(isinstance(v, str) and len(v) > MAX_CELL for v in row):
        raise SheetError("not_a_table", "a cell is longer than Excel allows")
    rows.append(row)
    numbers.append(n)


def _delimiter(text: str) -> str:
    """The one that gives most rows the same number of columns, more than one."""
    # Cut at a line end, so the last row of the sample is a whole one.
    sample = text if len(text) < 100_000 else text[:text.rfind("\n", 0, 100_000) + 1] or text[:100_000]
    best, best_score = ";", (0.0, 0)
    for delimiter in (";", "\t", ",", "|"):
        widths: Counter = Counter()
        try:
            for i, row in enumerate(csv.reader(io.StringIO(sample, newline=""), delimiter=delimiter)):
                if any(v.strip() for v in row):
                    widths[len(row)] += 1
                if i >= 200:
                    break
        except csv.Error:
            continue
        wide = {w: n for w, n in widths.items() if w > 1}
        if not wide:
            continue
        width, count = max(wide.items(), key=lambda x: (x[1], x[0]))
        score = (round(count / sum(widths.values()), 1), width)
        if score[0] >= 0.5 and score > best_score:
            best, best_score = delimiter, score
    return best


# ---------------------------------------------------------------------------
# .xlsx: a zip of XML parts
# ---------------------------------------------------------------------------


class _Parts:
    """The parts of the zip, read once each, with a limit on what they unpack to in all.

    The sizes a zip states about itself are not believed: bytes are counted as
    they come out. Parts are parsed with expat, which opens nothing by itself,
    and a document type declaration, where entities would be defined, is refused.
    """

    def __init__(self, data: bytes) -> None:
        try:
            self.zip = zipfile.ZipFile(io.BytesIO(data))
        except (zipfile.BadZipFile, OSError, ValueError) as e:
            raise SheetError("not_a_table", f"a damaged file: {e}") from None
        self.names = set(self.zip.namelist())
        if len(self.zip.infolist()) > MAX_PARTS:
            raise SheetError("too_big", "the file has too many parts")
        self.left = MAX_UNPACKED

    def parse(self, name: str, start=None, end=None, text=None) -> None:
        if name not in self.names:
            raise SheetError("not_a_table", f"the file has no {name}")
        parser = expat.ParserCreate()
        parser.buffer_text = True

        def refuse(*args) -> None:
            raise SheetError("not_a_table", "the file declares a document type")

        parser.StartDoctypeDeclHandler = refuse
        if start:
            parser.StartElementHandler = lambda tag, attrs: start(tag.rpartition(":")[2], attrs)
        if end:
            parser.EndElementHandler = lambda tag: end(tag.rpartition(":")[2])
        if text:
            parser.CharacterDataHandler = text
        try:
            with self.zip.open(name) as f:
                while chunk := f.read(256 * 1024):
                    self.left -= len(chunk)
                    if self.left < 0:
                        raise SheetError("too_big", "the file unpacks to too much")
                    parser.Parse(chunk, False)
                parser.Parse(b"", True)
        except (expat.ExpatError, zipfile.BadZipFile, EOFError, OSError, RuntimeError, NotImplementedError) as e:
            raise SheetError("not_a_table", f"a damaged file: {e}") from None


def _attr(attrs: dict, name: str) -> str | None:
    """An attribute by its name without a prefix (``r:id`` is ``id``)."""
    return next((v for k, v in attrs.items() if k.rpartition(":")[2] == name), None)


def _read_xlsx(data: bytes, wanted: str | None) -> Sheet:
    names, cells = _open_xlsx(data)
    if wanted is not None and wanted not in names:
        raise SheetError("no_such_sheet", "the file has no sheet with that name")
    for name in names if wanted is None else [wanted]:
        rows, numbers, merged, held = cells(name)
        if rows:
            return Sheet(rows, numbers, sheets=names, sheet=name, merged=merged, merged_numbers=held)
    raise SheetError("empty", "the sheet is empty")


def _open_xlsx(data: bytes) -> tuple[list[str], Callable[[str], tuple[list, list[int], int, int]]]:
    """The names of the visible sheets, and what reads the cells of one of them."""
    parts = _Parts(data)
    if "xl/workbook.xml" not in parts.names:
        raise SheetError("not_a_table", "a zip file that is not an .xlsx file")
    found: list[tuple[str, str]] = []
    book = {"1904": False}

    def workbook(tag: str, attrs: dict) -> None:
        if tag == "sheet" and attrs.get("state", "visible") == "visible":
            ref = next((v for k, v in attrs.items() if ":" in k and k.endswith(":id")), None)
            found.append((attrs.get("name") or "", ref or ""))
        elif tag == "workbookPr":
            book["1904"] = attrs.get("date1904") in ("1", "true")

    parts.parse("xl/workbook.xml", workbook)
    targets: dict[str, str] = {}

    def relation(tag: str, attrs: dict) -> None:
        if tag == "Relationship" and attrs.get("TargetMode") != "External":
            target = attrs.get("Target") or ""
            targets[attrs.get("Id") or ""] = target.lstrip("/") if target.startswith("/") else "xl/" + target

    parts.parse("xl/_rels/workbook.xml.rels", relation)
    # A sheet that is only a chart has no cells.
    pages = [(name, targets[ref]) for name, ref in found if "worksheets/" in targets.get(ref, "")]
    if not pages:
        raise SheetError("empty", "the file has no sheets")
    strings = _shared_strings(parts)
    formats = _formats(parts)
    epoch = datetime(1904, 1, 1) if book["1904"] else datetime(1899, 12, 30)
    return [n for n, _ in pages], lambda name: _cells(parts, dict(pages)[name], strings, formats, epoch)


def _shared_strings(parts: _Parts) -> list[str]:
    if "xl/sharedStrings.xml" not in parts.names:
        return []
    out: list[str] = []
    now: dict = {"buf": [], "on": False, "ruby": False}

    def start(tag: str, attrs: dict) -> None:
        if tag == "si":
            now["buf"] = []
        elif tag == "rPh":  # how the text is read aloud
            now["ruby"] = True
        elif tag == "t":
            now["on"] = not now["ruby"]

    def end(tag: str) -> None:
        if tag == "si":
            out.append("".join(now["buf"]))
        elif tag == "rPh":
            now["ruby"] = False
        elif tag == "t":
            now["on"] = False

    parts.parse("xl/sharedStrings.xml", start, end, lambda s: now["buf"].append(s) if now["on"] else None)
    return out


#: Excel's built-in number formats that show a date or a time.
_DATE_FORMATS = {*range(14, 23), *range(27, 37), *range(45, 48), *range(50, 59)}
_TIME_FORMATS = {18, 19, 20, 21, 45, 46, 47}


def _formats(parts: _Parts) -> list[str]:
    """What each cell style shows: ``number``, ``date``, ``time``, or ``0000`` for a number with leading zeros."""
    if "xl/styles.xml" not in parts.names:
        return []
    custom: dict[int, str] = {}
    out: list[str] = []
    inside = {"xfs": False}

    def start(tag: str, attrs: dict) -> None:
        if tag == "numFmt":
            custom[int(attrs.get("numFmtId") or 0)] = attrs.get("formatCode") or ""
        elif tag == "cellXfs":
            inside["xfs"] = True
        elif tag == "xf" and inside["xfs"]:
            out.append(_shows(int(attrs.get("numFmtId") or 0), custom))

    def end(tag: str) -> None:
        if tag == "cellXfs":
            inside["xfs"] = False

    parts.parse("xl/styles.xml", start, end)
    return out


def _shows(number: int, custom: dict[int, str]) -> str:
    if number in custom:
        code = re.sub(r'"[^"]*"|\\.|\[(?!h+\]|m+\]|s+\])[^\]]*\]|_.|\*.', "", custom[number].split(";")[0]).lower()
        if re.fullmatch(r"0{2,}", code):
            return code
        if re.search(r"[yd]", code) or ("m" in code and not re.search(r"[hs]", code)):
            return "date"
        return "time" if re.search(r"[hs]", code) else "percent" if "%" in code else "number"
    if number in (9, 10):
        return "percent"
    if number in _TIME_FORMATS:
        return "time"
    return "date" if number in _DATE_FORMATS else "number"


def _cells(parts: _Parts, target: str, strings: list[str], formats: list[str], epoch: datetime):
    rows: list[list[Any]] = []
    numbers: list[int] = []
    now: dict = {"row": 0, "col": -1, "cells": [], "type": "n", "style": 0, "buf": [], "on": False}
    merges: list[str] = []

    def start(tag: str, attrs: dict) -> None:
        if tag == "row":
            now["row"] = int(attrs.get("r") or now["row"] + 1)
            now["cells"], now["col"] = [], -1
        elif tag == "c":
            ref = re.match(r"[A-Z]+", attrs.get("r") or "")
            now["col"] = _column_index(ref.group()) if ref else now["col"] + 1
            now["type"], now["style"], now["buf"] = attrs.get("t") or "n", int(attrs.get("s") or 0), []
        elif tag in ("v", "t"):
            now["on"] = True
        elif tag == "mergeCell":
            merges.append(attrs.get("ref") or "")

    def end(tag: str) -> None:
        if tag in ("v", "t"):
            now["on"] = False
        elif tag == "c":
            shows = formats[now["style"]] if now["style"] < len(formats) else "number"
            value = _cell("".join(now["buf"]), now["type"], shows, strings, epoch)
            if value is None:
                return
            if now["col"] >= MAX_COLUMNS:
                raise SheetError("too_many_columns", f"more than {MAX_COLUMNS} columns")
            cells = now["cells"]
            cells += [None] * (now["col"] - len(cells))
            cells.append(value)
        elif tag == "row":
            _keep(rows, numbers, now["row"], now["cells"])

    parts.parse(target, start, end, lambda s: now["buf"].append(s) if now["on"] else None)
    return rows, numbers, *_unmerged(rows, numbers, merges)


def _unmerged(rows: list[list[Any]], numbers: list[int], merges: list[str]) -> tuple[int, int]:
    """Give every row under a merged cell the value it shows there. The file has it on the first row only.

    ``(rows filled, cells with a number)``. A number is left where it is, and so is a cell merged across: that is a
    title over the columns and not a value in each.
    """
    at = {n: i for i, n in enumerate(numbers)}
    filled: set[int] = set()
    held = 0
    for ref in merges:
        m = re.fullmatch(r"([A-Z]{1,3})(\d{1,7}):[A-Z]{1,3}(\d{1,7})", ref)
        if m is None or int(m[2]) not in at or int(m[3]) <= int(m[2]):
            continue
        col, first = _column_index(m[1]), at[int(m[2])]
        value = rows[first][col] if col < len(rows[first]) else None
        if value is None:
            continue
        if isinstance(value, Decimal):
            held += 1
            continue
        for i in range(first + 1, len(rows)):
            if numbers[i] > int(m[3]):
                break
            rows[i] += [None] * (col + 1 - len(rows[i]))
            if rows[i][col] is None:
                rows[i][col] = value
                filled.add(i)
    return len(filled), held


def _column_index(letters: str) -> int:
    n = 0
    for c in letters[:4]:
        n = n * 26 + ord(c) - 64
    return n - 1


def _cell(raw: str, kind: str, shows: str, strings: list[str], epoch: datetime) -> Any:
    if kind == "s":
        try:
            return _text(strings[int(raw)])
        except (ValueError, IndexError):
            return None
    if kind in ("str", "inlineStr"):
        return _text(raw)
    if kind == "b":
        return "TRUE" if raw.strip() == "1" else "FALSE"
    if kind == "d":
        return parse_date(raw) or _text(raw)
    if kind == "e" or not raw.strip():
        return None
    try:
        value = Decimal(raw.strip())
    except InvalidOperation:
        return None
    if not value.is_finite():
        return None
    if shows in ("date", "time"):
        try:
            when = epoch + timedelta(seconds=round(float(value) * 86400))
        except OverflowError:
            return None
        if shows == "time" and value < 1:
            return f"{when:%H:%M:%S}"
        return when.date() if when.time() == datetime.min.time() else when
    if shows.startswith("00"):
        return str(int(value)).zfill(len(shows)) if value == value.to_integral_value() and value >= 0 else value
    # Excel stores 0.1 + 0.2 as 0.30000000000000004 and shows 15 digits at most.
    if len(value.as_tuple().digits) > 15:
        value = Decimal(f"{value:.15g}")
    return Percent(value) if shows == "percent" else value


# ---------------------------------------------------------------------------
# Values
# ---------------------------------------------------------------------------

_SPACES = re.compile(r"[\s\u00a0\u2007\u2009\u202f]+")
_CURRENCY = re.compile(r"^(?:kr\.?|nok|sek|dkk|eur|usd|€|\$)\s*|\s*(?:kr\.?|nok|sek|dkk|eur|usd|€|\$)$", re.IGNORECASE)
_BLANK = {"-", "–", "—", "n/a", "#n/a", "#i/t", "#ref!", "#verdi!", "#value!", "#div/0!", "#navn?", "null"}
_GROUPED = {
    ",": re.compile(r"^(?:\d+|[1-9]\d{0,2}(?:([ .])\d{3})(?:\1\d{3})*)?(?:,\d+)?$", re.ASCII),
    ".": re.compile(r"^(?:\d+|[1-9]\d{0,2}(?:([ ,'])\d{3})(?:\1\d{3})*)?(?:\.\d+)?$", re.ASCII),
}
#: Hours and minutes: ``7:30``, and ``07:30:00`` as Excel stores them.
_HOURS = re.compile(r"^(\d{1,4}):([0-5]\d)(?::([0-5]\d))?$", re.ASCII)
_POWER = re.compile(r"^\d(?:[.,]\d+)?E[+-]?\d{1,3}$", re.IGNORECASE | re.ASCII)


class Percent(Decimal):
    """A cell Excel shows as ``25 %`` and stores as 0.25."""


def is_percent(value: Any) -> bool:
    written = isinstance(value, str) and value.rstrip().endswith("%") and parse_number(value) is not None
    return written or isinstance(value, Percent)


def is_blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and value.lower() in _BLANK)


def parse_number(value: Any, decimal: str = ",") -> Decimal | None:
    """A number as people and accounting systems write it: ``1 234,50``, ``kr 12,-``, ``(100)``, ``45,00-``, ``25 %``.

    Hours and minutes are hours: ``7:30`` is 7.5.
    """
    if isinstance(value, Decimal):
        return value
    if not isinstance(value, str):
        return None
    text = _CURRENCY.sub("", _SPACES.sub(" ", value).strip()).strip().replace("\u2212", "-")
    percent = text.endswith("%")
    text = text.rstrip("%").rstrip()
    negative = False
    if text.startswith("(") and text.endswith(")"):
        negative, text = True, text[1:-1].strip()
    if text.endswith(",-") or text.endswith(".-"):
        text = text[:-2]
    if text[:1] in ("-", "+"):
        negative, text = negative ^ (text[0] == "-"), text[1:].strip()
    elif text.endswith("-"):
        negative, text = True, text[:-1].strip()
    text = _CURRENCY.sub("", text).strip()
    if not text or not text[-1].isdigit():
        return None
    if _POWER.match(text):
        text = text.replace(",", ".")
    elif m := _HOURS.match(text):
        hours = Decimal(m[1]) + (Decimal(m[2]) + Decimal(m[3] or 0) / 60) / 60
        return round(-hours if negative else hours, 4).normalize() + 0
    elif _GROUPED[decimal].match(text):
        text = re.sub(r"[ .']" if decimal == "," else r"[ ,']", "", text).replace(",", ".")
    else:
        return None
    try:
        number = Decimal(text)
    except InvalidOperation:
        return None
    if percent:
        number /= 100
    return -number if negative else number


_TIME = r"(?:[ T,]+(?:kl\.? ?)?(\d{1,2})[:.](\d{2})(?:[:.](\d{2})(?:[.,]\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?"
_DMY = re.compile(r"^(\d{1,2})([./-])(\d{1,2})\2(\d{4}|\d{2})" + _TIME + r"$", re.ASCII)
#: ``1/7-26``: a day and a month as they are written by hand, and then the year.
_SLASHED = re.compile(r"^(\d{1,2})/(\d{1,2})[- ](\d{4}|\d{2})$", re.ASCII)
_YMD = re.compile(r"^(\d{4})([./-]?)(\d{2})\2(\d{2})" + _TIME + r"$", re.ASCII)
_NAMED = re.compile(r"^(?:(\d{1,2})\.?[ -]*)?([^\W\d_]{3,9})\.?[ -]?([0-9]{4}|[0-9]{2})$")
_MONTHS = {
    m: i for i, names in enumerate((
        "jan januar january", "feb februar february", "mar mars march", "apr april", "mai may", "jun juni june",
        "jul juli july", "aug august", "sep sept september", "okt oct oktober october", "nov november",
        "des dec desember december"), start=1) for m in names.split()
}


def parse_date(value: Any, order: str = "dmy") -> date | datetime | None:
    """A date, or a time on a date. ``order`` says whether 03.04.2026 is in April (``dmy``) or in March (``mdy``)."""
    if isinstance(value, (date, datetime)):
        return value
    if not isinstance(value, str):
        return None
    text = _SPACES.sub(" ", value).strip()
    m = _YMD.match(text)
    if m:
        year, month, day, clock = int(m[1]), int(m[3]), int(m[4]), m.groups()[4:]
    elif m := _DMY.match(text):
        first, second = int(m[1]), int(m[3])
        day, month = (first, second) if order == "dmy" else (second, first)
        year, clock = _year(m[4]), m.groups()[4:]
    elif m := _SLASHED.match(text):
        day, month, year, clock = int(m[1]), int(m[2]), _year(m[3]), (None, None, None)
    elif (m := _NAMED.match(text)) and m[2].lower() in _MONTHS:
        year, month, day, clock = _year(m[3]), _MONTHS[m[2].lower()], int(m[1] or 1), (None, None, None)
    else:
        return None
    try:
        if not 1900 <= year <= 2200:
            return None
        if clock[0] is None:
            return date(year, month, day)
        return datetime(year, month, day, int(clock[0]), int(clock[1]), int(clock[2] or 0))
    except ValueError:
        return None


def _year(text: str) -> int:
    year = int(text)
    return year if len(text) == 4 else year + (2000 if year < 70 else 1900)


# ---------------------------------------------------------------------------
# Headers and columns
# ---------------------------------------------------------------------------

_CODE_ENDINGS = ("nr", "nummer", "number", "kode", "code")
_CODE_IDS = tuple(f"{w}id" for w in (
    "kunde", "ordre", "vare", "produkt", "bruker", "ansatt", "prosjekt", "faktura", "avdeling",
    "customer", "order", "item", "product", "user", "employee", "project", "invoice"))
_TEXT_NAMES = {"id", "no", "sku", "ean", "gtin", "tlf", "telefon", "mobil", "phone", "zip", "kid", "iban", "ref", "referanse", "konto", "account"}
#: A column called this and nothing more has the number of one in each row. How many there are is "Prosjekter".
_THINGS = set("""prosjekt avdeling kunde ansatt butikk vare produkt leverandør bilag konsern region
    project department customer employee store shop item product supplier vendor""".split())
_HOUR_NAMES = {"timetall", "hours", "hrs", "varighet", "duration", "arbeidstid", "overtid", "overtime"}
_ACCOUNT_NAMES = ("konto", "account")


def words(header: str) -> list[str]:
    """A header's words, lower case: ``KundeNr`` and ``Kunde nr.`` are both kunde, nr."""
    parted = re.sub(r"(?<=[a-zæøå0-9])(?=[A-ZÆØÅ])", " ", str(header))
    return [w for w in re.split(r"[^0-9a-zæøå]+", parted.lower()) if w]


def _sort_of(value: Any) -> str:
    """What a cell looks like by itself: ``text``, ``number`` or ``date``."""
    if isinstance(value, str) and re.fullmatch(r"(19|20)\d\d", value):
        return "number"
    if parse_date(value) is not None:
        return "date"
    return "number" if parse_number(value) is not None or parse_number(value, ".") is not None else "text"


def _stands_out(row: list[Any], below: list[list[Any]]) -> int:
    """Above 0 when ``row`` looks like headers for the rows ``below``, under 0 when it is data like them.

    A header stands out from its column: a word over amounts. Months and years
    over amounts are headers too, as budgets have them.
    """
    if any(isinstance(v, str) and re.fullmatch(r"[^@\s]+@[^@\s]+\.\w{2,}", v) for v in row):
        return -1
    score = 0
    for at, value in enumerate(row):
        if value is None:
            continue
        sorts = Counter(_sort_of(r[at]) for r in below if at < len(r) and not is_blank(r[at]))
        usual = sorts.most_common(1)[0][0] if sorts else "text"
        if usual == "text":
            continue
        year = re.fullmatch(r"(19|20)\d\d", as_text(value)) is not None
        if _sort_of(value) == usual and not (year and usual == "number"):
            score -= 1
        else:
            score += 1
    return score


def find_header(sheet: Sheet) -> int:
    """The number of the row with the headers, or 0 when the first row is data already."""
    filled = [sum(v is not None for v in r) for r in sheet.rows[:200]]
    usual = Counter(filled[1:] or filled).most_common(1)[0][0]
    first = None
    for i, row in enumerate(sheet.rows[:30]):
        # A title or a note above the table fills one cell or two; the header fills nearly every column.
        if filled[i] < max(min(usual, 2), 0.6 * usual):
            continue
        score = _stands_out(row, sheet.rows[i + 1:i + 51])
        if score > 0:
            return sheet.numbers[i]
        if score < 0:
            return first or 0
        first = first or sheet.numbers[i]
    return first or sheet.numbers[0]


_TOTAL = re.compile(r"(sum|totalt?):?", re.IGNORECASE)


def body(sheet: Sheet, header: int) -> tuple[list[list[Any]], bool]:
    """The rows under the header, and whether a line of totals at the end was left out."""
    rows = [r for n, r in zip(sheet.numbers, sheet.rows) if n > header]
    if len(rows) > 2:
        # The whole cell: "Total Energi AS" is a customer.
        filled = [v for v in rows[-1] if v is not None]
        # Alone it is a sum that nobody has worked out yet, as in a file a program has written.
        if any(isinstance(v, str) and _TOTAL.fullmatch(v.strip()) for v in filled) and (
                any(_sort_of(v) != "text" for v in filled)
                or len(filled) == 1 < max(sum(v is not None for v in r) for r in rows[:-1])):
            return rows[:-1], True
    return rows, False


def left_out(sheet: Sheet, header: int) -> dict:
    """How many lines stand over the headers, and how many rows between the first and the last of the table are empty."""
    under = [n for n in sheet.numbers if n >= max(header, 1)]
    return {"above": sum(n < header for n in sheet.numbers), "empty": under[-1] - under[0] + 1 - len(under) if under else 0}


def place(sheet: Sheet, at: int) -> dict:
    """Where row ``at`` of the sheet is in the file."""
    name, row = sheet.places[at] if sheet.places else (None, sheet.numbers[at])
    return {"sheet": name, "row": row} if name else {"row": row}


def remarks(sheet: Sheet, header: int, column: dict) -> dict:
    """What a person who looks closely sees in a column.

    ``"unread"`` by kind: the first cells that would be lost as it. ``"ways"`` by kind: in how many ways the ones that
    are understood are written, with ``"hours"``, one that is hours and minutes and what it is read as. ``"without"``:
    the rows that have nothing where nearly all the others do. ``"spellings"``: words that differ in capitals only.
    """
    rows, _ = body(sheet, header)
    first = next((i for i, n in enumerate(sheet.numbers) if n > header), 0)
    at = column["at"]
    cells = [(i, r[at] if at < len(r) else None) for i, r in enumerate(rows, start=first)]
    filled = [(i, v) for i, v in cells if not is_blank(v)]
    values, decimal = [v for _, v in filled], _decimal_mark(rows, sheet.decimal)
    out: dict[str, Any] = {"filled": len(filled), "unread": {}, "ways": {}}
    for kind in ("number", "date"):
        style = _typed(kind, values, decimal)["style"]
        read = {i for i, v in filled if (parse_number(v, style) if kind == "number" else parse_date(v, style)) is not None}
        out["unread"][kind] = [{**place(sheet, i), "text": as_text(v)[:40]} for i, v in filled if i not in read][:5]
        known = [v for i, v in filled if i in read]
        if kind == "date":
            out["ways"][kind] = len({re.sub(r"\d+", "9", v) if isinstance(v, str) else "" for v in known})
        else:
            hours = [v for v in known if isinstance(v, str) and ":" in v]
            out["ways"][kind] = (len(hours) < len(known)) + bool(hours)
            if hours:
                out["hours"] = [hours[0], float(parse_number(hours[0], style))]
    empty = [i for i, v in cells if v is None]
    out["without"] = [place(sheet, i) for i in empty] if 0 < len(empty) <= min(0.05 * len(cells), 20) else []
    seen: dict[str, Counter] = {}
    if column["kind"] == "text":
        for v in values:
            seen.setdefault(as_text(v).lower(), Counter())[as_text(v)] += 1
    # A list of names has each once. A department or a kind comes again.
    repeated = seen and len(seen) <= 50 and len(values) >= 4 * len(seen)
    out["spellings"] = [[w for w, _ in c.most_common()] for c in seen.values() if len(c) > 1][:3] if repeated else []
    return out


def find_columns(sheet: Sheet, header: int, kinds: dict[str, str] | None = None, misfits: bool = False,
                 shares: Collection[str] = ()) -> list[dict]:
    """Every column: ``{"at", "header", "kind", "sql", "style"}``, and ``"lost"``, the values that are not of its kind.

    ``kinds`` overrides the kind found, by header, or by ``#`` and its place for a
    column without one. ``misfits`` adds how many values would be lost as each kind. ``style`` is how numbers or
    dates are written in the column. ``header`` is None for a column without one. ``"percent"`` is there for a column
    of nothing but percentages: 25 % is 25 in it, and 0.25 in the ``shares``, which were connected as that before.
    """
    kinds = kinds or {}
    rows, _ = body(sheet, header)
    heads = next((r for n, r in zip(sheet.numbers, sheet.rows) if n == header), []) if header else []
    width = max([len(heads), *(len(r) for r in rows)], default=0)
    decimal = _decimal_mark(rows, sheet.decimal)
    out, seen = [], Counter()
    for at in range(width):
        head = heads[at] if at < len(heads) else None
        values = [r[at] for r in rows if at < len(r) and not is_blank(r[at])]
        if head is None and not values:
            continue
        name = as_text(head).replace("\n", " ") if head is not None else None
        if name:
            seen[name] += 1
            if seen[name] > 1:
                name = f"{name} {seen[name]}"
        found = _kind(name or "", values, decimal)
        kind = kinds.get(name or f"#{at}") or found
        column = {"at": at, "header": name, "kind": kind, "found": found, **_typed(kind, values, decimal)}
        if kind == "number" and values and column["header"] not in shares and all(map(is_percent, values)):
            column = {**column, "percent": True}
            column.update(_typed(kind, [convert(v, column) for v in values], decimal), style=column["style"])
            # A rate is as often 12.5 as 12, whatever this file has.
            column["sql"] = "DECIMAL(18,2)" if column["sql"] == "BIGINT" else column["sql"]
        if misfits:
            column["misfits"] = {k: _typed(k, values, decimal)["lost"] for k in ("number", "date")}
        out.append(column)
    if not out:
        raise SheetError("empty", "the sheet has no columns")
    return out


def _decimal_mark(rows: list[list[Any]], default: str) -> str:
    """The mark most numbers of the file that leave no doubt have: ``12,5`` or ``1.234,50`` against ``12.5``."""
    seen: Counter = Counter()
    for row in rows[:2000]:
        for v in row:
            if isinstance(v, str) and len(v) < 30 and ("," in v or "." in v):
                as_comma, as_dot = parse_number(v, ",") is not None, parse_number(v, ".") is not None
                if as_comma != as_dot:
                    seen["," if as_comma else "."] += 1
    return seen.most_common(1)[0][0] if seen else default


def _styles(values: list[Any], decimal: str) -> str | None:
    """The decimal mark that reads every value as a number, the file's own first."""
    other = "." if decimal == "," else ","
    return next((d for d in (decimal, other) if all(parse_number(v, d) is not None for v in values)), None)


def _order(values: list[Any]) -> str | None:
    return next((o for o in ("dmy", "mdy") if all(parse_date(v, o) for v in values)), None)


def _kind(header: str, values: list[Any], decimal: str) -> str:
    if not values:
        return "text"
    compact = all(isinstance(v, str) and re.fullmatch(r"\d{8}", v) for v in values)
    if _order(values) and (not compact or any(w.endswith(("dato", "date")) for w in words(header))):
        return "date"
    if _styles(values, decimal) is None or _is_code(header, values):
        return "text"
    # A clock and a number of hours look the same. It is hours when the header says so, or plain numbers stand among them.
    if all(isinstance(v, str) and _HOURS.match(v) for v in values) and not any(w in _HOUR_NAMES or w.endswith("timer") for w in words(header)):
        return "text"
    return "number"


def _is_code(header: str, values: list[Any]) -> bool:
    """Digits that name something and are never added up: a phone, order, account or organisation number."""
    digits = [re.sub(r"[\s\u00a0.]", "", v) if isinstance(v, str) else as_text(v) for v in values]
    whole = all(re.fullmatch(r"\d+", d) for d in digits)
    if not whole:
        return False
    if any(len(d) > 1 and d[0] == "0" for d in digits) or any(len(d) > 15 for d in digits):
        return True
    names = words(header)
    if "antall" in names or "of" in names:  # ``Number of items`` counts
        return False
    longest = max(len(d) for d in digits)
    if longest <= 6 and any(n.startswith(_ACCOUNT_NAMES) for n in names):
        return False  # an account in the chart of accounts, a whole number in the ledger too
    if len(names) == 1 and names[0] in _THINGS or any(n in _TEXT_NAMES or n.endswith(_CODE_ENDINGS + _CODE_IDS) for n in names):
        return True
    return len(digits) > 1 and longest >= 8 and len({len(d) for d in digits}) == 1


def _typed(kind: str, values: list[Any], decimal: str) -> dict:
    """The DuckDB type that holds ``values`` as ``kind``, how they are written, and how many are something else."""
    if kind == "number":
        style = _styles(values, decimal) or max(
            (decimal, "." if decimal == "," else ","), key=lambda d: sum(parse_number(v, d) is not None for v in values))
        numbers = [n for v in values if (n := parse_number(v, style)) is not None]
        scale = min(max((-n.normalize().as_tuple().exponent for n in numbers), default=0), 10)
        whole = max((n.adjusted() + 1 for n in numbers if n), default=1)
        # ``196 000,00`` is an amount that happens to be whole this time.
        decimals = scale > 0 or any(isinstance(v, str) and style in v for v in values)
        sql = "BIGINT" if not decimals and whole <= 18 else None
        if sql is None:
            scale = max(scale, 2)
            sql = f"DECIMAL({18 if whole + scale <= 18 else 38},{scale})" if whole + scale <= 38 else "DOUBLE"
        return {"sql": sql, "style": style, "lost": len(values) - len(numbers)}
    if kind == "date":
        order = _order(values) or max(("dmy", "mdy"), key=lambda o: sum(parse_date(v, o) is not None for v in values))
        dates = [d for v in values if (d := parse_date(v, order)) is not None]
        clock = any(isinstance(d, datetime) for d in dates)
        return {"sql": "TIMESTAMP" if clock else "DATE", "style": order, "lost": len(values) - len(dates)}
    return {"sql": "VARCHAR", "style": None, "lost": 0}


def as_text(value: Any) -> str:
    if isinstance(value, Decimal):
        text = f"{value:f}"
        return text.rstrip("0").rstrip(".") if "." in text else text
    if isinstance(value, datetime):
        return value.isoformat(sep=" ")
    return value.isoformat() if isinstance(value, date) else str(value)


def convert(value: Any, column: dict) -> Any:
    """``value`` as its column's type, or None when it is empty or something else."""
    kind = column["kind"]
    if value is None or (kind != "text" and is_blank(value)):
        return None
    if kind == "number":
        number = parse_number(value, column.get("style") or ",")
        # Excel has 0.25 in the cell, also where somebody has taken the percent sign away.
        in_hundreds = column.get("percent") and number is not None and (isinstance(value, Decimal) or is_percent(value))
        return Decimal(number * 100) if in_hundreds else number
    if kind == "date":
        found = parse_date(value, column.get("style") or "dmy")
        return found.date() if isinstance(found, datetime) and column["sql"] == "DATE" else found
    return as_text(value)


# ---------------------------------------------------------------------------
# Names and loading
# ---------------------------------------------------------------------------


def identifier(text: str | None, fallback: str = "column") -> str:
    """A plain SQL name from any text: ``Beløp eks. mva`` is ``belop_eks_mva``."""
    lowered = str(text or "").lower()
    for letter, plain in (("æ", "ae"), ("ø", "o"), ("å", "a"), ("ä", "a"), ("ö", "o"), ("ß", "ss"), ("%", " prosent ")):
        lowered = lowered.replace(letter, plain)
    plain = unicodedata.normalize("NFKD", lowered).encode("ascii", "ignore").decode()
    name = re.sub(r"[^a-z0-9]+", "_", plain).strip("_")[:50].strip("_")
    if not name:
        return fallback
    return f"c_{name}" if name[0].isdigit() else name


def read_rows(path: str | Path, sheet: str | None, header: int, columns: list[dict]) -> list[list[Any]]:
    """The file's rows as ``columns`` describes them; a column whose header has gone is refused."""
    found = read_sheet(path, sheet)
    now = {c["header"]: c["at"] for c in find_columns(found, header)}
    # ``also`` has what the column is called on the other sheets it was put together from.
    columns = [{**c, "header": next((h for h in c["also"] if h in now), c["header"])} if c.get("also") and c["header"] not in now else c
               for c in columns]
    missing = [c["header"] for c in columns if c["header"] is not None and c["header"] not in now]
    if missing:
        raise SheetError("columns_gone", f"the file no longer has the columns {', '.join(missing)}")
    at = [now[c["header"]] if c["header"] is not None else c["at"] for c in columns]
    rows, _ = body(found, header)
    return [[convert(r[i], c) if i < len(r) else None for i, c in zip(at, columns)] for r in rows]


def fill(db, table: str, columns: list[dict], rows: list[list[Any]]) -> None:
    """Insert ``rows`` into the empty ``table``, and say how many."""
    insert(db, table, columns, rows)
    print(f"Loaded {len(rows)} rows into {table}")


def insert(db, table: str, columns: list[dict], rows: list[list[Any]]) -> None:
    """A few thousand at a time."""
    picked = ", ".join(f"CAST(r->>{i} AS {c['sql']})" for i, c in enumerate(columns))
    for first in range(0, len(rows), 5000):
        chunk = json.dumps([[None if v is None else as_text(v) for v in r] for r in rows[first:first + 5000]])
        db.execute(f"INSERT INTO {table} SELECT {picked} FROM (SELECT unnest(from_json(?, '[\"JSON\"]')) AS r)", [chunk])
