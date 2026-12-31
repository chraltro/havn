"""The canary test: no hidden value, free text value or secret ever leaves through the wizard.

Every hidden column of the sample company, and a free text column, carries a
canary string. A recording provider plays the model. The run connects a
source that has a secret, connects the sample company, and asks a question
on the built path whose first plan fails in a way that puts a hidden value
into DuckDB's error message. Then no canary and no secret may be found in
anything a model received, any session file, the registry, the
``_havn.ai_calls`` rows or the log.
"""

from __future__ import annotations

import json
import logging

import pytest

from havn.engine.connector import CONNECTORS
from havn.engine.wizard import library, sessions
from tests.test_wizard_new_question import Scripted, built_plan, step_to, with_silver
from tests.test_wizard_new_source import (  # noqa: F401 - fixtures
    TOKEN,
    SecretConnector,
    answer,
    client_for,
    load_tables,
    project,
    provider,
    query,
    run_sample_company,
    save_columns,
    settle,
)

CANARY = "CNRYx"
FREE_TEXT = "Ring Kari CNRYfree om denne fakturaen"
ROUTE_BUILD = {"decision": "build", "playbook_id": None, "question": None, "options": []}

#: The first plan casts the hidden email column to INTEGER, so the scratch
#: build fails with ``Could not convert string 'CNRYx...' to INT32``.
LEAKY_FIRST_PLAN = with_silver(built_plan(), (
    "SELECT i.invoice_id, i.customer_id, c.customer_name, CAST(c.email AS INTEGER) AS email_number,\n"
    "       i.invoice_date, i.amount_ex_vat\n"
    "FROM bronze.acc_invoice AS i LEFT JOIN bronze.acc_customer AS c ON c.customer_id = i.customer_id\n"))


#: What the model asks to look up before that plan and before its repair: hidden values as they are, bent, in a
#: filter, in an error, through a view, through a model's description and in a table's own description.
LOOKUPS = [{"lookups": [{"why": "Who they are", **r} for r in asked]} for asked in (
    [{"sql": "SELECT customer_name, email, upper(phone) AS p, left(email, 3) AS e FROM bronze.acc_customer"},
     {"sql": "SELECT * FROM landing.demo_customer"},
     {"sql": f"SELECT count(*) AS n FROM bronze.acc_customer WHERE email LIKE '{CANARY[:3]}%'"},
     {"sql": "SELECT CAST(email AS INTEGER) AS n FROM bronze.acc_customer"}],
    [{"sql": "SELECT string_agg(customer_name, ', ') AS all_names, max(struct_pack(c := comment)) AS s "
             "FROM bronze.acc_customer, landing.demo_invoice"},
     {"sql": "SELECT error(email) AS e FROM bronze.acc_customer"},
     {"about": "bronze.acc_customer"}, {"about": "landing.demo_invoice"}],
)]


@pytest.fixture
def fake_source(monkeypatch):
    from havn.engine.connector import ensure_connectors_loaded

    ensure_connectors_loaded()  # before adding to CONNECTORS, or the built-ins never load
    CONNECTORS["fake_secret"] = SecretConnector
    src = library.SourceDef(connector="fake_secret", label={"nb": "Falsk", "en": "Fake"},
                            description={"nb": "x", "en": "x"}, default_tables=["fake_things"],
                            guide=None, provides=None)
    real = library._sources()
    monkeypatch.setattr(library, "_sources", lambda: {**real, "fake_secret": src})
    yield
    CONNECTORS.pop("fake_secret", None)


REPORT = {"title": "Customers", "period": None, "other_period": None, "items": [{"id": "", "question": None}]}
def largest(found: list[dict]) -> dict:
    """A sentence on the first name the figures sent are about."""
    return {"text": "[customer_name 1] is the largest.", "figures": [next(f["id"] for f in found if f.get("about") == "[customer_name 1]")]}


def draft(payload: dict) -> dict:
    said = largest(payload["sections"][0]["figures"])
    said["text"] = said["text"].replace("largest.", f"largest as of {payload['sections'][0]['stands_as_of']}.")
    return {"summary": [said], "comments": [{"section": "s1", "sentences": [said]}]}


def saying_what_is_not_there(plan: dict) -> dict:
    """The plan with a sentence that has it read again for hidden columns."""
    return {**plan, "assumptions": [*plan["assumptions"], "Invoices without a customer are left out."]}


def connect_secret_source(c) -> None:
    body = c.post("/api/wizard/sessions", json={"kind": "new_source", "locale": "en"}).json()
    body = answer(c, body, "continue", {"selected": ["more"]}).json()
    body = answer(c, body, "continue", {"selected": ["fake_secret"]}).json()
    body = answer(c, body, "test", {"fields": {"account": "acme", "token": TOKEN}}).json()
    assert load_tables(c, body, ["fake_things"])["step"]["state"] == "source_done"


def connect_sample_with_canaries(c) -> list[str]:
    """Load the sample company with the suggested decisions, and plant the canaries in the columns they hide."""
    body = run_sample_company(c)
    tables = body["step"]["props"]["tables"]
    assert save_columns(c, body)["step"]["state"] == "source_done"
    planted = []
    for table in tables:
        for col in table["columns"]:
            if col["visible"]:
                continue
            assert col["type"] == "VARCHAR", (table["name"], col)
            mark = f"{CANARY}{table['name']}{col['name']}".replace("_", "")
            query(f'UPDATE landing."{table["name"]}" SET "{col["name"]}" = ? || CAST(rowid AS VARCHAR)', [mark])
            planted.append(mark)
    assert any("email" in m for m in planted) and any("comment" in m for m in planted), planted
    # The customer's name is hidden too, and it is a column every answer shows.
    assert any(m.endswith("democustomername") for m in planted), planted
    query("UPDATE landing.demo_invoice SET comment = ? WHERE rowid % 2 = 0", [FREE_TEXT])
    leaked = query("SELECT count(*) FROM bronze.acc_customer WHERE email LIKE ?", [f"{CANARY}%"])[0][0]
    assert leaked == 40, "the canaries must reach the bronze views the plans read"
    return planted


