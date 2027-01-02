"""Reconciliation on small, known tables: each check passes, and each fails when it should."""

from __future__ import annotations

import copy
import datetime as dt
import json
from decimal import Decimal

import duckdb
import pytest
import yaml

from havn.engine.semantic import MetricDef, parse_metric
from havn.engine.wizard.plans.plan import localise, sql_body
from havn.engine.wizard.plans.reconcile import _matched, _rounding, _spread_thin, failures, reconcile
from tests.test_wizard_new_question import built_plan
from tests.wizard_plans import WHY_OCTOBER, load_orders, margin_plan, webshop_plan

CUSTOMERS = 40


def build(conn, plan: dict) -> dict:
    """Create the plan's models in ``conn`` and return its metrics."""
    for f in plan["files"]:
        if f["path"].endswith(".sql"):
            _, schema, name = f["path"][:-4].split("/")
            conn.execute(f"CREATE SCHEMA IF NOT EXISTS {schema}")
            conn.execute(f"CREATE OR REPLACE TABLE {schema}.{name} AS {sql_body(f['content'])}")
    metrics = {}
    for f in plan["files"]:
        if f["path"].startswith("metrics/"):
            for entry in yaml.safe_load(f["content"])["metrics"]:
                m = parse_metric(entry, f["path"])
                metrics[m.name] = m
    return metrics


@pytest.fixture
def conn():
    c = duckdb.connect()
    c.execute("CREATE SCHEMA bronze")
    c.execute(f"""CREATE TABLE bronze.acc_customer AS
        SELECT CAST(i AS VARCHAR) AS customer_id, 'Customer ' || i AS customer_name
        FROM range(1, {CUSTOMERS + 1}) t(i)""")
    c.execute(f"""CREATE TABLE bronze.acc_invoice AS
        SELECT CAST(n AS VARCHAR) AS invoice_id, CAST(1 + n % {CUSTOMERS} AS VARCHAR) AS customer_id,
               DATE '2025-01-01' + CAST(n % 300 AS INTEGER) AS invoice_date,
               CAST(round(100 + (n * 37) % 900 + 0.25, 2) AS DECIMAL(18,2)) AS amount_ex_vat
        FROM range(1, 401) t(n)""")
    yield c
    c.close()


def statuses(checks):
    return {c["id"]: c["status"] for c in checks}


def test_a_correct_build_passes(conn):
    plan = built_plan()
    metrics = build(conn, plan)
    checks = reconcile(conn, plan, metrics, seed="ws_1", locale="en")
    assert statuses(checks) == {"answer_runs": "pass", "drill_sums_match": "pass", "control_invoices_total": "pass"}
    by_id = {c["id"]: c for c in checks}
    assert by_id["answer_runs"]["detail"] == f"{CUSTOMERS} rows"
    assert by_id["drill_sums_match"]["detail"].startswith(f"All {CUSTOMERS} numbers")
    control = by_id["control_invoices_total"]
    assert control["left"] == control["right"] and control["difference"] == "0.00"
    assert failures(checks) == []


def test_empty_answer_fails_first_and_stops(conn):
    plan = built_plan()
    metrics = build(conn, plan)
    conn.execute("DELETE FROM gold.wz_revenue_by_customer")
    checks = reconcile(conn, plan, metrics, seed="ws_1", locale="en")
    assert statuses(checks) == {"answer_runs": "fail"}
    assert failures(checks) == [{"check": "answer_runs", "summary": "the answer query returned no rows"}]


def two_metrics(measure: str) -> dict:
    """The correct plan with a second metric over a column the model computes as ``measure``."""
    plan = built_plan()
    gold, metric = plan["files"][1], plan["files"][2]
    gold["content"] = gold["content"].replace("AS revenue\n", f"AS revenue, {measure} AS days_to_pay\n")
    metric["content"] += ("  - name: wz_days\n    model: gold.wz_revenue_by_customer\n"
                          "    measure: AVG(days_to_pay)\n    dimensions: [customer_name]\n")
    plan["answer"]["spec"]["metrics"].append("wz_days")
    plan["answer"]["labels"] = {"en": {"wz_days": "Days to pay"}}
    return plan


def test_a_metric_that_is_empty_everywhere_fails(conn):
    plan = two_metrics("CAST(NULL AS INTEGER)")
    checks = reconcile(conn, plan, build(conn, plan), seed="ws_1", locale="en")
    assert statuses(checks) == {"answer_runs": "fail"}
    assert checks[0]["detail"] == "Days to pay is empty on every row"
    assert "wz_days is null on every row" in checks[0]["summary"]


def test_a_metric_with_some_empty_rows_passes(conn):
    plan = two_metrics("NULLIF(COUNT(*), 14)")
    checks = reconcile(conn, plan, build(conn, plan), seed="ws_1", locale="en")
    assert statuses(checks)["answer_runs"] == "pass"


def test_a_second_metric_is_said_to_be_unchecked(conn):
    plan = two_metrics("COUNT(*)")
    checks = reconcile(conn, plan, build(conn, plan), seed="ws_1", locale="en")
    assert statuses(checks)["control_invoices_total"] == "pass"
    assert checks[-1] | {"summary": ""} == {"id": "metric_wz_days", "label": "Days to pay", "status": "warn",
                                            "detail": "not checked against the source", "summary": ""}
    assert failures(checks) == []


