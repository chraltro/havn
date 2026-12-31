"""Spreadsheets as a source of the simple view: upload, preview, load, replace, disconnect."""

from __future__ import annotations

import json
import re
from contextlib import nullcontext
from decimal import Decimal
from pathlib import Path

import pytest
import yaml

from havn.engine.wizard import jobs, sessions
from havn.engine.wizard.flows import spreadsheet
from tests.test_spreadsheet_reader import xlsx
from tests.test_wizard_disconnect import start
from tests.test_wizard_new_question import connect_sample, relations, step_to
from tests.test_wizard_new_source import (  # noqa: F401 - fixtures
    answer,
    client_for,
    decisions_of,
    load_tables,
    project,
    query,
    save_columns,
    settle,
)

BUDGET = (
    "Salgsbudsjett 2026;;;\r\n;;;\r\n"
    "Dato;Varegruppe;Kundenr;Budsjettert salg\r\n"
    "01.12.2026;Arbeidsklær;0042;196 000,00\r\n"
    "01.12.2026;Verktøy;0043;168 000,50\r\n"
).encode("cp1252")


def upload(c, body: dict, data: bytes, name: str = "Budsjett.csv"):
    return c.post(f"/api/wizard/sessions/{body['session']['id']}/upload", params={"name": name}, content=data)


def choose(c) -> dict:
    return step_to(c, start(c, "new_source"), "continue", {"selected": ["spreadsheet"]}, expect="upload")


def to_preview(c, data: bytes, name: str = "Salgsbudsjett 2026", filename: str = "Budsjett.csv", expect: str = "preview") -> dict:
    body = choose(c)
    r = upload(c, body, data, filename)
    assert r.status_code == 200, r.text
    return step_to(c, body, "continue", {"fields": {"file": filename, "name": name}}, expect=expect)


def finish(c, body: dict, **values) -> dict:
    r = answer(c, body, "load", values)
    assert r.status_code == 200, r.text
    done = save_columns(c, settle(c, r.json()))
    assert done["step"]["state"] == "source_done", done["step"]
    return done


def add(c, data: bytes, name: str) -> dict:
    return finish(c, to_preview(c, data, name))


def stored(project: Path) -> list[str]:  # noqa: F811
    return [p.name for d in ("files", "uploads") for p in sorted((project / ".havn/wizard" / d).glob("*")) if p.name != ".gitignore"]


def test_a_budget_from_norwegian_excel(project):  # noqa: F811
    with client_for(project) as c:
        body = to_preview(c, BUDGET)
        props = body["step"]["props"]
        assert props["header"]["value"] == "3" and props["row_count"] == 2
        assert [(x["label"], x["kind"]) for x in props["choices"]] == [
            ("Dato", "date"), ("Varegruppe", "text"), ("Kundenr", "text"), ("Budsjettert salg", "number")]
        assert props["rows"][0] == ["2026-12-01", "Arbeidsklær", "0042", 196000]

        body = step_to(c, body, "load", {"kinds": {"Kundenr": "skip"}}, expect="column_review")
        (table,) = body["step"]["props"]["tables"]
        assert table["label"] == "Salgsbudsjett 2026" and table["name"] == "sheet_salgsbudsjett_2026"
        assert [x.get("label") for x in table["columns"]] == ["Dato", "Varegruppe", "Budsjettert salg"]
        decisions = decisions_of(body["step"])
        decisions["landing.sheet_salgsbudsjett_2026"]["varegruppe"] = False
        body = step_to(c, body, "save", {"decisions": decisions}, expect="source_done")
        assert "Salgsbudsjett 2026" in body["step"]["props"]["text"]

        for schema in ("landing", "bronze"):
            assert query(f"SELECT * FROM {schema}.sheet_salgsbudsjett_2026 ORDER BY 3 DESC")[0][1:] == ("Arbeidsklær", Decimal("196000.00"))
        types = dict(query("SELECT column_name, data_type FROM information_schema.columns WHERE table_schema = 'landing'"))
        assert types == {"dato": "DATE", "varegruppe": "VARCHAR", "budsjettert_salg": "DECIMAL(18,2)"}
        view = (project / "transform/bronze/sheet_salgsbudsjett_2026.sql").read_text()
        assert "@col budsjettert_salg: Budsjettert salg" in view and "materialized=view" in view
        assert dict(query("SELECT column_name, visible FROM _havn.ai_column_visibility WHERE schema_name = 'bronze'")) == {
            "dato": True, "varegruppe": False, "budsjettert_salg": True}

        # The sources page changes both, and the table is not listed as somebody else's.
        at = "/api/simple/sources/sheet_salgsbudsjett_2026/visibility"
        decisions["landing.sheet_salgsbudsjett_2026"]["varegruppe"] = True
        assert c.put(at, json={"decisions": decisions}).status_code == 200
        assert query("SELECT visible FROM _havn.ai_column_visibility WHERE schema_name = 'bronze' AND column_name = 'varegruppe'") == [(True,)]
        assert {t["source"] for t in c.get("/api/simple/tables").json()["tables"]} == {"sheet_salgsbudsjett_2026"}
        assert all((project / ".havn/wizard" / d / ".gitignore").read_text() == "*\n" for d in ("files", "uploads", "sessions"))
        (source,) = c.get("/api/simple/home").json()["sources"]
        assert source["label"] == "Salgsbudsjett 2026" and source["rows"] == 2 and source["status"] == "ok" and source["replaceable"]


