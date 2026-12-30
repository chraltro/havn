"""A number that is in the workspace already is not stored a second time without somebody choosing it."""

from __future__ import annotations

import copy
import time

import duckdb
import pytest

from havn.engine.wizard.flows.question import building
from havn.engine.wizard.plans import already_built
from tests.test_wizard_new_question import (  # noqa: F401 - fixtures
    ROUTE_BUILD,
    Scripted,
    ask_typed,
    built_plan,
    client_for,
    connect_sample,
    project,
    provider,
    relations,
    step_to,
)


def as_view_of(table: str) -> dict:
    """The plan a model writes when the number is to be read from a table that is there."""
    plan = built_plan()
    plan["files"] = plan["files"][1:]
    plan["files"][0]["content"] = (
        "@config materialized=view, schema=gold\n@description Revenue excluding VAT per customer\n"
        "@assert row_count > 0\n@assert unique(customer_id)\n\n"
        f"SELECT customer_id, customer_name, turnover AS revenue FROM {table}\n")
    plan["drill"]["sql"] = (
        "SELECT i.invoice_id, i.amount_ex_vat FROM bronze.acc_invoice AS i JOIN bronze.acc_customer AS c "
        "ON c.customer_id = i.customer_id WHERE c.customer_name = $customer_name")
    return plan


def make_turnover(c, project, rounded: bool = False) -> None:
    """Somebody's own table with the same number, under other names and with other SQL."""
    amount = "round(SUM(i.amount_ex_vat))" if rounded else "SUM(i.amount_ex_vat)"
    path = project / "transform/gold/customer_turnover.sql"
    path.write_text("@config materialized=table, schema=gold\n@description Turnover of each customer\n\n"
                    f"SELECT i.customer_id, c.customer_name, {amount} AS turnover\n"
                    "FROM bronze.acc_invoice AS i LEFT JOIN bronze.acc_customer AS c USING (customer_id)\nGROUP BY ALL\n")
    r = c.post("/api/transform", json={"targets": ["gold.customer_turnover"]})
    assert r.status_code == 200, r.text


@pytest.mark.parametrize("rounded", [False, True])
def test_that_the_number_is_there_already_stands_below_it(project, provider, rounded):  # noqa: F811
    provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[built_plan()])
    with client_for(project) as c:
        connect_sample(c)
        make_turnover(c, project, rounded)
        body = step_to(c, ask_typed(c), "build", expect="result")
        step = body["step"]
        assert step["body"] is None, "nobody who asked for something else starts with reading this"
        assert (("Nearly the same" if rounded else "The same") + " number is already in the table gold.customer_turnover."
                in step["props"]["answer"]["assumptions"])
        assert "read_there" not in [a["id"] for a in step["actions"]]


def test_a_table_about_the_same_that_says_something_else_is_named(project, provider):  # noqa: F811
    provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[built_plan()])
    with client_for(project) as c:
        connect_sample(c)
        make_turnover(c, project)
        there = project / "transform/gold/customer_turnover.sql"
        (project / "transform/gold/revenue_of_customers.sql").write_text(there.read_text().replace("AS turnover", "* 1.25 AS revenue"))
        there.unlink()
        assert c.post("/api/transform", json={"targets": ["gold.revenue_of_customers"]}).status_code == 200
        step = step_to(c, ask_typed(c), "build", expect="result")["step"]
        assert step["body"] == "The table gold.revenue_of_customers is about the same and says something else."
        assert "read_there" in [a["id"] for a in step["actions"]]


def test_the_number_can_be_read_from_the_table_that_is_named(project, provider, monkeypatch):  # noqa: F811
    named = building.table_there_before
    monkeypatch.setattr(building, "table_there_before", lambda *a: (there := named(*a)) and {**there, "another": True})
    fake = provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[built_plan(), built_plan()],
                                    repair_plan=[as_view_of("gold.customer_turnover")])
    with client_for(project) as c:
        connect_sample(c)
        make_turnover(c, project)
        body = step_to(c, ask_typed(c), "build", expect="result")
        figure = body["step"]["props"]["headline"]["value"]
        body = step_to(c, body, "read_there", expect="plan_review")
        told = next(x for x in reversed(fake.calls) if x["purpose"] in ("build_plan", "repair_plan"))["payload"]
        assert "gold.customer_turnover" in told["clarifications"][-1]["question"]
        assert told["existing_models"][0]["table"] == "gold.customer_turnover"
        assert body["step"]["props"]["sources"] == ["gold.customer_turnover"], "a plan that calculates it again is refused"
        step = step_to(c, body, "build", expect="result")["step"]
        assert step["props"]["headline"]["value"] == figure and step["body"] is None
        step_to(c, {**body, "step": step}, "confirm", expect="question_done")
        until = time.monotonic() + 30  # it is removed in the background
        while "wz_invoices" in relations("silver") and time.monotonic() < until:
            time.sleep(0.05)
        assert "wz_invoices" not in relations("silver"), "the table nobody kept is gone"


