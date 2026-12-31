"""Flow new_export and the simple view's exports: described in words, previewed, saved, run and scheduled."""

from __future__ import annotations

import json

from tests.test_simple_api import h, serve, world  # noqa: F401 - fixture
from tests.test_wizard_new_question import Scripted, connect_sample, step_to
from tests.test_wizard_new_source import (  # noqa: F401 - fixtures
    NoModel,
    answer,
    client_for,
    project,
    provider,
    query,
)

SCRIPT = '''"""Customer list

All customers in one Excel file.
"""
# @havn: isolate=true
import os
from havn.files import write_xlsx

rows = db.execute("SELECT {select} FROM {table} ORDER BY 1").fetchall()
n = write_xlsx(out / "{file}.xlsx", {columns}, rows)
{extra}
print(f"{file}.xlsx with {{n}} rows")
'''


def written(extra: str = "", file: str = "customers", **more):
    """A model's answer: a script over the first table it was told about."""

    def reply(payload: dict) -> dict:
        table = next(t for t in payload["tables"] if "customer" in t["table"])
        script = SCRIPT.format(table=table["table"], select=", ".join(table["columns"]), extra=extra, file=file,
                               columns=[c.capitalize() for c in table["columns"]])
        return {"title": "Customer list", "summary": "All customers in one Excel file.", "name": "customer_list",
                "script": script, "secrets": [], "question": None, **more}

    return reply


def start(c, text: str = "an Excel file with all customers", expect: str = "preview") -> dict:
    r = c.post("/api/wizard/sessions", json={"kind": "new_export", "locale": "en"})
    assert r.status_code == 200, r.text
    assert r.json()["step"]["state"] == "describe"
    return step_to(c, r.json(), "continue", {"selected": []}, text=text, expect=expect)


def kinds(step: dict, kind: str) -> list[dict]:
    return [c for c in step["props"]["children"] if c["kind"] == kind]


def test_an_export_from_a_sentence(project, provider):  # noqa: F811
    fake = provider["p"] = Scripted(write_export=[written()])
    with client_for(project) as c:
        connect_sample(c)
        body = start(c)
        (call,) = fake.calls
        assert call["payload"]["text"] == "an Excel file with all customers"
        assert all(set(t) <= {"table", "source", "columns", "description", "column_descriptions"} for t in call["payload"]["tables"]), "names and what is written of them, never a value"

        step = body["step"]
        (table,) = kinds(step, "table")
        assert table["title"] == "customers.xlsx" and table["rows"] and "rows" in table["caption"]
        assert any("From the trial run: customers.xlsx with" in n["value"] for n in kinds(step, "note"))
        assert "db.execute" not in json.dumps(step), "the script is not what a simple-view user reads"
        assert not list((project / "export").glob("*.py")) and not (project / "output").exists(), "nothing is saved yet"

        done = step_to(c, body, "save", expect="export_done")
        assert done["step"]["props"]["forward"] == "/simple/exports/customer_list?made=1"
        saved = project / "export/customer_list.py"
        assert "# @havn: isolate=true" in saved.read_text()
        assert (project / "output/customer_list/customers.xlsx").is_file()
        assert query("SELECT status FROM _havn.run_log WHERE run_type = 'export'") == [("success",)]

        assert c.put("/api/simple/exports/customer_list/schedule", json={"selected": "weekly"}).status_code == 200
        job = (project / "orchestration/export-customer-list.yml").read_text()
        assert "export/customer_list.py" in job and "0 7 * * 1" in job

        listed = c.get("/api/simple/exports").json()
        (card,) = listed["exports"]
        assert (card["name"], card["title"], card["schedule"]) == ("customer_list", "Customer list", "weekly")
        assert card["last_run"]["status"] == "success" and [f["name"] for f in card["files"]] == ["customers.xlsx"]
        assert listed["can"] == {"make": True, "run": True, "fetch": True, "engineer": True}

        page = c.get("/api/simple/exports/customer_list").json()
        assert "script" not in page and page["schedule"]["selected"] == "weekly"
        shown = c.post("/api/simple/exports/customer_list/preview", json={}).json()
        assert shown["ok"] and shown["children"][0]["kind"] == "table"
        got = c.get("/api/simple/exports/customer_list/files/customers.xlsx")
        assert got.status_code == 200 and got.content[:2] == b"PK"
        assert c.get("/api/simple/exports/customer_list/files/../../project.yml").status_code in (403, 404)

        r = c.put("/api/simple/exports/customer_list/schedule", json={"selected": "manual"})
        assert r.status_code == 200 and r.json()["selected"] == "manual"
        assert not (project / "orchestration/export-customer-list.yml").exists()
        assert c.put("/api/simple/exports/customer_list/schedule", json={"selected": "hourly"}).status_code == 400

        assert c.delete("/api/simple/exports/customer_list").status_code == 200
        assert not saved.exists() and not (project / "output/customer_list").exists()
        assert c.get("/api/simple/exports/customer_list").status_code == 404
        assert c.get("/api/simple/exports").json()["exports"] == []