def test_several_files_and_a_new_file_for_one(project):  # noqa: F811
    with client_for(project) as c:
        add(c, BUDGET, "Budsjett")
        add(c, "Ordrenr;Beløp\n1;10,50\n2;20\n".encode(), "Ordre")
        body = choose(c)
        upload(c, body, BUDGET)
        r = answer(c, body, "continue", {"fields": {"file": "x", "name": "budsjett"}})
        assert r.status_code == 400 and "name" in r.json()["field_errors"]
        first = stored(project)
        assert len([f for f in first if f.startswith("sheet_")]) == 2

        body = start(c, "new_source", source="sheet_ordre")
        assert body["step"]["state"] == "upload" and [f["name"] for f in body["step"]["props"]["fields"]] == ["file"]
        # The columns have moved, one is new, and a type the user can see is kept.
        upload(c, body, "Dato;Beløp;Ordrenr\n01.01.2026;5;3\n".encode())
        body = step_to(c, body, "continue", {"fields": {"file": "ny.csv"}}, expect="preview")
        body = finish(c, body)
        assert query("SELECT * FROM landing.sheet_ordre")[0][1:] == (5, "3")
        body = start(c, "new_source", source="sheet_ordre")
        upload(c, body, "Dato;Beløp;Ordrenr\n01.01.2026;5;3\n".encode())
        body = step_to(c, body, "continue", {"fields": {"file": "ny.csv"}}, expect="preview")
        step_to(c, body, "load", {}, expect="source_done")  # nobody is asked twice about the same columns
        assert query("SELECT count(*) FROM landing.sheet_budsjett") == [(2,)]
        assert query("SELECT count(*) FROM bronze.sheet_ordre WHERE dato IS NOT NULL") == [(1,)]
        now = stored(project)
        assert len([f for f in now if f.startswith("sheet_")]) == 2 and now != first, "the old file is gone"

        # The generated scripts load the same files again on their own.
        for name in ("sheet_ordre", "sheet_budsjett"):
            query(f"DELETE FROM landing.{name}")
            from havn.server.wizard_runtime import ServerRuntime

            assert ServerRuntime().run_script(f"ingest/connector_{name}.py", {"username": "local", "role": "admin"})["status"] == "success"
        assert query("SELECT count(*) FROM landing.sheet_budsjett") == [(2,)]
        assert "root" not in yaml.safe_load((project / "project.yml").read_text())["connections"]["sheet_ordre"]


def test_a_source_that_has_shares_goes_on_having_them(project):  # noqa: F811
    data = b"Vare;Margin\nA;25 %\nB;12,5 %\n"

    def again(c) -> None:
        body = start(c, "new_source", source="sheet_varer")
        upload(c, body, data)
        finish(c, step_to(c, body, "continue", {"fields": {"file": "ny.csv"}}, expect="preview"))

    with client_for(project) as c:
        add(c, data, "Varer")
        again(c)
        assert query("SELECT margin_percent FROM landing.sheet_varer ORDER BY 1") == [(Decimal("12.50"),), (Decimal("25.00"),)]
        # What is remembered of one that was connected before percentages were kept in percent.
        memory = project / ".havn/wizard/connections.json"
        known = json.loads(memory.read_text())
        assert '"percent": ["Margin"]' in json.dumps(known)
        memory.write_text(json.dumps(known).replace('"percent": ["Margin"]', '"other": []'))
        again(c)
        assert query("SELECT margin FROM landing.sheet_varer ORDER BY 1") == [(Decimal("0.125"),), (Decimal("0.250"),)]


def test_a_new_file_without_a_column_that_is_used(project):  # noqa: F811
    with client_for(project) as c:
        add(c, "Gruppe;Beløp;Tekst\nA;10,50;x\n".encode(), "Ordre")

        def replace(data: str) -> dict:
            body = start(c, "new_source", source="sheet_ordre")
            upload(c, body, data.encode())
            return step_to(c, body, "continue", {"fields": {"file": "ny.csv"}}, expect="preview")

        body = replace("Gruppe;Beløp\nB;1\n")
        assert "Tekst" in body["step"]["props"]["notes"][0]["text"] and "load" in [a["id"] for a in body["step"]["actions"]]
        finish(c, body)

        (project / "transform/gold/mine.sql").write_text("@config materialized=table\n\nSELECT gruppe, sum(belop) AS n FROM bronze.sheet_ordre GROUP BY 1\n")
        # A change of type: what is built on the old rows is built again with the new ones.
        finish(c, replace("Gruppe;Beløp\nC;7,25\nC;1\n"))
        assert query("SELECT * FROM gold.mine") == [("C", Decimal("8.25"))]
        body = replace("Gruppe;Tekst\nB;1\n")
        assert "Beløp" in body["step"]["props"]["notes"][0]["text"] and "load" not in [a["id"] for a in body["step"]["actions"]]
        assert query("SELECT DISTINCT gruppe FROM landing.sheet_ordre") == [("C",)]


def test_another_header_row_and_sheet(project):  # noqa: F811
    with client_for(project) as c:
        body = to_preview(c, BUDGET)
        body = step_to(c, body, "reread", {"header": "0"}, expect="preview")
        assert body["step"]["props"]["choices"][0]["label"] == "Column 1" and body["step"]["props"]["row_count"] == 4
        assert answer(c, body, "reread", {"header": "99"}).status_code == 400
        body = step_to(c, body, "reread", {"header": "3"}, expect="preview")
        assert body["step"]["props"]["row_count"] == 2

        finish(c, body)