def test_the_user_can_keep_a_number_of_its_own(project, provider):  # noqa: F811
    fake = provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[built_plan()])
    with client_for(project) as c:
        connect_sample(c)
        make_turnover(c, project)
        step_to(c, step_to(c, ask_typed(c), "build", expect="result"), "confirm", expect="question_done")
        assert fake.purposes().count("build_plan") == 1
        assert "wz_revenue_by_customer" in relations("gold")


def test_no_question_when_the_plan_reads_the_table(project, provider):  # noqa: F811
    provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[as_view_of("gold.customer_turnover")])
    with client_for(project) as c:
        connect_sample(c)
        make_turnover(c, project)
        step_to(c, ask_typed(c), "build", expect="result")


PLAN = {
    "answer": {"spec": {"metrics": ["sales"], "dimensions": ["grp"], "grain": "month"}},
    "files": [
        {"path": "transform/gold/new.sql", "content": "@config materialized=table, schema=gold\n@grain month, grp\nSELECT 1"},
        {"path": "metrics/new.yml", "content": "metrics:\n  - {name: sales, model: gold.new, measure: SUM(sales), dimensions: [grp], time_dimension: month}\n"},
    ],
}


@pytest.fixture
def conn():
    with duckdb.connect() as c:
        c.execute("CREATE SCHEMA gold; CREATE SCHEMA silver")
        c.execute("CREATE TABLE gold.new AS SELECT DATE '2026-01-01' + INTERVAL (m) MONTH AS month, g AS grp, "
                  "100.123 * (m + 1) + length(g) * 7 AS sales FROM range(12) t(m), (VALUES ('Tools'), ('Clothes')) x(g)")
        yield c


def test_a_table_with_more_months_and_rounded_numbers_is_nearly_the_same(conn):
    conn.execute("CREATE TABLE gold.old AS SELECT CAST(month AS DATE) AS m, upper(grp) AS product_group, round(sales, 1) AS actual, 1 AS budget FROM gold.new "
                 "UNION ALL SELECT DATE '2025-12-01', 'TOOLS', 9, 1")
    assert already_built.find(conn, PLAN, ["gold.old"]) == {"table": "gold.old", "exact": False}
    conn.execute("CREATE VIEW silver.twin AS SELECT * FROM gold.new")
    assert already_built.find(conn, PLAN, ["gold.old", "silver.twin"]) == {"table": "silver.twin", "exact": True}


def test_a_share_is_told_by_the_numbers_it_is_worked_out_from(conn):
    conn.execute("ALTER TABLE gold.new ADD COLUMN cost DOUBLE; UPDATE gold.new SET cost = sales * 0.6 + 3; CREATE TABLE gold.old AS SELECT * FROM gold.new")
    plan = copy.deepcopy(PLAN)
    plan["files"][1]["content"] = plan["files"][1]["content"].replace("SUM(sales)", "'100 * (SUM(sales) - SUM(cost)) / SUM(sales)'")
    assert already_built.find(conn, plan, ["gold.old"]) == {"table": "gold.old", "exact": True, "parts": True}


@pytest.mark.parametrize("sql", [
    "SELECT month, grp, sales * 1.02 AS sales FROM gold.new",  # another number
    "SELECT month, grp, sales FROM gold.new WHERE month >= DATE '2026-04-01'",  # only some of the rows
    "SELECT month, grp, sales FROM gold.new UNION ALL SELECT month + INTERVAL 2 YEAR, grp, sales FROM gold.new",  # many more
    "SELECT month, sum(sales) AS sales FROM gold.new GROUP BY ALL",  # not split the same way
    "SELECT month, grp, CAST(sales AS VARCHAR) AS sales FROM gold.new",
])
def test_what_is_not_the_same_number_is_left_alone(conn, sql):
    conn.execute(f"CREATE TABLE gold.old AS {sql}")
    assert already_built.find(conn, PLAN, ["gold.old", "gold.gone"]) is None


