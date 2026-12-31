"""Files an export script writes: a CSV that Excel opens, an .xlsx, and a PDF with a table.

Standard library only, so a script can use it wherever havn runs::

    from havn.files import write_csv, write_pdf, write_xlsx

    rows = db.execute("SELECT customer, revenue FROM gold.revenue").fetchall()
    write_xlsx(out / "revenue.xlsx", ["Customer", "Revenue"], rows)
    write_pdf(out / "revenue.pdf", "Revenue per customer", ["Customer", "Revenue"], rows)

Each takes the column names and the rows as a query gives them, and returns the
number of rows written.
"""

from __future__ import annotations

import csv
import re
import textwrap
import zipfile
from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal
from pathlib import Path
from typing import IO, Any, Iterable, Mapping, Sequence
from xml.sax.saxutils import escape

__all__ = ["write_csv", "write_pdf", "write_xlsx"]

Rows = Iterable[Sequence[Any]]

#: What XML 1.0 cannot hold, and so what a cell cannot either.
_UNWRITABLE = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")
_EPOCH = datetime(1899, 12, 30)
_SHEET_NAME = re.compile(r"[\[\]:*?/\\]")
#: Columns with numbers nobody adds up: an account, a voucher, a year. They are written without spaces.
_CODES = re.compile(r"(^|[_ ])(id|nr\.?|no\.?|number|nummer|code|kode|konto|account|year|år|aar)$|(nr|nummer)$", re.IGNORECASE)
_BODY, _HEAD, _DATE, _TIME, _WHOLE, _PARTS, _LONG = 0, 1, 2, 3, 4, 5, 6
#: The widest column, and how long a line of text over the table is before it goes on in the next row.
_WIDEST, _LINE = 60, 100
#: More rows than this over the table would fill a small screen if they stayed in view.
_IN_VIEW = 8


def write_csv(path: str | Path, columns: Sequence[str], rows: Rows, *, delimiter: str = ";",
              decimal: str = ",") -> int:
    """Write ``rows`` under ``columns`` as a CSV file that Excel opens with the letters intact.

    The defaults are what Excel reads in Norway: semicolons between the values and a comma in a
    number. ``delimiter=","`` with ``decimal="."`` is the file other programs expect.
    """
    count = 0
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=delimiter)
        w.writerow([str(c) for c in columns])
        for row in rows:
            w.writerow([_plain(v, decimal) for v in row])
            count += 1
    return count


def _plain(value: Any, decimal: str) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (float, Decimal)):
        text = format(value, "f") if isinstance(value, Decimal) else repr(value)
        return text.replace(".", decimal) if decimal != "." else text
    if isinstance(value, datetime):
        return value.isoformat(sep=" ", timespec="seconds")
    return str(value)


@dataclass(frozen=True)
class SumAbove:
    """A cell that adds up the ``rows`` cells right over it, as a formula.

    ``value`` is what they add up to, for programs that do not calculate. ``but`` are the rows among them that are
    sums themselves, counted upwards from this one: 1 is the one right over it.
    """

    rows: int
    value: int | float | Decimal
    but: tuple[int, ...] = ()


def write_xlsx(path: str | Path | IO[bytes], columns: Sequence[str] | Mapping[str, tuple[Sequence[str], Rows]],
               rows: Rows | None = None, *, sheet: str = "Data",
               above: Sequence[str] | Mapping[str, Sequence[str]] | None = None, filters: bool = False) -> int:
    """Write an Excel file: the column names in bold on a row that stays in view, the rows under it.

    One sheet from ``columns`` and ``rows``, or several from ``{sheet name: (columns, rows)}``.
    Numbers, dates and times are written as such, so Excel can add them up and sort them.
    ``above`` are lines of text over the table, such as the company, the period and where the numbers are from:
    the same on every sheet, or ``{sheet name: lines}``. The first is in bold, and stands on every printed page
    with the number of the page. The column names are printed on every page too.
    ``filters`` puts a filter on the column names. A :class:`SumAbove` in a row is a sum Excel works out.
    """
    sheets = dict(columns) if isinstance(columns, Mapping) else {sheet: (columns, rows or [])}
    if not sheets:
        raise ValueError("An Excel file needs at least one sheet")
    names: list[str] = []
    over = [[part for x in (above.get(n) if isinstance(above, Mapping) else above) or [] for part in textwrap.wrap(str(x), _LINE)]
            for n in sheets]
    for wanted in sheets:
        name = _SHEET_NAME.sub(" ", str(wanted)).strip()[:31] or f"Sheet{len(names) + 1}"
        while name.lower() in (n.lower() for n in names):
            name = f"{name[:28]} {len(names) + 1}"
        names.append(name)
    count = 0
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", _content_types(len(names)))
        z.writestr("_rels/.rels", _RELS)
        z.writestr("xl/workbook.xml", _workbook(names, [len(lines) + 2 if lines else 1 for lines in over]))
        z.writestr("xl/_rels/workbook.xml.rels", _workbook_rels(len(names)))
        z.writestr("xl/styles.xml", _STYLES)
        for i, (cols, body) in enumerate(sheets.values(), start=1):
            xml, written = _sheet(cols, body, over[i - 1], filters)
            z.writestr(f"xl/worksheets/sheet{i}.xml", xml)
            count += written
    return count


