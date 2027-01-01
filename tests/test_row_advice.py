"""What the language model says of the rows that wait for a person: it is checked, it decides nothing, and it goes when
the row changes."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from havn.engine.ai.gate import set_visibility
from havn.engine.wizard import row_advice
from havn.engine.wizard.flows import WizardProblem
from havn.server.deps import get_shared_conn
from tests.test_judgements_api import ODD, by_flag, mask, shop  # noqa: F401 - fixture
from tests.test_wizard_new_question import Scripted
from tests.test_wizard_new_source import provider, settle  # noqa: F401 - fixture

SEEN = "SELECT about, day, amount FROM landing.src WHERE about = 'Wages' ORDER BY day"
LOOK = {"lookups": [{"why": "wages in other years", "sql": SEEN}]}
FINE = "No wages in June 2025, and 950.00 is missing in June 2026 as well."


def visible(shop, people=(), **hidden):  # noqa: F811
    columns = {c: c not in hidden for c in ("flag_id", "kind", "day", "about", "amount")}
    set_visibility(get_shared_conn().cursor(), "landing", "src", columns, "admin", people=people,
                   project_dir=shop.root)


def ids(payload):
    return {r["flag_id"] if "flag_id" in r else r["about"] + str(r["day"]): r["id"] for r in payload["rows"]}


def said(**texts):
    """An answer about the rows by the day and what they are about, as ``answer: text``."""
    def write(payload):
        at = {f"{r['about']}_{str(r['day'])[:4]}": r["id"] for r in payload["rows"]}
        return {"rows": [{"id": at[row], "answer": answer, "text": text, "lookup": "l1"}
                         for row, (answer, text) in texts.items()]}
    return write


def start(shop, **more):  # noqa: F811
    return shop.post("/api/wizard/sessions", json={"kind": "look_through", "source": "gold.odd", **more})


def look(shop):  # noqa: F811
    r = start(shop)
    assert r.status_code == 200, r.text
    return settle(shop, r.json())["step"]


ANSWER = said(Wages_2025=("fine", FINE), Wages_2026=("ask", "950.00 is missing in June 2026. Check if it was left out."),
              Rent_2025=("ask", "12.50 was entered on 3 July 2025. Check if it is there twice."))


def test_each_row_gets_a_text_and_a_person_agrees(shop, provider):  # noqa: F811
    visible(shop)
    fake = provider["p"] = Scripted(look_through_rows=[LOOK, ANSWER])
    before = shop.get(ODD).json()
    assert before["asks"]["rows"] == 3 and before["asks"]["after_loads"] is False
    assert all(r["advice"] is None for r in before["rows"])
    assert look(shop)["props"]["tone"] == "success"
    body = shop.get(ODD).json()
    rows = by_flag(body)
    assert rows["a"]["advice"]["answer"] == "fine" and rows["a"]["advice"]["text"] == FINE == rows["a"]["advice"]["reason"]
    assert rows["c"]["advice"]["answer"] == "ask" and body["asks"]["rows"] == 0
    # It decides nothing: every row still waits, and the front page leaves out what looks fine.
    assert all(r["open"] and r["judgement"] is None for r in body["rows"])
    assert [a["detail"] for a in shop.get("/api/home").json()["attention"] if a["subject"] == "gold.odd"] == [
        "3 of 3 rows waiting for a judgement"]
    assert shop.get("/api/simple/home?quick=true").json()["judge"][0]["open"] == 2

    assert shop.post(ODD, json={"flags": ["c"], "answer": "advised"}).status_code == 409
    after = by_flag(shop.post(ODD, json={"flags": ["a"], "answer": "advised"}).json())["a"]
    assert not after["open"] and after["advice"] is None
    assert after["judgement"]["answer"] == "fine" and after["judgement"]["reason"] == FINE and after["judgement"]["by"] == "admin"

    # The next look has what people said, and only the rows that are new to it.
    get_shared_conn().cursor().execute("UPDATE gold.odd SET amount = 13 WHERE flag_id = 'c'")
    row = by_flag(shop.get(ODD).json())["c"]
    assert row["advice"] is None
    fake.queues["look_through_rows"] = [
        {"rows": [{"id": "r1", "answer": "ask", "text": "13.00 on 3 July 2025. Check the bill.", "lookup": None}]}]
    fake.calls.clear()
    look(shop)
    [sent] = [c["payload"] for c in fake.calls if c["purpose"] == "look_through_rows"]
    assert [r["about"] for r in sent["rows"]] == ["Rent"] and "flag_id" not in sent["rows"][0]
    assert [(r["about"], r["answer"], r["reason"]) for r in sent["said_before"]] == [("Wages", "fine", FINE)]


def test_a_number_that_is_not_in_the_rows_is_not_told(shop, provider):  # noqa: F811
    visible(shop)
    wrong = said(Wages_2025=("fine", "It was 7,777 on 9 June 2025."), Rent_2025=("ask", "12.50 on 3 July 2025. Check it."))
    fake = provider["p"] = Scripted(look_through_rows=[LOOK, wrong, said(Wages_2025=("fine", "It was 7,777 in June 2025."))])
    look(shop)
    rows = by_flag(shop.get(ODD).json())
    assert rows["a"]["advice"] is None and rows["b"]["advice"] is None and rows["c"]["advice"]["answer"] == "ask"
    again = [c["payload"] for c in fake.calls if c["purpose"] == "look_through_rows"][-1]
    assert [w["text"] for w in again["your_last_answer"]] == ["It was 7,777 on 9 June 2025."]
    assert any("7,777" in p for p in again["your_last_answer"][0]["problems"])


def test_the_second_reader_can_say_no(shop, provider):  # noqa: F811
    visible(shop)

    def no(payload):
        assert payload["figures"][0]["rows"]
        return {"sentences": [{"id": s["id"], "why": "nothing shows it", "follows": False} for s in payload["sentences"]]}

    provider["p"] = Scripted(look_through_rows=[LOOK, said(Wages_2025=("fine", FINE))], check_text=[no])
    assert look(shop)["props"]["tone"] == "info"
    body = shop.get(ODD).json()
    # Those it had no answer for can be asked about again.
    assert all(r["advice"] is None for r in body["rows"]) and body["asks"]["rows"] == 3


@pytest.mark.parametrize("people, shown", [(["about"], "Wages is"), ([], "… is")])
def test_a_hidden_name_is_shown_to_those_who_may_see_it_and_not_kept_as_a_reason(shop, provider, people, shown):  # noqa: F811
    visible(shop, people, about=True)

    def write(payload):
        assert "Wages" not in json.dumps(payload["rows"]) + json.dumps(payload["looked_up"])
        name = payload["rows"][0]["about"]
        return {"rows": [{"id": "r1", "answer": "fine", "text": f"{name} is 950.00 in June 2026.", "lookup": None}]}

    provider["p"] = Scripted(look_through_rows=[write])
    look(shop)
    advice = by_flag(shop.get(ODD).json())["b"]["advice"]
    assert advice["text"] == f"{shown} 950.00 in June 2026." and advice["reason"] == "… is 950.00 in June 2026."
    kept = get_shared_conn().cursor().execute("SELECT said FROM _havn.row_advice").fetchall()
    assert "Wages" not in str(kept)


def test_rows_the_model_may_not_see_are_not_sent(shop, provider):  # noqa: F811
    visible(shop, flag_id=True, kind=True, day=True, about=True, amount=True)
    provider["p"] = Scripted()
    step = look(shop)
    assert "may not see the rows" in json.dumps(step) and not provider["p"].calls


def test_rows_are_told_apart_when_what_names_them_is_hidden(shop, provider):  # noqa: F811
    visible(shop, ["flag_id", "about"], flag_id=True, about=True)

    def write(payload):
        sent = json.dumps(payload["rows"])
        assert "Wages" not in sent and "flag_id" not in sent and len(payload["rows"]) == 3
        [row] = [r["id"] for r in payload["rows"] if str(r["day"]).startswith("2026")]
        return {"rows": [{"id": row, "answer": "ask", "text": "950.00 is missing in June 2026.", "lookup": None}]}

    provider["p"] = Scripted(look_through_rows=[write])
    look(shop)
    rows = by_flag(shop.get(ODD).json())
    assert rows["b"]["advice"]["answer"] == "ask" and rows["a"]["advice"] is None


def test_one_who_sees_less_gets_the_rows_without_the_texts(shop, provider):  # noqa: F811
    visible(shop)
    provider["p"] = Scripted(look_through_rows=[LOOK, ANSWER])
    look(shop)
    shop.post("/api/users", json={"username": "ed", "password": "edpass1234", "role": "editor"})
    token = shop.post("/api/auth/login", json={"username": "ed", "password": "edpass1234"}).json()["token"]
    editor = {"Authorization": f"Bearer {token}"}
    assert by_flag(shop.get(ODD, headers=editor).json())["a"]["advice"]["text"] == FINE
    assert by_flag(shop.get(ODD, headers=shop.viewer).json())["a"]["advice"] is None
    assert start(shop).status_code == 200
    assert shop.post("/api/wizard/sessions", headers=shop.viewer, json={"kind": "look_through", "source": "gold.odd"}).status_code == 403
    mask(shop, "amount")
    r = shop.get(ODD, headers=editor)
    assert r.status_code == 200 and all(row["advice"] is None for row in r.json()["rows"]) and "950" not in r.text


def test_only_a_list_can_be_looked_into(shop, provider):  # noqa: F811
    assert start(shop, source="gold.plain").status_code == 404 and start(shop, source=None).status_code == 404


def test_new_rows_are_looked_into_after_a_scheduled_load(shop, provider):  # noqa: F811
    visible(shop)
    fake = provider["p"] = Scripted(look_through_rows=[LOOK, said(Wages_2025=("fine", FINE))])
    conn = get_shared_conn().cursor()
    done = SimpleNamespace(status="success")

    row_advice.after_job("scheduled", done, conn, shop.root)
    assert not fake.calls  # Nobody asked for it.
    assert shop.put(f"{ODD}/after-loads", json={"on": True}, headers=shop.viewer).status_code == 403
    assert shop.put(f"{ODD}/after-loads", json={"on": True}).json()["asks"]["after_loads"] is True
    assert row_advice.asked_for(shop.root) == {"gold.odd": "admin"}
    row_advice.after_job("manual", done, conn, shop.root)
    row_advice.after_job("scheduled", SimpleNamespace(status="failure"), conn, shop.root)
    assert not fake.calls
    row_advice.after_job("scheduled", done, conn, shop.root)
    assert by_flag(shop.get(ODD).json())["a"]["advice"]["text"] == FINE
    # Not again for the same rows, also not for those it had no answer for.
    fake.calls.clear()
    row_advice.after_job("scheduled", done, conn, shop.root)
    assert not fake.calls
    conn.execute("UPDATE gold.odd SET amount = 13 WHERE flag_id = 'c'")

    def broken(payload):
        raise WizardProblem("no")

    fake.queues["look_through_rows"] = [broken]
    row_advice.after_job("scheduled", done, conn, shop.root)  # The load has gone as it went.
    assert [r["about"] for r in fake.calls[0]["payload"]["rows"]] == ["Rent"]

    assert shop.put(f"{ODD}/after-loads", json={"on": False}).json()["asks"]["after_loads"] is False
    fake.calls.clear()
    row_advice.after_job("scheduled", done, conn, shop.root)
    assert not fake.calls


@pytest.mark.parametrize("line", ["  enabled: false\n", "    share_results: false\n"])
def test_it_is_not_offered_where_it_may_not_look(shop, provider, line):  # noqa: F811
    provider["p"] = Scripted()
    file = shop.root / "project.yml"
    text = file.read_text()
    file.write_text(text.replace("  enabled: true\n", line) if "enabled" in line else text + line)
    from havn.server import deps

    deps.clear_config_cache()
    assert shop.get(ODD).json()["asks"] is None
