"""The static plan checks: each rule has a failing example and the sentence it produces."""

from __future__ import annotations

import copy

import pytest
import yaml

from havn.engine.wizard import library
from havn.engine.wizard.plans import plan as plans
from havn.engine.wizard.plans.plan import (
    PlanContext,
    gold_models,
    localise,
    names_left_out,
    nothing_strict,
    plain,
    plan_models,
    source_tables_read,
    table_refs,
    with_links,
)
from havn.engine.wizard.plans.plan_check import check_plan, without_unread_controls
from tests.test_wizard_new_question import built_plan
from tests.wizard_plans import margin_plan, webshop_plan

SOURCES = {"bronze.acc_invoice", "bronze.acc_customer", "bronze.acc_ledger_posting", "landing.demo_invoice"}


@pytest.fixture
def ctx(tmp_path):
    return PlanContext(project_dir=tmp_path, source_tables=set(SOURCES), existing_models={"silver.kept"},
                       existing_metrics={"kept_metric"})


def file_of(plan: dict, path_part: str) -> dict:
    return next(f for f in plan["files"] if path_part in f["path"])


def replace_in(plan: dict, path_part: str, old: str, new: str) -> dict:
    plan = copy.deepcopy(plan)
    f = file_of(plan, path_part)
    assert old in f["content"], (old, f["content"])
    f["content"] = f["content"].replace(old, new)
    return plan


def sql_file(path: str, body: str, schema: str | None = None, extra: str = "") -> dict:
    schema = schema or path.split("/")[1]
    return {"path": path, "content": f"@config materialized=table, schema={schema}\n@description x\n{extra}{body}\n"}


def run(plan: dict, ctx: PlanContext) -> list[dict]:
    return check_plan(plan, ctx)


def test_a_correct_plan_passes(ctx):
    assert run(built_plan(), ctx) == []


def test_a_ratio_plan_passes(ctx):
    assert run(margin_plan(), ctx) == []


@pytest.fixture
def two_sources(tmp_path):
    """The books, and an uploaded file next to them."""
    from havn.engine.wizard.plans.parts import SourceMap

    columns = {"bronze.acc_invoice": {"invoice_id", "customer_id", "amount_ex_vat"},
               "bronze.acc_customer": {"customer_id", "customer_name"},
               "landing.nettbutikk_ordre": {"ordrenr", "ordredato", "kundenavn", "belop_eks_mva"}}
    known = SourceMap(source_of={t: "books" if t.startswith("bronze") else t for t in columns},
                      names={"books": {"nb": "Regnskap", "en": "Accounting"},
                             "landing.nettbutikk_ordre": {"nb": "nettbutikk", "en": "webshop"}}, columns=columns)
    return PlanContext(project_dir=tmp_path, source_tables=set(columns), existing_models=set(), existing_metrics=set(),
                       sources=known)


def test_a_plan_over_two_sources_passes(two_sources):
    assert run(webshop_plan(), two_sources) == []


def test_what_a_number_is_calculated_from(two_sources):
    from havn.engine.wizard.plans.parts import combined

    known = two_sources.sources
    assert combined(webshop_plan(), known) == {"landing.nettbutikk_ordre": ["web_revenue"], "books": ["revenue"]}
    # Another source that only groups the rows gives no amount.
    plan = built_plan()
    plan["files"][0]["content"] = plan["files"][0]["content"].replace("bronze.acc_customer", "landing.nettbutikk_ordre")
    assert combined(plan, known) == {}
    assert known.with_plan(plan).joins_sources("silver.wz_invoices") == {"books", "landing.nettbutikk_ordre"}
    assert known.with_plan(plan).joins_sources("gold.wz_revenue_by_customer") == set()


MONTHS = """@config materialized=table, schema=gold
@description Shop sales per month beside the books
@assert row_count > 0
WITH shop AS (SELECT CAST(date_trunc('month', ordredato) AS DATE) AS m, SUM(belop_eks_mva) AS sales FROM landing.nettbutikk_ordre GROUP BY 1),
books AS (SELECT CAST(date_trunc('month', invoice_date) AS DATE) AS m, SUM(amount_ex_vat) AS revenue FROM bronze.acc_invoice GROUP BY 1)
SELECT shop.m, shop.sales, books.revenue FROM shop LEFT JOIN books ON <ON>
"""


def _linked(two_sources, content):
    two_sources.sources.columns["bronze.acc_invoice"].add("invoice_date")
    plan = {"files": [{"path": "transform/gold/x.sql", "content": content}]}
    return with_links(plan, two_sources, "nb").get("links")