def _letters(index: int) -> str:
    out = ""
    index += 1
    while index:
        index, rest = divmod(index - 1, 26)
        out = chr(65 + rest) + out
    return out


def _cell(ref: str, value: Any, head: bool = False, code: bool = False, long: bool = False) -> tuple[str, int]:
    """The XML of one cell and how wide it is as text. A ``code`` is a number nobody adds up: an account, a year.

    Text that is wider than the widest column goes over several lines when it is ``long``.
    """
    if value is None or value == "":
        return "", 0
    if head:
        text = _UNWRITABLE.sub("", str(value))
        return f'<c r="{ref}" s="{_HEAD}" t="inlineStr"><is><t xml:space="preserve">{escape(text)}</t></is></c>', len(text)
    if isinstance(value, SumAbove):
        column, row = re.fullmatch(r"([A-Z]+)(\d+)", ref).groups()
        xml, width = _cell(ref, value.value)
        breaks = [value.rows + 1, *sorted(value.but, reverse=True), 0]
        parts = [
            f"{column}{int(row) - a + 1}:{column}{int(row) - b - 1}" for a, b in zip(breaks, breaks[1:]) if a - b > 1
        ]
        return xml.replace("<v>", f"<f>SUM({','.join(parts)})</f><v>", 1), width
    if isinstance(value, bool):
        return f'<c r="{ref}" t="b"><v>{int(value)}</v></c>', 5
    if isinstance(value, int):
        return f'<c r="{ref}" s="{_BODY if code else _WHOLE}"><v>{value}</v></c>', len(str(value)) + 2
    if isinstance(value, (float, Decimal)):
        if value != value or value in (float("inf"), float("-inf")):
            return "", 0
        text = format(value, "f") if isinstance(value, Decimal) else repr(float(value))
        return f'<c r="{ref}" s="{_PARTS}"><v>{text}</v></c>', len(f"{float(value):,.2f}")
    if isinstance(value, datetime):
        moment = value.replace(tzinfo=None)
        days = (moment - _EPOCH).total_seconds() / 86400
        return f'<c r="{ref}" s="{_TIME}"><v>{days!r}</v></c>', 16
    if isinstance(value, date):
        return f'<c r="{ref}" s="{_DATE}"><v>{(datetime(value.year, value.month, value.day) - _EPOCH).days}</v></c>', 10
    if isinstance(value, time):
        value = value.isoformat(timespec="seconds")
    text = _UNWRITABLE.sub("", str(value))[:32767]
    look = f' s="{_LONG}"' if long and len(text) > _WIDEST else ""
    return f'<c r="{ref}"{look} t="inlineStr"><is><t xml:space="preserve">{escape(text)}</t></is></c>', len(text)


