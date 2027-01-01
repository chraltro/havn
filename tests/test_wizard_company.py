"""Whose books a login opens: shown, chosen, and not switched by accident."""

from __future__ import annotations

import json

import pytest
import yaml

from havn.engine.wizard import sessions
from tests.test_wizard_disconnect import (  # noqa: F401 - fixtures
    connect_tripletex,
    fake,
    start,
)
from tests.test_wizard_new_question import (
    ROUTE_BUILD,
    Scripted,
    ask_typed,
    built_plan,
    step_to,
)
from tests.test_wizard_new_source import (  # noqa: F401 - fixtures
    answer,
    client_for,
    load_tables,
    project,
    provider,
    query,
    settle,
)
from tests.tripletex_fake import API_TOKEN, OFFICE_TOKEN

CLIENTS = [{"id": 71, "name": "Å Kafe AS", "organizationNumber": "000000071"},
           {"id": 70, "name": "Bakeri AS", "organizationNumber": "000000070"}]


def credentials(c) -> dict:
    return step_to(c, start(c, "new_source"), "continue", {"selected": ["tripletex"]}, expect="credentials")


def login(c, body: dict, token: str = API_TOKEN, expect: str = "choose_tables") -> dict:
    return step_to(c, body, "test", {"fields": {"api_token": token, "start_date": "2025-01-01"}}, expect=expect)


def finish(c, body: dict) -> dict:
    done = load_tables(c, body)
    assert done["step"]["state"] == "source_done", done["step"]
    return done


def company_on_sources_page(c):
    return c.get("/api/simple/home?locale=en").json()["sources"][0]["company"]


def test_the_company_is_shown_and_kept_from_the_model(project, provider, fake):  # noqa: F811
    model = provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[built_plan()], repair_plan=[built_plan()])
    fake.company["organizationNumber"] = "000000091"  # one no customer has
    with client_for(project) as c:
        done = connect_tripletex(c, credentials(c))
        shown = "Prøveselskapet AS (org. no. 000 000 091)"
        assert shown in done["step"]["props"]["text"] and company_on_sources_page(c) == shown
        ask_typed(c)
        assert model.calls
        sent = json.dumps(model.calls, ensure_ascii=False, default=str)
        assert "Prøveselskapet" not in sent and "000000091" not in sent


def test_another_companys_token_stops_and_asks(project, provider, fake):  # noqa: F811
    with client_for(project) as c:
        connect_tripletex(c, credentials(c))
        connect_tripletex(c, credentials(c))  # the same company: nothing to ask
        env = (project / ".env").read_text()
        fake.company = {"id": 2, "name": "Et Annet AS", "organizationNumber": "000000002"}

        body = login(c, credentials(c), expect="other_company")
        text = body["step"]["props"]["text"]
        assert "Prøveselskapet AS" in text and "Et Annet AS" in text
        assert (project / ".env").read_text() != env, "the new login waits beside the old one"
        assert API_TOKEN not in json.dumps(body)
        step_to(c, body, "keep", expect="cancelled")
        assert (project / ".env").read_text() == env
        assert "Prøveselskapet" in company_on_sources_page(c)

        body = login(c, credentials(c), expect="other_company")
        c.post(f"/api/wizard/sessions/{body['session']['id']}/cancel")
        from havn.engine.wizard import jobs

        jobs.wait(body["session"]["id"], 20)
        assert (project / ".env").read_text() == env

        body = login(c, credentials(c), expect="other_company")
        finish(c, step_to(c, body, "replace", expect="choose_tables"))
        assert "Et Annet" in company_on_sources_page(c)
        assert "PENDING" not in (project / ".env").read_text() + (project / "project.yml").read_text()


def test_an_office_picks_the_client(project, provider, fake):  # noqa: F811
    fake.clients = CLIENTS
    with client_for(project) as c:
        body = login(c, credentials(c), OFFICE_TOKEN, expect="choose_company")
        (field,) = body["step"]["props"]["fields"]
        assert field["options"] == [{"id": "71", "label": "Å Kafe AS (org. no. 000 000 071)"},
                                    {"id": "70", "label": "Bakeri AS (org. no. 000 000 070)"}][::-1]
        assert answer(c, body, "continue", {"fields": {"company": "0"}}).status_code == 400
        body = step_to(c, body, "back", expect="credentials")
        body = login(c, body, OFFICE_TOKEN, expect="choose_company")
        fake.users.clear()
        body = finish(c, step_to(c, body, "continue", {"fields": {"company": "71"}}, expect="choose_tables"))
        assert "Å Kafe AS" in body["step"]["props"]["text"]
        assert yaml.safe_load((project / "project.yml").read_text())["connections"]["tripletex"]["company_id"] == "71"
        assert "company_id=71," in (project / "ingest/connector_tripletex.py").read_text()

        body = login(c, credentials(c), OFFICE_TOKEN, expect="choose_company")
        assert body["step"]["props"]["fields"][0]["value"] == "71"
        assert "Bakeri" in json.dumps(step_to(c, body, "continue", {"fields": {"company": "70"}}, expect="other_company"))


def test_an_office_with_one_client_is_not_asked(project, provider, fake):  # noqa: F811
    fake.clients = CLIENTS[:1]
    with client_for(project) as c:
        assert "Å Kafe AS" in finish(c, login(c, credentials(c), OFFICE_TOKEN))["step"]["props"]["text"]