def test_how_two_sources_find_each_other_is_read_from_the_join(two_sources):
    (link,) = _linked(two_sources, MONTHS.replace("<ON>", "books.m = shop.m"))
    assert link == {"left": "landing.nettbutikk_ordre", "left_column": "ordredato", "left_amount": None, "right": "bronze.acc_invoice",
                    "right_column": "invoice_date", "right_amount": None, "normalise": ["month"], "rows": "rader fra nettbutikk", "finds": "treff i Regnskap"}
    # Anything but column = column is for the language model to say.
    assert _linked(two_sources, MONTHS.replace("<ON>", "books.m = shop.m + INTERVAL 1 MONTH")) is None
    assert _linked(two_sources, MONTHS.replace("<ON>", "books.m = shop.m AND books.revenue > 0")) is None


JOINED = """@config materialized=table, schema=silver
SELECT o.ordrenr, c.customer_name FROM landing.nettbutikk_ordre o <JOIN> bronze.acc_invoice i ON TRIM(o.ordrenr) = i.invoice_id
LEFT JOIN bronze.acc_customer c ON c.customer_name = o.kundenavn"""


def test_a_join_that_leaves_rows_out_is_said_beside_the_one_the_plan_has(two_sources):
    said = {"left": "landing.nettbutikk_ordre", "left_column": "kundenavn", "right": "bronze.acc_customer", "right_column": "customer_name"}

    def links(join, *given):
        plan = {"files": [{"path": "transform/silver/x.sql", "content": JOINED.replace("<JOIN>", join)}], "links": list(given)}
        return with_links(plan, two_sources, "nb")["links"]

    (first, second) = links("INNER JOIN", said)
    assert first == said
    assert (second["left_column"], second["right_column"], second["normalise"]) == ("ordrenr", "invoice_id", ["trim"])
    assert links("LEFT JOIN", said) == [said], "a row without a match is still in the model"
    other = {**said, "left_column": "ordrenr", "right": "bronze.acc_invoice", "right_column": "invoice_id"}
    assert links("INNER JOIN", said, other) == [said, other]


def test_a_total_beside_every_row_pairs_no_rows(two_sources):
    known = two_sources.sources
    plan = {"files": [{"path": "transform/silver/x.sql", "content": "@config materialized=table, schema=silver\n"
                       "SELECT i.invoice_id, c.customer_name, i.amount_ex_vat / t.total AS part FROM bronze.acc_invoice i "
                       "JOIN bronze.acc_customer c ON c.customer_id = i.customer_id "
                       "CROSS JOIN (SELECT SUM(belop_eks_mva) AS total FROM landing.nettbutikk_ordre) t"}]}
    assert known.with_plan(plan).joins_sources("silver.x") == set()


def test_something_holds_the_number_to_the_cent():
    plan = built_plan()
    assert nothing_strict(plan) == []
    loose = {**plan, "controls": [{**c, "strict": False} for c in plan["controls"]]}
    assert "no control of wz_revenue is strict" in nothing_strict(loose)[0]
    assert nothing_strict({**loose, "controls": [*loose["controls"], {**plan["controls"][0], "metric": "another"}]}), "that is another number"


def test_a_list_of_customers_has_their_names(two_sources):
    two_sources.sources.columns["bronze.acc_invoice"].add("invoice_date")
    plan = built_plan()
    assert names_left_out(plan, two_sources) == []
    plan["files"] = [{**f, "content": f["content"].replace("c.customer_name", "c.customer_id AS customer_number").replace("customer_name", "customer_number")}
                     for f in plan["files"]]
    plan["answer"]["spec"]["dimensions"] = ["customer_number"]
    (said,) = names_left_out(plan, two_sources)
    assert "leaves out customer_name, which bronze.acc_customer has" in said
    assert names_left_out(plan, two_sources, {("bronze.acc_customer", "customer_name")}) == [], "nobody may see it"


def test_the_name_of_anything_with_a_number_is_asked_for(two_sources):
    two_sources.sources.columns["bronze.acc_customer"] |= {"berth_no", "berth_name"}
    two_sources.sources.columns["bronze.acc_invoice"].add("invoice_date")
    plan = built_plan()
    plan["files"] = [{**f, "content": f["content"].replace("c.customer_name", "c.berth_no").replace("customer_name", "berth_no")} for f in plan["files"]]
    plan["answer"]["spec"]["dimensions"] = ["berth_no"]
    (said,) = names_left_out(plan, two_sources)
    assert "leaves out berth_name" in said