def _sheet(columns: Sequence[str], rows: Rows, above: Sequence[str] = (), filters: bool = False) -> tuple[str, int]:
    widths = [0] * len(columns)
    codes = [bool(_CODES.search(str(c))) for c in columns]
    lines: list[str] = []

    def line(number: int, values: Sequence[Any], head: bool = False) -> None:
        cells = []
        for i, value in enumerate(values):
            xml, width = _cell(f"{_letters(i)}{number}", value, head, i < len(codes) and codes[i], long=True)
            cells.append(xml)
            if i < len(widths):
                widths[i] = max(widths[i], width)
        lines.append(f'<row r="{number}">{"".join(cells)}</row>')

    for i, text in enumerate(above, start=1):
        lines.append(f'<row r="{i}">{_cell(f"A{i}", text, i == 1)[0]}</row>')
    # An empty row keeps the table apart from what is said about it, also when Excel sorts it.
    top = len(above) + 2 if above else 1
    line(top, list(columns), head=True)
    count = held = 0
    sums = 0
    for row in rows:
        count += 1
        # A sum and what stands under it are not among the rows that are filtered.
        is_sum = any(isinstance(v, SumAbove) for v in row)
        sums += is_sum
        if held == count - 1 and row and not is_sum:
            held = count
        line(top + count, list(row))
    cols = "".join(
        f'<col min="{i + 1}" max="{i + 1}" width="{min(max(w + 2, 8), _WIDEST)}" customWidth="1"/>' for i, w in enumerate(widths)
    )
    return (
        (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            '<sheetPr><pageSetUpPr fitToPage="1"/></sheetPr>'
            + (
                f'<sheetViews><sheetView workbookViewId="0"><pane ySplit="{top}" topLeftCell="A{top + 1}" activePane="bottomLeft" state="frozen"/>'
                "</sheetView></sheetViews>"
                if top <= _IN_VIEW
                else ""
            )
            + (f"<cols>{cols}</cols>" if cols else "")
            + f"<sheetData>{''.join(lines)}</sheetData>"
            + (
                f'<autoFilter ref="A{top}:{_letters(len(columns) - 1)}{top + held}"/>'
                if filters and columns and held > 1 and sums < 2
                else ""
            )
            # As wide as the page, and as long as it takes.
            + f'<pageSetup paperSize="9" orientation="{"landscape" if len(columns) > 5 else "portrait"}" fitToWidth="1" fitToHeight="0"/>'
            f"<headerFooter><oddFooter>{escape(_footer(above))}</oddFooter></headerFooter></worksheet>"
        ),
        count,
    )


def _footer(above: Sequence[str]) -> str:
    """What stands under every printed page: what it belongs to, and which page of how many it is."""
    said = "&L" + str(above[0]).replace("&", "&&")[:120] if above else ""
    return f"{said}&R&P / &N"


_RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
    'Target="xl/workbook.xml"/></Relationships>'
)

# Fonts: body, bold. Cell formats in the order of _BODY .. _PARTS: 14 is the reader's own short date,
# 22 its date with a time, 3 a whole number with thousands, 4 the same with two decimals.
_STYLES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
    '<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><name val="Calibri"/></font></fonts>'
    '<fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills>'
    '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
    '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
    '<cellXfs count="7">'
    '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
    '<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/>'
    '<xf numFmtId="14" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
    '<xf numFmtId="22" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
    '<xf numFmtId="3" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
    '<xf numFmtId="4" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
    '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf>'
    '</cellXfs><cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>'
)


def _content_types(sheets: int) -> str:
    parts = "".join(
        f'<Override PartName="/xl/worksheets/sheet{i}.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        for i in range(1, sheets + 1)
    )
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/styles.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
        f"{parts}</Types>"
    )


def _quoted(name: str) -> str:
    return "'" + name.replace("'", "''") + "'"


def _workbook(names: list[str], heads: list[int]) -> str:
    sheets = "".join(
        f'<sheet name="{escape(n, {chr(34): "&quot;"})}" sheetId="{i}" r:id="rId{i}"/>' for i, n in enumerate(names, start=1)
    )
    titles = "".join(
        f'<definedName name="_xlnm.Print_Titles" localSheetId="{i}">{escape(_quoted(n))}!${row}:${row}</definedName>'
        for i, (n, row) in enumerate(zip(names, heads))
    )
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f"<sheets>{sheets}</sheets><definedNames>{titles}</definedNames></workbook>"
    )


def _workbook_rels(sheets: int) -> str:
    rels = "".join(
        f'<Relationship Id="rId{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
        f'Target="worksheets/sheet{i}.xml"/>'
        for i in range(1, sheets + 1)
    )
    styles = (
        f'<Relationship Id="rId{sheets + 1}" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
    )
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{rels}{styles}</Relationships>'
    )


