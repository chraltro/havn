"""An export script's files, its preview, and the process it runs in."""

from __future__ import annotations

import datetime as dt
import textwrap
from pathlib import Path

import duckdb
import pytest

from havn import files
from havn.engine import exports
from havn.engine.database import ensure_meta_table
from havn.engine.runner import run_script

ROWS = [("Bø & Sønn AS", 120500.5, dt.date(2021, 3, 1)), ("Åse Frisør", 80000.0, dt.date(2023, 1, 15)),
        ("Nordlys", 5.25, dt.date(2025, 11, 30))]


@pytest.fixture
def shop(tmp_path, monkeypatch):
    root = tmp_path / "shop"
    (root / "export").mkdir(parents=True)
    (root / "project.yml").write_text("name: shop\ndatabase:\n  path: warehouse.duckdb\n")
    (root / ".env").write_text("MAILER_KEY=supersecretvalue\n")
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "the-servers-own-token")
    monkeypatch.chdir(root)
    conn = duckdb.connect(str(root / "warehouse.duckdb"))
    ensure_meta_table(conn)
    conn.execute("CREATE SCHEMA gold")
    conn.execute("CREATE TABLE gold.customers (name VARCHAR, revenue DOUBLE, since DATE)")
    conn.executemany("INSERT INTO gold.customers VALUES (?, ?, ?)", ROWS)
    yield root, conn
    conn.close()


def script(root: Path, name: str, body: str) -> Path:
    path = root / "export" / f"{name}.py"
    path.write_text(textwrap.dedent(body))
    return path


def test_xlsx_and_csv_read_back(tmp_path):
    from havn.connectors.spreadsheet_reader import read_sheets

    n = files.write_xlsx(tmp_path / "a.xlsx", {"Kunder": (["Navn", "Omsetning", "Siden"], ROWS),
                                              "Tom/ark": (["A"], [])})
    assert n == 3
    first, second = read_sheets(tmp_path / "a.xlsx")
    assert (first.sheet, first.rows[0]) == ("Kunder", ["Navn", "Omsetning", "Siden"])
    assert first.rows[1][0] == "Bø & Sønn AS" and float(first.rows[1][1]) == 120500.5 and first.rows[1][2] == dt.date(2021, 3, 1)
    assert "/" not in second.sheet

    assert files.write_csv(tmp_path / "a.csv", ["Navn", "Omsetning", "Siden"], ROWS) == 3
    text = (tmp_path / "a.csv").read_text(encoding="utf-8-sig").splitlines()
    assert text[0] == "Navn;Omsetning;Siden" and text[1] == "Bø & Sønn AS;120500,5;2021-03-01"
    files.write_csv(tmp_path / "b.csv", ["n", "v"], [("x", 1.5)], delimiter=",", decimal=".")
    assert (tmp_path / "b.csv").read_text(encoding="utf-8-sig").splitlines()[1] == "x,1.5"


def test_a_preview_shows_the_files_and_leaves_nothing_behind(shop):
    root, conn = shop
    path = script(root, "customers", '''
        """Customers with revenue.

        One Excel file and one CSV.
        """
        # @havn: isolate=true
        import json, os
        from havn.files import write_csv, write_xlsx

        rows = db.execute("SELECT name, revenue, since FROM gold.customers ORDER BY revenue DESC").fetchall()
        write_xlsx(out / "customers.xlsx", ["Name", "Revenue", "Since"], rows)
        write_csv(out / "customers.csv", ["Name", "Revenue", "Since"], rows)
        db.execute("COPY (SELECT * FROM gold.customers) TO 'output/all.csv' (HEADER, DELIMITER ';')")
        db.execute("COPY gold.customers TO 's3://bucket/customers.parquet' (FORMAT parquet)")
        db.execute("CREATE TABLE gold.export_log AS SELECT 3 AS n")
        with open("output/note.txt", "w") as f:
            f.write("hello\\n")
        print("token", os.environ.get("CLAUDE_CODE_OAUTH_TOKEN"), "key", os.environ.get("MAILER_KEY"))
        if preview:
            print(f"Would send {len(rows)} customers to the mailer")
        else:
            import urllib.request
            urllib.request.urlopen("https://example.invalid/api", data=json.dumps(len(rows)).encode())
    ''')
    shown = exports.preview(conn, path, project_dir=root)
    assert shown["ok"], shown
    by_name = {f["name"]: f for f in shown["files"]}
    assert set(by_name) == {"customers.parquet", "output/all.csv", "output/customers/customers.csv",
                            "output/customers/customers.xlsx", "output/note.txt"}
    xlsx = by_name["output/customers/customers.xlsx"]
    assert xlsx["columns"] == ["Name", "Revenue", "Since"] and xlsx["row_count"] == 3
    assert xlsx["rows"][0][0] == "Bø & Sønn AS"
    assert by_name["output/note.txt"]["text"] == "hello\n"
    assert any("s3://bucket/customers.parquet" in note for note in shown["notes"])
    # The server's own token is not in the script's process, and a project secret is masked in what it prints.
    assert "the-servers-own-token" not in shown["output"] and "token None" in shown["output"]
    assert "supersecretvalue" not in shown["output"]
    assert "Would send 3 customers to the mailer" in shown["output"]
    # Nothing was written, and the table the script made is gone.
    assert not (root / "output").exists()
    assert conn.execute("SELECT count(*) FROM information_schema.tables WHERE table_name = 'export_log'").fetchone()[0] == 0


