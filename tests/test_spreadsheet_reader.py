"""Spreadsheets as people save them: encodings, separators, Norwegian numbers and dates, .xlsx."""

from __future__ import annotations

import io
import zipfile
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import duckdb
import pytest

from havn.connectors import spreadsheet_reader as reader
from havn.connectors.spreadsheet_reader import (
    SheetError,
    find_columns,
    find_header,
    identifier,
    parse_date,
    parse_number,
    read_rows,
    read_sheet,
)


def load(tmp_path: Path, data: str | bytes, encoding: str = "utf-8"):
    path = tmp_path / "f.csv"
    path.write_bytes(data if isinstance(data, bytes) else data.encode(encoding))
    return read_sheet(path)


def columns(sheet, header=None) -> dict:
    found = find_columns(sheet, find_header(sheet) if header is None else header)
    return {c["header"]: (c["kind"], c["sql"]) for c in found}


NORWEGIAN = (
    "Ordrenr;Dato;Kunde;Beløp eks. mva;Merknad;;\r\n"
    '1001;31.12.2026;Bråten Transport AS;1 234 567,50;"Linje 1\r\nLinje 2; og mer";;\r\n'
    "1002;01.01.2027;Ås Kafé;-99,00;;;\r\n"
    ";;;;;;\r\n"
)


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "cp1252", "utf-16"])
@pytest.mark.parametrize("space", [" ", "\u00a0", "\u202f"])
def test_csv_as_norwegian_excel_writes_it(tmp_path, encoding, space):
    if encoding == "cp1252" and space == "\u202f":
        pytest.skip("not in Windows-1252")
    sheet = load(tmp_path, NORWEGIAN.replace("1 234 567", f"1{space}234{space}567"), encoding)
    assert find_header(sheet) == 1
    assert columns(sheet) == {
        "Ordrenr": ("text", "VARCHAR"), "Dato": ("date", "DATE"), "Kunde": ("text", "VARCHAR"),
        "Beløp eks. mva": ("number", "DECIMAL(18,2)"), "Merknad": ("text", "VARCHAR")}
    rows = read_rows(tmp_path / "f.csv", None, 1, find_columns(sheet, 1))
    assert rows == [
        ["1001", date(2026, 12, 31), "Bråten Transport AS", Decimal("1234567.50"), "Linje 1\nLinje 2; og mer"],
        ["1002", date(2027, 1, 1), "Ås Kafé", Decimal("-99.00"), None]]


@pytest.mark.parametrize("text,delimiter", [
    ("a;b\n1,5;x\n2,5;y\n", ";"), ("a,b\n1.5,x\n2.5,y\n", ","), ("a\tb\n1,5\tx\n", "\t"), ("sep=|\na|b\n1|x\n", "|"),
    ('Navn,Beløp\n"Olsen, Kari","1,5"\n"Berg, Ola","2,5"\n', ","), ("Navn\nKari\nOla\n", ";"),
])
def test_the_delimiter_is_found(tmp_path, text, delimiter):
    sheet = load(tmp_path, text)
    header = "a" if "a" in sheet.rows[0] else "Navn"
    assert sheet.rows[0][0] == header and len(sheet.rows[0]) == (1 if text.startswith("Navn\n") else 2)


@pytest.mark.parametrize("above", [
    "Salgsbudsjett 2026;;\n;;\n", "Salgsbudsjett 2026\n\nSkrevet ut 01.12.2025;;\n", "Firma:;Bråten AS;\nUtskrift\n"])
def test_a_title_above_the_headers(tmp_path, above):
    sheet = load(tmp_path, above + "Måned;Gruppe;Beløp\njanuar;Verktøy;100,50\nfebruar;Verktøy;200\n")
    found = find_header(sheet)
    assert sheet.rows[sheet.numbers.index(found)] == ["Måned", "Gruppe", "Beløp"]
    assert found == above.count("\n") + 1, "the row number a person sees in the file"


def test_a_file_without_headers(tmp_path):
    sheet = load(tmp_path, "Verktøy;100,50;01.01.2026\nKlær;200;01.02.2026\n")
    assert find_header(sheet) == 0
    assert [c["header"] for c in find_columns(sheet, 0)] == [None, None, None]
    assert len(reader.body(sheet, 0)[0]) == 2
    assert find_header(load(tmp_path, "Kari;kari@firma.no\nOla;ola@firma.no\n")) == 0