# ---------------------------------------------------------------------------
# PDF
# ---------------------------------------------------------------------------

#: How wide each character of Helvetica is, in thousandths of the type size, from space to "~".
_HELVETICA = (
    278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278,
    556, 556, 556, 556, 556, 556, 556, 556, 556, 556, 278, 278, 584, 584, 584, 556,
    1015, 667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833, 722, 778,
    667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469, 556,
    333, 556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556,
    556, 556, 333, 500, 278, 556, 500, 722, 500, 500, 500, 334, 260, 334, 584,
)
_HELVETICA_MORE = {"æ": 889, "ø": 611, "å": 556, "Æ": 1000, "Ø": 778, "Å": 667, "\xa0": 278, "…": 1000, "–": 556, "€": 556}
_A4 = (595.0, 842.0)
_MARGIN, _PAD, _SIZE, _LEAD = 42.0, 6.0, 9.0, 16.0


def _width(text: str, size: float, bold: bool = False) -> float:
    total = 0
    for ch in text:
        code = ord(ch)
        total += _HELVETICA[code - 32] if 32 <= code < 127 else _HELVETICA_MORE.get(ch, 667 if ch.isupper() else 556)
    return total * size / 1000 * (1.08 if bold else 1.0)


def _fit(text: str, room: float, size: float, bold: bool = False) -> str:
    """``text``, cut with an ellipsis when it is wider than ``room``."""
    if _width(text, size, bold) <= room:
        return text
    while text and _width(text + "…", size, bold) > room:
        text = text[:-1]
    return text.rstrip() + "…"


def _printed(value: Any, decimal: str) -> tuple[str, bool]:
    """A value as it is printed, and whether it is a number (set to the right)."""
    if value is None:
        return "", False
    if isinstance(value, bool):
        return ("true" if value else "false"), False
    if isinstance(value, int):
        return f"{value:,}".replace(",", "\xa0"), True
    if isinstance(value, (float, Decimal)):
        whole, _, parts = f"{value:,.2f}".partition(".")
        return whole.replace(",", "\xa0") + decimal + parts, True
    if isinstance(value, datetime):
        return value.strftime("%d.%m.%Y %H:%M" if decimal == "," else "%Y-%m-%d %H:%M"), False
    if isinstance(value, date):
        return value.strftime("%d.%m.%Y" if decimal == "," else "%Y-%m-%d"), False
    return " ".join(str(value).split()), False


