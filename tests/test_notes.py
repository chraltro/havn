"""What people have asked havn to remember: who sees which notes, and what of them reaches the language model."""

from __future__ import annotations

import duckdb
import pytest
import yaml

from havn.engine import descriptions
from havn.engine.ai.gate import without_hidden_values
from havn.engine.wizard import notes
from havn.engine.wizard.llm import validate_json
from havn.server.deps import get_shared_conn
from tests.test_simple_api import h, scaffold, serve, world  # noqa: F401 - fixture

KARI = {"username": "kari", "role": "editor"}
PER = {"username": "per", "role": "viewer"}


def texts(project, user, whose, may=True):
    return [x["text"] for x in notes.listed(project, user, may)[whose]]


def ids(project, user, whose):
    return [x["id"] for x in notes.listed(project, user, True)[whose]]


def test_a_note_for_everybody_is_a_line_in_the_project(tmp_path):
    notes.add(tmp_path, KARI, "everyone", "  Revenue is\n without VAT. ", "Kari")
    kept = yaml.safe_load(notes.path(tmp_path).read_text(encoding="utf-8"))["notes"]
    assert [(n["text"], n["by"]) for n in kept] == [("Revenue is without VAT.", "Kari")] and kept[0]["at"]
    assert texts(tmp_path, PER, "everyone") == ["Revenue is without VAT."]


def test_lines_written_by_hand_in_the_file_count_too(tmp_path):
    notes.path(tmp_path).parent.mkdir()
    notes.path(tmp_path).write_text("notes:\n  - We say order intake, never sales\n  - text: Second\n    paused: true\n  - 7:\n", encoding="utf-8")
    assert texts(tmp_path, PER, "everyone")[:2] == ["We say order intake, never sales", "Second"]
    assert notes.texts(tmp_path)[0] == "We say order intake, never sales" and "Second" not in notes.texts(tmp_path)
    notes.path(tmp_path).write_text("notes: [", encoding="utf-8")
    assert texts(tmp_path, PER, "everyone") == []


def test_ones_own_notes_are_for_nobody_else(tmp_path):
    notes.add(tmp_path, KARI, "own", "Short answers", "Kari")
    assert texts(tmp_path, KARI, "own") == ["Short answers"]
    assert texts(tmp_path, PER, "own") == [] and not notes.path(tmp_path).exists()
    assert notes.for_model(None, tmp_path, PER) == {}
    assert notes.for_model(None, tmp_path, KARI)["person"][0]["note"] == "Short answers"
    # What is written for everybody follows none of them.
    assert notes.for_model(None, tmp_path, None) == {}


def test_a_suggestion_waits_until_somebody_takes_it_in(tmp_path):
    notes.add(tmp_path, PER, "suggested", "Leave out the internal customer", "Per")
    assert notes.for_model(None, tmp_path, PER) == {}
    assert texts(tmp_path, PER, "suggested", may=False) == ["Leave out the internal customer"]
    assert texts(tmp_path, {"username": "ola"}, "suggested", may=False) == []
    note = ids(tmp_path, KARI, "suggested")[0]
    with pytest.raises(KeyError):
        notes.remove(tmp_path, {"username": "ola"}, "suggested", note, may_write=False)
    notes.move(tmp_path, KARI, "suggested", note, "everyone", "Kari")
    listed = notes.listed(tmp_path, KARI, True)
    assert listed["suggested"] == [] and [(n["text"], n["by"]) for n in listed["everyone"]] == [("Leave out the internal customer", "Per")]


def test_changing_pausing_and_removing(tmp_path):
    notes.add(tmp_path, KARI, "own", "Tables, please", "Kari")
    note = ids(tmp_path, KARI, "own")[0]
    notes.change(tmp_path, KARI, "own", note, "Kari", text="Charts, please")
    with pytest.raises(KeyError):
        notes.change(tmp_path, KARI, "own", note, "Kari", text="Something else")
    note = ids(tmp_path, KARI, "own")[0]
    notes.change(tmp_path, KARI, "own", note, "Kari", paused=True)
    assert notes.for_model(None, tmp_path, KARI) == {} and texts(tmp_path, KARI, "own") == ["Charts, please"]
    # Written once more, it is taken up again and stands there once.
    notes.add(tmp_path, KARI, "own", "charts, please", "Kari")
    assert texts(tmp_path, KARI, "own") == ["Charts, please"] and notes.for_model(None, tmp_path, KARI)
    assert notes.remove(tmp_path, KARI, "own", note)["text"] == "Charts, please"
    assert texts(tmp_path, KARI, "own") == []


@pytest.mark.parametrize("text, why", [("  ", "notes.empty"), ("x" * 401, "notes.long")])
def test_what_cannot_be_a_note(tmp_path, text, why):
    with pytest.raises(notes.NoteError, match=why):
        notes.add(tmp_path, KARI, "own", text, "Kari")


def test_there_is_an_end_to_how_many(tmp_path):
    for i in range(notes.MOST["own"]):
        notes.add(tmp_path, KARI, "own", f"Note {i}", "Kari")
    with pytest.raises(notes.NoteError, match="notes.many"):
        notes.add(tmp_path, KARI, "own", "One more", "Kari")


