"""Tests for data import engine."""

import csv
import json
from pathlib import Path

import duckdb

from havn.engine.importer import import_file, preview_file


def _make_csv(tmp_path: Path, name: str = "test.csv") -> Path:
    """Create a sample CSV file."""
    path = tmp_path / name
    with open(path, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["id", "name", "value"])
        writer.writerow([1, "Alice", 100])
        writer.writerow([2, "Bob", 200])
        writer.writerow([3, "Charlie", 300])
    return path


def _make_json(tmp_path: Path, name: str = "test.json") -> Path:
    """Create a sample JSON file."""
    path = tmp_path / name
    data = [
        {"id": 1, "city": "London"},
        {"id": 2, "city": "Paris"},
    ]
    path.write_text(json.dumps(data))
    return path


def test_preview_csv(tmp_path):
    """Preview a CSV file."""
    csv_path = _make_csv(tmp_path)
    result = preview_file(str(csv_path))
    assert result["columns"] == ["id", "name", "value"]
    assert len(result["rows"]) == 3
    assert result["source_type"] == "csv"


def test_preview_json(tmp_path):
    """Preview a JSON file."""
    json_path = _make_json(tmp_path)
    result = preview_file(str(json_path))
    assert "id" in result["columns"]
    assert "city" in result["columns"]
    assert len(result["rows"]) == 2


def test_import_csv(tmp_path):
    """Import a CSV file into the warehouse."""
    csv_path = _make_csv(tmp_path)
    db_path = tmp_path / "test.duckdb"
    conn = duckdb.connect(str(db_path))
    try:
        result = import_file(conn, str(csv_path), "landing", "customers")
        assert result["status"] == "success"
        assert result["rows"] == 3
        assert result["table"] == "landing.customers"

        # Verify data
        rows = conn.execute("SELECT * FROM landing.customers ORDER BY id").fetchall()
        assert len(rows) == 3
        assert rows[0][1] == "Alice"
    finally:
        conn.close()


def test_import_json(tmp_path):
    """Import a JSON file into the warehouse."""
    json_path = _make_json(tmp_path)
    db_path = tmp_path / "test.duckdb"
    conn = duckdb.connect(str(db_path))
    try:
        result = import_file(conn, str(json_path), "landing")
        assert result["status"] == "success"
        assert result["rows"] == 2
    finally:
        conn.close()


def test_import_missing_file(tmp_path):
    """Import non-existent file raises error."""
    db_path = tmp_path / "test.duckdb"
    conn = duckdb.connect(str(db_path))
    try:
        try:
            import_file(conn, "/nonexistent/file.csv", "landing")
            assert False, "Should have raised"
        except FileNotFoundError:
            pass
    finally:
        conn.close()


def _make_xlsx(tmp_path: Path, name: str = "budsjett.xlsx") -> Path:
    from test_spreadsheet_reader import CELLS, STRINGS, xlsx

    other = '<row r="1"><c r="A1" t="inlineStr"><is><t>Land</t></is></c></row><row r="2"><c r="A2" t="inlineStr"><is><t>Norge</t></is></c></row>'
    path = tmp_path / name
    path.write_bytes(xlsx({"Budsjett": CELLS, "Land": other}, STRINGS))
    return path


def test_an_excel_file_is_shown_and_imported_sheet_by_sheet(tmp_path):
    path = _make_xlsx(tmp_path)
    first = preview_file(str(path))
    assert first["sheets"] == ["Budsjett", "Land"]
    assert first["columns"][:2] == ["dato", "konto"], "the heading above the table is passed over"
    second = preview_file(str(path), sheet="Land")
    assert second["sheets"][0] == "Land" and second["columns"] == ["land"] and second["rows"] == [["Norge"]]

    conn = duckdb.connect(":memory:")
    assert import_file(conn, str(path), "landing", "land", sheet="Land")["rows"] == 1
    assert conn.execute("SELECT land FROM landing.land").fetchall() == [("Norge",)]


def test_an_excel_file_that_cannot_be_read_says_what_to_do_and_leaves_the_table(tmp_path):
    conn = duckdb.connect(":memory:")
    import_file(conn, str(_make_xlsx(tmp_path)), "landing", "land", sheet="Land")
    old = tmp_path / "gammel.xls"
    old.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 600)
    answer = import_file(conn, str(old), "landing", "land")
    assert answer["status"] == "error" and "Save it as .xlsx" in answer["error"]
    answer = import_file(conn, str(_make_xlsx(tmp_path)), "landing", "land", sheet="Finnes ikke")
    assert answer["status"] == "error"
    assert conn.execute("SELECT count(*) FROM landing.land").fetchone() == (1,)
