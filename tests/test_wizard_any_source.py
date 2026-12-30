"""Any connector through the simple view: found by name, filled in, loaded, loaded again, and told why not."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from havn.engine.wizard import failures, library
from havn.engine.wizard.flows import new_source
from tests.test_wizard_disconnect import start
from tests.test_wizard_new_question import relations, start_question, step_to
from tests.test_wizard_new_source import (  # noqa: F401 - fixtures
    Routed,
    answer,
    client_for,
    load_tables,
    project,
    provider,
    query,
    settle,
)

KEY = "nokkel-til-ordresystemet"


@pytest.fixture
def api():
    """An order system with an API: a key, pages, and rows in an envelope."""

    class Handler(BaseHTTPRequestHandler):
        key, orders, broken = KEY, 5, False

        def do_GET(self):
            path, _, qs = self.path.partition("?")
            if Handler.broken:
                return self.reply(503, {"error": "maintenance"})
            if path == "/prices.csv":
                return self.reply(200, "vare,pris\nHammer,199\nSag,249\n", "text/csv")
            if path == "/page":
                return self.reply(200, "<html>hello</html>", "text/html")
            if self.headers.get("X-Api-Key") != Handler.key:
                return self.reply(401, {"error": f"bad key {self.headers.get('X-Api-Key')}"})
            at = int(qs.removeprefix("from=") or 0)
            rows = [{"id": i, "customer": {"name": f"Kunde {i}"}, "amount": i * 10.5} for i in range(at, min(at + 2, Handler.orders))]
            more = f"{path}?from={at + 2}" if at + 2 < Handler.orders else None
            self.reply(200, {"data": rows, "links": {"next": more}})

        def reply(self, status, body, kind="application/json"):
            data = (body if isinstance(body, str) else json.dumps(body)).encode()
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    Handler.url = f"http://127.0.0.1:{server.server_port}"
    yield Handler
    server.shutdown()
    server.server_close()


def form(c) -> dict:
    body = step_to(c, start(c, "new_source"), "continue", {"selected": ["more"]}, expect="choose_more")
    return step_to(c, body, "continue", {"selected": ["rest_api"]}, expect="credentials")


def fields(api, path="/orders", key: str | None = KEY, **more) -> dict:
    return {"fields": {"source_name": "Ordresystemet", "url": api.url + path,
                       **({"auth_header": key, "key_header": "X-Api-Key"} if key else {}), **more}}


def connect(c, api) -> dict:
    body = step_to(c, form(c), "test", fields(api), expect="choose_tables")
    done = load_tables(c, body)
    assert done["step"]["state"] == "source_done", done["step"]
    return done


def test_an_api_with_a_key_and_pages(project, provider, api):  # noqa: F811
    with client_for(project) as c:
        body = form(c)
        names = [f["name"] for f in body["step"]["props"]["fields"]]
        assert names == ["source_name", "url", "auth_header", "key_header"], "three questions, not the connector's nine"
        body = step_to(c, body, "test", fields(api, key="feil-nokkel"), expect="credentials")
        assert "key" in body["step"]["error"] and "feil-nokkel" not in json.dumps(body)
        body = step_to(c, body, "test", fields(api, path="/page"), expect="credentials")
        assert "web page" in body["step"]["error"]

        body = step_to(c, body, "test", fields(api), expect="choose_tables")
        assert body["step"]["props"]["selected"] == ["ordresystemet"]
        assert [o["label"] for o in body["step"]["props"]["options"]] == ["Ordresystemet"]
        done = load_tables(c, body)
        assert "5 rows" in done["step"]["props"]["text"] and "Ordresystemet" in done["step"]["props"]["text"]
        assert query("SELECT count(*), sum(amount) FROM landing.ordresystemet") == [(5, 105.0)]
        assert KEY not in (project / "project.yml").read_text() + (project / "ingest/connector_ordresystemet.py").read_text()
        assert KEY in (project / ".env").read_text()

        # A question can read it.
        assert "ordresystemet" in {t["name"] for t in c.get("/api/simple/tables").json()["tables"]}
        assert start_question(c)["step"]["state"] == "goal"

        # A second address is a source of its own, and its name is not taken twice.
        body = step_to(c, form(c), "test", fields(api, "/prices.csv", None), expect="credentials")
        assert "Ordresystemet" in body["step"]["error"]
        body = step_to(c, body, "test", fields(api, "/prices.csv", None, source_name="Priser"), expect="choose_tables")
        load_tables(c, body)
        assert relations("landing") == {"ordresystemet", "priser"}
        assert query("SELECT * FROM landing.priser ORDER BY 1") == [("Hammer", 199), ("Sag", 249)]
        assert {s["label"] for s in c.get("/api/simple/home").json()["sources"]} == {"Ordresystemet", "Priser"}


def test_loading_again_and_a_new_login(project, provider, api):  # noqa: F811
    with client_for(project) as c:
        connect(c, api)
        api.orders = 8
        done = settle(c, start(c, "load_source", source="ordresystemet"))
        assert done["step"]["state"] == "loaded" and "8 rows" in done["step"]["props"]["text"], done["step"]

        api.key = "en-ny-nokkel"
        for _ in range(4):  # more times than a schedule is let through, which must not stop a person
            body = settle(c, start(c, "load_source", source="ordresystemet"))
            assert body["step"]["state"] == "load_failed"
        assert "did not accept the key" in body["step"]["props"]["text"] and KEY not in json.dumps(body)
        assert [a["id"] for a in body["step"]["actions"]] == ["sources", "login", "retry"]
        (source,) = c.get("/api/simple/home?locale=en").json()["sources"]
        assert source["status"] == "failed" and "did not accept the key" in source["problem"] and source["has_login"] and not source["has_tables"]
        assert query("SELECT count(*) FROM landing.ordresystemet") == [(8,)], "the last rows stay"

        body = answer(c, body, "login").json()
        step = body["step"]
        assert step["state"] == "credentials" and "source_name" not in [f["name"] for f in step["props"]["fields"]]
        kept = {f["name"]: f.get("value") for f in step["props"]["fields"]}
        assert kept["url"] == api.url + "/orders" and kept["key_header"] == "X-Api-Key" and not kept["auth_header"]
        body = step_to(c, body, "test", {"fields": {**{k: v for k, v in kept.items() if v}, "auth_header": "en-ny-nokkel"}}, expect="choose_tables")
        done = settle(c, answer(c, body, "continue", {"selected": body["step"]["props"]["selected"]}).json())
        assert done["step"]["state"] == "source_done", "the same columns are not asked about twice"
        (source,) = c.get("/api/simple/home").json()["sources"]
        assert source["status"] == "ok" and source["problem"] is None
        assert settle(c, start(c, "load_source", source="ordresystemet"))["step"]["state"] == "loaded"


def test_a_load_that_fails_on_the_way_in_changes_nothing(project, provider, api):  # noqa: F811
    with client_for(project) as c:
        before = (project / "project.yml").read_text()
        body = step_to(c, form(c), "test", fields(api), expect="choose_tables")
        api.broken = True
        body = settle(c, answer(c, body, "continue", {"selected": ["ordresystemet"]}).json())
        assert body["step"]["state"] == "problem" and "Ordresystemet" in body["step"]["props"]["details"]
        assert (project / "project.yml").read_text() == before and not list((project / "ingest").iterdir())
        assert not relations("landing") and c.get("/api/simple/home").json()["sources"] == []
        # The way back out leaves nothing either, and trying again when it works does.
        api.broken = False
        body = settle(c, answer(c, body, "retry").json())
        assert body["step"]["state"] in ("column_review", "source_done"), body["step"]
        c.post(f"/api/wizard/sessions/{body['session']['id']}/cancel")
        from havn.engine.wizard import jobs

        jobs.wait(body["session"]["id"], 20)
        assert KEY not in (project / ".env").read_text() and not list((project / ".havn/wizard/staged").iterdir())


@pytest.mark.parametrize("typed,connector", [
    ("Postgres", "postgres"), ("vi har en postgresql-database", "postgres"), ("Shopify", "shopify"), ("HubSpot CRM", "hubspot"),
    ("Google Sheets", "google_sheets"), ("en mysql database", "mysql"), ("api", "rest_api"), ("Fiken", None), ("api og stripe", "stripe")])
def test_a_connector_is_found_by_its_name(typed, connector):
    assert new_source.named(typed) == connector


def test_every_offered_connector_has_a_form_in_both_languages(project, provider):  # noqa: F811
    from havn.engine.connector import CONNECTORS

    offered = {s.connector for s in new_source._offered()}
    assert offered | {"webhook", "csv"} == {n for n in CONNECTORS if n != "fake_secret"}, "a webhook waits for others, and a CSV is uploaded or has an address"
    with client_for(project) as c:
        for src in new_source._offered():
            if src.connector == "spreadsheet":
                continue  # it has steps of its own
            assert {f["name"] for f in src.fields or []} <= {p.name for p in new_source._connector(src.connector).params}, src.connector
            required = {p.name for p in new_source._connector(src.connector).params if p.required and p.default is None}
            asked = {f["name"] for f in src.fields or []} | set(src.config or {}) | ({"table_name"} if src.one_table else set())
            assert required <= asked, (src.connector, required - asked)
            texts = [src.label, src.description, *(f["label"] for f in src.fields or []), *src.errors.values(),
                     *(words for table in src.tables.values() for words in table.values())]
            for words in texts:
                assert words.get("nb") and words.get("en"), (src.connector, words)
        body = start(c, "new_source")
        assert [o["id"] for o in body["step"]["props"]["options"]][:4] == ["demo_accounting", "demo_webshop", "tripletex", "spreadsheet"]


def test_a_system_havn_does_not_know(project, provider):  # noqa: F811
    provider["p"] = Routed({"decision": "unsupported"})
    with client_for(project) as c:
        body = settle(c, answer(c, start(c, "new_source"), "continue", {"selected": []}, text="Fiken").json())
        step = body["step"]
        assert step["state"] == "unsupported" and "Fiken" in step["props"]["text"] and "sample" not in json.dumps(step).lower()
        assert [a["id"] for a in step["actions"] if a["kind"] == "primary"] == ["upload"] and "api" in [a["id"] for a in step["actions"]]
        assert step_to(c, body, "upload", expect="upload")


def test_a_package_that_is_missing_is_named(project, provider, monkeypatch):  # noqa: F811
    monkeypatch.setattr(library.SourceDef, "missing_package", lambda self: "snowflake-connector-python" if self.connector == "snowflake" else None)
    with client_for(project) as c:
        body = settle(c, answer(c, start(c, "new_source"), "continue", {"selected": []}, text="Snowflake").json())
        assert body["step"]["state"] == "unsupported" and "snowflake-connector-python" in body["step"]["props"]["text"]


@pytest.mark.parametrize("error,code", [
    ("IO Error: could not translate host name \"db\" to address", "unreachable"), ("HTTP Error 401: Unauthorized", "refused"),
    ("FATAL: password authentication failed for user \"kari\"", "refused"), ("HTTP Error 503: x", "their_error"),
    ("KeyError: 'x'", None)])
def test_causes(error, code):
    assert failures.cause(error) == code
    for locale in ("nb", "en"):
        said = failures.explain("postgres", error, locale, source="Databasen")
        assert (said is None) == (code is None) and "kari" not in str(said)


def test_the_sheets_of_a_spreadsheet_are_chosen_like_tables(project, provider, monkeypatch):  # noqa: F811
    import io
    from urllib.parse import parse_qs, urlparse

    from tests.test_spreadsheet_reader import xlsx

    have = {"Kjøp 2026": b"vare,sum\nHammer,199\nSag,249\n", "Mål": b"uke,timer\n7,30\n", "Notater": b"\n"}
    book, asked = xlsx(dict.fromkeys(have, "")), []

    def google(url, timeout=None):
        if "/export" in url:
            return io.BytesIO(book)
        sheet = parse_qs(urlparse(url).query).get("sheet", [""])[0]
        asked.append(sheet)
        return io.BytesIO(have.get(sheet, have["Kjøp 2026"]))

    monkeypatch.setattr("urllib.request.urlopen", google)
    with client_for(project) as c:
        body = step_to(c, start(c, "new_source"), "continue", {"selected": ["google_sheets"]}, expect="credentials")
        body = step_to(c, body, "test", {"fields": {"source_name": "Budsjett", "spreadsheet_id":
                                         "https://docs.google.com/spreadsheets/d/1BxiMVs0XRA5nFMdKvBdBZ/edit#gid=5"}}, expect="choose_tables")
        props = body["step"]["props"]
        assert [o["label"] for o in props["options"]] == list(have) and props["selected"] == [f"budsjett: {n}" for n in have]
        done = load_tables(c, body, props["selected"])
        assert done["step"]["state"] == "source_done", done["step"]
        assert "Notater" in json.dumps(done["step"], ensure_ascii=False), "the empty one is told of"
        assert relations("landing") == {"budsjett_kjop_2026", "budsjett_mal"}
        assert query("SELECT * FROM landing.budsjett_mal") == [(7, 30)]
        entry = json.loads((project / ".havn/wizard/connections.json").read_text(encoding="utf-8"))["budsjett"]
        assert entry["tables"] == ["budsjett_kjop_2026", "budsjett_mal"]
        assert [p["label"] for p in entry["parts"]] == ["Kjøp 2026", "Mål"]

        # The script that a schedule runs reads the same sheets, and the choice can be made again.
        asked.clear()
        done = settle(c, c.post("/api/wizard/sessions", json={"kind": "load_source", "source": "budsjett", "locale": "nb"}).json())
        assert asked == ["Kjøp 2026", "Mål"], done["step"]
        body = settle(c, c.post("/api/wizard/sessions", json={"kind": "source_tables", "source": "budsjett", "locale": "nb"}).json())
        assert body["step"]["state"] == "choose_tables", body["step"]
        assert body["step"]["props"]["selected"] == ["budsjett: Kjøp 2026", "budsjett: Mål"]