@pytest.mark.parametrize("name", ["Budsjett 2026", "Budget", "Salgsprognose", "Forecast Q4"])
def test_a_budget_is_never_the_same_money_as_sales(two_sources, name):
    from havn.engine.wizard.plans.parts import combined

    known = two_sources.sources
    known.names["landing.nettbutikk_ordre"] = {"nb": name, "en": name}
    assert combined(webshop_plan(), known) == {}


@pytest.mark.parametrize("change,expect", [
    (lambda p: p["controls"][0].pop("of"), "adds up an amount, but wz_web_share is a ratio"),
    (lambda p: p["controls"][0].update(of="SUM(turnover)"), "of uses turnover, which gold.wz_web_share_by_customer does not have"),
    (lambda p: p["controls"][0].update(of="revenue"), "of must be an aggregate expression"),
    (lambda p: p["controls"][0].update(of="(SELECT 1)"), "of "),
    (lambda p: p["controls"][0].update(of="SUM(web_revenue) / SUM(revenue)"), "its of is a ratio"),
    (lambda p: p.pop("links"), "joins Accounting and webshop, two different sources"),
    (lambda p: p["links"][0].update(right="silver.wz_sales_lines"), "right must be a bronze or landing table"),
    (lambda p: p["links"][0].update(left_column="kunde"), "landing.nettbutikk_ordre has no column kunde"),
    (lambda p: p["links"][0].update(left_amount="(SELECT 1)"), "left_amount "),
    (lambda p: p["links"][0].update(left_amount="belop_eks_mva), max(ordrenr"), "left_amount "),
    (lambda p: p["links"][0].update(left_where="(SELECT 1) = 1"), "left_where "),
    (lambda p: p["links"][0].update(left_where=f"{p['links'][0]['left_column']} IS NOT NULL"), "never which have a"),
    (lambda p: p["links"][0].update(normalise=["month", "trim"]), "normalise may hold"),
    (lambda p: p.update(links=p["links"] * 9), "at most 8 are allowed"),
])
def test_what_a_plan_over_two_sources_must_say(two_sources, change, expect):
    plan = webshop_plan()
    change(plan)
    found = run(plan, two_sources)
    assert found and any(expect in f["summary"] for f in found), found


def test_a_control_may_read_its_table_in_steps(ctx):
    plan = built_plan()
    plan["controls"][0]["sql"] = (
        "WITH dated AS (SELECT * FROM bronze.acc_invoice WHERE invoice_date <= (SELECT MAX(invoice_date) FROM bronze.acc_invoice)) "
        "SELECT SUM(amount_ex_vat) AS value FROM dated")
    assert run(plan, ctx) == []


@pytest.mark.parametrize("pb_id", ["revenue_per_customer_month", "revenue_per_month", "outstanding_per_customer"])
def test_every_playbook_passes(tmp_path, pb_id):
    ctx = PlanContext(project_dir=tmp_path, source_tables=set(library.ACCOUNTING_V1), existing_models=set(),
                      existing_metrics=set(), playbook=True)
    assert run(library.plan_of(library.playbook(pb_id)), ctx) == []