def test_nothing_hidden_or_secret_leaves(project, provider, fake_source, caplog, monkeypatch):
    from havn.server.wizard_runtime import ServerRuntime

    caplog.set_level(logging.DEBUG)
    reports: list[str] = []
    real_verify = ServerRuntime.verify

    def keep_report(self, cs_id, role):
        cs = real_verify(self, cs_id, role)
        reports.append(json.dumps(cs.report, default=str, ensure_ascii=False))
        return cs

    monkeypatch.setattr(ServerRuntime, "verify", keep_report)
    first, repaired = map(saying_what_is_not_there, (LEAKY_FIRST_PLAN, built_plan()))
    fake = provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[*LOOKUPS, first],
                                    repair_plan=[LOOKUPS[1], repaired], explain_answer=[lambda sent: {"sentences": [largest(sent["figures"])]}],
                                    plan_report=[REPORT], draft_report=[draft])
    with client_for(project) as c:
        connect_secret_source(c)
        planted = connect_sample_with_canaries(c)

        body = c.post("/api/wizard/sessions", json={"kind": "new_question", "locale": "en"}).json()
        body = step_to(c, body, "continue", {"selected": []}, text="revenue per customer", expect="plan_review")
        body = step_to(c, body, "build", expect="result")
        assert {ch["status"] for ch in body["step"]["props"]["checks"]} == {"pass"}
        # The reader gets the hidden name back in the text; the model wrote it without having seen it.
        assert body["step"]["props"]["explanation"]["text"].startswith(CANARY)
        step_to(c, body, "confirm", expect="question_done")
        slug = next((project / "simple/answers").glob("*.yml")).stem
        fake.queues["plan_report"][0]["items"][0]["id"] = f"answer:{slug}"
        body = c.post("/api/wizard/sessions", json={"kind": "new_report", "locale": "en"}).json()
        body = step_to(c, body, "continue", {"selected": []}, text="report on our customers", expect="setup")
        values = {k: body["step"]["props"][k] for k in ("title", "company", "period")}
        body = step_to(c, body, "create", {**values, "answers": [f"answer:{slug}"]}, expect="report_done")
        page = c.get("/api" + body["step"]["props"]["forward"]).json()
        assert page["sections"][0]["draft"]["text"].startswith(CANARY), "the reader gets the name back here too"
        kept = query("SELECT drafts FROM _havn.meeting_reports")[0][0]
        ai_rows = query("SELECT * FROM _havn.ai_calls")

    # The forced failure happened, and DuckDB's error carried a hidden value...
    assert [cl["purpose"] for cl in fake.calls] == ["route_question", *["build_plan"] * 3, *["repair_plan"] * 2, "explain_answer", "check_text",
                                                   "plan_report", "draft_report", "check_text"]
    looked = [found for cl in fake.calls[2:4] for found in cl["payload"]["looked_up"]]
    assert sum("found" in x for x in looked) == 7 and sum("refused" in x for x in looked) == 5, looked
    failed = [r for r in reports if r.startswith('{"ok": false')]
    assert len(failed) == 1, [r[:200] for r in reports]
    assert f"{CANARY}democustomeremail" in failed[0], failed[0][:2000]
    assert "INT" in failed[0]
    # ...and the repair payload holds the failure without it.
    repair = fake.calls[4]
    assert repair["payload"]["failures"]
    repair_text = repair["system"] + "\n" + json.dumps(repair["payload"], ensure_ascii=False)
    assert CANARY not in repair_text and "democustomeremail" not in repair_text
    # The model did see the hidden columns by name, never their values.
    customer = next(t for t in fake.calls[1]["payload"]["tables"] if t["table"] == "landing.demo_customer")
    assert "email" in {col["name"] for col in customer["columns"]}

    forbidden = [CANARY, "CNRYfree", "Ring Kari", TOKEN] + planted
    places: dict[str, str] = {"the stored drafts": kept}
    for i, call in enumerate(fake.calls):
        places[f"call {i} {call['purpose']}"] = call["system"] + "\n" + json.dumps(call["payload"], ensure_ascii=False)
    for path in sessions.store_dir(project).glob("*.json"):
        places[f"session {path.name}"] = path.read_text(encoding="utf-8")
    for path in (project / ".havn" / "wizard" / "checks").glob("*.json"):
        kept = json.loads(path.read_text(encoding="utf-8"))
        assert kept["explanations"]["en"]["sentences"] == ["[customer_name 1] is the largest."]
        places["kept text"] = json.dumps(kept["explanations"])
    assert "kept text" in places
    registry = project.parent / "registry"
    files = [p for p in registry.rglob("*") if p.is_file()]
    assert any("inbox/playbooks" in str(p) for p in files), "the confirmed answer writes a candidate"
    for path in files:
        places[f"registry {path.relative_to(registry)}"] = path.read_text(encoding="utf-8")
    places["ai_calls"] = json.dumps([[str(v) for v in row] for row in ai_rows])
    fmt = logging.Formatter("%(name)s %(message)s")
    places["log"] = "\n".join(fmt.format(r) for r in caplog.records)
    assert len(ai_rows) == 13, "two of them read a plan for hidden columns"

    found = [(where, needle) for where, text in places.items() for needle in forbidden if needle in text]
    assert not found, found