def grid(*rows) -> str:
    """The XML of a sheet with ``rows``: text as text, numbers as numbers."""
    out = ""
    for n, row in enumerate(rows, 1):
        cells = "".join(f'<c r="{"ABCDEF"[i]}{n}"><v>{v}</v></c>' if isinstance(v, (int, float)) else
                        f'<c r="{"ABCDEF"[i]}{n}" t="inlineStr"><is><t>{v}</t></is></c>' for i, v in enumerate(row))
        out += f'<row r="{n}">{cells}</row>'
    return out


def book(*names, **more) -> bytes:
    """A workbook with one sheet for each month in ``names``, and the sheets in ``more``."""
    months = {m: grid(["Kunde", "Beløp"], ["A", i], [f"Bare {m}", i * 10]) for i, m in enumerate(names, 1)}
    return xlsx({**months, **more}, [])


def test_a_workbook_with_several_sheets(project):  # noqa: F811
    prices = grid(["Vare", "Pris"], ["Hammer", 199], ["Sag", 249])
    with client_for(project) as c:
        body = to_preview(c, book("Jan", "Feb", Priser=prices, Tom=grid()), "Salg", "salg.xlsx", expect="choose_sheets")
        props = body["step"]["props"]
        assert [o["label"] for o in props["options"]] == props["selected"] == ["Jan", "Feb", "Priser"]
        assert "2 rows" in props["options"][2]["description"] and "Vare, Pris" in props["options"][2]["description"]
        assert "Tom" in body["step"]["body"] and props["toggle"]["value"] is True and "Jan, Feb" in props["toggle"]["help"]

        body = step_to(c, body, "continue", {"selected": props["selected"], "together": True}, expect="preview")
        assert "(1 of 2)" in body["step"]["title"] and body["step"]["props"]["row_count"] == 4
        body = step_to(c, body, "next", {}, expect="preview")
        assert "Priser" in body["step"]["title"] and body["step"]["props"]["header"]["value"] == "1"
        done = finish(c, body)
        assert "6 rows" in done["step"]["props"]["text"]
        assert query("SELECT * FROM bronze.sheet_salg_jan ORDER BY sheet DESC, belop") == [
            ("A", 1, "Jan"), ("Bare Jan", 10, "Jan"), ("A", 2, "Feb"), ("Bare Feb", 20, "Feb")]
        assert query("SELECT * FROM bronze.sheet_salg_priser ORDER BY 1") == [("Hammer", 199), ("Sag", 249)]
        (source,) = c.get("/api/simple/home").json()["sources"]
        assert source["label"] == "Salg" and source["rows"] == 6

        # A new month in the next file joins the others, in the same table.
        body = start(c, "new_source", source="sheet_salg")
        upload(c, body, book("Jan", "Feb", "Mars", Priser=prices), "salg.xlsx")
        body = step_to(c, body, "continue", {"fields": {"file": "salg.xlsx"}}, expect="choose_sheets")
        assert body["step"]["props"]["selected"] == ["Jan", "Feb", "Priser"]
        body = step_to(c, body, "continue", {"selected": ["Jan", "Feb", "Mars", "Priser"], "together": True}, expect="preview")
        finish(c, body)
        assert query("SELECT DISTINCT sheet FROM landing.sheet_salg_jan ORDER BY 1") == [("Feb",), ("Jan",), ("Mars",)]
        assert relations("landing") == {"sheet_salg_jan", "sheet_salg_priser"}

        # The same choice stands on the source's own page, without a new file.
        body = settle(c, start(c, "source_tables", source="sheet_salg"))
        assert body["step"]["state"] == "choose_sheets" and body["step"]["props"]["selected"] == ["Jan", "Feb", "Mars", "Priser"]
        finish(c, step_to(c, body, "continue", {"selected": ["Jan", "Feb"], "together": True}, expect="preview"))
        assert relations("landing") == relations("bronze") == {"sheet_salg_jan"}
        assert not (project / "transform/bronze/sheet_salg_priser.sql").exists()

        from havn.server.wizard_runtime import ServerRuntime

        assert ServerRuntime().run_script("ingest/connector_sheet_salg.py", {"username": "local", "role": "admin"})["status"] == "success"
        step_to(c, start(c, "remove_source", source="sheet_salg"), "remove", expect="removed")
        assert not relations("landing") and not relations("bronze") and stored(project) == []


def test_a_line_of_totals_on_each_sheet_is_said(project):  # noqa: F811
    month = grid(["Kunde", "Beløp"], ["A", 10], ["B", 20], ["Sum", 30])
    with client_for(project) as c:
        body = to_preview(c, xlsx({"Jan": month, "Feb": month}, []), "Salg", "salg.xlsx", expect="choose_sheets")
        body = step_to(c, body, "continue", {"selected": ["Jan", "Feb"], "together": True}, expect="preview")
        props = body["step"]["props"]
        assert props["row_count"] == 4 and any("counted twice" in n["text"] for n in props["notes"]), props["notes"]
        assert "Left out: 2 rows of totals." in body["step"]["body"]


def rota(names: list[str], *rows) -> str:
    return grid(["Vaktliste 2026"], names, *rows, ["Sum", "", "", "", 20])