def _mutations():
    def too_many(p):
        p = copy.deepcopy(p)
        p["files"] += [{"path": f"tests/unit/t{i}.yml", "content": "x: 1\n"} for i in range(6)]
        return p

    def too_long(p):
        p = copy.deepcopy(p)
        p["files"][0]["content"] += "-- " + "x" * 20_000
        return p

    def bad_path(p):
        p = copy.deepcopy(p)
        p["files"].append(sql_file("transform/bronze/sneaky.sql", "SELECT 1 AS a"))
        return p

    def upper_path(p):
        p = copy.deepcopy(p)
        p["files"][0]["path"] = "transform/silver/WzInvoices.sql"
        return p

    def no_config(p):
        return replace_in(p, "silver/", "@config materialized=table, schema=silver\n", "")

    def incremental(p):
        return replace_in(p, "silver/", "materialized=table", "materialized=incremental")

    def wrong_schema(p):
        return replace_in(p, "silver/", "schema=silver", "schema=gold")

    def no_description(p):
        return replace_in(p, "silver/", "@description One row per invoice with the customer's name\n", "")

    def writes(p):
        p = copy.deepcopy(p)
        p["files"][0]["content"] = ("@config materialized=table, schema=silver\n@description x\n"
                                    "DELETE FROM bronze.acc_invoice")
        return p

    def reads_havn(p):
        return replace_in(p, "silver/", "FROM bronze.acc_invoice AS i", "FROM _havn.model_state AS i")

    def reads_missing(p):
        return replace_in(p, "silver/", "FROM bronze.acc_invoice AS i", "FROM bronze.acc_nothing AS i")

    def unqualified(p):
        return replace_in(p, "silver/", "FROM bronze.acc_invoice AS i", "FROM acc_invoice AS i")

    def gold_reads_landing(p):
        return replace_in(p, "gold/", "FROM silver.wz_invoices", "FROM landing.demo_invoice")

    def no_row_count(p):
        return replace_in(p, "gold/", "@assert row_count > 0\n", "")

    def no_unique(p):
        return replace_in(p, "gold/", "@assert unique(customer_id)\n", "")

    def bad_yaml(p):
        p = copy.deepcopy(p)
        file_of(p, "metrics/")["content"] = "metrics: [unclosed"
        return p

    def old_metric(p):
        return replace_in(p, "metrics/", "name: wz_revenue", "name: kept_metric")

    def metric_off_plan(p):
        return replace_in(p, "metrics/", "model: gold.wz_revenue_by_customer", "model: silver.kept")

    def answer_unknown_metric(p):
        p = copy.deepcopy(p)
        p["answer"]["spec"]["metrics"] = ["kept_metric"]
        return p

    def answer_filters(p):
        p = copy.deepcopy(p)
        p["answer"]["spec"]["start"] = "2025-01-01"
        return p

    def answer_bad_dimension(p):
        p = copy.deepcopy(p)
        p["answer"]["spec"]["dimensions"] = ["city"]
        return p

    def long_caveat(p):
        p = copy.deepcopy(p)
        p["answer"]["caveat"] = "x" * 241
        return p

    def range_of(value):
        def f(p):
            p = copy.deepcopy(p)
            p["answer"]["range"] = value
            return p
        return f

    def chart_of(**chart):
        def f(p):
            p = copy.deepcopy(p)
            p["answer"]["chart"] = {**p["answer"]["chart"], **chart}
            return p
        return f

    def drill_unlisted_param(p):
        p = copy.deepcopy(p)
        p["drill"]["sql"] += " AND invoice_date > $since"
        return p

    def drill_param_not_dimension(p):
        p = copy.deepcopy(p)
        p["drill"]["params"].append("period")
        return p

    def drill_no_measure(p):
        p = copy.deepcopy(p)
        p["drill"]["sql"] = p["drill"]["sql"].replace(", amount_ex_vat", "")
        return p

    def drill_bad_aggregate(p):
        p = copy.deepcopy(p)
        p["drill"]["aggregate"] = "mode"
        return p

    def drill_ratio(**drill):
        def f(p):
            p = copy.deepcopy(p)
            p["drill"].update(aggregate="ratio", **drill)
            return p
        return f

    def drill_writes(p):
        p = copy.deepcopy(p)
        p["drill"]["sql"] = "UPDATE silver.wz_invoices SET amount_ex_vat = 0"
        return p

    def no_controls(p):
        return {**copy.deepcopy(p), "controls": []}

    def control(sql):
        def f(p):
            p = copy.deepcopy(p)
            p["controls"][0]["sql"] = sql
            return p
        return f

    return [
        ("too_many_files", too_many, "plan_files", "at most 8 are allowed"),
        ("too_long", too_long, "plan_files", "longer than 20000 characters"),
        ("bad_path", bad_path, "plan_paths", "transform/bronze/sneaky.sql is not an allowed path"),
        ("upper_path", upper_path, "plan_paths", "is not an allowed path"),
        ("no_config", no_config, "plan_sql_config", "must start with an @config line"),
        ("incremental", incremental, "plan_sql_config", "materialized must be table or view"),
        ("wrong_schema", wrong_schema, "plan_sql_config", "schema must be silver"),
        ("no_description", no_description, "plan_sql_description", "needs an @description line"),
        ("writes", writes, "plan_sql_select", "is not one read-only SELECT"),
        ("reads_havn", reads_havn, "plan_sql_reads", "_havn is never allowed"),
        ("reads_missing", reads_missing, "plan_sql_reads", "reads bronze.acc_nothing, which is not"),
        ("unqualified", unqualified, "plan_sql_reads", "acc_invoice is not schema-qualified"),
        ("gold_reads_landing", gold_reads_landing, "plan_gold_layer", "never landing"),
        ("no_row_count", no_row_count, "plan_gold_asserts", "needs @assert row_count > 0"),
        ("no_unique", no_unique, "plan_gold_asserts", "needs a uniqueness check on its grain"),
        ("quoted_assert", lambda p: replace_in(p, "gold/", "@assert row_count > 0\n",
                                               '@assert row_count > 0\n@assert "revenue >= 0"\n'),
         "plan_sql_asserts", "without quotes"),
        ("bad_yaml", bad_yaml, "plan_metrics", "is not valid YAML"),
        ("old_metric", old_metric, "plan_metrics", "a metric named kept_metric already exists"),
        ("metric_off_plan", metric_off_plan, "plan_metrics", "must point at a gold model in this plan"),
        ("answer_unknown_metric", answer_unknown_metric, "plan_answer", "names metric kept_metric, which is not in this plan"),
        ("answer_filters", answer_filters, "plan_answer", "must have no filters and null start and end"),
        ("answer_bad_dimension", answer_bad_dimension, "plan_answer", "city"),
        ("long_caveat", long_caveat, "plan_answer", "answer.caveat is longer than 240 characters"),
        ("range_upside_down", range_of({"min": 5, "max": 1}), "plan_answer", "answer.range must be"),
        ("range_words", range_of({"min": "0"}), "plan_answer", "answer.range must be"),
        ("range_key", range_of({"low": 0}), "plan_answer", "answer.range must be"),
        ("chart_type", chart_of(type="radar"), "plan_answer", "answer.chart.type must be one of"),
        ("chart_x", chart_of(x="city"), "plan_answer", "answer.chart.x names city"),
        ("chart_series", chart_of(series="city"), "plan_answer", "answer.chart.series names city"),
        ("chart_y", chart_of(y=["kept_metric"]), "plan_answer", "answer.chart.y names kept_metric"),
        ("chart_bottom", chart_of(top=3, bottom=0), "plan_answer", "answer.chart.bottom must be a whole number"),
        ("chart_top", chart_of(top=0), "plan_answer", "answer.chart.top must be a whole number"),
        ("drill_unlisted_param", drill_unlisted_param, "plan_drill", "uses $since, which is not in drill.params"),
        ("drill_param_not_dimension", drill_param_not_dimension, "plan_drill", "drill param period is not a dimension"),
        ("drill_no_measure", drill_no_measure, "plan_drill", "must select drill.measure_column"),
        ("drill_bad_aggregate", drill_bad_aggregate, "plan_drill", "drill.aggregate must be one of"),
        ("ratio_without_denominator", drill_ratio(), "plan_drill", "must select drill.denominator_column"),
        ("ratio_unknown_denominator", drill_ratio(denominator_column="turnover"), "plan_drill",
         "must select drill.denominator_column"),
        ("ratio_scale", drill_ratio(denominator_column="amount_ex_vat", scale=0), "plan_drill",
         "drill.scale must be a number above 0"),
        ("drill_writes", drill_writes, "plan_drill", "drill.sql is not one read-only SELECT"),
        ("no_controls", no_controls, "plan_controls", "needs at least one control"),
        ("control_join", control("SELECT SUM(i.amount_ex_vat) AS value FROM bronze.acc_invoice i "
                                 "JOIN bronze.acc_customer c ON c.customer_id = i.customer_id"),
         "plan_controls", "must add up the rows of exactly one table with no join"),
        ("control_two_tables", control("SELECT SUM(amount_ex_vat) AS value FROM bronze.acc_invoice "
                                       "WHERE amount_ex_vat > (SELECT COUNT(*) FROM bronze.acc_customer)"),
         "plan_controls", "must add up the rows of exactly one table with no join"),
        ("control_counts_in_another", control("SELECT SUM(amount_ex_vat * (SELECT COUNT(c.customer_id) FROM bronze.acc_customer c "
                                              "WHERE c.customer_id = i.customer_id)) AS value FROM bronze.acc_invoice i"),
         "plan_controls", "must add up the rows of exactly one table with no join"),
        ("control_silver", control("SELECT SUM(amount_ex_vat) AS value FROM silver.wz_invoices"),
         "plan_controls", "must read a bronze or landing table"),
        ("control_missing", control("SELECT SUM(amount) AS value FROM landing.nothing"),
         "plan_controls", "reads a table that does not exist"),
        ("control_column", control("SELECT SUM(amount_ex_vat) AS total FROM bronze.acc_invoice"),
         "plan_controls", "must return one column named value"),
        ("control_writes", control("DROP TABLE bronze.acc_invoice"), "plan_controls", "is not one read-only SELECT"),
    ]