def with_its_own_check(plan: dict) -> dict:
    """The plan of :func:`two_metrics` where the second number is a sum with a control and rows of its own."""
    metric = plan["files"][2]
    metric["content"] = metric["content"].replace("AVG(days_to_pay)", "SUM(days_to_pay)")
    plan["drill"]["also"] = [{"metric": "wz_days", "measure_column": plan["drill"]["measure_column"], "aggregate": "count",
                              "denominator_column": None, "scale": None, "sql": None}]
    plan["controls"].append({"id": "count", "label": "Invoices", "strict": True, "metric": "wz_days",
                             "sql": plan["controls"][0]["sql"].replace("SUM(amount_ex_vat)", "COUNT(*)")})
    return plan


def test_a_second_metric_with_a_control_and_rows_of_its_own_is_checked(conn):
    plan = with_its_own_check(two_metrics("COUNT(*)"))
    checks = reconcile(conn, plan, build(conn, plan), seed="ws_1", locale="en")
    assert statuses(checks)["control_count"] == "pass", checks
    assert statuses(checks)["metric_wz_days"] == "pass", checks[-1]


def test_a_second_metric_that_disagrees_with_its_control_fails(conn):
    plan = with_its_own_check(two_metrics("COUNT(*) + 1"))
    assert statuses(reconcile(conn, plan, build(conn, plan), seed="ws_1", locale="en"))["control_count"] == "fail"


def test_a_second_metric_that_is_zero_everywhere_says_so(conn):
    plan = two_metrics("0")
    checks = reconcile(conn, plan, build(conn, plan), seed="ws_1", locale="en")
    assert (checks[-1]["status"], checks[-1]["detail"]) == ("warn", "0 in all the data")


@pytest.mark.parametrize("limits,status,detail", [
    ({"min": 0}, "pass", "none of the numbers is below 0"),
    ({"min": 0, "max": 10_000_000}, "pass", "every row is between 0 and 10,000,000"),
    ({"min": None, "max": 1.5}, "fail", "cannot be above 1.50"),
])
def test_every_row_is_held_to_the_bounds(conn, limits, status, detail):
    plan = built_plan()
    plan["answer"]["range"] = limits
    checks = {c["id"]: c for c in reconcile(conn, plan, build(conn, plan), seed="ws_1", locale="en")}
    assert checks["within_bounds"]["status"] == status
    assert detail in checks["within_bounds"]["detail"]


def test_one_impossible_row_is_named_and_not_refused(conn):
    plan = built_plan()
    plan["answer"]["range"] = {"min": 0}
    metrics = build(conn, plan)
    conn.execute("UPDATE gold.wz_revenue_by_customer SET revenue = -23.9 WHERE customer_name = 'Customer 7'")
    checks = reconcile(conn, plan, metrics, seed="ws_1", locale="nb")
    found = next(c for c in checks if c["id"] == "within_bounds")
    assert found["status"] == "warn"
    assert found["detail"].startswith("1 av 40 rader er under 0,00: Customer 7 −23,90. ") or \
        found["detail"].startswith("1 av 40 rader er under 0: Customer 7 −23,90. ")
    assert "Årsaken er ikke undersøkt" in found["detail"]
    assert "Customer" not in found["summary"] and "23" not in found["summary"]


def test_the_number_as_a_whole_or_most_rows_outside_is_refused(conn):
    plan = built_plan()
    plan["answer"].update(range={"min": 0}, unit="%")
    metrics = build(conn, plan)
    conn.execute("UPDATE gold.wz_revenue_by_customer SET revenue = -23.9 WHERE customer_name <> 'Customer 7'")
    found = next(c for c in reconcile(conn, plan, metrics, seed="ws_1", locale="en") if c["id"] == "within_bounds")
    assert found["status"] == "fail"
    conn.execute("UPDATE gold.wz_revenue_by_customer SET revenue = CASE customer_name WHEN 'Customer 7' THEN -1e9 ELSE 1 END")
    found = next(c for c in reconcile(conn, plan, metrics, seed="ws_1", locale="en") if c["id"] == "within_bounds")
    assert found["status"] == "fail" and "never clamp" in found["summary"] and "9" not in found["summary"]


def test_more_rows_than_three_are_counted(conn):
    plan = built_plan()
    plan["answer"].update(range={"max": 100}, unit="%")
    plan["files"][2]["content"] = plan["files"][2]["content"].replace("SUM(revenue)", "AVG(revenue)")
    metrics = build(conn, plan)
    conn.execute("UPDATE gold.wz_revenue_by_customer SET revenue = CASE WHEN CAST(customer_id AS INTEGER) <= 5 "
                 "THEN 100 + CAST(customer_id AS INTEGER) ELSE 50 END")
    found = next(c for c in reconcile(conn, plan, metrics, seed="ws_1", locale="en") if c["id"] == "within_bounds")
    assert found["status"] == "warn", found
    assert found["detail"].startswith("5 of 40 rows are above 100%: Customer 5 105.00%, Customer 4 104.00%, "
                                      "Customer 3 103.00% and 2 more. ")