def shifts() -> bytes:
    """Two sheets with the same list under headers that are written a little differently, as people keep them."""
    first = rota(["Navn", "Fødselsnummer", "Dato", "Avdeling", "Timer"],
                 ["Kari Nordmann", "01010112345", "1/7-26", "Butikk", "7:30"], ["Ola Hansen", "02020223456", "02.07.2026", "butikk", 7.5],
                 *[["Kari Nordmann", "01010112345", f"{d}.07.2026", "Butikk", "7,5"] for d in range(3, 12)])
    second = rota(["Ansatt navn", "Fødselsnr.", "Dato vakt", "Avd.", "Ant. timer"],
                  ["Ola Hansen", "02020223456", "1/10-26", "Lager", "4:15"], ["Ola Hansen", "02020223456", "02.10.2026", "Lager", 5])
    return xlsx({"Jul-Sep": first, "Okt-Nov": second}, [])


def test_a_list_kept_by_hand_is_read_as_a_person_reads_it(project):  # noqa: F811
    with client_for(project) as c:
        body = to_preview(c, shifts(), "Vaktliste", "vaktliste.xlsx", expect="choose_sheets")
        props = body["step"]["props"]
        assert "Left out: 1 title line and 1 row of totals." in props["options"][0]["description"]
        assert "Navn, Fødselsnummer, Dato, Avdeling, Timer" in props["options"][0]["description"], "every column is named"
        assert props["toggle"]["label"] == "The sheets look alike. Put them together in one table?"
        assert "Navn and Ansatt navn; Fødselsnummer and Fødselsnr.; Dato and Dato vakt" in props["toggle"]["help"]

        body = step_to(c, body, "continue", {"selected": ["Jul-Sep", "Okt-Nov"], "together": True}, expect="preview")
        props = body["step"]["props"]
        assert "13 rows. Left out: 2 title lines and 2 rows of totals." in body["step"]["body"]
        assert [x["name"] for x in props["columns"] if x.get("private")] == ["Navn", "Fødselsnummer"]
        by = {x["key"]: x for x in props["choices"]}
        assert by["Dato"]["kind"] == "date" and by["Dato"]["ways"]["date"] == 2 and by["Dato"]["misfits"]["date"] == 0
        assert by["Timer"]["kind"] == "number" and by["Timer"]["hours"] == ["7:30", 7.5]
        assert by["Avdeling"]["spellings"] == [["Butikk", "butikk"]]
        assert by["Fødselsnummer"]["kind"] == "skip" and by["Fødselsnummer"]["birth"]
        assert by["Navn"]["unread"]["number"][0] == {"sheet": "Jul-Sep", "row": 3, "text": None}, "what is covered is not written beside it"
        assert by["Dato"]["unread"]["number"][-1]["sheet"] == "Jul-Sep"

        finish(c, body)
        kept = "".join(f.read_text() for f in (project / ".havn/wizard/sessions").glob("*.json"))
        assert not re.search(r"\b\d{6} ?\d{5}\b", kept), "the numbers of the preview do not stay behind in the session"
        assert "fodselsnummer" not in [r[0] for r in query("DESCRIBE landing.sheet_vaktliste")]
        assert query("SELECT CAST(dato AS VARCHAR), timer, sheet FROM landing.sheet_vaktliste WHERE sheet = 'Okt-Nov' ORDER BY 1") == [
            ("2026-10-01", 4.25, "Okt-Nov"), ("2026-10-02", 5, "Okt-Nov")]

        # The script that loads it again finds each sheet's own headers.
        from havn.server.wizard_runtime import ServerRuntime

        assert ServerRuntime().run_script("ingest/connector_sheet_vaktliste.py", {"username": "local", "role": "admin"})["status"] == "success"
        assert query("SELECT count(*) FROM landing.sheet_vaktliste") == [(13,)]


def test_what_the_preview_covers_is_covered_in_the_choice_of_header_row_too(project):  # noqa: F811
    with client_for(project) as c:
        body = to_preview(c, shifts(), "Vaktliste", "vaktliste.xlsx", expect="choose_sheets")
        body = step_to(c, body, "continue", {"selected": ["Jul-Sep"], "together": False}, expect="preview")
        texts = [o["label"] for o in body["step"]["props"]["header"]["options"]]
        assert any("Navn, " in x for x in texts), "the headers themselves can be read"
        assert any("•••••, •••••" in x for x in texts) and not any(re.search(r"\d{6} ?\d{5}", x) for x in texts)


def test_birth_numbers_come_in_when_somebody_says_yes(project):  # noqa: F811
    with client_for(project) as c:
        body = to_preview(c, shifts(), "Vaktliste", "vaktliste.xlsx", expect="choose_sheets")
        body = step_to(c, body, "continue", {"selected": ["Jul-Sep"], "together": False}, expect="preview")
        finish(c, body, kinds={"Fødselsnummer": "text"})
        assert query("SELECT count(DISTINCT fodselsnummer) FROM landing.sheet_vaktliste") == [(2,)]


def test_one_step_back_keeps_the_file_and_the_name(project):  # noqa: F811
    with client_for(project) as c:
        body = to_preview(c, b"Vare;Pris\nHammer;199\nSag;249\n", "Priser", "priser.csv")
        body = step_to(c, body, "back", expect="upload")
        body = step_to(c, body, "back", expect="choose_source")
        fields = step_to(c, body, "continue", {"selected": ["spreadsheet"]}, expect="upload")["step"]["props"]["fields"]
        assert [f["value"] for f in fields] == ["priser.csv", "Priser"]
        r = answer(c, choose(c), "continue", {"fields": {"name": "X"}})
        assert "Choose a file first." in r.text