def test_a_control_may_pick_its_rows_by_another_table(ctx):
    plan = built_plan()
    plan["controls"][0]["sql"] = ("SELECT SUM(amount_ex_vat) AS value FROM bronze.acc_invoice WHERE customer_id IN "
                                  "(SELECT customer_id FROM bronze.acc_customer WHERE customer_name ILIKE '%nordlys%')")
    assert run(plan, ctx) == []
    plan["controls"][0]["sql"] = plan["controls"][0]["sql"].replace("bronze.acc_customer", "silver.wz_invoices")
    assert "bronze or landing" in run(plan, ctx)[0]["summary"]


def test_a_control_may_look_a_rate_up_in_another_table(ctx):
    plan = built_plan()
    plan["controls"][0]["sql"] = ("SELECT SUM(i.amount_ex_vat * (SELECT c.customer_id FROM bronze.acc_customer AS c "
                                  "WHERE c.customer_id = i.customer_id)) AS value FROM bronze.acc_invoice AS i")
    assert run(plan, ctx) == []
    # Added up, or cut to one row, it would hide that there are two.
    for hides in ("SELECT MAX(c.customer_id) FROM bronze.acc_customer AS c WHERE c.customer_id = i.customer_id",
                  "SELECT c.customer_id FROM bronze.acc_customer AS c WHERE c.customer_id = i.customer_id LIMIT 1",
                  "SELECT c.customer_id FROM bronze.acc_customer AS c"):
        plan["controls"][0]["sql"] = f"SELECT SUM(i.amount_ex_vat * ({hides})) AS value FROM bronze.acc_invoice AS i"
        assert "exactly one table" in run(plan, ctx)[0]["summary"]