def test_a_table_about_the_same_with_another_number_is_named(conn):
    plan = copy.deepcopy(PLAN)
    plan["files"][0].update(path="transform/gold/payroll_cost_share_by_month.sql", content="@config materialized=table, schema=gold\n@grain month\nSELECT 1")
    plan["files"][1]["content"] = ("metrics:\n  - {name: payroll_share_percent, model: gold.payroll_cost_share_by_month, measure: SUM(share), dimensions: [], time_dimension: month}\n")
    plan["answer"]["spec"] = {"metrics": ["payroll_share_percent"], "dimensions": [], "grain": "month"}
    conn.execute("CREATE TABLE gold.payroll_cost_share_by_month AS SELECT DATE '2026-01-01' + INTERVAL (m) MONTH AS month, 22.5 + m AS share FROM range(12) t(m)")
    conn.execute("CREATE TABLE gold.payroll_share_of_revenue AS SELECT CAST(month AS DATE) AS month, share * 8 AS payroll_share, 1000 AS revenue FROM gold.payroll_cost_share_by_month")
    conn.execute("CREATE TABLE gold.payroll_by_department AS SELECT month, share AS pay FROM gold.payroll_cost_share_by_month")
    others = ["gold.payroll_by_department", "gold.payroll_share_of_revenue", "gold.new"]
    assert already_built.find(conn, plan, others[1:]) is None
    found = already_built.another_number(conn, plan, others)
    assert found == {"table": "gold.payroll_share_of_revenue", "column": "payroll_share", "key": "month"}
    assert [float(r[1]) for r in conn.execute(already_built.newest_rows(found)).fetchall()] == [268.0, 260.0]
    assert already_built.another_number(conn, PLAN, others) is None, "a name that is about nothing the two share"


def test_two_numbers_split_the_same_way_are_not_about_the_same(conn):
    plan = copy.deepcopy(PLAN)
    plan["files"][0].update(path="transform/gold/overtime_by_department_day.sql", content="@config materialized=table, schema=gold\n@grain department, day\nSELECT 1")
    plan["files"][1]["content"] = ("metrics:\n  - {name: overtime_hours, model: gold.overtime_by_department_day, measure: SUM(overtime_hours), "
                                   "dimensions: [department], time_dimension: day}\n")
    plan["answer"]["spec"] = {"metrics": ["overtime_hours"], "dimensions": ["department"], "grain": "month"}
    conn.execute("CREATE TABLE gold.overtime_by_department_day AS SELECT CAST(month AS DATE) AS day, grp AS department, sales AS overtime_hours FROM gold.new")
    for name, number in (("stops_by_department_day", "stops"), ("overtime_cost_by_department_day", "overtime_cost")):
        conn.execute(f"CREATE TABLE gold.{name} AS SELECT day, department, overtime_hours * 3 AS {number} FROM gold.overtime_by_department_day")
    assert already_built.another_number(conn, plan, ["gold.stops_by_department_day"]) is None
    assert already_built.another_number(conn, plan, ["gold.overtime_cost_by_department_day"])["column"] == "overtime_cost"


def test_numbers_that_are_all_alike_say_nothing(conn):
    conn.execute("UPDATE gold.new SET sales = 0; CREATE TABLE gold.old AS SELECT * FROM gold.new")
    assert already_built.find(conn, copy.deepcopy(PLAN), ["gold.old"]) is None


@pytest.mark.parametrize("choice", ["o1", "o2"])
def test_a_number_for_a_dashboard_is_asked_about_too(project, provider, choice):  # noqa: F811
    from tests.test_wizard_new_dashboard import Planner, asked, saved, start

    def plan(payload):
        there = any("gold.customer_turnover" in x["question"] for x in payload["clarifications"])
        return as_view_of("gold.customer_turnover") if there else built_plan()

    fake = provider["p"] = Planner({"title": "Sales", "tiles": [asked("revenue per customer", "wz")]}, {"revenue per customer": plan})
    with client_for(project) as c:
        connect_sample(c)
        make_turnover(c, project)
        body = step_to(c, start(c), "continue", {"selected": []}, text="revenue per customer", expect="proposal")
        body = step_to(c, body, body["step"]["actions"][0]["id"], expect="clarify")
        assert "gold.customer_turnover" in body["step"]["body"]
        body = step_to(c, body, "continue", {"selected": [choice]}, expect="proposal")
        step_to(c, body, body["step"]["actions"][0]["id"], expect="dashboard_done")
        assert len(saved(project)) == 1
        assert ("wz_invoices" in relations("silver")) == (choice == "o2")
        assert len(fake.planned) == (2 if choice == "o1" else 1)
