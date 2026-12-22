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
    decisions_of,
    project,
    provider,
    query,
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


@pytest.fixture
def fake_source(monkeypatch):
    from havn.engine.connector import _ensure_connectors_loaded

    _ensure_connectors_loaded()  # before adding to CONNECTORS, or the built-ins never load
    CONNECTORS["fake_secret"] = SecretConnector
    src = library.SourceDef(connector="fake_secret", label={"nb": "Falsk", "en": "Fake"},
                            description={"nb": "x", "en": "x"}, default_tables=["fake_things"],
                            guide=None, provides=None)
    real = library._sources()
    monkeypatch.setattr(library, "_sources", lambda: {**real, "fake_secret": src})
    yield
    CONNECTORS.pop("fake_secret", None)


def connect_secret_source(c) -> None:
    body = c.post("/api/wizard/sessions", json={"kind": "new_source", "locale": "en"}).json()
    body = answer(c, body, "continue", {"selected": ["fake_secret"]}).json()
    body = answer(c, body, "test", {"fields": {"account": "acme", "token": TOKEN}}).json()
    body = settle(c, answer(c, body, "continue", {"selected": ["fake_things"]}).json())
    assert body["step"]["state"] == "column_review", body["step"]
    step_to(c, body, "save", {"decisions": decisions_of(body["step"])}, expect="source_done")


def connect_sample_with_canaries(c) -> list[str]:
    """Load the sample company, plant the canaries, save the default decisions."""
    body = c.post("/api/wizard/sessions", json={"kind": "new_source", "locale": "en"}).json()
    body = settle(c, answer(c, body, "continue", {"selected": ["demo_accounting"]}).json())
    assert body["step"]["state"] == "column_review", body["step"]
    planted = []
    for table in body["step"]["props"]["tables"]:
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
    step_to(c, body, "save", {"decisions": decisions_of(body["step"])}, expect="source_done")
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
    fake = provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[LEAKY_FIRST_PLAN],
                                    repair_plan=[built_plan()])
    with client_for(project) as c:
        connect_secret_source(c)
        planted = connect_sample_with_canaries(c)

        body = c.post("/api/wizard/sessions", json={"kind": "new_question", "locale": "en"}).json()
        body = step_to(c, body, "continue", {"selected": []}, text="revenue per customer", expect="plan_review")
        body = step_to(c, body, "build", expect="result")
        assert {ch["status"] for ch in body["step"]["props"]["checks"]} == {"pass"}
        body = step_to(c, body, "confirm", expect="schedule")
        step_to(c, body, "save", {"selected": "daily"}, expect="question_done")
        ai_rows = query("SELECT * FROM _havn.ai_calls")

    # The forced failure happened, and DuckDB's error carried a hidden value...
    assert [cl["purpose"] for cl in fake.calls] == ["route_question", "build_plan", "repair_plan"]
    failed = [r for r in reports if r.startswith('{"ok": false')]
    assert len(failed) == 1, [r[:200] for r in reports]
    assert f"{CANARY}democustomeremail" in failed[0], failed[0][:2000]
    assert "INT" in failed[0]
    # ...and the repair payload holds the failure without it.
    repair = fake.calls[2]
    assert repair["payload"]["failures"]
    repair_text = repair["system"] + "\n" + json.dumps(repair["payload"], ensure_ascii=False)
    assert CANARY not in repair_text and "democustomeremail" not in repair_text
    # The model did see the hidden columns by name, never their values.
    customer = next(t for t in fake.calls[1]["payload"]["tables"] if t["table"] == "landing.demo_customer")
    assert "email" in {col["name"] for col in customer["columns"]}

    forbidden = [CANARY, "CNRYfree", "Ring Kari", TOKEN] + planted
    places: dict[str, str] = {}
    for i, call in enumerate(fake.calls):
        places[f"call {i} {call['purpose']}"] = call["system"] + "\n" + json.dumps(call["payload"], ensure_ascii=False)
    for path in sessions.store_dir(project).glob("*.json"):
        places[f"session {path.name}"] = path.read_text(encoding="utf-8")
    registry = project.parent / "registry"
    files = [p for p in registry.rglob("*") if p.is_file()]
    assert any("inbox/playbooks" in str(p) for p in files), "the confirmed answer writes a candidate"
    for path in files:
        places[f"registry {path.relative_to(registry)}"] = path.read_text(encoding="utf-8")
    places["ai_calls"] = json.dumps([[str(v) for v in row] for row in ai_rows])
    fmt = logging.Formatter("%(name)s %(message)s")
    places["log"] = "\n".join(fmt.format(r) for r in caplog.records)
    assert len(ai_rows) == 3

    found = [(where, needle) for where, text in places.items() for needle in forbidden if needle in text]
    assert not found, found