@pytest.mark.parametrize("months", ["jan;feb;mar", "jan.26;feb.26;mar.26", "2024;2025;2026", "01.01.2026;01.02.2026;01.03.2026"])
def test_a_budget_with_months_or_years_across(tmp_path, months):
    sheet = load(tmp_path, f"Konto;{months}\n3000;1 000;2 000,50;3 000\n4000;500;600;700\n")
    assert find_header(sheet) == 1
    assert {k for k, _ in list(columns(sheet).values())[1:]} == {"number"}


def test_digits_that_are_not_numbers(tmp_path):
    sheet = load(tmp_path, (
        "Orgnr;Telefon;Konto;Bankkonto;Postnr;EAN;Antall ordrenummer;Arbeidstid;Kundeid;Ukjent;Løpenummer\n"
        "912 345 678;22334455;3000;12345678901;0150;7012345678901;12;7,5;17;00123;1\n"
        "987 654 321;99887766;4000;12345678902;5003;7012345678918;3;8;18;00124;2\n"))
    got = {k: v[0] for k, v in columns(sheet).items()}
    assert got == {"Orgnr": "text", "Telefon": "text", "Konto": "number", "Bankkonto": "text", "Postnr": "text",
                   "EAN": "text", "Antall ordrenummer": "number", "Arbeidstid": "number", "Kundeid": "text",
                   "Ukjent": "text", "Løpenummer": "text"}
    rows = read_rows(tmp_path / "f.csv", None, 1, find_columns(sheet, 1))
    assert rows[0][9] == "00123" and rows[0][4] == "0150" and rows[0][0] == "912 345 678"


@pytest.mark.parametrize("text,want", [
    ("1 234,50", "1234.50"), ("1.234,50", "1234.50"), ("1.234.567", "1234567"), ("-12,3", "-12.3"), ("12,3-", "-12.3"),
    ("(100)", "-100"), ("\u2212 5", "-5"), ("kr 1 200,-", "1200"), ("NOK 5,5", "5.5"), ("250 kr", "250"), ("25 %", "0.25"),
    ("0,5", "0.5"), (",5", "0.5"), ("1,2E+05", "120000"), ("", None), ("12 34", None), ("1,2,3", None), ("12.5", None),
    ("abc", None), ("-", None), ("01.02.2026", None), ("1-2", None), ("٣", None),
])
def test_norwegian_numbers(text, want):
    assert parse_number(text) == (None if want is None else Decimal(want))


def test_hours_and_minutes(tmp_path):
    assert [parse_number(v) for v in ("7:30", "-1:15", "07:30:00", "100:00")] == [Decimal("7.5"), Decimal("-1.25"), Decimal("7.5"), 100]
    assert parse_number("7:75") is None
    sheet = load(tmp_path, "Timer;Fleks;Oppmøte\n7:30;1:15;07:30\n7:45;2,5;08:00\n")
    found = {c["header"]: c["kind"] for c in find_columns(sheet, find_header(sheet))}
    assert found == {"Timer": "number", "Fleks": "number", "Oppmøte": "text"}, "a clock alone is a time of day"


def test_a_file_with_decimal_points(tmp_path):
    sheet = load(tmp_path, "item,amount\nx,\"1,234.50\"\ny,12.5\n")
    assert columns(sheet)["amount"] == ("number", "DECIMAL(18,2)")
    assert [r[1] for r in read_rows(tmp_path / "f.csv", None, 1, find_columns(sheet, 1))] == [Decimal("1234.50"), Decimal("12.5")]
    # In a semicolon file the comma rules, unless the numbers say otherwise.
    assert columns(load(tmp_path, "a;b\nx;1.234\ny;2.000\n"))["b"] == ("number", "BIGINT")
    assert columns(load(tmp_path, "a;b\nx;1.25\ny;2.5\n"))["b"] == ("number", "DECIMAL(18,2)")