def gross_margin(cogs: str = "SUM(CASE WHEN account_number BETWEEN 4000 AND 4999 THEN amount ELSE 0 END)") -> dict:
    """A gross margin as a model writes it for books that have no cost of goods."""
    plan = margin_plan()
    plan["files"] = [
        {"path": "transform/gold/wz_gross.sql", "content": (
            "@config materialized=table, schema=gold\n@description Revenue and cost of goods per month\n"
            "@assert row_count > 0\n@assert unique(month_start)\n\n"
            "SELECT CAST(date_trunc('month', posting_date) AS DATE) AS month_start,\n"
            f"       SUM(CASE WHEN account_number < 4000 THEN -amount END) AS revenue, {cogs} AS cogs\n"
            "FROM bronze.acc_ledger_posting GROUP BY 1\n")},
        {"path": "metrics/wz_margin.yml", "content": (
            "metrics:\n  - name: wz_margin\n    model: gold.wz_gross\n"
            "    measure: 100.0 * (SUM(revenue) - SUM(cogs)) / NULLIF(SUM(revenue), 0)\n"
            "    time_dimension: month_start\n")},
    ]
    plan["drill"] = {"sql": "SELECT 1 AS x", "params": [], "measure_column": "x", "aggregate": "none"}
    plan["controls"] = [
        {"id": "revenue", "label": "Omsetning i hovedboken", "strict": True, "of": "SUM(revenue)",
         "sql": "SELECT SUM(-amount) AS value FROM bronze.acc_ledger_posting WHERE account_number < 4000"},
        {"id": "cogs", "label": "Varekost i hovedboken", "strict": True, "of": "SUM(cogs)",
         "sql": "SELECT SUM(amount) AS value FROM bronze.acc_ledger_posting WHERE account_number BETWEEN 4000 AND 4999"},
    ]
    return plan


def hollow(conn, plan: dict, **extra) -> dict | None:
    plan = {**localise(plan, "nb"), **extra}
    checks = reconcile(conn, plan, build(conn, plan), seed="ws_1", locale="nb")
    return next((c for c in checks if c["id"] == "empty_part"), None)


def test_a_part_that_is_zero_over_all_the_data_is_no_answer(ledger):
    found = hollow(ledger, gross_margin())
    assert found["status"] == "fail"
    assert found["detail"] == "Varekost i hovedboken er 0 i alle dataene, så tallet sier ikke noe."
    assert "answer with cannot" in found["summary"]
    # Without a control that names the part it is found all the same, and so is a null.
    plan = gross_margin("SUM(CASE WHEN account_number BETWEEN 4000 AND 4999 THEN amount END)")
    plan["controls"].pop()
    assert hollow(ledger, plan)["detail"].startswith("cogs er 0 i alle dataene")
    assert hollow(ledger, gross_margin(), accepts_zero=True)["status"] == "warn"


def test_a_missing_part_hidden_in_a_column_is_found(ledger):
    plan = gross_margin("SUM(CASE WHEN account_number < 5000 THEN -amount END)")
    plan["files"][1]["content"] = plan["files"][1]["content"].replace(
        "(SUM(revenue) - SUM(cogs))", "SUM(cogs)")
    plan["controls"] = plan["controls"][:1]
    assert hollow(ledger, plan)["detail"].startswith("Driftsmargin (%) er 100 på alle 12 radene")


def test_a_part_that_is_zero_in_one_period_is_ordinary(ledger):
    ledger.execute("INSERT INTO bronze.acc_ledger_posting VALUES ('x', '1', DATE '2026-04-03', 4300, 250)")
    assert hollow(ledger, gross_margin()) is None
    assert hollow(ledger, margin_plan()) is None


def test_a_link_inside_one_source_is_not_shown(conn):
    def inside(plan):
        plan["links"].append({"left": "bronze.acc_invoice", "left_column": "customer_id", "right": "bronze.acc_customer",
                              "right_column": "customer_id", "rows": "invoices", "finds": "a customer"})

    assert [k for k in checked(conn, inside) if k.startswith("link")] == ["link_1"]


def test_one_row_is_not_written_in_the_plural():
    from havn.engine.wizard.copy import t

    assert t("check.rows", "nb", rows=1) == "1 rad" and t("check.rows", "en", rows=2) == "2 rows"
    assert t("source_done.text", "nb", rows="1", tables=3, source="X") == "1 rad fra 3 tabeller er hentet fra X."


def test_a_row_that_does_not_add_up_fails_without_naming_it_to_the_model(conn):
    plan = built_plan()
    metrics = build(conn, plan)
    # The largest row is always drilled, whatever the seed.
    top = conn.execute("SELECT customer_name FROM gold.wz_revenue_by_customer ORDER BY revenue DESC LIMIT 1").fetchone()[0]
    conn.execute("UPDATE gold.wz_revenue_by_customer SET revenue = revenue + 1 WHERE customer_name = ?", [top])
    checks = reconcile(conn, plan, metrics, seed="ws_1", locale="en")
    drill = next(c for c in checks if c["id"] == "drill_sums_match")
    assert drill["status"] == "fail"
    assert top in drill["detail"] and drill["difference"] == "1.00"
    sent = json.dumps(failures(checks))
    assert top not in sent and "1.00" not in sent


def test_a_drill_that_cannot_be_checked_says_so_in_the_readers_language(conn):
    plan = built_plan()
    metrics = build(conn, plan)
    plan["drill"]["params"] = ["region"]
    drill = next(c for c in reconcile(conn, plan, metrics, seed="ws_1", locale="nb") if c["id"] == "drill_sums_match")
    assert drill["status"] == "fail"
    assert drill["detail"] == "Radene bak deles på region, som svaret ikke har noen kolonne for"
    assert drill["summary"] == "drill param region has no column in the answer"


def test_a_row_that_does_not_add_up_is_named_as_a_reader_says_it():
    from types import SimpleNamespace

    from havn.engine.wizard.plans.reconcile import _place

    row, spec = (dt.date(2026, 5, 1), "Drammen", None), SimpleNamespace(grain="month")
    assert _place(spec, row, {"period": 0, "city": 1}, "nb") == "mai 2026, Drammen"
    assert _place(spec, row, {"city": 1, "customer": 2}, "en") == "Drammen, rows without a value"
    assert _place(spec, row, {}, "nb") == "hele svaret"


