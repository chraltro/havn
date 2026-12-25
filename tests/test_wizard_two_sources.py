"""The wizard with the sample company and its webshop side by side."""

from __future__ import annotations

import json
from contextlib import contextmanager

import yaml

from havn.engine.wizard import library
from tests.test_wizard_new_question import start_question, step_to
from tests.test_wizard_new_source import (  # noqa: F401 - fixtures
    answer,
    client_for,
    decisions_of,
    project,
    provider,
    query,
    settle,
)

CROSS = "margin_per_product_group_month"


def pick(c, connector: str) -> dict:
    body = c.post("/api/wizard/sessions", json={"kind": "new_source", "locale": "nb"}).json()
    return settle(c, answer(c, body, "continue", {"selected": [connector]}).json())


def connect(c, connector: str) -> dict:
    body = pick(c, connector)
    assert body["step"]["state"] == "column_review", body["step"]
    return settle(c, answer(c, body, "save", {"decisions": decisions_of(body["step"])}).json())


@contextmanager
def connected(project, *connectors):  # noqa: F811
    with client_for(project) as c:
        for connector in connectors:
            assert connect(c, connector)["step"]["state"] == "source_done", connector
        yield c


def offered(c) -> list[str]:
    return [o["id"] for o in start_question(c)["step"]["props"]["options"]]


def test_two_kinds_of_source_live_side_by_side(project, provider):  # noqa: F811
    with connected(project, "demo_accounting") as c:
        assert CROSS not in offered(c) and "gross_margin_per_month" in offered(c)
        assert connect(c, "demo_webshop")["step"]["state"] == "source_done"
        assert offered(c) == list(library.playbooks()), "every ready question, in the library's order"

        providers = json.loads((project / ".havn/wizard/providers.json").read_text())
        assert {k: v["connector"] for k, v in providers.items()} == {
            "accounting.v1": "demo_accounting", "webshop.v1": "demo_webshop"}
        sources = c.get("/api/simple/home?locale=nb").json()["sources"]
        assert [(s["label"], s["status"], s["rows"] > 1000) for s in sources] == [
            ("Eksempelfirma", "ok", True), ("Eksempelnettbutikk", "ok", True)]
        # The customer's name is hidden from the model in the shop's tables as in the books'.
        shown = dict(query("SELECT column_name, visible FROM _havn.ai_column_visibility "
                           "WHERE schema_name = 'bronze' AND table_name = 'shop_order'"))
        assert shown["customer_name"] is False and shown["invoice_number"] is True
        line = dict(query("SELECT column_name, visible FROM _havn.ai_column_visibility "
                          "WHERE schema_name = 'bronze' AND table_name = 'shop_order_line'"))
        assert all(line.values()), line


def test_only_the_webshop(project, provider):  # noqa: F811
    with connected(project, "demo_webshop") as c:
        assert offered(c) == []


def test_an_answer_over_both_sources(project, provider):  # noqa: F811
    from havn.engine.orchestration import preview_plan
    from havn.engine.transform.discovery import build_dag, discover_all_models

    with connected(project, "demo_accounting", "demo_webshop") as c:
        # A question about the books alone gets the books' job and nothing else.
        body = step_to(c, start_question(c), "continue", {"selected": ["gross_margin_per_month"]}, expect="plan_review")
        body = step_to(c, body, "build", expect="result")
        head, rows = body["step"]["props"]["headline"], body["step"]["props"]["table"]["rows"]
        (also,) = head["also"]
        assert also["label"] and [also["value"], also["previous"]] == [r[2] for r in rows[:2]] and rows[0][0] == head["period"]
        body = step_to(c, body, "confirm", expect="schedule")
        step_to(c, body, "save", {"selected": "weekly"}, expect="question_done")
        assert c.get("/api/simple/answers/gross-margin-per-month").json()["headline"]["also"] == head["also"]
        jobs = project / "orchestration"
        assert [p.name for p in jobs.glob("*.yml")] == ["simple-demo-accounting.yml"]
        books = yaml.safe_load((jobs / "simple-demo-accounting.yml").read_text())
        steps = [s["target"] for s in preview_plan(
            books["targets"], build_dag(discover_all_models(project)), project, resolve="upstream")["steps"]]
        assert "ingest/connector_demo_accounting.py" in steps and "ingest/connector_demo_webshop.py" not in steps

        body = step_to(c, start_question(c), "continue", {"selected": [CROSS]}, expect="plan_review")
        assert set(body["step"]["props"]["sources"]) == {"bronze.acc_invoice", "bronze.shop_order", "bronze.shop_order_line"}
        body = step_to(c, body, "build", expect="result")
        checks = {ch["id"]: ch["status"] for ch in body["step"]["props"]["checks"]}
        assert checks == {"answer_runs": "pass", "drill_sums_match": "pass", "control_order_lines": "pass",
                          "control_order_line_sales": "pass", "metric_product_group_margin_percent": "pass"}
        body = step_to(c, body, "confirm", expect="schedule")
        step_to(c, body, "save", {"selected": "daily"}, expect="question_done")

        # One job per source, each loading its own source first.
        saved = {p.name: yaml.safe_load(p.read_text()) for p in jobs.glob("*.yml")}
        assert set(saved) == {"simple-demo-accounting.yml", "simple-demo-webshop.yml"}
        assert saved["simple-demo-webshop.yml"]["targets"][0] == "ingest/connector_demo_webshop.py"
        for job in saved.values():
            assert job["schedules"] == ["0 6 * * *"]
            assert "gold.product_group_margin_by_month" in job["targets"]

        got = c.get("/api/simple/answers/margin-per-product-group-month/drill",
                    params={"period": "2026-10-01", "product_group": "Elektroverktøy"}).json()
        discount = [col["name"] for col in got["columns"]].index("discount_amount")
        # Ordered in September and invoiced in October: a few lines at the old price.
        assert sum(r[discount] > 0 for r in got["rows"]) > 0.9 * len(got["rows"])
        assert {n["label"] for n in got["chain"] if n["kind"] == "source"} == {"Sample company", "Sample webshop"}


def test_a_second_accounting_system_is_still_refused(project, provider):  # noqa: F811
    folder = project / ".havn/wizard"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "connections.json").write_text(json.dumps({"books": {"connector": "tripletex", "tables": []}}))
    (folder / "providers.json").write_text(json.dumps({"accounting.v1": {"connector": "tripletex", "connection": "books"}}))
    with client_for(project) as c:
        step = pick(c, "demo_accounting")["step"]
        assert step["state"] == "slot_taken" and "Tripletex" in step["props"]["text"]
        assert connect(c, "demo_webshop")["step"]["state"] == "source_done"


def test_connecting_again_brings_an_older_pack_up_to_date(project, provider):  # noqa: F811
    path = project / "transform/bronze/acc_ledger_posting.sql"
    entry = next(f for f in library.source("demo_accounting").pack_files if f["path"].endswith(path.name))
    older = "".join(ln for ln in entry["content"].splitlines(keepends=True) if "is_opening_balance" not in ln)
    older = older.replace("AS description,\n", "AS description\n")
    path.write_text(older)
    with client_for(project) as c:
        assert connect(c, "demo_accounting")["step"]["state"] == "source_done"
        assert library.same_content(path.read_text(), entry["content"])
        path.write_text(entry["content"] + "-- an engineer's change\n")
        step = pick(c, "demo_accounting")["step"]
        assert step["state"] == "slot_taken" and "acc_ledger_posting.sql" in step["props"]["text"]
        assert path.read_text().endswith("-- an engineer's change\n")