def test_the_prompt_has_them_only_when_there_are_some(tmp_path):
    assert notes.told("S", {"goal": "g"}, None, tmp_path, KARI) == ("S", {"goal": "g"})
    notes.add(tmp_path, KARI, "everyone", "Revenue is without VAT.", "Kari")
    system, payload = notes.told("S", {"goal": "g"}, None, tmp_path, PER, which=True)
    assert payload["notes"] == {"company": [{"id": notes.mark("Revenue is without VAT."), "note": "Revenue is without VAT."}]}
    assert "notes_followed" in system and "playbook" not in system
    assert "playbook" in notes.told("S", {}, None, tmp_path, PER, purpose="route_question")[0]


def test_what_the_model_says_of_them(tmp_path):
    notes.add(tmp_path, KARI, "everyone", "Revenue is without VAT.", "Kari")
    notes.add(tmp_path, KARI, "own", "Count returns as sales", "Kari")
    vat, mine = notes.mark("Revenue is without VAT."), notes.mark("Count returns as sales")
    out = {"notes_followed": [vat, "nonsense"], "notes_against": [mine, vat], "remember": {"text": "Leave out the shop in Bodø.", "counts": True}, "title": "T"}
    assert validate_json({k: out[k] for k in notes.SCHEMA}, {"type": "object", "properties": notes.SCHEMA}) == []
    data: dict = {}
    notes.take(tmp_path, KARI, data, out, afresh=True)
    assert out == {"title": "T"}
    got = notes.shown(tmp_path, KARI, data["noted"])
    assert [n["text"] for n in got["followed"]] == ["Revenue is without VAT."]
    # A company's note is followed, whatever the model says of it.
    assert [n["text"] for n in got["against"]] == ["Count returns as sales"]
    assert got["remember"] == {"text": "Leave out the shop in Bodø.", "counts": True} and got["can_write"] and not got["alone"]
    # A repair says nothing of what the person wrote, and what was said before stands.
    notes.take(tmp_path, KARI, data, {}, afresh=False)
    assert notes.shown(tmp_path, KARI, data["noted"]) == got
    notes.add(tmp_path, KARI, "everyone", "Leave out the shop in Bodø.", "Kari")
    assert notes.shown(tmp_path, KARI, data["noted"])["remember"] is None
    notes.take(tmp_path, KARI, data, {}, afresh=True)
    assert notes.shown(tmp_path, KARI, data["noted"]) is None


def test_a_ready_question_is_planned_anew_when_a_note_is_about_it(tmp_path):
    notes.add(tmp_path, KARI, "everyone", "Omsetning er alltid uten mva", "Kari")
    assert notes.about(tmp_path, "Omsetning per måned")
    assert not notes.about(tmp_path, "Reisekostnader per avdeling", None)


def test_a_hidden_name_is_hidden_in_a_note_too(tmp_path):
    from havn.engine.ai.gate import set_visibility
    from havn.engine.database import ensure_meta_table

    conn = duckdb.connect()
    ensure_meta_table(conn)
    conn.execute("CREATE SCHEMA landing")
    conn.execute("CREATE TABLE landing.customers AS SELECT 'Fjordbakk AS' AS customer_name, 'Bergen' AS city")
    said = ["Leave out fjordbakk as, it is our own", "Fjordbakk ASA is another", "Bergen first"]
    assert without_hidden_values(conn, said, tmp_path) == said
    set_visibility(conn, "landing", "customers", {"customer_name": False, "city": True}, "kari", project_dir=tmp_path)
    assert without_hidden_values(conn, said, tmp_path) == ["Leave out (hidden), it is our own", *said[1:]]


class _Model:
    full_name, description, column_docs = "silver.orders", "One row per order", {"Net": "Without VAT"}


class _Source:
    schema = "landing"

    class _T:
        name, description = "Orders", "As the shop sends them"
        columns = [type("C", (), {"name": "amt", "description": "Amount in øre"})]

    tables = [_T]


def test_what_is_written_of_tables_and_columns_goes_along():
    known = descriptions.known([_Model], [_Source])
    whole = descriptions.on_table({"table": "landing.orders", "columns": [{"name": "amt"}, {"name": "id"}]}, known)
    assert whole["description"] == "As the shop sends them" and whole["columns"] == [{"name": "amt", "description": "Amount in øre"}, {"name": "id"}]
    named = descriptions.on_names([{"table": "silver.orders", "columns": ["id", "net"]}, {"table": "gold.x", "columns": ["a"]}], known)
    assert named[0]["column_descriptions"] == {"net": "Without VAT"} and named[1] == {"table": "gold.x", "columns": ["a"]}


def test_a_long_list_keeps_the_texts_of_the_tables_and_drops_those_of_the_last_columns():
    columns = {f"c{i}": "x" * 300 for i in range(60)}
    known = {f"gold.t{n}": descriptions.Described("About it", columns) for n in range(4)}
    out = descriptions.on_names([{"table": t, "columns": list(columns)} for t in known], known)
    assert "column_descriptions" in out[0] and "column_descriptions" not in out[-1] and out[-1]["description"] == "About it"
    assert max(map(len, out[0]["column_descriptions"].values())) <= descriptions.SHORT + 2