def test_aggregate_none_is_a_warning(conn):
    plan = built_plan()
    plan["drill"]["aggregate"] = "none"
    metrics = build(conn, plan)
    checks = reconcile(conn, plan, metrics, seed="ws_1", locale="nb")
    drill = next(c for c in checks if c["id"] == "drill_sums_match")
    assert drill["status"] == "warn" and drill["detail"] == "ikke kontrollert rad for rad"


@pytest.fixture
def ledger(conn):
    """Twelve months of income, wages and rent; December has costs and no income."""
    conn.execute("""CREATE TABLE bronze.acc_ledger_posting AS
        SELECT CAST(n AS VARCHAR) AS posting_id, CAST(1000 + n AS VARCHAR) AS voucher_number,
               DATE '2026-01-05' + to_months(CAST(n % 12 AS INTEGER)) AS posting_date,
               CASE n // 12 WHEN 0 THEN 3000 WHEN 1 THEN 3000 WHEN 2 THEN 5000 ELSE 6300 END AS account_number,
               CAST(CASE WHEN n // 12 < 2 THEN -(1000 + 37 * n) ELSE 300 + 11 * n END AS DECIMAL(18,2)) AS amount
        FROM range(48) t(n) WHERE NOT (n % 12 = 11 AND n // 12 < 2)""")
    return conn


def test_a_ratio_is_recomputed_from_its_rows(ledger):
    plan = localise(margin_plan(), "nb")
    checks = reconcile(ledger, plan, build(ledger, plan), seed="ws_1", locale="en")
    assert statuses(checks) == {"answer_runs": "pass", "drill_sums_match": "pass", "control_ledger_margin": "pass"}
    # December has no income: the answer is empty there, and so are its rows.
    assert next(c for c in checks if c["id"] == "drill_sums_match")["detail"].startswith("All 12 numbers")


def test_a_ratio_that_is_off_fails(ledger):
    plan = localise(margin_plan(), "nb")
    metrics = build(ledger, plan)
    ledger.execute("UPDATE gold.wz_margin_by_month SET wages = wages + 20 WHERE month(month_start) = 3")
    assert statuses(reconcile(ledger, plan, metrics, seed="ws_1"))["drill_sums_match"] == "fail"


def test_the_parts_of_a_change_are_checked(ledger):
    plan = localise(margin_plan(comparison=copy.deepcopy(WHY_OCTOBER)), "nb")
    metrics = build(ledger, plan)
    got = next(c for c in reconcile(ledger, plan, metrics, seed="ws_1", locale="en") if c["id"] == "comparison")
    assert got["status"] == "pass" and "add up to" in got["detail"]

    plan["answer"]["comparison"]["parts"].pop()
    got = next(c for c in reconcile(ledger, plan, metrics, seed="ws_1", locale="en") if c["id"] == "comparison")
    assert got["status"] == "fail" and "does not give the metric" in got["summary"]

    plan["answer"]["comparison"]["period"] = "2031-01-01"
    got = next(c for c in reconcile(ledger, plan, metrics, seed="ws_1", locale="en") if c["id"] == "comparison")
    assert got["status"] == "fail" and "2031" not in got["summary"]


def test_a_missing_ratio_is_not_zero(ledger):
    plan = localise(margin_plan(), "nb")
    plan["files"][2]["content"] = plan["files"][2]["content"].replace("100.0 * (", "coalesce(100.0 * (").replace(
        "NULLIF(SUM(revenue), 0)", "NULLIF(SUM(revenue), 0), 0)")
    assert statuses(reconcile(ledger, plan, build(ledger, plan), seed="ws_1"))["drill_sums_match"] == "fail"


def test_drill_value():
    from havn.engine.wizard.plans.reconcile import drill_value

    ratio = {"aggregate": "ratio", "measure_column": "A", "denominator_column": "b", "scale": 100}
    rows = [(Decimal("1"), 4), (None, 4), (Decimal("3"), None)]
    assert drill_value(["a", "B"], rows, ratio) == 50
    assert drill_value(["a", "b"], rows, {**ratio, "scale": None}) == Decimal("0.5")
    assert drill_value(["a", "b"], [(1, 2), (1, -2)], ratio) is None
    assert drill_value(["a", "b"], [], ratio) is None
    assert drill_value(["a", "b"], rows, {"aggregate": "sum", "measure_column": "a"}) == 4


def two_source_map():
    from havn.engine.wizard.plans.parts import SourceMap

    return SourceMap(source_of={"bronze.acc_invoice": "books", "bronze.acc_customer": "books",
                                "landing.nettbutikk_ordre": "landing.nettbutikk_ordre"},
                     names={"books": {"nb": "Regnskap", "en": "Accounting"},
                            "landing.nettbutikk_ordre": {"nb": "nettbutikk", "en": "webshop"}},
                     columns={"landing.nettbutikk_ordre": {"kundenavn", "belop_eks_mva"}})


def checked(conn, change=lambda plan: None, unknown: int = 3, after: str = "") -> dict:
    """The checks of the webshop plan by id, after ``change`` to the plan and ``after`` run on what it built."""
    load_orders(conn, unknown)
    plan = localise(webshop_plan(), "en")
    change(plan)
    metrics = build(conn, plan)
    if after:
        conn.execute(after)
    checks = reconcile(conn, plan, metrics, seed="ws_1", locale="en", sources=two_source_map().with_plan(plan))
    return {c["id"]: c for c in checks}