def test_a_login_that_lists_its_own_company_is_not_asked(project, provider, fake):  # noqa: F811
    own = {"id": 1, "name": "Prøveselskapet AS", "organizationNumber": "000000001"}
    fake.clients = [own]
    with client_for(project) as c:
        finish(c, login(c, credentials(c), API_TOKEN, expect="choose_tables"))
        fake.clients = [own, *CLIENTS]
        (field,) = login(c, credentials(c), API_TOKEN, expect="choose_company")["step"]["props"]["fields"]
        assert [o["id"] for o in field["options"]] == ["0", "70", "71"]


def test_an_office_without_clients_gets_the_reason(project, provider, fake):  # noqa: F811
    with client_for(project) as c:
        body = login(c, credentials(c), OFFICE_TOKEN, expect="credentials")
        assert body["step"]["error"] and OFFICE_TOKEN not in json.dumps(body)


def test_a_client_known_by_another_id_is_the_same_company(project, provider, fake):  # noqa: F811
    """The office lists the company under its own id for it; the organisation number is the same."""
    with client_for(project) as c:
        connect_tripletex(c, credentials(c))
        fake.clients = [{"id": 71, "name": "Prøveselskapet AS", "organizationNumber": "000000001"}]
        login(c, credentials(c), OFFICE_TOKEN, expect="choose_tables")


@pytest.mark.parametrize("hidden", [{"name"}, {"name", "organizationNumber", "company", "companyId", "id"}])
def test_a_company_tripletex_does_not_name(project, provider, fake, hidden):  # noqa: F811
    with client_for(project) as c:
        body = credentials(c)
        fake.hidden = hidden
        result = answer(c, body, "test", {"fields": {"api_token": API_TOKEN, "start_date": "2025-01-01"}})
        assert result.status_code == 200
        fake.hidden = set()
        body = settle(c, result.json())
        assert body["step"]["state"] == "choose_tables", body["step"]
        body = finish(c, body)
        assert "None" not in body["step"]["props"]["text"] and company_on_sources_page(c) is None


def test_back_needs_nothing_filled_in(project, provider, fake):  # noqa: F811
    with client_for(project) as c:
        step_to(c, credentials(c), "back", expect="choose_source")
        assert not [s for s in sessions.all_sessions(project) if s.finished]


def test_the_odd_postings_from_an_earlier_version_are_replaced_when_nobody_has_edited_them(project, provider, fake, monkeypatch):  # noqa: F811
    from havn.engine.wizard import library

    model = project / "transform/gold/odd_postings.sql"
    [ours] = [f for f in library.source("tripletex").pack_files if f["path"].endswith("odd_postings.sql")]
    now = ours["content"]
    with client_for(project) as c:
        with monkeypatch.context() as earlier:
            earlier.setitem(ours, "content", now.replace("60 AS same_bill_days", "61 AS same_bill_days"))
            connect_tripletex(c, credentials(c))
            assert "61 AS same_bill_days" in model.read_text()
        connect_tripletex(c, credentials(c))
        assert "60 AS same_bill_days" in model.read_text()


def enter_the_last_voucher_again(fake) -> None:  # noqa: F811
    ledger = fake.data["/ledger/posting"]
    last = [p for p in ledger if p["voucher"] == ledger[-1]["voucher"]]
    ledger += [{**p, "id": p["id"] + 9_000, "voucher": {"id": 49_999, "number": 9_999, "year": p["voucher"]["year"]}} for p in last]


def test_the_odd_postings_come_with_the_books_and_stay_as_edited(project, provider, fake):  # noqa: F811
    enter_the_last_voucher_again(fake)
    model = project / "transform/gold/odd_postings.sql"
    with client_for(project) as c:
        connect_tripletex(c, credentials(c))
        first = query("SELECT flag_id FROM gold.odd_postings ORDER BY 1")
        assert first
        edited = model.read_text().replace("3000 AS smallest_jump", "5 AS smallest_jump")
        assert edited != model.read_text()
        model.write_text(edited)
        # The same login once more: the limit somebody has set is neither in the way nor undone.
        connect_tripletex(c, credentials(c))
        assert model.read_text() == edited
        assert {f for f, in first} <= {f for f, in query("SELECT flag_id FROM gold.odd_postings")}
        # Disconnecting takes the views havn wrote, not a model somebody has changed.
        body = step_to(c, start(c, "remove_source", source="tripletex"), "remove", expect="removed")
    assert body and model.is_file() and not (project / "transform/bronze/acc_ledger_posting.sql").exists()


def test_the_odd_postings_are_open_to_people_when_their_text_is_hidden_from_the_model(project, provider, fake):  # noqa: F811
    enter_the_last_voucher_again(fake)
    with client_for(project) as c:
        connect_tripletex(c, credentials(c))
        [waits] = c.get("/api/simple/home?locale=en").json()["judge"]
        name = f"/api/judgements/{waits['model']}"
        body = c.get(name).json()
        text = [x["name"] for x in body["columns"]].index("about")
        assert body["rows"] and not body["masked"] and not any("***" in str(r["cells"][text]) for r in body["rows"])
        assert [x["model"] for x in c.get("/api/judgements").json()] == [waits["model"]]
        flag = body["rows"][0]["flag"]
        after = c.post(name, json={"flags": [flag], "answer": "fine", "reason": "Known"}).json()
        assert next(r for r in after["rows"] if r["flag"] == flag)["judgement"]["answer"] == "fine"
        # Whoever asks for a coding agent is told no more than it is anywhere else.
        assert c.get(name, headers={"X-Havn-Agent": "1"}).status_code == 403
        r = c.post("/api/wizard/sessions", json={"kind": "look_through", "locale": "en", "source": waits["model"]})
        assert r.status_code == 200, r.text