def test_sheets_kept_apart(project):  # noqa: F811
    with client_for(project) as c:
        body = to_preview(c, book("Jan", "Feb"), "Salg", "salg.xlsx", expect="choose_sheets")
        finish(c, step_to(c, body, "continue", {"selected": ["Jan", "Feb"], "together": False}, expect="preview"))
        assert relations("bronze") == {"sheet_salg_jan", "sheet_salg_feb"}
        assert query("SELECT * FROM bronze.sheet_salg_feb ORDER BY 2") == [("A", 2), ("Bare Feb", 20)]


def test_a_spreadsheet_from_before_several_sheets(project):  # noqa: F811
    """Its record names one table and no parts, and a new file still goes into it."""
    with client_for(project) as c:
        add(c, "Gruppe;Beløp\nA;10,50\n".encode(), "Ordre")
        path = project / ".havn/wizard/connections.json"
        recorded = json.loads(path.read_text())
        (part,) = recorded["sheet_ordre"].pop("parts")
        recorded["sheet_ordre"].update(columns=part["columns"], kinds=part["kinds"], sheet=None, header=1)
        path.write_text(json.dumps(recorded))
        body = start(c, "new_source", source="sheet_ordre")
        upload(c, body, "Gruppe;Beløp\nB;5\n".encode())
        finish(c, step_to(c, body, "continue", {"fields": {"file": "ny.csv"}}, expect="preview"))
        assert query("SELECT gruppe FROM bronze.sheet_ordre") == [("B",)] and relations("landing") == {"sheet_ordre"}


def test_choices_for_columns(project):  # noqa: F811
    with client_for(project) as c:
        body = to_preview(c, b"Kode;Mest tall;Dato\nA1;5;01.01.2026\nA2;ukjent;02.01.2026\n", "Valg")
        assert body["step"]["props"]["choices"][1]["misfits"] == {"number": 1, "date": 2}
        for bad in ({"kinds": {"Kode": "integer"}}, {"kinds": {"Kode": "skip", "Mest tall": "skip", "Dato": "skip"}}):
            assert answer(c, body, "load", bad).status_code == 400
        finish(c, body, kinds={"Mest tall": "number", "Dato": "text"})
        assert query("SELECT * FROM bronze.sheet_valg ORDER BY 1") == [("A1", 5, "01.01.2026"), ("A2", None, "02.01.2026")]


def test_names_that_would_be_sql(project):  # noqa: F811
    header = 'Select;"a""; DROP TABLE x; --";"@config materialized=table\n@assert false";2026;select;'
    with client_for(project) as c:
        add(c, f"{header}\nx;y;z;1;w;v\n".encode(), "'; DROP SCHEMA landing; -- \n@assert false")
        (name,) = [t["name"] for t in c.get("/api/simple/tables").json()["tables"] if t["schema"] == "bronze"]
        assert name == "sheet_drop_schema_landing_assert_false"
        assert [r[0] for r in query(f"DESCRIBE bronze.{name}")] == [
            "select_col", "a_drop_table_x", "config_materialized_table_assert_false", "c_2026", "select_col_2", "column_6"]
        assert query(f"SELECT * FROM bronze.{name}") == [("x", "y", "z", 1, "w", "v")]