def test_an_answer_over_two_sources_passes(conn):
    got = checked(conn)
    assert {k: c["status"] for k, c in got.items()} == {
        "answer_runs": "pass", "drill_sums_match": "pass", "control_books_revenue": "pass",
        "control_webshop_orders": "pass", "parts": "pass", "sources": "pass", "link_1": "pass"}, got
    (orders,), (share,) = conn.execute("SELECT count(*) FROM landing.nettbutikk_ordre UNION ALL SELECT "
                                       "round(100 * sum(web_revenue) / sum(revenue), 2) FROM gold.wz_web_share_by_customer").fetchall()
    assert str(share) in got["parts"]["detail"]
    assert "Accounting" in got["sources"]["detail"] and "webshop" in got["sources"]["detail"]
    assert got["link_1"]["label"] == "Link between webshop and Accounting (ordrer)"
    assert got["link_1"]["detail"].startswith(f"{int(orders) - 3} of {int(orders)} ordrer found en kunde i regnskapet.")
    assert "of the others is" in got["link_1"]["detail"]


def test_rows_that_find_no_partner_are_a_warning(conn):
    got = checked(conn, unknown=20)
    assert got["link_1"]["status"] == "warn"
    assert {got[k]["status"] for k in ("control_webshop_orders", "parts", "sources")} == {"pass"}
    assert "Privatkunde" not in json.dumps(got)


def test_a_link_that_never_matches_fails(conn):
    got = checked(conn, unknown=1000)
    assert got["link_1"]["status"] == "fail"


def test_a_join_that_drops_orders_fails(conn):
    def inner(plan):
        f = plan["files"][0]
        f["content"] = f["content"].replace("FROM landing.nettbutikk_ordre AS o\nLEFT JOIN", "FROM landing.nettbutikk_ordre AS o\nJOIN")

    got = checked(conn, inner)
    assert got["control_webshop_orders"]["status"] == "fail"
    assert "SUM(web_revenue)" in got["control_webshop_orders"]["summary"]
    assert got["sources"]["status"] == "warn" and got["sources"]["detail"] == "not checked against webshop"


def test_a_part_that_is_off_fails(conn):
    got = checked(conn, after="UPDATE gold.wz_web_share_by_customer SET revenue = revenue * 2 WHERE customer_name = 'Customer 3'")
    assert got["control_books_revenue"]["status"] == "fail" and got["control_webshop_orders"]["status"] == "pass"


def test_a_source_without_a_control_is_named(conn):
    got = checked(conn, lambda plan: plan["controls"].pop())
    assert got["sources"]["status"] == "warn" and got["sources"]["detail"] == "not checked against webshop"
    assert got["parts"]["status"] == "warn" and "Fra nettbutikken" in got["parts"]["detail"]


def test_parts_are_put_into_the_formula(conn):
    # Both controls agree, but the number adds something neither of them speaks for.
    def constant(plan):
        plan["files"][2]["content"] = plan["files"][2]["content"].replace("NULLIF(SUM(revenue), 0)", "NULLIF(SUM(revenue) + COUNT(*), 0)")

    got = checked(conn, constant)
    assert got["parts"]["status"] == "warn" and got["control_books_revenue"]["status"] == "pass"


def test_months_can_link_two_sources(conn):
    def by_month(plan):
        plan["links"] = [{"left": "landing.nettbutikk_ordre", "left_column": "ordredato", "right": "bronze.acc_invoice",
                          "right_column": "invoice_date", "normalise": ["month"], "rows": "orders", "finds": "a month"}]

    got = checked(conn, by_month)
    assert got["link_1"]["status"] == "pass" and "Amount" not in got["link_1"]["detail"]


def test_the_number_of_an_invoice_can_stand_in_the_text_of_a_posting():
    """A ledger says "Faktura 50001" where the invoice list has 50001. A text with two numbers in it says neither."""
    conn = duckdb.connect()
    conn.execute("CREATE TABLE books AS SELECT * FROM (VALUES ('Faktura 50001', 10.0), ('kreditnota 0050002', 5.0), ('Husleie', 1.0), "
                 "('Faktura 50003 rate 2', 2.0)) t(said, amount)")
    conn.execute("CREATE TABLE invoices AS SELECT * FROM (VALUES (50001), (50002), (50003)) t(no)")
    link = {"left": "main.books", "left_column": "said", "left_amount": "amount", "right": "main.invoices", "right_column": "no"}
    assert _matched(conn, "left", "right", link)[1] == 0
    assert _matched(conn, "left", "right", {**link, "normalise": ["number"]})[:3] == (4, 2, Decimal("3.00"))
    # Rent is nothing the number is made of, and is not said to lack an invoice.
    only = {**link, "normalise": ["number"], "left_where": "amount > 4"}
    assert _matched(conn, "left", "right", only)[:3] == (2, 2, Decimal("0")) and _matched(conn, "right", "left", only)[:2] == (3, 2)


@pytest.mark.parametrize("strict,expected", [(True, "fail"), (False, "warn")])
def test_a_control_that_differs(conn, strict, expected):
    plan = built_plan()
    plan["controls"][0]["strict"] = strict
    metrics = build(conn, plan)
    conn.execute("UPDATE bronze.acc_invoice SET amount_ex_vat = amount_ex_vat + 10 WHERE invoice_id = '7'")
    checks = reconcile(conn, plan, metrics, seed="ws_1", locale="en")
    control = next(c for c in checks if c["id"] == "control_invoices_total")
    assert control["status"] == expected
    assert control["difference"] == "-10.00"
    assert "differs from the control by -10.00" in control["detail"]
    assert "10" not in control["summary"]
    assert [f["check"] for f in failures(checks)] == (["control_invoices_total"] if strict else [])