def test_a_control_of_order_lines_looks_up_the_order_and_what_the_currency_was_worth_that_day(ctx):
    """The date, the currency and the sign of a line are on its order, and the rate is the last one up to that day."""
    def of_order(what: str) -> str:
        return f"(SELECT {what} FROM bronze.acc_invoice AS o WHERE o.invoice_id = l.invoice_id)"

    rate = ("(SELECT r.customer_id FROM bronze.acc_customer AS r WHERE r.customer_name = {name} "
            "AND r.customer_id <= {day}{order} LIMIT 1)")
    names = {"name": of_order("o.customer_id"), "day": of_order("o.invoice_date")}
    names["order"] = " ORDER BY r.customer_id DESC"
    sign = of_order("CASE WHEN o.amount_ex_vat < 0 THEN -1 ELSE 1 END")
    sql = (f"SELECT SUM({sign} * l.amount_ex_vat * {{rate}}) AS value "
           f"FROM bronze.acc_ledger_entry AS l WHERE {of_order('o.customer_id')} = 7")
    plan = built_plan()
    plan["controls"][0]["sql"] = sql.format(rate=rate.format(**names))
    ctx.source_tables.add("bronze.acc_ledger_entry")
    assert not [f for f in run(plan, ctx) if "exactly one table" in f["summary"]]
    plan["controls"][0]["sql"] = sql.format(rate=rate.format(**{**names, "order": ""}))
    assert [f for f in run(plan, ctx) if "exactly one table" in f["summary"]], "any of them is not the newest"


def test_a_control_of_two_sources_is_left_out_while_another_checks_the_number(ctx):
    plan = built_plan()
    joined = {**copy.deepcopy(plan["controls"][0]), "id": "shared", "sql": "SELECT SUM(i.amount_ex_vat) AS value FROM bronze.acc_invoice i "
              "JOIN bronze.acc_customer c ON c.customer_id = i.customer_id"}
    whole = {**plan, "controls": [*plan["controls"], joined, {**plan["controls"][0], "id": "other", "metric": "gone"}]}
    assert run(whole, ctx), "it was sent back to the language model for this"
    kept = without_unread_controls(whole, ctx)
    assert kept["controls"] == plan["controls"] and run(kept, ctx) == []
    # Nothing else checks the number: the plan has to say something better.
    assert without_unread_controls({**plan, "controls": [joined]}, ctx)["controls"] == [joined]
    loose = {**plan["controls"][0], "strict": False}
    assert without_unread_controls({**plan, "controls": [loose, joined]}, ctx)["controls"] == [loose, joined], "nor the only strict one"


@pytest.mark.parametrize("name,mutate,check,fragment", _mutations(), ids=[m[0] for m in _mutations()])
def test_each_rule_fails_with_its_sentence(ctx, name, mutate, check, fragment):
    found = run(mutate(built_plan()), ctx)
    assert any(f["check"] == check and fragment in f["summary"] for f in found), found


def test_only_new_files_unless_this_session_wrote_them(ctx):
    path = ctx.project_dir / "transform/gold/wz_revenue_by_customer.sql"
    path.parent.mkdir(parents=True)
    path.write_text("@config materialized=table, schema=gold\nSELECT 1\n")
    found = run(built_plan(), ctx)
    assert any(f["check"] == "plan_new_files" and "already exists" in f["summary"] for f in found)
    ctx.session_files = {"transform/gold/wz_revenue_by_customer.sql"}
    assert run(built_plan(), ctx) == []