@pytest.mark.parametrize("data,words", [
    (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", ".xls"), (b"\x89PNG\x00\x00", "cannot be read"), (b"a;b\n", "no rows"), (b"  ", "nothing")])
def test_a_file_that_cannot_be_used(project, data, words):  # noqa: F811
    with client_for(project) as c:
        body = to_preview(c, data, expect="upload")
        assert words in body["step"]["error"]
        assert body["step"]["props"]["fields"][1]["value"] == "Salgsbudsjett 2026", "what was typed is still there"


def test_the_upload_endpoint(project, monkeypatch):  # noqa: F811
    with client_for(project) as c:
        body = choose(c)
        assert answer(c, body, "continue", {"fields": {"file": "x.csv", "name": "A"}}).json()["field_errors"]["file"]
        assert upload(c, body, b"").status_code == 400
        assert upload(c, body, BUDGET, "../../../etc/passwd").json() == {"name": "passwd", "size": len(BUDGET)}
        assert stored(project) == [body["session"]["id"]], "the server names the file"
        monkeypatch.setattr("havn.connectors.spreadsheet_reader.MAX_BYTES", 10)
        assert upload(c, body, BUDGET).status_code == 413
        monkeypatch.undo()
        assert stored(project) == [body["session"]["id"]]

        other = start(c, "new_source")
        assert upload(c, other, BUDGET).status_code == 409, "not waiting for a file"
        assert c.post("/api/wizard/sessions/ws_000000000000/upload", content=b"x").status_code == 404
        assert c.post("/api/wizard/sessions/..%2f..%2fx/upload", content=b"x").status_code in (404, 405)

        c.post(f"/api/wizard/sessions/{body['session']['id']}/cancel")
        jobs.wait(body["session"]["id"], 20)
        assert stored(project) == [], "a cancelled upload is not kept"


def test_uploads_nobody_finished_are_swept(project):  # noqa: F811
    with client_for(project) as c:
        body = choose(c)
        upload(c, body, BUDGET)
        old = body["session"]["id"]
        s = sessions.load(project, old)
        s.finished = True
        sessions.save(project, s)
        (project / ".havn/wizard/uploads/ws_00000000dead").write_bytes(b"x")
        body = choose(c)
        upload(c, body, BUDGET)
        assert stored(project) == [body["session"]["id"]]


def test_cancelling_a_new_file_halfway_leaves_the_old_one(project, monkeypatch):  # noqa: F811
    with client_for(project) as c:
        add(c, BUDGET, "Budsjett")
        before = {p: (project / p).read_bytes() for p in ("project.yml", "ingest/connector_sheet_budsjett.py")}
        files = stored(project)
        body = start(c, "new_source", source="sheet_budsjett")
        upload(c, body, b"Dato;Beloep\n01.01.2026;1\n")
        body = step_to(c, body, "continue", {"fields": {"file": "ny.csv"}}, expect="preview")
        monkeypatch.setattr("havn.engine.runner.run_script", lambda *a, **k: {"status": "error", "error": "no"})
        body = settle(c, answer(c, body, "load", {}).json())
        assert body["step"]["state"] == "problem"
        monkeypatch.undo()
        c.post(f"/api/wizard/sessions/{body['session']['id']}/cancel")
        jobs.wait(body["session"]["id"], 20)
        assert (project / "ingest/connector_sheet_budsjett.py").read_bytes() == before["ingest/connector_sheet_budsjett.py"]
        assert yaml.safe_load((project / "project.yml").read_text()) == yaml.safe_load(before["project.yml"])
        assert stored(project) == files


def test_a_new_file_can_be_dropped_before_it_is_read(project):  # noqa: F811
    with client_for(project) as c:
        add(c, BUDGET, "Budsjett")
        files = stored(project)
        rows = query("SELECT count(*) FROM landing.sheet_budsjett")[0][0]
        body = start(c, "new_source", source="sheet_budsjett")
        assert ("sources", "/simple/sources") in [(a["id"], a.get("href")) for a in body["step"]["actions"]]
        upload(c, body, b"Dato;Beloep\n01.01.2026;1\n")
        # What the front page does with a session nobody got anywhere with.
        c.post(f"/api/wizard/sessions/{body['session']['id']}/cancel?unused=true")
        jobs.wait(body["session"]["id"], 20)
        assert stored(project) == files
        assert query("SELECT count(*) FROM landing.sheet_budsjett")[0][0] == rows


def test_disconnecting_a_spreadsheet(project):  # noqa: F811
    with client_for(project) as c:
        clean = (project / "project.yml").read_text()
        add(c, BUDGET, "Budsjett")
        body = start(c, "remove_source", source="sheet_budsjett")
        assert "file" in body["step"]["props"]["text"] and "login" not in body["step"]["props"]["text"]
        step_to(c, body, "remove", expect="removed")
        assert stored(project) == [] and not (project / "transform/bronze/sheet_budsjett.sql").exists()
        assert not (project / "ingest/connector_sheet_budsjett.py").exists()
        assert not query("SELECT 1 FROM information_schema.tables WHERE table_name = 'sheet_budsjett'")
        assert "sheet_budsjett" not in (project / "project.yml").read_text(), clean
        add(c, BUDGET, "Budsjett")


def test_an_edited_view_is_left_alone(project):  # noqa: F811
    with client_for(project) as c:
        add(c, "Gruppe;Beløp\nA;10,50\n".encode(), "Ordre")
        view = project / "transform/bronze/sheet_ordre.sql"
        view.write_text(view.read_text() + "WHERE belop > 1\n")
        body = start(c, "new_source", source="sheet_ordre")
        upload(c, body, "Gruppe;Beløp\nB;5\n".encode())
        finish(c, step_to(c, body, "continue", {"fields": {"file": "ny.csv"}}, expect="preview"))
        assert "WHERE belop > 1" in view.read_text() and query("SELECT gruppe FROM bronze.sheet_ordre") == [("B",)]


def test_how_many_customers_the_accounts_know(project):  # noqa: F811
    with client_for(project) as c:
        def sheet_of(names, orgs):
            rows = "".join(f"{n};{o}\n" for n, o in zip(names, orgs))
            return f"Kundenavn;Orgnr\n{rows}".encode()

        done = add(c, sheet_of(["Ukjent AS"], ["1"]), "Alene")
        assert "accounts" not in done["step"]["props"]["text"], "no accounts to compare with yet"
        connect_sample(c)
        known = query("SELECT customer_name, org_number FROM bronze.acc_customer WHERE org_number IS NOT NULL ORDER BY 1 LIMIT 3")
        names = [f"  {known[0][0].upper()} ", known[1][0], known[1][0], "Finnes Ikke AS"]
        orgs = [f"{known[0][1][:3]} {known[0][1][3:6]} {known[0][1][6:]}", f"NO {known[1][1]} MVA", known[2][1], "000"]
        text = add(c, sheet_of(names, orgs), "Kunder")["step"]["props"]["text"]
        assert "2 of 3 customer names in Kunder are in the accounts." in text
        assert "3 of 4 organisation numbers in Kunder are in the accounts." in text and "Alene" not in text


def test_connecting_the_accounts_later_tells_too(project):  # noqa: F811
    with client_for(project) as c:
        add(c, "Kunde;Beløp\nUkjent AS;1\n".encode(), "Ordre")
        body = step_to(c, start(c, "new_source"), "continue", {"selected": ["demo_accounting"]}, expect="choose_tables")
        body = load_tables(c, body)
        assert "0 of 1 customer names in Ordre are in the accounts." in body["step"]["props"]["text"]


def test_a_locked_user_may_upload_and_so_may_an_editor(project):  # noqa: F811
    from havn.engine.wizard.access import simple_only_may_open

    assert simple_only_may_open("/api/wizard/sessions/ws_0123456789ab/upload") and simple_only_may_open("/api/simple/tables")
    with client_for(project) as c:
        body = choose(c)
    from havn.engine.wizard import flows

    class Rt:
        project_dir = project

    spreadsheet.check_can_upload(Rt(), body["session"]["id"], {"username": body["session"]["user"], "role": "editor"})
    with pytest.raises(flows.Forbidden):
        spreadsheet.check_can_upload(Rt(), body["session"]["id"], {"username": body["session"]["user"], "role": "viewer"})
    with pytest.raises(sessions.SessionNotFound):
        spreadsheet.check_can_upload(Rt(), body["session"]["id"], {"username": "someone", "role": "editor"})
    assert json.dumps(body)


def test_an_editor_adds_her_own_file_and_asks_for_the_rest(project, monkeypatch):  # noqa: F811
    import havn.server.app as server_app
    from havn.server.deps import get_shared_conn
    from tests.people import authenticate, create_user

    with client_for(project) as c:
        cur = get_shared_conn().cursor()
        tokens = {}
        for name, role, shown in (("kari", "admin", "Kari Nordmann"), ("sam", "editor", "Samira"), ("ed", "editor", "Ed")):
            create_user(cur, name, "long-enough-pass-1", role, shown)
            tokens[name] = authenticate(cur, name, "long-enough-pass-1")
        cur.close()
        monkeypatch.setattr(server_app, "AUTH_ENABLED", True)

        def as_(name: str) -> None:
            c.headers["Authorization"] = f"Bearer {tokens[name]}"

        as_("sam")
        body = start(c, "new_source")
        assert [o["id"] for o in body["step"]["props"]["options"]] == ["spreadsheet", "ask"]
        # Nobody gets past the choice by naming a system instead.
        assert answer(c, body, "continue", {"selected": ["tripletex"]}).status_code == 400
        body = step_to(c, body, "continue", {"selected": ["ask"]}, expect="ask_admin")
        assert "Kari Nordmann" in body["step"]["body"]
        body = step_to(c, body, "send", {"fields": {"what": " Tripletex  "}}, expect="asked_admin")
        assert "Kari Nordmann" in body["step"]["props"]["text"]
        assert c.get("/api/simple/home").json()["asked"] == []
        assert c.get("/api/simple/data-use").json()["administrators"] == "Kari Nordmann"

        add(c, BUDGET, "Budsjett")
        (source,) = c.get("/api/simple/home").json()["sources"]
        assert source["mine"] and source["rows"] == 2
        new = {"kind": "new_source", "source": "sheet_budsjett"}
        assert start(c, "new_source", source="sheet_budsjett")["step"]["state"] == "upload"
        as_("ed")
        assert not c.get("/api/simple/home").json()["sources"][0]["mine"]
        for kind in ("new_source", "remove_source", "source_tables"):
            assert c.post("/api/wizard/sessions", json={**new, "kind": kind}).status_code == 403, kind

        as_("kari")
        (ask,) = c.get("/api/simple/home").json()["asked"]
        assert (ask["name"], ask["what"]) == ("Samira", "Tripletex")
        as_("ed")
        assert c.delete(f"/api/simple/asked/{ask['id']}").status_code == 403
        as_("kari")
        assert c.delete(f"/api/simple/asked/{ask['id']}").status_code == 200
        assert c.get("/api/simple/home").json()["asked"] == []
        assert "tripletex" in [o["id"] for o in start(c, "new_source")["step"]["props"]["options"]]

        as_("sam")
        body = start(c, "remove_source", source="sheet_budsjett")
        body = settle(c, answer(c, body, "remove").json())
        assert body["step"]["state"] == "removed" and c.get("/api/simple/home").json()["sources"] == []


def test_how_often_says_that_a_file_does_not_change_by_itself(monkeypatch):
    from types import SimpleNamespace

    from havn.engine.wizard.copy import t
    from havn.engine.wizard.flows.question import schedule

    ctx = SimpleNamespace(locale="nb", data={}, t=lambda key, **v: t(key, "nb", **v),
                          rt=SimpleNamespace(project_dir=Path("."), config=lambda: None, read_cursor=nullcontext))
    file, system = {"connector": "spreadsheet", "label": "Vakter"}, {"connector": "tripletex", "label": "Tripletex"}
    monkeypatch.setattr("havn.engine.wizard.meetings.meeting_schedule.scheduler_runs", lambda cur: True)
    monkeypatch.setattr(schedule, "schedule_timezone", lambda config: "Europe/Oslo")

    def asked(**sources) -> dict:
        monkeypatch.setattr(schedule, "_feeding", lambda ctx: sources)
        monkeypatch.setattr(schedule, "_unknown_scripts", lambda ctx: [])
        monkeypatch.setattr(schedule, "names_of_sources", lambda ctx: ", ".join(e["label"] for e in sources.values()))
        return schedule.schedule_step(ctx)

    alone, both, neither = asked(a=file), asked(a=file, b=system), asked(b=system)
    assert "Tallene kommer fra en fil: Vakter. De endres når du laster opp en ny" in alone["body"]
    assert alone["props"]["selected"] == "manual" and len(alone["props"]["options"]) == 4
    assert "Vakter er lastet opp som fil, og endres bare når du laster opp en ny." in both["body"] and both["props"]["selected"] == "daily"
    assert "fil" not in neither["body"]


def test_what_came_in_can_be_ticked_off(project):  # noqa: F811
    with client_for(project) as c:
        add(c, "Dato;Varegruppe;Beløp;År\n01.01.2026;A;10,50;2026\n01.02.2026;B;20;2026\nSum;;30,50;\n".encode(), "Budsjett")
        (t,) = c.get("/api/simple/sources/sheet_budsjett/contents").json()["tables"]
        assert (t["label"], t["rows"], t["first"], t["last"]) == ("Budsjett", 2, "2026-01-01", "2026-02-01")
        assert t["sums"] == [{"column": "belop", "label": "Beløp", "sum": 30.5}], "a year is not added up"
        assert c.get("/api/simple/sources/nothing/contents").status_code == 404
        (row,) = [x for x in c.get("/api/tables/contents").json() if x["schema"] == "landing"]
        assert (row["name"], row["rows"], row["columns"], row["last"]) == ("sheet_budsjett", 2, 4, "2026-02-01") and row["built_at"]


def test_the_numbers_of_people_and_orders_are_not_added_up(project):  # noqa: F811
    with client_for(project) as c:
        add(c, "Montør;Ordre;Vekt;Antall\n1091;5001;2,5;3\n1092;5002;1;4\n".encode(), "Oppdrag")
        (t,) = c.get("/api/simple/sources/sheet_oppdrag/contents").json()["tables"]
        assert [(s["column"], s["sum"]) for s in t["sums"]] == [("vekt", 3.5), ("antall", 7)]


def test_the_ledger_says_its_vouchers_and_its_debit_and_credit():
    import duckdb

    from havn.engine.wizard.sources.what_came_in import table_contents

    conn = duckdb.connect()
    conn.execute("CREATE TABLE posting AS SELECT * FROM (VALUES (DATE '2025-12-31', 7, 100.5), (DATE '2025-12-31', 7, -100.5), "
                 "(DATE '2026-01-02', 7, 20), (DATE '2026-01-02', 7, -20)) t(posting_date, voucher_number, amount)")
    got = table_contents(conn, "main", "posting", lambda sql: {"rows": conn.execute(sql).fetchall()})
    assert (got["rows"], got["vouchers"], float(got["debit"]), float(got["credit"])) == (4, 2, 120.5, -120.5), "7 is another voucher next year"


def test_several_files_in_one_go(project):  # noqa: F811
    from havn.engine.row_policies import create_row_policy, load_row_policies
    from havn.server.deps import get_shared_conn
    from tests.people import create_user

    with client_for(project) as c:
        cur = get_shared_conn().cursor()
        create_user(cur, "per", "long-enough-pass-1", "viewer", "Per Hauge")
        cur.execute("CREATE SCHEMA landing")
        cur.execute("CREATE TABLE landing.old AS SELECT 1 AS n")
        create_row_policy(cur, schema_name="landing", table_name="old", filter_sql="false", applies_to_users=["per"])
        body = choose(c)
        at = f"/api/wizard/sessions/{body['session']['id']}/upload"
        for i, (name, data) in enumerate((("Budsjett.csv", BUDGET), ("tom.csv", b"a;b\r\n"), ("vakt_liste.csv", b"dag;navn\r\n1;x\r\n"),
                                          ("vakt liste.csv", b"dag;navn\r\n1;x\r\n2;y\r\n"))):
            assert c.post(at, params={"name": name, "more": i > 0}, content=data).status_code == 200
        assert len(stored(project)) == 4
        body = step_to(c, body, "continue", {"fields": {"file": "Budsjett.csv", "name": "Budsjett"}}, expect="preview")
        assert "Budsjett (" in body["step"]["title"] and "1" in body["step"]["title"] and "4" in body["step"]["title"]

        def through(body: dict) -> dict:
            return save_columns(c, settle(c, answer(c, body, "load", {}).json()))

        body = through(body)
        assert body["step"]["state"] == "upload" and body["step"]["error"] and "Tom (" in body["step"]["title"], "one that cannot be read stops there"
        body = settle(c, answer(c, body, "skip").json())
        assert body["step"]["state"] == "preview" and "Vakt liste (" in body["step"]["title"]
        body = through(through(body))
        assert body["step"]["state"] == "source_done", body["step"]
        text = body["step"]["props"]["text"]
        assert all(w in text for w in ("Budsjett (2", "Vakt liste (1", "Vakt liste 2 (2", "Tom", "Per Hauge")), text
        assert not [p for p in stored(project) if p.startswith("ws_")], "nothing is left waiting"
        assert sum(p["applies_to_users"] == ["per"] for p in load_row_policies(cur)) == 4, "each of them is closed to Per"
        cur.close()


def test_files_that_wait_go_with_the_session(project):  # noqa: F811
    with client_for(project) as c:
        body = choose(c)
        at = f"/api/wizard/sessions/{body['session']['id']}/upload"
        for more in (False, True, True):
            assert c.post(at, params={"name": "a.csv", "more": more}, content=BUDGET).status_code == 200
        assert len(stored(project)) == 3
        assert c.post(at, params={"name": "b.csv"}, content=BUDGET).status_code == 200
        assert len(stored(project)) == 1, "a new choice replaces all of them"
        assert c.post(at, params={"name": "c.csv", "more": True}, content=BUDGET).status_code == 200
        c.post(f"/api/wizard/sessions/{body['session']['id']}/cancel")
        jobs.wait(body["session"]["id"], 20)
        assert stored(project) == []