def test_a_difference_of_some_oere_on_millions_is_rounding(conn):
    plan = built_plan()
    metrics = build(conn, plan)
    conn.execute("UPDATE bronze.acc_invoice SET amount_ex_vat = 11000000.32 WHERE invoice_id = '7'")
    ((total,),) = conn.execute("SELECT SUM(amount_ex_vat) - 0.32 FROM bronze.acc_invoice").fetchall()
    plan["controls"][0]["sql"] = f"SELECT {total} AS value FROM bronze.acc_invoice LIMIT 1"
    metrics = build(conn, plan)
    control = next(c for c in reconcile(conn, plan, metrics, seed="ws_1", locale="nb") if c["id"] == "control_invoices_total")
    assert control["status"] == "pass" and control["detail"].startswith("Forskjellen er 0,32. Det er avrunding")
    # The same amount on a small sum is something that is missing.
    assert not _rounding(Decimal("1000.32"), Decimal("1000.00")) and _rounding(Decimal("11000000.32"), Decimal("11000000"))


def test_some_kroner_of_millions_are_rounding_only_when_no_month_holds_them():
    """Lines rounded one by one in the books come to 3.39 of 13.8 million; a posting of 3.39 that is missing is in one month."""
    conn = duckdb.connect()
    conn.execute("CREATE SCHEMA landing")
    conn.execute("CREATE TABLE landing.books AS SELECT DATE '2024-01-01' + INTERVAL (i) MONTH AS day, 900000.00::DECIMAL(18,2) AS amount "
                 "FROM range(12) r(i)")
    conn.execute("CREATE TABLE landing.lines AS SELECT day, amount + 0.30 AS amount FROM landing.books")
    part = MetricDef(name="sales", model="landing.lines", measure="SUM(amount)", time_dimension="day")

    def thin() -> bool:
        of = [conn.execute(f"SELECT SUM(amount) FROM {t}").fetchone()[0] for t in ("landing.lines", "landing.books")]
        return _spread_thin(conn, "SELECT SUM(amount) AS value FROM landing.books", part, *of)

    assert thin()
    conn.execute("UPDATE landing.lines SET amount = 900000.00 + CASE WHEN month(day) = 3 THEN 3.60 ELSE 0 END")
    assert not thin()


def test_a_control_that_is_far_off_is_no_warning(conn):
    plan = built_plan()
    plan["controls"][0]["strict"] = False
    metrics = build(conn, plan)
    conn.execute("UPDATE bronze.acc_invoice SET amount_ex_vat = amount_ex_vat * 2")
    checks = reconcile(conn, plan, metrics, seed="ws_1", locale="en")
    assert statuses(checks)["control_invoices_total"] == "fail"
    assert "answer with cannot" in failures(checks)[0]["summary"]


def test_tolerance(conn):
    plan = built_plan()
    metrics = build(conn, plan)
    # DOUBLE, so the sub-cent changes are not rounded away as DECIMAL(38,2) would.
    conn.execute("""CREATE OR REPLACE TABLE gold.wz_revenue_by_customer AS
        SELECT customer_id, customer_name, CAST(revenue AS DOUBLE) AS revenue FROM gold.wz_revenue_by_customer""")
    conn.execute("UPDATE gold.wz_revenue_by_customer SET revenue = revenue + 0.004")
    assert statuses(reconcile(conn, plan, metrics, seed="ws_1", locale="en"))["drill_sums_match"] == "pass"
    conn.execute("UPDATE gold.wz_revenue_by_customer SET revenue = revenue + 0.002")
    assert statuses(reconcile(conn, plan, metrics, seed="ws_1", locale="en"))["drill_sums_match"] == "fail"


def test_the_sample_follows_the_seed(conn, monkeypatch):
    """When there is no time for all the rows, which ones are drilled past the top depends only on the session id."""
    monkeypatch.setattr("havn.engine.wizard.plans.reconcile.DRILL_S", -1)
    plan = built_plan()
    metrics = build(conn, plan)
    smallest = conn.execute(
        "SELECT customer_name FROM gold.wz_revenue_by_customer ORDER BY abs(revenue), customer_name LIMIT 1").fetchone()[0]
    conn.execute("UPDATE gold.wz_revenue_by_customer SET revenue = revenue + 5 WHERE customer_name = ?", [smallest])
    outcomes = {seed: statuses(reconcile(conn, plan, metrics, seed=seed, locale="en"))["drill_sums_match"]
                for seed in (f"ws_{i}" for i in range(30))}
    assert set(outcomes.values()) == {"pass", "fail"}
    again = {seed: statuses(reconcile(conn, plan, metrics, seed=seed, locale="en"))["drill_sums_match"]
             for seed in outcomes}
    assert again == outcomes


def test_period_parameter_uses_the_grain_column(conn):
    plan = copy.deepcopy(built_plan())
    plan["files"][1]["content"] = (
        "@config materialized=table, schema=gold\n@description x\n@assert row_count > 0\n"
        "@grain customer_id, invoice_month\n"
        "SELECT customer_id, customer_name, CAST(date_trunc('month', invoice_date) AS DATE) AS invoice_month,\n"
        "       SUM(amount_ex_vat) AS revenue\nFROM silver.wz_invoices GROUP BY ALL\n")
    plan["files"][2]["content"] = plan["files"][2]["content"] + "    time_dimension: invoice_month\n"
    plan["answer"]["spec"]["grain"] = "month"
    plan["drill"]["sql"] = ("SELECT invoice_id, amount_ex_vat FROM silver.wz_invoices "
                            "WHERE customer_name = $customer_name AND date_trunc('month', invoice_date) = $period")
    plan["drill"]["params"] = ["customer_name", "period"]
    metrics = build(conn, plan)
    checks = reconcile(conn, plan, metrics, seed="ws_1", locale="en")
    assert statuses(checks) == {"answer_runs": "pass", "drill_sums_match": "pass", "control_invoices_total": "pass"}