def test_a_preview_has_no_network_and_takes_the_unsaved_text(shop):
    root, conn = shop
    path = script(root, "sends", '''
        import urllib.request
        urllib.request.urlopen("https://example.invalid/api", data=b"1")
    ''')
    shown = exports.preview(conn, path, project_dir=root)
    assert not shown["ok"] and "network is closed" in shown["error"]

    unsaved = 'from havn.files import write_csv\nwrite_csv(out / "one.csv", ["n"], [(1,)])\nprint("made", preview)\n'
    shown = exports.preview(conn, path, unsaved, project_dir=root)
    assert shown["ok"] and [f["name"] for f in shown["files"]] == ["output/sends/one.csv"]
    assert "made True" in shown["output"]
    assert "urlopen" in path.read_text(), "the file on disk is left alone"

    with pytest.raises(exports.ExportError):
        exports.preview(conn, path, "def broken(:\n", project_dir=root)


def test_a_preview_cannot_remove_or_overwrite_what_is_in_the_project(shop):
    root, conn = shop
    (root / "keep.txt").write_text("mine")
    path = script(root, "tidy", '''
        import os
        with open("keep.txt", "w") as f:
            f.write("changed")
        print(open("keep.txt").read())
        os.remove("project.yml")
    ''')
    shown = exports.preview(conn, path, project_dir=root)
    assert not shown["ok"]
    assert "changed" in shown["output"], "the script reads back what it wrote"
    assert (root / "keep.txt").read_text() == "mine" and (root / "project.yml").exists()


def test_a_run_gives_out_and_preview_and_isolate_keeps_the_servers_secrets_away(shop):
    root, conn = shop
    plain = script(root, "plain", '''
        import os
        from havn.files import write_csv
        write_csv(out / "plain.csv", ["n"], [(1,)])
        print("preview", preview, "token", os.environ.get("CLAUDE_CODE_OAUTH_TOKEN"))
    ''')
    result = run_script(conn, plain, "export", force=True)
    assert result["status"] == "success", result
    assert (root / "output/plain/plain.csv").exists()
    assert "preview False" in result["log_output"]

    apart = script(root, "apart", '''
        # @havn: isolate=true
        import os
        from havn.files import write_xlsx
        write_xlsx(out / "apart.xlsx", ["n"], [(1,)])
        print("token", os.environ.get("CLAUDE_CODE_OAUTH_TOKEN"), "key", len(os.environ.get("MAILER_KEY", "")))
    ''')
    result = run_script(conn, apart, "export", force=True)
    assert result["status"] == "success", result
    assert (root / "output/apart/apart.xlsx").exists()
    assert "token None" in result["log_output"] and "key 16" in result["log_output"]

    quiet = script(root, "quiet", 'print("no files")\n')
    assert run_script(conn, quiet, "export", force=True)["status"] == "success"
    assert not (root / "output/quiet").exists(), "the folder is only made for a script that uses it"

    listed = {e["name"]: e for e in exports.list_exports(root, conn)}
    assert [f["name"] for f in listed["apart"]["files"]] == ["apart.xlsx"]
    assert listed["plain"]["last_run"]["status"] == "success" and listed["quiet"]["uses_out"] is False
    assert exports.output_file(root, "apart", "apart.xlsx").is_file()
    with pytest.raises(KeyError):
        exports.output_file(root, "apart", "../../project.yml")


def test_a_pdf_with_a_table(tmp_path):
    rows = [(f"Kunde {i} Bø & Sønn (øst)", 1234567.5 + i, i, dt.date(2026, 1, 1)) for i in range(95)]
    assert files.write_pdf(tmp_path / "a.pdf", "Omsetning per kunde", ["Kunde", "Omsetning", "Antall", "Siden"], rows,
                           subtitle="Per 26. desember") == 95
    raw = (tmp_path / "a.pdf").read_bytes()
    assert raw.startswith(b"%PDF-1.4") and raw.rstrip().endswith(b"%%EOF")
    assert b"/Count 3" in raw and b"/MediaBox [0 0 595 842]" in raw
    text = raw.decode("cp1252")
    assert "(Omsetning per kunde) Tj" in text and "(Per 26. desember) Tj" in text
    assert "(Kunde 0 Bø & Sønn \\(øst\\)) Tj" in text, "brackets are escaped, Norwegian letters kept"
    assert "(1\xa0234\xa0567,50) Tj" in text and "(01.01.2026) Tj" in text
    assert text.count("(Kunde) Tj") == 3 and "(3 / 3) Tj" in text, "the column names stand on every page"
    xref = int(raw.rsplit(b"startxref", 1)[1].split()[0])
    assert raw[xref:xref + 4] == b"xref"

    wide = [tuple(f"a rather long text {i} {j}" for j in range(9)) + (1.5 * i,) for i in range(4)]
    files.write_pdf(tmp_path / "b.pdf", "Wide", [f"Column {j}" for j in range(9)] + ["Number"], wide, decimal=".")
    wide_raw = (tmp_path / "b.pdf").read_bytes().decode("cp1252")
    assert "/MediaBox [0 0 842 595]" in wide_raw, "a wide table turns the page"
    assert "…) Tj" in wide_raw and "(4.50) Tj" in wide_raw, "what does not fit is cut with an ellipsis"

    assert files.write_pdf(tmp_path / "c.pdf", "Empty", ["A", "B"], []) == 0
    assert b"/Count 1" in (tmp_path / "c.pdf").read_bytes()