@pytest.mark.parametrize("text,want", [
    ("31.12.2026", date(2026, 12, 31)), ("1.2.26", date(2026, 2, 1)), ("2026-12-31", date(2026, 12, 31)),
    ("31/12/2026", date(2026, 12, 31)), ("20261231", date(2026, 12, 31)), ("1. mai 2026", date(2026, 5, 1)),
    ("31.12.2026 14:30", datetime(2026, 12, 31, 14, 30)), ("2026-12-31T14:30:05Z", datetime(2026, 12, 31, 14, 30, 5)),
    ("31.02.2026", None), ("12.5", None), ("1234", None), ("mai", None), ("32.12.2026", None),
])
def test_dates(text, want):
    assert parse_date(text) == want


def test_american_dates_and_mixed_columns(tmp_path):
    sheet = load(tmp_path, "d,n\n12/31/2026,1\n01/02/2026,x\n")
    (d, n) = find_columns(sheet, 1)
    assert (d["kind"], d["style"]) == ("date", "mdy") and n["kind"] == "text"
    forced = find_columns(sheet, 1, {"n": "number"})[1]
    assert forced["lost"] == 1 and forced["sql"] == "BIGINT"
    assert read_rows(tmp_path / "f.csv", None, 1, [d, forced])[1] == [date(2026, 1, 2), None]


def test_whole_amounts_written_with_decimals_stay_decimals(tmp_path):
    assert columns(load(tmp_path, "a;b\nx;196 000,00\ny;5,-\n"))["b"] == ("number", "DECIMAL(18,2)")


def test_totals_and_duplicate_headers(tmp_path):
    sheet = load(tmp_path, "Gruppe;Beløp;Beløp;\nA;1;2;x\nB;3;4;\nSum;4;6;\n")
    assert [c["header"] for c in find_columns(sheet, 1)] == ["Gruppe", "Beløp", "Beløp 2", None]
    rows, dropped = reader.body(sheet, 1)
    assert dropped and len(rows) == 2


@pytest.mark.parametrize("last,dropped", [
    ("4;Sum;", True), ("4;;TOTALT:", True), ("4; Total ;", True),
    ("Sum;;", True),
    ("4;Total Energi AS;", False), ("4;Summen av alt;", False), ("Sum;Sum;Sum", False), ("4;B;", False),
])
def test_only_a_cell_that_is_the_word_marks_a_total(tmp_path, last, dropped):
    sheet = load(tmp_path, f"Beløp;Kunde;Gruppe\n1;A;x\n3;B;y\n{last}\n")
    rows, left_out = reader.body(sheet, 1)
    assert (left_out, len(rows)) == (dropped, 2 if dropped else 3)


def test_percentages_are_in_percent_and_their_name_says_so(tmp_path):
    from havn.connectors.spreadsheet import named

    found = named(find_columns(load(tmp_path, "Mva %;Margin;Vekst\n25 %;12,5%;5 %\n-15 %;8%;7\n"), 1))
    assert [(c["name"], c["sql"], c.get("percent")) for c in found] == [
        ("mva_prosent", "DECIMAL(18,2)", True), ("margin_percent", "DECIMAL(18,2)", True), ("vekst", "DECIMAL(18,2)", None)]
    assert read_rows(tmp_path / "f.csv", None, 1, found) == [[25, Decimal("12.5"), Decimal("0.05")], [-15, 8, 7]]
    # A file that was connected before that has shares in it, and goes on having them.
    kept = find_columns(read_sheet(tmp_path / "f.csv"), 1, shares=["Mva %"])
    assert [r[:2] for r in read_rows(tmp_path / "f.csv", None, 1, kept)] == [[Decimal("0.25"), Decimal("12.5")], [Decimal("-0.15"), 8]]


def test_a_column_that_moved_and_one_that_is_gone(tmp_path):
    cols = find_columns(load(tmp_path, "a;b\n1;x\n"), 1)
    load(tmp_path, "b;ny;a\ny;0;2\n")
    assert read_rows(tmp_path / "f.csv", None, 1, cols) == [[2, "y"]]
    load(tmp_path, "b;ny\ny;0\n")
    with pytest.raises(SheetError) as e:
        read_rows(tmp_path / "f.csv", None, 1, cols)
    assert e.value.reason == "columns_gone"