def test_a_failing_query_is_scrubbed(conn):
    plan = built_plan()
    metrics = build(conn, plan)
    plan["controls"][0]["sql"] = "SELECT CAST(customer_name AS INTEGER) AS value FROM bronze.acc_customer"
    checks = reconcile(conn, plan, metrics, seed="ws_1", locale="en")
    control = next(c for c in checks if c["id"] == "control_invoices_total")
    assert control["status"] == "fail"
    assert control["summary"] == "Conversion Error"


def test_amounts_stay_decimal_until_serialised():
    """DECIMAL(38,2) holds more digits than a float. Read through the simple
    view, the values stay Decimal, so a drill sum equals DuckDB's SUM to the
    cent; summed as floats the same rows would look 0.07 off."""
    from havn.engine.wizard.flows.question.shared import json_value
    from havn.engine.wizard.plans.reconcile import _aggregate, same_amount
    from havn.engine.wizard.saved import answers

    conn = duckdb.connect()
    conn.execute("CREATE TABLE t (v DECIMAL(38,2))")
    conn.execute("INSERT INTO t VALUES (1234567890123456.01), (1234567890123456.02), (1234567890123456.04)")
    got = answers.read_rows(conn, "SELECT v FROM t", {"username": "admin", "role": "admin"})
    values = [r[0] for r in got["rows"]]
    assert all(isinstance(v, Decimal) for v in values)
    (exact,) = conn.execute("SELECT sum(v) FROM t").fetchone()
    assert _aggregate(values, "sum") == exact == Decimal("3703703670370368.07")
    assert not same_amount(exact, _aggregate([float(v) for v in values], "sum"))
    assert isinstance(json_value(values[0]), float)


def test_numbers_in_checks_follow_the_language():
    from havn.engine.wizard.plans.reconcile import written_amount

    assert written_amount(Decimal("32244933.00"), "en") == "32,244,933.00"
    assert written_amount(Decimal("32244933.00"), "nb") == "32\u00a0244\u00a0933,00"
    assert written_amount(Decimal("40"), "nb") == "40"


def test_an_uploaded_file_is_called_what_the_user_called_it(tmp_path):
    from havn.engine.wizard.flows.new_source import _record_connection
    from havn.engine.wizard.plans.parts import source_map

    _record_connection(tmp_path, "sheet_mal", {"connector": "spreadsheet", "tables": ["sheet_mal"], "label": "Salgsmål"})
    known = source_map(tmp_path, [], {"landing.sheet_mal": {"belop"}})
    assert known.name(known.source_of["landing.sheet_mal"], "nb") == "Salgsmål"


def test_a_table_that_is_gone_is_said_in_words_and_the_repair_gets_the_error(conn):
    plan = built_plan()
    metrics = build(conn, plan)
    conn.execute("DROP TABLE gold.wz_revenue_by_customer")
    [check] = reconcile(conn, plan, metrics, seed="ws_1", locale="en")
    assert check["status"] == "fail" and check["detail"].startswith("The table wz_revenue_by_customer does not exist.")
    assert "LINE" not in check["detail"] and "CatalogException" in check["summary"]


def test_a_control_of_another_time_raises_no_alarm_over_a_number_that_is_right(conn):
    """What is unpaid today is no control of what was unpaid on 30 June."""
    from havn.engine.wizard.plans.parts import SourceMap
    from havn.engine.wizard.saved.answers import as_plan

    plan = built_plan()
    silver, gold = (f for f in plan["files"] if f["path"].endswith(".sql"))
    silver["content"] = silver["content"].rstrip() + "\nWHERE i.invoice_date <= DATE '2025-06-30'\n"
    metrics = build(conn, plan)
    models = {f["path"][len("transform/"):-4].replace("/", "."): sql_body(f["content"]) for f in (silver, gold)}
    sources = SourceMap({}, {}, models, {})

    def control(plan: dict) -> dict | None:
        return next((c for c in reconcile(conn, plan, metrics, seed="ws_1", locale="en", sources=sources) if c["id"].startswith("control_")), None)

    # While it is made, it goes back to be put right.
    found = control(plan)
    assert found["status"] == "fail" and "not of the time the answer is of" in found["summary"]
    saved = as_plan({**plan["answer"], "models": list(models), "drill": plan["drill"], "controls": plan["controls"]})
    assert control(saved) is None
    # One of the same date still says when the two differ.
    of_june = [{**plan["controls"][0], "sql": "SELECT SUM(amount_ex_vat) + 1 AS value FROM bronze.acc_invoice WHERE invoice_date <= DATE '2025-06-30'"}]
    assert control({**saved, "controls": of_june})["status"] == "fail"