def test_a_script_that_stops_in_the_preview_goes_back_to_the_model(project, provider):  # noqa: F811
    fake = provider["p"] = Scripted(write_export=[
        written(extra="1 / 0"),
        lambda p: {**written()(p), "script": written()(p)["script"].replace("# @havn: isolate=true\n", "")},
        written(),
    ])
    with client_for(project) as c:
        connect_sample(c)
        body = start(c)
        first, second, third = (call["payload"] for call in fake.calls)
        assert "failed" not in first
        assert "ZeroDivisionError" in second["failed"]["error"] and "1 / 0" in second["script"]
        assert "isolate=true" in third["failed"]["error"]
        assert len(kinds(body["step"], "table")) == 1


def test_three_scripts_that_stop_end_in_a_problem_and_save_nothing(project, provider):  # noqa: F811
    provider["p"] = Scripted(write_export=[written(extra="1 / 0")])
    with client_for(project) as c:
        connect_sample(c)
        body = start(c, expect="problem")
        assert "db.execute" not in json.dumps(body["step"])
        assert not list((project / "export").glob("*.py"))


def test_a_question_from_the_model_and_no_model_at_all(project, provider):  # noqa: F811
    asks = {"title": "", "summary": "", "name": "", "script": "", "secrets": [], "question": "Which system should it go to?"}
    fake = provider["p"] = Scripted(write_export=[asks, written()])
    with client_for(project) as c:
        connect_sample(c)
        body = start(c, "send the customers somewhere", expect="clarify")
        assert body["step"]["title"] == "Which system should it go to?"
        step_to(c, body, "continue", {"selected": []}, text="an Excel file is fine", expect="preview")
        assert "Which system should it go to? an Excel file is fine" in fake.calls[-1]["payload"]["text"]

        provider["p"] = NoModel()
        body = start(c, expect="describe")
        assert body["step"]["error"] and body["step"]["props"]["text"] == "an Excel file with all customers"


def test_a_key_is_asked_for_in_a_form_and_stays_out_of_the_session(project, provider):  # noqa: F811
    sends = ('if preview:\n    print(f"Would send {len(rows)} customers to Mailer")\n'
             'else:\n    print("sent with a key of", len(os.environ["MAILER_KEY"]), "characters")')
    provider["p"] = Scripted(write_export=[written(extra=sends, secrets=[{"name": "MAILER_KEY", "label": "API key for Mailer"}])])
    with client_for(project) as c:
        connect_sample(c)
        body = start(c, "send all customers to Mailer")
        notes = [n["value"] for n in kinds(body["step"], "note")]
        assert any("Would send" in n and "customers to Mailer" in n for n in notes)
        assert any("API key for Mailer" in n for n in notes)

        body = step_to(c, body, "save", expect="keys")
        (field,) = body["step"]["props"]["fields"]
        assert (field["name"], field["type"]) == ("MAILER_KEY", "secret")
        body = step_to(c, body, "save", {"fields": {"MAILER_KEY": "s3cr3t-value-1234"}}, expect="export_done")
        assert "s3cr3t-value-1234" in (project / ".env").read_text()
        stored = json.dumps(c.get(f"/api/wizard/sessions/{body['session']['id']}").json())
        assert "s3cr3t-value-1234" not in stored
        assert all("s3cr3t-value-1234" not in str(row) for row in query("SELECT * FROM _havn.run_log"))
        (log,) = query("SELECT log_output FROM _havn.run_log WHERE run_type = 'export'")
        assert "sent with a key of 17 characters" in log[0]