def test_a_playbook_may_reuse_an_identical_file(tmp_path):
    ctx = PlanContext(project_dir=tmp_path, source_tables=set(library.ACCOUNTING_V1), existing_models=set(),
                      existing_metrics={"customer_revenue"}, playbook=True)
    plan = library.plan_of(library.playbook("revenue_per_customer_month"))
    for f in plan["files"]:
        (tmp_path / f["path"]).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / f["path"]).write_text(f["content"].replace("\n", "\r\n"))
    assert run(plan, ctx) == []
    (tmp_path / plan["files"][0]["path"]).write_text("-- changed\n" + plan["files"][0]["content"])
    assert [f["check"] for f in run(plan, ctx)] == ["plan_new_files"]


def test_group_names_are_typed_in_one_model(ctx):
    case = "CASE WHEN days <= 0 THEN '1 Early' WHEN days <= 30 THEN '2 Late' ELSE '3 Lost' END AS age_group"
    plan = built_plan()
    plan["files"].append(sql_file("transform/silver/aged.sql", f"SELECT {case} FROM bronze.acc_invoice"))
    assert not [f for f in run(plan, ctx) if f["check"] == "plan_groups"]
    plan["files"].append(sql_file("transform/gold/by_age.sql", "WITH g AS (SELECT '1 Early' AS age_group UNION ALL SELECT '2 Late' "
                                  "UNION ALL SELECT '3 Lots') SELECT g.age_group FROM g LEFT JOIN silver.aged USING (age_group)"))
    found = [f["summary"] for f in run(plan, ctx) if f["check"] == "plan_groups"]
    assert len(found) == 1 and "transform/gold/by_age.sql" in found[0] and "'1 Early', '2 Late'" in found[0]


def test_a_stray_blank_does_not_part_an_order_from_its_invoice():
    import duckdb

    from havn.engine.wizard.plans.plan import sql_body

    packs = library.sources()
    content = {f["path"]: f["content"] for c in ("demo_webshop", "tripletex", "demo_accounting") for f in packs[c].pack_files
               if "AS invoice_number," in f["content"]}
    assert set(content) == {"transform/bronze/shop_order.sql", "transform/bronze/acc_invoice.sql"}
    for connector in ("demo_webshop", "tripletex", "demo_accounting"):
        for f in packs[connector].pack_files:
            if "AS invoice_number," not in f["content"]:
                continue
            column = next(ln for ln in sql_body(f["content"]).splitlines() if ln.strip().endswith("AS invoice_number,"))
            got = duckdb.connect().execute(f"SELECT {column.strip().rstrip(',')} FROM (VALUES (' 1001 '), (' ')) t(invoice_number)").fetchall()
            assert got == [("1001",), (None,)], connector


def test_messages_carry_no_data(ctx):
    """A failure names paths and rules; the SQL's literals never reach the sentence."""
    p = replace_in(built_plan(), "silver/", "FROM bronze.acc_invoice AS i",
                   "FROM bronze.acc_nothing AS i WHERE i.customer_id = 'Kari Nordmann'")
    text = " ".join(f["summary"] for f in run(p, ctx))
    assert "Kari" not in text


def test_helpers():
    p = built_plan()
    assert plan_models(p) == ["silver.wz_invoices", "gold.wz_revenue_by_customer"]
    assert gold_models(p) == ["gold.wz_revenue_by_customer"]
    assert source_tables_read(p) == ["bronze.acc_customer", "bronze.acc_invoice"]
    refs, problems = table_refs("WITH x AS (SELECT 1) SELECT * FROM x JOIN bronze.a USING (id)")
    assert refs == {"bronze.a"} and problems == []
    local = localise(p, "nb")
    assert local["title"] == {"nb": "Revenue per customer"} and local["steps"]["nb"][0] == "Joins invoices to customers."
    assert local["controls"][0]["label"] == {"nb": "All invoices"}
    back = plain(local)
    assert back["title"] == "Revenue per customer" and back["controls"][0]["label"] == "All invoices"


def test_the_prompt_the_schema_and_the_checks_agree_on_the_limits(ctx):
    from havn.engine.wizard import prompts
    from havn.engine.wizard.llm import validate_json
    from havn.engine.wizard.plans.plan import MAX_CONTROLS

    plan = built_plan()
    plan["controls"] = [dict(plan["controls"][0], id=f"c{i}") for i in range(MAX_CONTROLS)]
    assert validate_json(plan, prompts.PLAN_SCHEMA) == [] and run(plan, ctx) == []
    plan["controls"].append(dict(plan["controls"][0], id="one_more"))
    assert validate_json(plan, prompts.PLAN_SCHEMA) and run(plan, ctx)
    assert f"One to {MAX_CONTROLS} controls" in prompts.BUILD_PLAN
    assert "<MAX" not in prompts.REPAIR_PLAN


