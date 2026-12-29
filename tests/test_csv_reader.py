"""A CSV file is read whole, or not at all with the line that is wrong."""

from __future__ import annotations

import gzip

import duckdb
import pytest

from havn.engine.csv_reader import load_csv
from havn.engine.importer import import_file, preview_file
from havn.engine.seeds import load_seed

LATE = "code,name\n" + "".join(f"{i},x{i}\n" for i in range(20)) + "21,Oslo, Norge\n"


@pytest.fixture
def conn():
    with duckdb.connect() as c:
        yield c


def load(conn, path, body, encoding="utf-8"):
    path.write_bytes(gzip.compress(body.encode()) if path.suffix == ".gz" else body.encode(encoding))
    load_csv(conn, str(path), "t")
    result = conn.execute("FROM t")
    return [d[0] for d in result.description], result.fetchall()


@pytest.mark.parametrize("body, said", [
    ("id,navn\n1,a\n2,b,c\n", "Line 3 has 3 values and the header has 2: 2,b,c."),
    (LATE, "Line 22 has 3 values and the header has 2: 21,Oslo, Norge."),
    ("id,navn,by\n1,a\n2,b,c\n", "Line 2 has 2 values and the header has 3: 1,a."),
    ("id,navn\n2,b,c\n3,d,e\n", "Line 2 has 3 values"),
    ("id;belop;navn\n1;10,5;a\n2;11,5;b;c\n", "Line 3 has 4 values and the header has 3"),
    ("code,name\n" + "1,x\n" * 50000 + "21,Oslo, Norge\n", "Line 50002 has 3 values and the header has 2"),
])
def test_a_line_that_does_not_fit_is_named(conn, tmp_path, body, said):
    with pytest.raises(ValueError, match="must stand in quotes") as e:
        load(conn, tmp_path / "a.csv", body)
    assert said in str(e.value)


def test_also_in_a_packed_file(conn, tmp_path):
    with pytest.raises(ValueError, match="Line 22"):
        load(conn, tmp_path / "a.csv.gz", LATE)


@pytest.mark.parametrize("body, columns, rows", [
    ("Rapport 2026\n\nid,navn\n1,a\n2,b\n", ["id", "navn"], [(1, "a"), (2, "b")]),
    ("Rapport 2026\nFirma AS\nid,navn\n1,a\n2,b\n", ["id", "navn"], [(1, "a"), (2, "b")]),
    ("Rapport, 2026\nPeriode, jan\n\nid,navn,by\n1,a,x\n2,b,y\n", ["id", "navn", "by"], [(1, "a", "x"), (2, "b", "y")]),
    ("id;navn\n1;a, b\n2;c\n", ["id", "navn"], [(1, "a, b"), (2, "c")]),
    ("navn\nOla\nKari, x\n", ["navn"], [("Ola",), ("Kari, x",)]),
    ("Beskrivelse, lang\nfoo\nbar\n", ["Beskrivelse, lang"], [("foo",), ("bar",)]),
    ('a;b\n"x;y";2\n"q\nr";3\n', ["a", "b"], [("x;y", 2), ("q\nr", 3)]),
    ("a,b\n", ["a", "b"], []),
])
def test_what_was_read_before_still_is(conn, tmp_path, body, columns, rows):
    assert load(conn, tmp_path / "a.csv", body) == (columns, rows)


@pytest.mark.parametrize("encoding", ["cp1252", "utf-16", "utf-8-sig"])
def test_files_saved_by_excel(conn, tmp_path, encoding):
    assert load(conn, tmp_path / "a.csv", "navn;sum\nÅse;1\n", encoding) == (["navn", "sum"], [("Åse", 1)])


def test_a_letter_that_cannot_be_read_far_down(conn, tmp_path):
    with pytest.raises(ValueError, match="^Line 30002 has a letter that is not UTF-8"):
        load(conn, tmp_path / "a.csv", "navn;sum\n" + "x;1\n" * 30000 + "Bjørn;2\n", "cp1252")


def test_seeds_import_and_preview_say_the_same(conn, tmp_path):
    path = tmp_path / "plass.csv"
    path.write_text(LATE, encoding="utf-8")
    with pytest.raises(ValueError, match="Line 22"):
        load_seed(conn, path)
    assert "Line 22" in import_file(conn, str(path))["error"]
    with pytest.raises(ValueError, match="Line 22"):
        preview_file(str(path))
    path.write_text("1,2\n3,4\n", encoding="utf-8")
    assert load_seed(conn, path)["row_count"] == 1, "the first line of a seed is always the column names"


@pytest.mark.parametrize("values, kind, first", [
    (["196 000,00", "12,5", "-3"], "DOUBLE", 196000.0),
    (["1.250,50", "\u2212900,00", ""], "DOUBLE", 1250.5),
    (["1\u00a0250,50"], "DOUBLE", 1250.5),
    (["987 654 321", "123 456 789"], "VARCHAR", "987 654 321"),  # organisation numbers
    (["1,234", "5,678"], "VARCHAR", "1,234"),  # thousands or decimals, nobody can say
    (["0123,5"], "VARCHAR", "0123,5"),
    (["12,5", "ukjent"], "VARCHAR", "12,5"),
])
def test_amounts_written_the_norwegian_way(conn, tmp_path, values, kind, first):
    from havn.connectors.loading import write_csv

    path = tmp_path / "budsjett.csv"
    path.write_text("maaned;belop\n" + "".join(f"m{i};{v}\n" for i, v in enumerate(values)), encoding="utf-8")
    preview = preview_file(str(path))
    assert (preview["column_types"][1]["type"], preview["rows"][0][1]) == (kind, first)
    assert import_file(conn, str(path))["status"] == "success"
    write_csv(conn, str(path), "landing", "fra_kobling")
    for table in ("budsjett", "fra_kobling"):
        assert conn.execute(f"SELECT typeof(belop), belop FROM landing.{table}").fetchone() == (kind, first)


def test_a_column_that_is_text_in_the_table_stays_text(conn, tmp_path):
    from havn.connectors.loading import write_csv

    path = tmp_path / "budsjett.csv"
    path.write_text("maaned;belop\njan;196 000,00\n", encoding="utf-8")
    conn.execute("CREATE SCHEMA landing; CREATE TABLE landing.b (maaned VARCHAR, belop VARCHAR)")
    write_csv(conn, str(path), "landing", "b")
    assert conn.execute("SELECT belop FROM landing.b").fetchone() == ("196 000,00",)