def test_an_export_is_changed_in_words(project, provider):  # noqa: F811
    fake = provider["p"] = Scripted(write_export=[written(), written(file="clients")])
    with client_for(project) as c:
        connect_sample(c)
        step_to(c, start(c), "save", expect="export_done")
        assert c.post("/api/wizard/sessions", json={"kind": "new_export", "locale": "en", "source": "nope"}).status_code == 404

        r = c.post("/api/wizard/sessions", json={"kind": "new_export", "locale": "en", "source": "customer_list"})
        assert r.status_code == 200 and r.json()["step"]["state"] == "change", r.text
        assert answer(c, r.json(), "continue", {"selected": []}, "").status_code == 400, "a change needs words"
        body = step_to(c, r.json(), "continue", {"selected": []}, text="call the file clients", expect="preview")
        sent = fake.calls[-1]["payload"]
        assert sent["change"] == "call the file clients" and "customers.xlsx" in sent["script"]
        assert kinds(body["step"], "table")[0]["title"] == "clients.xlsx"
        assert "customers.xlsx" in (project / "export/customer_list.py").read_text(), "not saved before the user says so"

        # Changing once more from the preview keeps the same file name.
        r = answer(c, body, "change", None, "")
        assert r.status_code == 200 and r.json()["step"]["error"]
        step_to(c, r.json(), "save", expect="export_done")
        assert "clients.xlsx" in (project / "export/customer_list.py").read_text()
        assert [p.name for p in (project / "export").glob("*.py")] == ["customer_list.py"]


def test_a_pdf_and_a_drawing_are_shown_as_they_look(project, provider):  # noqa: F811
    extra = ('from havn.files import write_pdf\n'
             'write_pdf(out / "board.pdf", "Customers", ["A", "B"], [(r[0], 1.5) for r in rows])\n'
             '(out / "chart.svg").write_text(\'<svg xmlns="http://www.w3.org/2000/svg"><script>1</script></svg>\')')
    fake = provider["p"] = Scripted(write_export=[written(extra)])
    with client_for(project) as c:
        connect_sample(c)
        body = start(c, "a PDF for the board and a chart")
        assert "libraries" in fake.calls[0]["payload"]
        pdf, drawing = kinds(body["step"], "view")
        assert (pdf["title"], pdf["view"], pdf["caption"][:11]) == ("board.pdf", "pdf", "PDF, 1 page")
        assert (drawing["title"], drawing["view"], drawing["caption"][:7]) == ("chart.svg", "image", "Picture")
        assert [t["title"] for t in kinds(body["step"], "table")] == ["customers.xlsx"]

        at = f"/api/simple/exports/previews/{pdf['token']}"
        got = c.get(f"{at}/{pdf['file']}")
        assert got.status_code == 200 and got.content.startswith(b"%PDF") and got.headers["content-type"] == "application/pdf"
        got = c.get(f"/api/simple/exports/previews/{drawing['token']}/{drawing['file']}")
        assert got.headers["content-type"].startswith("image/svg+xml")
        assert got.headers["content-security-policy"].startswith("sandbox"), "a drawing with a script in it runs none"
        assert c.get(f"/api/exports/previews/{pdf['token']}/{pdf['file']}").status_code == 200, "the engineer view reads the same"
        for path in (f"{at}/owner.json", f"{at}/9.pdf", f"/api/simple/exports/previews/{'x' * 24}/{pdf['file']}"):
            assert c.get(path).status_code == 404
        for page in pdf["pages"]:
            assert c.get(f"{at}/{page}").headers["content-type"] == "image/png"

        step_to(c, body, "save", expect="export_done")
        files = {f["name"] for f in c.get("/api/simple/exports/customer_list").json()["files"]}
        assert files == {"board.pdf", "chart.svg", "customers.xlsx"}
        pages = c.get("/api/simple/exports/customer_list/pages/board.pdf").json()["pages"]
        assert pages in (0, 1)
        if pages:
            assert c.get("/api/simple/exports/customer_list/pages/board.pdf?page=1").headers["content-type"] == "image/png"
        assert c.get("/api/simple/exports/customer_list/pages/board.pdf?page=2").status_code == 404
        assert c.get("/api/simple/exports/customer_list/pages/chart.svg").json() == {"pages": 0}
        assert c.get("/api/simple/exports/customer_list/pages/nothing.pdf").status_code == 404