@pytest.mark.parametrize("before,after,kept", [
    ({"min": 0, "max": 100}, None, {"min": 0, "max": 100}),
    ({"min": 0}, {"min": -1000, "max": 50}, {"min": 0, "max": 50}),
    ({"min": 0}, {"min": 2}, {"min": 2}),
    (None, {"max": 5}, {"max": 5}),
    ({"min": "x"}, {"max": 5}, {"max": 5}),
])
def test_a_repair_cannot_widen_the_bounds(before, after, kept):
    from havn.engine.wizard.plans.plan import keep_range

    old, new = built_plan(), built_plan()
    old["answer"]["range"], new["answer"]["range"] = before, after
    assert keep_range(new, old)["answer"]["range"] == kept
    assert keep_range(new, {}) == new


def _joined(measure: str, gold: str, unit: str = "NOK") -> dict:
    """A plan with ``measure`` over a model that has columns of the books and of the webshop's file."""
    return {"files": [
        {"path": "transform/silver/wz_web.sql", "content": (
            "@config materialized=table, schema=silver\n\nSELECT ordrenr, CAST(belop_eks_mva AS DOUBLE) AS web "
            "FROM landing.nettbutikk_ordre\n")},
        {"path": "transform/gold/wz_both.sql", "content": f"@config materialized=table, schema=gold\n\n{gold}\n"},
        {"path": "metrics/wz_both.yml", "content": yaml.safe_dump({"metrics": [
            {"name": "wz_both", "model": "gold.wz_both", "measure": measure, "dimensions": ["k"]}]})}],
        "answer": {"spec": {"metrics": ["wz_both"], "dimensions": ["k"]}, "unit": {"en": unit}}}


SIDE_BY_SIDE = ("WITH b AS (SELECT customer_id AS k, SUM(amount_ex_vat) AS booked FROM bronze.acc_invoice GROUP BY 1), "
                "w AS (SELECT ordrenr AS k, SUM(web) AS web FROM silver.wz_web GROUP BY 1) "
                "SELECT b.k, booked, web, coalesce(booked, 0) + coalesce(web, 0) AS total, booked - web AS rest, booked / web AS per "
                "FROM b LEFT JOIN w ON w.k = b.k")
STACKED = ("SELECT k, kind, SUM(amount) AS amount FROM (SELECT customer_id AS k, 'a' AS kind, amount_ex_vat AS amount FROM bronze.acc_invoice "
           "UNION ALL SELECT ordrenr, 'b', web FROM silver.wz_web) AS u GROUP BY 1, 2")


@pytest.mark.parametrize("measure,gold,unit,asks", [
    ("SUM(booked) / NULLIF(SUM(web), 0)", SIDE_BY_SIDE, "NOK", False),
    ("SUM(per)", SIDE_BY_SIDE, "NOK", False),
    ("SUM(booked) - SUM(web)", SIDE_BY_SIDE, "NOK", False),
    ("SUM(rest)", SIDE_BY_SIDE, "NOK", False),
    ("100 * (SUM(booked) - SUM(web)) / SUM(booked)", SIDE_BY_SIDE, "%", False),
    ("SUM(booked) + SUM(web)", SIDE_BY_SIDE, "NOK", True),
    ("SUM(total)", SIDE_BY_SIDE, "NOK", True),
    ("SUM(total) / COUNT(*)", SIDE_BY_SIDE, "NOK", True),
    ("100 * SUM(web) / SUM(booked)", SIDE_BY_SIDE, "%", True),
    ("SUM(amount)", STACKED, "NOK", True),
    ("SUM(CASE WHEN kind = 'a' THEN amount ELSE -amount END)", STACKED, "NOK", True),
], ids=lambda v: v if isinstance(v, str) and "SELECT" not in v else "")
def test_only_amounts_that_are_added_can_be_counted_twice(two_sources, measure, gold, unit, asks):
    from havn.engine.wizard.plans.parts import combined

    found = combined(_joined(measure, gold, unit), two_sources.sources)
    assert set(found) == ({"books", "landing.nettbutikk_ordre"} if asks else set())


def test_what_a_plan_says_is_read_a_sentence_at_a_time():
    plan = {"summary": {"nb": "Lønn. Per måned."}, "assumptions": {"nb": ["Kostnaden er fra regnskapet. Den er uten feriepenger.", None]},
            "answer": {"caveat": {"nb": "Per måned."}}}
    assert plans.sentences(plan) == ["Lønn.", "Per måned.", "Kostnaden er fra regnskapet.", "Den er uten feriepenger."]