def test_a_credit_note_has_no_good_margin(conn):
    """Sales below zero and no cost is a loss, and 100 per cent of it is no margin."""
    from havn.engine.wizard.numbers import missing_budget

    conn.execute("CREATE SCHEMA gold; CREATE TABLE gold.vouchers AS SELECT * FROM (VALUES "
                 "('1', 100.0, 70.0), ('2', -50.0, 0.0), ('3', 80.0, 60.0)) t(voucher, sales, cost)")

    def metrics(measure: str) -> dict:
        return {n: parse_metric({"name": n, "model": "gold.vouchers", "measure": m, "dimensions": ["voucher"]}, "m.yml")
                for n, m in (("margin", measure), ("sold", "SUM(sales)"))}

    plan = {"answer": {"spec": {"metrics": ["margin", "sold"], "dimensions": ["voucher"], "limit": 100}}, "files": [{"path": "x", "content": ""}],
            "drill": {"sql": "SELECT sales - cost AS profit, sales FROM gold.vouchers WHERE voucher = $voucher", "params": ["voucher"],
                      "measure_column": "profit", "denominator_column": "sales", "scale": 100, "aggregate": "ratio"}, "controls": []}
    loose = metrics("100 * SUM(sales - cost) / NULLIF(SUM(sales), 0)")
    tight = metrics("100 * SUM(sales - cost) / CASE WHEN SUM(sales) > 0 THEN SUM(sales) END")
    found = {c["id"]: c for c in reconcile(conn, plan, loose, seed="s", locale="en")}
    assert found["share_margin"]["status"] == "fail" and "below zero in 1 of 3 rows" in found["share_margin"]["summary"]
    put_right = {c["id"]: c["status"] for c in reconcile(conn, plan, tight, seed="s", locale="en")}
    assert "share_margin" not in put_right and put_right["drill_sums_match"] == "pass"
    # One that is saved is read without it. Income held below zero, as a ledger has it, is left as it is.
    got = {"columns": ["voucher", "margin", "sold"], "rows": [["1", 30.0, 100.0], ["2", 100.0, -50.0], ["3", 25.0, 80.0]]}
    assert [r[1] for r in missing_budget.blank(plan["answer"], loose, got)["rows"]] == [30.0, None, 25.0]
    ledger = {**got, "rows": [["1", 30.0, -100.0], ["2", 25.0, -80.0]]}
    assert [r[1] for r in missing_budget.blank(plan["answer"], loose, ledger)["rows"]] == [30.0, 25.0]


def goods(conn, measure: str, freight: bool = True) -> list[dict]:
    """The checks of an answer about goods, with ``measure`` as its further number."""
    from havn.engine.semantic import MetricDef

    conn.execute("""CREATE OR REPLACE TABLE bronze.line AS SELECT * FROM (VALUES
        ('Drill', 4, 2000.0, 1400.0, 90.0), ('Drill', 3, 1500.0, 1300.0, 60.0), ('Saw', 1, 900.0, 100.0, 45.0)) t(product, quantity, sales, cost, freight)""")
    conn.execute("CREATE SCHEMA IF NOT EXISTS gold")
    conn.execute("CREATE OR REPLACE TABLE gold.line AS SELECT *, sales - cost - freight AS result FROM bronze.line")
    metrics = {n: MetricDef(name=n, model="gold.line", measure=m, dimensions=["product"]) for n, m in {"sold": "SUM(quantity)", "each": measure}.items()}
    controls = [{"id": c, "label": c, "sql": f"SELECT SUM({c}) AS value FROM bronze.line", "strict": True, "of": f"SUM({c})", "metric": "sold" if c == "quantity" else "each"}
                for c in ("quantity", "sales", "cost", *(["freight"] if freight else []))]
    rows = "SELECT product, quantity, result FROM gold.line WHERE product = $product"
    plan = {"answer": {"spec": {"metrics": ["sold", "each"], "dimensions": ["product"]}, "labels": {"nb": {"each": "Per stykk", "sales": "Salg", "cost": "Innkjøp", "freight": "Frakt", "quantity": "Antall"}}},
            "drill": {"sql": rows, "params": ["product"], "measure_column": "quantity", "aggregate": "sum",
                      "also": [{"metric": "each", "sql": rows, "measure_column": "result", "denominator_column": "quantity", "aggregate": "ratio"}]},
            "controls": controls}
    return reconcile(conn, plan, metrics, seed="s", locale="nb")


def test_a_number_from_a_column_the_model_worked_out_is_checked_by_its_parts(conn):
    each = {c["id"]: c for c in goods(conn, "SUM(result) / NULLIF(SUM(quantity), 0)")}["metric_each"]
    assert each["status"] == "pass", each


def test_a_part_that_is_not_checked_is_named(conn):
    each = {c["id"]: c for c in goods(conn, "(SUM(sales) - SUM(cost) - SUM(freight)) / NULLIF(SUM(quantity), 0)", freight=False)}["metric_each"]
    assert (each["status"], each["detail"]) == ("warn", "Antall, salg, innkjøp stemmer med kilden. Frakt er ikke kontrollert")
    # The column is not taken for its parts where they do not make it up on every row.
    each = {c["id"]: c for c in goods(conn, "SUM(result) / NULLIF(SUM(quantity), 0)", freight=False)}["metric_each"]
    assert each["status"] == "warn" and "result er ikke kontrollert" in each["detail"].lower()


def test_a_few_rows_without_a_match_are_counted(conn):
    from havn.engine.wizard.plans.reconcile import _link_check

    conn.execute("CREATE TABLE bronze.a AS SELECT CASE WHEN i < 3 THEN -i ELSE i END AS k FROM range(1, 401) t(i)")
    conn.execute("CREATE TABLE bronze.b AS SELECT i AS k FROM range(1, 401) t(i)")
    link = {"left": "bronze.a", "left_column": "k", "right": "bronze.b", "right_column": "k", "rows": {"nb": "rader"}, "finds": {"nb": "treff"}}
    got = _link_check(conn, 0, link, None)
    assert got["status"] == "pass" and got["missing"] == 2
    conn.execute("UPDATE bronze.a SET k = abs(k)")
    assert "missing" not in _link_check(conn, 0, link, None)