def _pdf_text(text: str) -> str:
    text = text.encode("cp1252", errors="replace").decode("cp1252")
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def write_pdf(path: str | Path, title: str, columns: Sequence[str], rows: Rows, *, subtitle: str | None = None,
              decimal: str = ",", landscape: bool | None = None) -> int:
    """Write an A4 PDF with ``title`` over one table of ``rows`` under ``columns``.

    Numbers stand to the right with a space between the thousands, and the column names are
    repeated on every page with the page number at the foot. The page is turned on its side when
    the table is too wide to stand upright, or when ``landscape`` says so. A text that is still too
    wide for its column is cut with an ellipsis. ``decimal="."`` writes numbers and dates the way
    other countries do.
    """
    names = [str(c) for c in columns]
    body = [[_printed(v, decimal) for v in (list(r) + [None] * len(names))[:len(names)]] for r in rows]
    numeric = [bool(body) and all(n or not t for t, n in (r[i] for r in body)) and any(r[i][1] for r in body)
               for i in range(len(names))]
    natural = [max([_width(name, _SIZE, True)] + [_width(r[i][0], _SIZE) for r in body]) + 2 * _PAD
               for i, name in enumerate(names)]
    if landscape is None:
        landscape = sum(natural) > _A4[0] - 2 * _MARGIN
    page_w, page_h = (_A4[1], _A4[0]) if landscape else _A4
    room = page_w - 2 * _MARGIN
    widths = list(natural)
    if sum(widths) > room and widths:
        # Numbers keep their width, and the text columns share what is left.
        fixed = sum(w for w, n in zip(widths, numeric) if n)
        loose = sum(w for w, n in zip(widths, numeric) if not n)
        share = max(room - fixed, room * 0.3) / loose if loose else 1.0
        widths = [w if n and loose else max(w * share, 36.0) for w, n in zip(widths, numeric)]
        over = sum(widths) / room
        if over > 1:
            widths = [w / over for w in widths]
    starts = [_MARGIN + sum(widths[:i]) for i in range(len(widths))]

    def cell(x: float, y: float, width: float, text: str, right: bool, bold: bool = False) -> str:
        text = _fit(text, width - 2 * _PAD, _SIZE, bold)
        at = x + width - _PAD - _width(text, _SIZE, bold) if right else x + _PAD
        return f"BT /{'F2' if bold else 'F1'} {_SIZE} Tf {at:.2f} {y:.2f} Td ({_pdf_text(text)}) Tj ET"

    def head(y: float) -> list[str]:
        out = [cell(starts[i], y, widths[i], name, numeric[i], True) for i, name in enumerate(names)]
        out.append(f"0.45 G 0.8 w {_MARGIN:.2f} {y - 5:.2f} m {page_w - _MARGIN:.2f} {y - 5:.2f} l S")
        return out

    pages: list[list[str]] = []
    y = 0.0
    for n, row in enumerate(body):
        if not pages or y - _LEAD < _MARGIN + 18:
            pages.append([])
            y = page_h - _MARGIN
            if len(pages) == 1:
                y -= 16
                pages[-1].append(f"BT /F2 16 Tf {_MARGIN} {y:.2f} Td ({_pdf_text(_fit(str(title), room, 16, True))}) Tj ET")
                if subtitle:
                    y -= 16
                    pages[-1].append(f"0.35 g BT /F1 10 Tf {_MARGIN} {y:.2f} Td ({_pdf_text(_fit(str(subtitle), room, 10))}) Tj ET 0 g")
                y -= 12
            y -= _LEAD
            pages[-1] += head(y)
        y -= _LEAD
        pages[-1] += [cell(starts[i], y, widths[i], text, numeric[i]) for i, (text, _) in enumerate(row)]
        if n + 1 < len(body):
            pages[-1].append(f"0.85 G 0.4 w {_MARGIN:.2f} {y - 5:.2f} m {page_w - _MARGIN:.2f} {y - 5:.2f} l S")
    if not pages:
        y = page_h - _MARGIN - 16
        pages.append([f"BT /F2 16 Tf {_MARGIN} {y:.2f} Td ({_pdf_text(_fit(str(title), room, 16, True))}) Tj ET"])
        if subtitle:
            pages[-1].append(f"0.35 g BT /F1 10 Tf {_MARGIN} {y - 16:.2f} Td ({_pdf_text(_fit(str(subtitle), room, 10))}) Tj ET 0 g")
        pages[-1] += head(y - 44)
    for number, content in enumerate(pages, start=1):
        mark = f"{number} / {len(pages)}"
        content.append(f"0.35 g BT /F1 8 Tf {(page_w - _width(mark, 8)) / 2:.2f} {_MARGIN - 14:.2f} Td ({mark}) Tj ET 0 g")

    objects: list[bytes] = [b"", b""]
    fonts = []
    for face in ("Helvetica", "Helvetica-Bold"):
        objects.append(f"<< /Type /Font /Subtype /Type1 /BaseFont /{face} /Encoding /WinAnsiEncoding >>".encode())
        fonts.append(len(objects))
    kids = []
    for content in pages:
        stream = "\n".join(content).encode("cp1252", errors="replace")
        objects.append(b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream")
        objects.append((f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {page_w:.0f} {page_h:.0f}] /Resources << /Font << "
                        f"/F1 {fonts[0]} 0 R /F2 {fonts[1]} 0 R >> >> /Contents {len(objects)} 0 R >>").encode())
        kids.append(len(objects))
    objects[0] = b"<< /Type /Catalog /Pages 2 0 R >>"
    objects[1] = f"<< /Type /Pages /Kids [{' '.join(f'{k} 0 R' for k in kids)}] /Count {len(kids)} >>".encode()
    with open(path, "wb") as f:
        f.write(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        offsets = []
        for i, obj in enumerate(objects, start=1):
            offsets.append(f.tell())
            f.write(f"{i} 0 obj\n".encode() + obj + b"\nendobj\n")
        xref = f.tell()
        f.write(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
        for off in offsets:
            f.write(f"{off:010d} 00000 n \n".encode())
        f.write(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return len(body)