@pytest.fixture
def office(world):  # noqa: F811
    """``world`` with Kari, who may only use the simple view and read there."""
    with serve(world["project"]) as c:
        admin = h(world, "admin")
        if "kari" in world["tokens"]:
            yield c, admin, h(world, "kari")
            return
        login = {"username": "kari", "password": "karipass1234"}
        assert c.post("/api/users", json={**login, "role": "viewer", "display_name": "Kari Vik"}, headers=admin).status_code == 200
        world["tokens"]["kari"] = c.post("/api/auth/login", json=login).json()["token"]
        assert c.put("/api/users/kari/attributes", json={"attributes": {"simple_only": True}}, headers=admin).status_code == 200
        yield c, admin, h(world, "kari")


def test_the_lists_over_the_api(office):
    c, admin, kari = office
    at = "/api/simple/notes"
    assert c.get(at).status_code == 401
    assert c.get(at, headers=kari).json() == {"everyone": [], "own": [], "suggested": [], "can_write": False, "alone": False}
    assert c.post(at, json={"whose": "own", "text": "Short answers"}, headers=kari).json()["own"][0]["text"] == "Short answers"
    # What somebody who only reads writes for everybody is a suggestion.
    got = c.post(at, json={"whose": "everyone", "text": "Leave out the internal customer"}, headers=kari).json()
    assert got["everyone"] == [] and [n["by"] for n in got["suggested"]] == ["Kari Vik"]
    waits = got["suggested"][0]["id"]
    seen = c.get(at, headers=admin).json()
    assert seen["own"] == [] and [n["id"] for n in seen["suggested"]] == [waits] and seen["can_write"]
    assert c.put(f"{at}/suggested/{waits}", json={"for_everyone": True}, headers=kari).status_code == 403
    took = c.put(f"{at}/suggested/{waits}", json={"for_everyone": True}, headers=admin).json()
    assert took["suggested"] == [] and [(n["text"], n["by"]) for n in took["everyone"]] == [("Leave out the internal customer", "Kari Vik")]
    assert c.delete(f"{at}/everyone/{waits}", headers=kari).status_code == 403
    assert c.put(f"{at}/everyone/{waits}", json={"paused": True}, headers=admin).json()["everyone"][0]["paused"]
    assert c.delete(f"{at}/everyone/{waits}", headers=admin).json()["everyone"] == []


def test_what_is_wrong_is_said_in_the_language_of_the_page(office):
    c, admin, kari = office
    at = "/api/simple/notes"
    c.post(at, json={"whose": "own", "text": "Tables first"}, headers=kari)
    assert c.post(f"{at}?locale=nb", json={"whose": "own", "text": " "}, headers=kari).json()["detail"] == "Skriv noe først."
    note = notes.mark("Tables first")
    assert c.put(f"{at}/own/{note}", json={"text": "Charts first"}, headers=kari).status_code == 200
    gone = c.delete(f"{at}/own/{note}?locale=en", headers=kari)
    assert gone.status_code == 404 and gone.json()["detail"].startswith("Somebody has changed")
    # One's own to everybody, by somebody who may not decide for them: it waits.
    got = c.put(f"{at}/own/{notes.mark('Charts first')}", json={"for_everyone": True}, headers=kari).json()
    assert [n["text"] for n in got["suggested"]] == ["Charts first"]
    assert c.delete(f"{at}/suggested/{notes.mark('Charts first')}", headers=kari).json()["suggested"] == []


def test_the_log_has_what_is_for_everybody_and_nothing_of_ones_own(office):
    c, admin, kari = office
    c.post("/api/simple/notes", json={"whose": "own", "text": "Mine only"}, headers=admin)
    c.post("/api/simple/notes", json={"whose": "everyone", "text": "Ours"}, headers=admin)
    log = get_shared_conn().cursor().execute("SELECT action, resource, detail FROM _havn.audit_log WHERE starts_with(action, 'note_')").fetchall()
    assert ("note_added", "simple/notes.yml", None) in [(a, r, d or None) for a, r, d in log]
    assert "Mine only" not in str(log) and all(r in ("simple/notes.yml", "suggestion") for _, r, _ in log)


def test_the_sidebar_agent_and_havn_ask_get_them(tmp_path):
    from havn.server.routes.agent import _build_system_prompt

    notes.add(tmp_path, KARI, "everyone", "Revenue is without VAT.", "Kari")
    notes.add(tmp_path, KARI, "own", "Short answers", "Kari")
    text = notes.in_words(None, tmp_path, KARI)
    assert "- Revenue is without VAT." in text and "- Short answers" in text and "Short answers" not in notes.in_words(None, tmp_path, PER)
    assert text in _build_system_prompt(str(tmp_path), None, text) and "@description" in _build_system_prompt(str(tmp_path))
    assert notes.in_words(None, tmp_path / "other", PER) == ""
