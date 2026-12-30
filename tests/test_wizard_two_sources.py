"""The wizard with the sample company and its webshop side by side."""

from __future__ import annotations

import json
from contextlib import contextmanager

import yaml

from havn.engine.wizard import library
from tests.test_wizard_new_question import set_often, start_question, step_to
from tests.test_wizard_new_source import (  # noqa: F401 - fixtures
    answer,
    client_for,
    load_tables,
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
    return load_tables(c, pick(c, connector))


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
        # Each source is loaded every morning from the start. A question about the books alone joins the books' job.
        body = step_to(c, start_question(c), "continue", {"selected": ["gross_margin_per_month"]}, expect="plan_review")
        body = step_to(c, body, "build", expect="result")
        head, rows = body["step"]["props"]["headline"], body["step"]["props"]["table"]["rows"]
        (also,) = head["also"]
        assert also["label"] and [also["value"], also["previous"]] == [r[2] for r in rows[:2]] and rows[0][0] == head["period"]
        body = step_to(c, body, "confirm", expect="question_done")
        set_often(c, body, "weekly")
        assert c.get("/api/simple/answers/gross-margin-per-month").json()["headline"]["also"] == head["also"]
        jobs = project / "orchestration"
        shop = yaml.safe_load((jobs / "simple-demo-webshop.yml").read_text())
        assert shop["targets"] == ["ingest/connector_demo_webshop.py"] and shop["schedules"] == ["0 6 * * *"]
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
        step_to(c, body, "confirm", expect="question_done")

        # It joins the job that builds the books already, which loads the webshop too and keeps its schedule.
        saved = {p.name: yaml.safe_load(p.read_text()) for p in jobs.glob("*.yml")}
        assert saved.pop("simple-demo-webshop.yml") == shop and set(saved) == {"simple-demo-accounting.yml"}, "the shop still comes every morning"
        job = saved["simple-demo-accounting.yml"]
        assert job["targets"][:2] == ["ingest/connector_demo_accounting.py", "ingest/connector_demo_webshop.py"]
        assert "gold.product_group_margin_by_month" in job["targets"] and job["schedules"] == ["0 6 * * 1"]
        answers = project / "simple/answers"
        assert yaml.safe_load((answers / "margin-per-product-group-month.yml").read_text())["job"] == "simple-demo_accounting"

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


def test_jobs_that_come_to_build_the_same_become_one(tmp_path):
    from types import SimpleNamespace

    from havn.engine.orchestration import discover_jobs, save_job
    from havn.engine.wizard.flows.question import schedule
    from havn.engine.wizard.saved import answers

    (tmp_path / "ingest").mkdir()
    for s in "abcd":
        (tmp_path / f"ingest/{s}.py").write_text("")

    def job(name, *targets, at="0 6 * * *", **more):
        save_job(tmp_path, {"name": name, "targets": list(targets), "schedules": [at] if at else [], **more})

    job("simple-a", "ingest/a.py", "gold.one")
    job("simple-b", "ingest/b.py", "gold.two")
    job("simple-c", "ingest/c.py", "gold.three", "gold.both", at="0 12 * * *")
    job("simple-report-x", "ingest/a.py", "gold.one", after=["meeting_report:x"])
    job("mine", "ingest/b.py", "gold.two")
    job("last", "ingest/d.py", at="after simple-b")
    (tmp_path / "simple/answers").mkdir(parents=True)
    (tmp_path / "simple/answers/two.yml").write_text("slug: two\ntitle: Two\njob: simple-b\n")
    # The new answer stands on a and b, and has just been put in a's job.
    job("simple-a", "ingest/a.py", "ingest/b.py", "gold.one", "gold.both")
    schedule._gather(SimpleNamespace(rt=SimpleNamespace(project_dir=tmp_path)), "simple-a", ["gold.both"])

    left = {j.name: (j.targets, j.schedules) for j in discover_jobs(tmp_path)}
    assert set(left) == {"simple-a", "simple-c", "simple-report-x", "mine", "last"}
    assert left["simple-a"][0] == ["ingest/a.py", "ingest/b.py", "gold.one", "gold.both", "gold.two"]
    assert left["simple-c"][0] == ["ingest/c.py", "gold.three"], "a time of its own, without the answer that moved"
    assert left["last"][1] == ["after simple-a"]
    assert answers.load_answer(tmp_path, "two")["job"] == "simple-a"