def test_who_may_do_what_with_an_export(world, monkeypatch):  # noqa: F811
    project_dir = world["project"]
    (project_dir / "export/monthly.py").write_text(
        '"""Monthly figures\n\nOne CSV.\n"""\nfrom havn.files import write_csv\n'
        'write_csv(out / "figures.csv", ["n"], [(1,)])\nprint("figures.csv with 1 row")\n')
    try:
        with serve(project_dir) as c:
            assert c.get("/api/simple/exports").status_code == 401
            seen = c.get("/api/simple/exports", headers=h(world, "vi")).json()
            assert [e["name"] for e in seen["exports"]] == ["monthly"]
            assert seen["can"] == {"make": False, "run": False, "fetch": False, "engineer": True}
            for call in (lambda: c.post("/api/simple/exports/monthly/run", json={}, headers=h(world, "vi")),
                         lambda: c.post("/api/simple/exports/monthly/preview", json={}, headers=h(world, "vi")),
                         lambda: c.put("/api/simple/exports/monthly/schedule", json={"selected": "daily"}, headers=h(world, "vi")),
                         lambda: c.delete("/api/simple/exports/monthly", headers=h(world, "vi")),
                         lambda: c.post("/api/wizard/sessions", json={"kind": "new_export", "locale": "en"}, headers=h(world, "vi"))):
                assert call().status_code == 403
            assert c.post("/api/exports/preview", json={"script_path": "export/monthly.py"}, headers=h(world, "vi")).status_code == 403

            ed = h(world, "ed")
            assert c.get("/api/simple/exports", headers=ed).json()["can"]["make"] is True
            shown = c.post("/api/exports/preview", json={"script_path": "export/monthly.py"}, headers=ed).json()
            assert shown["ok"] and shown["files"][0]["name"] == "output/monthly/figures.csv"
            unsaved = c.post("/api/exports/preview", headers=ed, json={
                "script_path": "export/monthly.py", "source": 'print("typed in the editor", preview)\n'}).json()
            assert "typed in the editor True" in unsaved["output"] and unsaved["files"] == []
            assert c.post("/api/exports/preview", json={"script_path": "ingest/x.py"}, headers=ed).status_code == 400
            assert c.post("/api/exports/preview", json={"script_path": "export/../project.yml"}, headers=ed).status_code in (400, 404)
            assert not (project_dir / "output/monthly").exists()

            seen = c.post("/api/exports/preview", headers=ed, json={
                "script_path": "export/monthly.py", "source": '(out / "p.html").write_text("<h1>Figures</h1>")\n'}).json()
            view = seen["files"][0]["view"]
            kept = f"previews/{view['token']}/{view['file']}"
            mine = c.get(f"/api/exports/{kept}", headers=ed)
            assert mine.status_code == 200 and "sandbox" in mine.headers["content-security-policy"]
            assert c.get(f"/api/simple/exports/{kept}", headers=ed).status_code == 200
            assert c.get(f"/api/exports/{kept}").status_code == 401
            for other in ("vi", "admin"):
                assert c.get(f"/api/exports/{kept}", headers=h(world, other)).status_code in (403, 404), other
                assert c.get(f"/api/simple/exports/{kept}", headers=h(world, other)).status_code in (403, 404), other
    finally:
        (project_dir / "export/monthly.py").unlink()