def test_a_preview_keeps_what_is_looked_at_for_the_one_who_made_it(shop, monkeypatch):
    root, conn = shop
    path = script(root, "board", """
        from havn.files import write_pdf, write_xlsx
        rows = db.execute("SELECT name, revenue FROM gold.customers ORDER BY 2 DESC").fetchall()
        write_pdf(out / "board.pdf", "Revenue", ["Customer", "Revenue"], rows)
        (out / "chart.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"><script>1</script></svg>')
        (out / "page.html").write_text("<h1>Revenue</h1><script>alert(1)</script>")
        write_xlsx(out / "rows.xlsx", ["Customer", "Revenue"], rows)
    """)
    monkeypatch.setattr(exports.shutil, "which", lambda name: None)
    shown = exports.preview(conn, path, run_as={"username": "kari", "role": "admin"}, project_dir=root)
    assert shown["ok"], shown
    by_name = {f["name"].rsplit("/", 1)[1]: f for f in shown["files"]}
    assert by_name["board.pdf"]["page_count"] == 1
    assert [by_name[n]["view"]["kind"] for n in ("board.pdf", "chart.svg", "page.html")] == ["pdf", "image", "page"]
    assert by_name["board.pdf"]["view"]["pages"] == [], "no pictures where the machine cannot draw them"
    assert "view" not in by_name["rows.xlsx"] and by_name["rows.xlsx"]["row_count"] == 3
    assert "text" not in by_name["page.html"]
    assert not (root / "output").exists()

    view = by_name["board.pdf"]["view"]
    kept = exports.kept_file(root, view["token"], view["file"], "kari")
    assert kept.read_bytes().startswith(b"%PDF") and kept.is_relative_to(root / ".havn/export-previews")
    for token, file, who in ((view["token"], view["file"], "ola"), (view["token"], "owner.json", "kari"),
                             (view["token"], "../owner.json", "kari"), ("../../export", "board.py", "kari"),
                             ("x" * 20, view["file"], "kari")):
        with pytest.raises(KeyError):
            exports.kept_file(root, token, file, who)

    import os
    import time

    old = time.time() - 2 * 24 * 3600
    os.utime(root / ".havn/export-previews" / view["token"], (old, old))
    again = exports.preview(conn, path, run_as={"username": "kari", "role": "admin"}, project_dir=root)
    assert again["files"][0]["view"]["token"] != view["token"]
    assert not (root / ".havn/export-previews" / view["token"]).exists(), "a kept preview is gone after a day"
    assert exports.pdf_pages(root, exports.kept_file(root, again["files"][0]["view"]["token"], "0.pdf", "kari")) == []


def test_a_file_says_whose_numbers_it_holds_and_the_preview_finds_the_table_under_it(shop):
    root, conn = shop
    body = '''\
        """Customers"""
        # @havn: isolate=true
        from havn.files import write_xlsx
        write_xlsx(out / "Kunder på vei.xlsx", ["Navn"], db.execute("SELECT name FROM gold.customers").fetchall(),
                   above=[f"{company}. Kunder, 2026", "Hentet fra Tripletex"])
        print(company)
    '''
    path = script(root, "customers", body)
    shown = exports.preview(conn, path, project_dir=root)
    assert shown["ok"], shown["error"]
    (file,) = shown["files"]
    assert file["above"] == ["shop. Kunder, 2026", "Hentet fra Tripletex"]
    assert (file["columns"], file["row_count"], file["name"]) == (["Navn"], 3, "output/customers/Kunder på vei.xlsx")
    assert run_script(conn, path, "export")["status"] == "success"
    assert exports.describe(root / "output/customers/Kunder på vei.xlsx")["above"][0] == "shop. Kunder, 2026"
    # The books that are connected say whose they are better than the project does.
    from havn.engine.wizard.flows.new_source import _connections_path

    _connections_path(root).parent.mkdir(parents=True, exist_ok=True)
    _connections_path(root).write_text('{"tripletex": {"company": {"name": "Nordlys AS"}}}')
    assert exports.company_name(root) == "Nordlys AS"