@pytest.mark.parametrize("data,reason", [
    (b"", "empty"), (b"  \r\n ", "empty"), (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1rest", "old_excel"),
    (b"\x89PNG\r\n\x1a\n\x00\x00", "not_a_table"), (b"<html><table></table></html>", "not_a_table"),
    (b"PK\x03\x04broken", "not_a_table"), (";".join("abc" for _ in range(201)).encode(), "too_many_columns"),
])
def test_files_that_are_refused(tmp_path, data, reason):
    with pytest.raises(SheetError) as e:
        load(tmp_path, data)
    assert e.value.reason == reason


def test_limits(tmp_path, monkeypatch):
    monkeypatch.setattr(reader, "MAX_ROWS", 3)
    with pytest.raises(SheetError) as e:
        load(tmp_path, "a;b\n" * 5)
    assert e.value.reason == "too_many_rows"
    monkeypatch.setattr(reader, "MAX_BYTES", 10)
    with pytest.raises(SheetError) as e:
        load(tmp_path, "a;b\n" * 5)
    assert e.value.reason == "too_big"


@pytest.mark.parametrize("header,name", [
    ("Beløp eks. mva", "belop_eks_mva"), ("Måned", "maned"), ("Kundenr.", "kundenr"), ("2026", "c_2026"), ("Andel %", "andel_prosent"),
    ('"; DROP TABLE x; --', "drop_table_x"), ("日本", "column"), (None, "column"), ("Ærlig Ås", "aerlig_as"), ("É", "e"),
])
def test_identifiers(header, name):
    assert identifier(header) == name


def test_rows_reach_duckdb_as_their_types(tmp_path):
    sheet = load(tmp_path, "Tekst;Beløp;Antall;Dato;Tid\n\"Anf'ør \"\"sitat\"\"\";12345678901,25;7;31.12.2026;31.12.2026 08:15\n;;;;\nx;;;;\n")
    cols = [{**c, "name": identifier(c["header"])} for c in find_columns(sheet, 1)]
    db = duckdb.connect()
    db.execute("CREATE TABLE t (" + ", ".join(f"{c['name']} {c['sql']}" for c in cols) + ")")
    reader.fill(db, "t", cols, read_rows(tmp_path / "f.csv", None, 1, cols))
    assert [t[1] for t in db.execute("DESCRIBE t").fetchall()] == ["VARCHAR", "DECIMAL(18,2)", "BIGINT", "DATE", "TIMESTAMP"]
    assert db.execute("SELECT * FROM t").fetchall() == [
        ("Anf'ør \"sitat\"", Decimal("12345678901.25"), 7, date(2026, 12, 31), datetime(2026, 12, 31, 8, 15)),
        ("x", None, None, None, None)]


# ---------------------------------------------------------------------------
# .xlsx
# ---------------------------------------------------------------------------

NS = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
R = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
STYLES = (f'<styleSheet {NS}><numFmts count="4"><numFmt numFmtId="167" formatCode="0.0\\ %"/><numFmt numFmtId="164" formatCode="dd\\.mm\\.yyyy"/>'
          '<numFmt numFmtId="165" formatCode="00000000000"/><numFmt numFmtId="166" formatCode="&quot;d&quot;\\ #,##0.00;[Red]-0"/>'
          '</numFmts><cellStyleXfs><xf numFmtId="14"/></cellStyleXfs><cellXfs><xf numFmtId="0"/><xf numFmtId="164"/>'
          '<xf numFmtId="165"/><xf numFmtId="166"/><xf numFmtId="22"/><xf numFmtId="9"/><xf numFmtId="167"/></cellXfs></styleSheet>')


def xlsx(sheets: dict[str, str], strings: list[str] = (), extra: dict[str, bytes] | None = None, pr: str = "", hidden=()) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("xl/workbook.xml", f'<?xml version="1.0"?><workbook {NS} {R}><workbookPr {pr}/><sheets>' + "".join(
            f'<sheet name="{n}" sheetId="{i}" r:id="rId{i}"{" state=" + chr(34) + "hidden" + chr(34) if n in hidden else ""}/>'
            for i, n in enumerate(sheets, 1)) + "</sheets></workbook>")
        z.writestr("xl/_rels/workbook.xml.rels", "<Relationships>" + "".join(
            f'<Relationship Id="rId{i}" Target="worksheets/sheet{i}.xml"/>' for i in range(1, len(sheets) + 1)) + "</Relationships>")
        z.writestr("xl/styles.xml", STYLES)
        z.writestr("xl/sharedStrings.xml", f"<sst {NS}>" + "".join(strings) + "</sst>")
        for i, cells in enumerate(sheets.values(), 1):
            z.writestr(f"xl/worksheets/sheet{i}.xml", f"<worksheet {NS}><sheetData>{cells}</sheetData></worksheet>")
        for name, data in (extra or {}).items():
            z.writestr(name, data)
    return out.getvalue()


STRINGS = ["<si><t>Dato</t></si>", "<si><t>Konto</t></si>", "<si><r><t>Be</t></r><r><t>løp</t></r><rPh><t>nei</t></rPh></si>",
           "<si><t xml:space=\"preserve\"> Ås &amp; Co </t></si>"]
CELLS = (
    '<row r="1"><c r="A1" t="inlineStr"><is><t>Budsjett</t></is></c></row>'
    '<row r="3"><c r="A3" t="s"><v>0</v></c><c r="B3" t="s"><v>1</v></c><c r="C3" t="s"><v>2</v></c><c r="E3" t="s"><v>1</v></c></row>'
    '<row r="4"><c r="A4" s="1"><v>46387</v></c><c r="B4" s="2"><v>1234567890</v></c><c r="C4" s="3"><v>0.30000000000000004</v></c>'
    '<c r="E4" t="s"><v>3</v></c></row>'
    '<row r="5"><c r="A5" s="4"><v>46387.5</v></c><c r="C5" t="str"><f>1+1</f><v>2</v></c><c r="D5" t="e"><v>#DIV/0!</v></c></row>'
)


def test_xlsx(tmp_path):
    sheet = load(tmp_path, xlsx({"Forside": "", "Budsjett & mer".replace("&", "&amp;"): CELLS, "Skjult": CELLS}, STRINGS, hidden=("Skjult",)))
    assert sheet.sheets == ["Forside", "Budsjett & mer"] and sheet.sheet == "Budsjett & mer", "the first sheet with something in it"
    assert find_header(sheet) == 3
    assert sheet.rows[1] == ["Dato", "Konto", "Beløp", None, "Konto"]
    assert sheet.rows[2] == [date(2026, 12, 31), "01234567890", Decimal("0.3"), None, "Ås & Co"]
    assert sheet.rows[3] == [datetime(2026, 12, 31, 12), None, "2"]
    assert columns(sheet) == {"Dato": ("date", "TIMESTAMP"), "Konto": ("text", "VARCHAR"),
                              "Beløp": ("number", "DECIMAL(18,2)"), "Konto 2": ("text", "VARCHAR")}
    with pytest.raises(SheetError):
        read_sheet(tmp_path / "f.csv", "Finnes ikke")


def test_a_column_named_after_one_thing_has_the_number_of_one(tmp_path):
    sheet = load(tmp_path, "Prosjekt;Prosjekter;Department;Timer\n1001;12;10;7\n1002;9;20;8\n")
    assert {k: v[0] for k, v in columns(sheet).items()} == {
        "Prosjekt": "text", "Prosjekter": "number", "Department": "text", "Timer": "number"}


def test_xlsx_percentages(tmp_path):
    def text(ref, value):
        return f'<c r="{ref}" t="inlineStr"><is><t>{value}</t></is></c>'

    cells = ('<row r="1">' + text("A1", "Mva") + text("B1", "Andel") + "</row>"
             '<row r="2"><c r="A2" s="5"><v>0.25</v></c><c r="B2" s="6"><v>0.07</v></c></row>'
             '<row r="3"><c r="A3" s="5"><v>0.15</v></c><c r="B3" s="6"><v>0.125</v></c></row>')
    found = find_columns(load(tmp_path, xlsx({"a": cells})), 1)
    assert [c.get("percent") for c in found] == [True, True]
    plain = cells.replace('<c r="A3" s="5">', '<c r="A3">')
    load(tmp_path, xlsx({"a": plain}))
    assert read_rows(tmp_path / "f.csv", None, 1, found) == [[25, 7], [15, Decimal("12.5")]], "also where one has lost its sign"


def merged(cells: str, *refs: str) -> bytes:
    data, out = io.BytesIO(xlsx({"Vakter": cells})), io.BytesIO()
    with zipfile.ZipFile(data) as was, zipfile.ZipFile(out, "w") as z:
        for name in was.namelist():
            text = was.read(name)
            if name == "xl/worksheets/sheet1.xml":
                found = "".join(f'<mergeCell ref="{r}"/>' for r in refs)
                text = text.replace(b"</worksheet>", f"<mergeCells>{found}</mergeCells></worksheet>".encode())
            z.writestr(name, text)
    return out.getvalue()


def test_a_merged_cell_counts_for_the_rows_it_covers(tmp_path):
    def text(ref, value):
        return f'<c r="{ref}" t="inlineStr"><is><t>{value}</t></is></c>'

    cells = ('<row r="1">' + text("A1", "Vaktliste") + "</row>"
             '<row r="2">' + text("A2", "Navn") + text("B2", "Avdeling") + text("C2", "Timer") + "</row>"
             '<row r="3">' + text("A3", "Ola") + text("B3", "Lager") + '<c r="C3"><v>8</v></c></row>'
             '<row r="4">' + text("A4", "Kari") + "</row>"
             '<row r="5">' + text("A5", "Per") + '<c r="B5"/><c r="C5"><v>4</v></c></row>'
             '<row r="9">' + text("A9", "Siri") + text("B9", "Butikk") + "</row>")
    sheet = load(tmp_path, merged(cells, "A1:H1", "B3:B7", "C3:C4", "C9:XFD1048576", "feil"))
    assert sheet.rows[0] == ["Vaktliste"], "a title across the columns is one cell"
    assert [r[1] for r in sheet.rows[2:]] == ["Lager", "Lager", "Lager", "Butikk"]
    assert sheet.numbers == [1, 2, 3, 4, 5, 9], "the empty rows a merged cell covers are not rows"
    # A number would be added up once for each row it stands on.
    assert [r[2] if len(r) > 2 else None for r in sheet.rows[2:]] == [Decimal(8), None, Decimal(4), None]
    assert (sheet.merged, sheet.merged_numbers) == (2, 1)


def test_xlsx_counting_from_1904(tmp_path):
    cells = '<row r="1"><c r="A1" s="1"><v>1</v></c></row>'
    assert load(tmp_path, xlsx({"a": cells}, pr='date1904="1"')).rows == [[date(1904, 1, 2)]]


def test_xlsx_that_would_unpack_to_too_much(tmp_path, monkeypatch):
    monkeypatch.setattr(reader, "MAX_UNPACKED", 1_000_000)
    bomb = xlsx({"a": CELLS + " " * 5_000_000}, STRINGS)
    assert len(bomb) < 50_000
    with pytest.raises(SheetError) as e:
        load(tmp_path, bomb)
    assert e.value.reason == "too_big"
    monkeypatch.setattr(reader, "MAX_PARTS", 10)
    with pytest.raises(SheetError) as e:
        load(tmp_path, xlsx({"a": CELLS}, STRINGS, extra={f"p{i}": b"" for i in range(20)}))
    assert e.value.reason == "too_big"


@pytest.mark.parametrize("doctype", [
    '<!DOCTYPE x [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;">]>', '<!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]>',
    '<!DOCTYPE x SYSTEM "http://127.0.0.1:1/x.dtd">'])
def test_xlsx_with_entities_is_refused(tmp_path, doctype):
    evil = f'<?xml version="1.0"?>{doctype}<sst {NS}><si><t>&e;</t></si></sst>'.encode()
    data = xlsx({"a": CELLS}, STRINGS)
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as old, zipfile.ZipFile(out, "w") as new:
        for name in old.namelist():
            new.writestr(name, evil if name == "xl/sharedStrings.xml" else old.read(name))
    with pytest.raises(SheetError) as e:
        load(tmp_path, out.getvalue())
    assert e.value.reason == "not_a_table"


def test_other_zip_files_are_refused(tmp_path):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("word/document.xml", "<x/>")
    with pytest.raises(SheetError) as e:
        load(tmp_path, out.getvalue())
    assert e.value.reason == "not_a_table"
