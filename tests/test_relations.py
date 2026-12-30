"""Relations between tables: what carries a press in one chart to the charts on other tables, and what does not."""

from __future__ import annotations

import datetime as dt
import json
import os

import duckdb
import pytest

from havn.engine.dashboards import relations, upstream
from havn.engine.dashboards.relations import Pick, Relation, Relations, Rows
from havn.engine.wizard.saved import answers
from tests.test_dashboard_tiles import answer_file, ok, seen, widget
from tests.test_simple_api import h, scaffold, serve

TODAY = dt.date(2026, 4, 10)
#: Models: invoices know the customer, a month does not. "costs" has rows of nobody, and "best" is no sum.
MODELS = {
    "silver/invoices": "SELECT invoice_id, customer_id, day, amount FROM bronze.invoice",
    "gold/per_month": """WITH inv AS (SELECT day, amount FROM silver.invoices), latest AS (SELECT max(day) AS last FROM inv),
sums AS (SELECT CAST(date_trunc('month', day) AS DATE) AS month, sum(amount) AS amount FROM inv GROUP BY 1),
months AS (SELECT CAST(make_date(CAST(year(l.last) AS INTEGER), CAST(r.m AS INTEGER), 1) AS DATE) AS month FROM latest l CROSS JOIN range(1, 13) r(m) WHERE r.m <= month(l.last))
SELECT months.month, coalesce(a.amount, 0) AS revenue, coalesce(b.amount, 0) AS revenue_last_year
FROM months LEFT JOIN sums a ON a.month = months.month LEFT JOIN sums b ON b.month = CAST(months.month - INTERVAL 1 YEAR AS DATE)""",
    "gold/best": "SELECT CAST(date_trunc('month', day) AS DATE) AS month, max(amount) AS largest, avg(amount) AS usual FROM silver.invoices GROUP BY 1",
    "gold/costs": "SELECT CAST(date_trunc('month', day) AS DATE) AS month, sum(amount) AS cost FROM bronze.cost GROUP BY 1",
}
SETUP = """
CREATE SCHEMA bronze; CREATE SCHEMA silver; CREATE SCHEMA gold;
CREATE TABLE bronze.region AS SELECT * FROM (VALUES (1, 'North'), (2, 'South')) t(region_id, region);
CREATE TABLE bronze.customer AS SELECT * FROM (VALUES (1, 'Al', 1, 'a-1'), (2, 'Bo', 1, 'b-2'), (3, 'Cy', 2, 'c-3')) t(customer_id, name, region_id, tax_number);
CREATE TABLE bronze.invoice AS SELECT row_number() OVER () AS invoice_id, c AS customer_id, CAST(d + INTERVAL (c) DAY AS DATE) AS day, CAST(100 * c + month(d) AS DECIMAL(18, 2)) AS amount
FROM (VALUES (1), (2)) k(c), (SELECT unnest(generate_series(DATE '2025-01-01', DATE '2026-03-01', INTERVAL 1 MONTH)) AS d) m;
INSERT INTO bronze.invoice VALUES (99, 3, DATE '2025-02-03', 5000);
CREATE TABLE bronze.cost AS SELECT * FROM (VALUES (DATE '2026-01-05', 1, 10), (DATE '2026-01-06', 2, 20), (DATE '2026-02-05', NULL, 70)) t(day, customer_id, amount);
"""
RELATIONS = [Relation("silver.invoices.customer_id", "bronze.customer.customer_id"), Relation("bronze.customer.region_id", "bronze.region.region_id"),
             Relation("bronze.cost.customer_id", "bronze.customer.customer_id")]
METRICS = """
metrics:
  - {name: revenue, model: gold.per_month, measure: SUM(revenue), time_dimension: month}
  - {name: cost, model: gold.costs, measure: SUM(cost), time_dimension: month}
  - {name: by_customer, model: silver.invoices, measure: SUM(amount), dimensions: [customer_id], time_dimension: day}
"""


@pytest.fixture(scope="module")
def shop(tmp_path_factory):
    base = tmp_path_factory.mktemp("relations")
    saved = os.environ.get("HAVN_REGISTRY_DIR")
    os.environ["HAVN_REGISTRY_DIR"] = str(base / "registry")
    project = scaffold(base / "proj")
    (project / "metrics" / "m.yml").write_text(METRICS)
    conn = duckdb.connect(str(project / "warehouse.duckdb"))
    conn.execute(SETUP)
    for name, sql in MODELS.items():
        path = project / "transform" / f"{name}.sql"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"@config materialized=table, schema={name.split('/')[0]}\n{sql}\n")
        conn.execute(f"CREATE TABLE {name.replace('/', '.')} AS {sql}")
    conn.close()
    for a in (answer_file("revenue", "Revenue", {"metrics": ["revenue"], "grain": "month"}, "gold.per_month"),
              answer_file("customers", "Customers", {"metrics": ["by_customer"], "dimensions": ["customer_id"], "grain": "month"}, "silver.invoices",
                          drill={"sql": "SELECT invoice_id, day, amount FROM silver.invoices WHERE customer_id = $customer_id AND date_trunc('month', day) = $period ORDER BY day",
                                 "params": ["customer_id", "period"], "measure_column": "amount", "aggregate": "sum"})):
        answers._write(answers._path(project, a["slug"]), a)
    tokens = {}
    with serve(project) as c:
        tokens["admin"] = c.post("/api/auth/setup", json={"username": "admin", "password": "adminpass1", "role": "admin"}).json()["token"]
        c.headers["Authorization"] = f"Bearer {tokens['admin']}"
        login = {"username": "vi", "password": "vipass1234"}
        assert c.post("/api/users", json={**login, "role": "viewer"}).status_code == 200
        tokens["vi"] = c.post("/api/auth/login", json=login).json()["token"]
    yield {"project": project, "tokens": tokens}
    if saved is None:
        os.environ.pop("HAVN_REGISTRY_DIR", None)
    else:
        os.environ["HAVN_REGISTRY_DIR"] = saved


@pytest.fixture
def c(shop, monkeypatch):
    monkeypatch.setattr("havn.engine.dashboards.tiles.workspace_today", lambda config: TODAY)
    relations.write(shop["project"], Relations(list(RELATIONS)))
    with serve(shop["project"]) as client:
        client.headers.update(h(shop, "admin"))
        yield client


BY = {"name": "SELECT c.name, sum(i.amount) AS amount FROM silver.invoices i JOIN bronze.customer c USING (customer_id) GROUP BY 1",
      "region": "SELECT r.region, count(*) AS n FROM bronze.customer c JOIN bronze.region r USING (region_id) GROUP BY 1"}


def board(c, *sqls: str) -> tuple[str, list[dict], dict[str, dict]]:
    """``(dashboard, the widgets on ``sqls``, a chart per kind of name to press in)``."""
    d = ok(c.post("/api/dashboards", json={"name": "Relations"}))["id"]
    pressed = {name: widget(c, d, widget_type="chart", chart_type="bar", sql_query=sql) for name, sql in BY.items()}
    return d, [widget(c, d, widget_type="table", sql_query=sql) for sql in sqls], pressed


def ask(c, d, w, source, column, value, **more):
    return ok(c.post(f"/api/dashboards/{d}/widgets/{w['id']}/query", json={"period": "all", "click": [{"widget": source["id"], "column": column, "value": value}], **more}))


def test_a_press_goes_from_the_one_side_to_the_many_also_through_a_table_between(c):
    d, (rows,), by = board(c, "SELECT sum(i.amount)::DOUBLE AS amount, count(*) AS n FROM silver.invoices i WHERE i.day >= DATE '2026-01-01'")
    assert ask(c, d, rows, by["name"], "name", "Al")["rows"] == [[306.0, 3]]
    north = ask(c, d, rows, by["region"], "region", "North")
    assert north["rows"] == [[912.0, 6]] and north["unfiltered"] == [] and north["why"] == {}
    # Not from the many to the one: the customers are the same whichever invoice is looked at.
    d, (people,), _ = board(c, "SELECT count(*) AS n FROM bronze.customer")
    first = widget(c, d, widget_type="chart", chart_type="bar", sql_query="SELECT invoice_id, sum(amount) AS a FROM silver.invoices GROUP BY 1")
    got = ask(c, d, people, first, "invoice_id", 1)
    assert got["rows"] == [[3]] and got["why"] == {"invoice_id": "the numbers are not linked to it"}


def test_without_a_relation_or_with_one_that_is_off_nothing_follows(c, shop):
    d, (rows,), by = board(c, "SELECT count(*) AS n FROM silver.invoices")
    relations.write(shop["project"], Relations([Relation(RELATIONS[0].many, RELATIONS[0].one, active=False)]))
    got = ask(c, d, rows, by["name"], "name", "Al")
    assert got["rows"] == [[31]] and got["unfiltered"] == ["name"]
    # Turning it on counts at once, without a new query.
    now = ok(c.get("/api/relations"))
    ok(c.put("/api/relations", json={"relations": [{**now["relations"][0], "active": True}], "columns": {}, "stamp": now["stamp"]}))
    assert ask(c, d, rows, by["name"], "name", "Al")["rows"] == [[15]]


def test_a_month_that_is_added_up_follows_when_its_sum_can_be_split(c):
    d, (month, best, costs), by = board(c, "SELECT month, revenue::DOUBLE AS revenue, revenue_last_year::DOUBLE AS before FROM gold.per_month ORDER BY 1",
                                        "SELECT month, largest FROM gold.best ORDER BY 1", "SELECT sum(cost) AS cost FROM gold.costs")
    assert ask(c, d, month, by["name"], "name", "Al")["rows"] == [["2026-01-01", 101.0, 101.0], ["2026-02-01", 102.0, 102.0], ["2026-03-01", 103.0, 103.0]]
    # Cy has bought nothing this year. The year is the one everybody has, and not Cy's last.
    assert ask(c, d, month, by["name"], "name", "Cy")["rows"] == [["2026-01-01", 0.0, 0.0], ["2026-02-01", 0.0, 5000.0], ["2026-03-01", 0.0, 0.0]]
    # The largest invoice is not the sum of the largest ones.
    assert "cannot be split" in ask(c, d, best, by["name"], "name", "Al")["why"]["name"]
    # 70 of the costs belong to nobody: a number for Al would look like all there is.
    got = ask(c, d, costs, by["name"], "name", "Al")
    assert float(got["rows"][0][0]) == 100 and "which one they are for" in got["why"]["name"]


def test_an_answer_follows_and_the_simple_view_says_why_not(c):
    d, _, by = board(c)
    for metric in ("revenue", "cost"):
        widget(c, d, widget_type="chart", chart_type="line", source="metric", source_ref=metric, config={"spec": {"grain": "month"}})
    click = {"clicks": [{"widget": by["name"]["id"], "column": "name", "value": "Al"}]}
    page = ok(c.get(f"/api/simple/dashboards/{d}", params={"period": "all", "locale": "nb", "picked": json.dumps(click)}))
    revenue, cost = page["tiles"][-2:]
    assert revenue["unfiltered"] == [] and sum(float(p[1]) for p in revenue["points"]) == 306
    assert cost["why"] == {"name": "ikke alle tallene sier hvem eller hva de gjelder"}


def test_what_somebody_may_not_see_is_not_followed(c, shop):
    d, (month, rows), by = board(c, "SELECT sum(revenue)::DOUBLE AS r FROM gold.per_month", "SELECT count(*) AS n FROM silver.invoices")
    ok(c.post("/api/masking/policies", json={"schema_name": "bronze", "table_name": "customer", "column_name": "tax_number", "method": "redact"}))
    secret = widget(c, d, widget_type="chart", chart_type="bar", sql_query="SELECT tax_number, count(*) AS n FROM bronze.customer GROUP BY 1")
    c.headers.update(h(shop, "vi"))
    for w in (month, rows):
        got = ask(c, d, w, secret, "tax_number", "a-1")
        assert got["unfiltered"] == ["tax_number"] and got["why"]["tax_number"] == "you do not have access to it"
    assert ask(c, d, rows, by["name"], "name", "Al")["rows"] == [[15]]
    c.headers.update(h(shop, "admin"))
    for p in ok(c.get("/api/masking/policies")):
        c.delete(f"/api/masking/policies/{p['id']}")


def test_the_rows_somebody_may_see_decide_what_can_be_split(c, shop):
    d, (month, rows), by = board(c, "SELECT sum(revenue)::DOUBLE AS r FROM gold.per_month", "SELECT count(*) AS n FROM silver.invoices")
    c.headers.update(h(shop, "vi"))
    assert ask(c, d, month, by["name"], "name", "Al")["rows"] == [[306.0]]
    c.headers.update(h(shop, "admin"))
    for table, rule in (("invoices", "customer_id = 2"), ("per_month", "month < DATE '2026-02-01'")):
        schema = "silver" if table == "invoices" else "gold"
        policy = ok(c.post("/api/governance/row-policies", json={"schema_name": schema, "table_name": table, "filter_sql": rule}))
        c.headers.update(h(shop, "vi"))
        # The invoices of others do not come out through the month, and the months of others not through the invoices.
        got = ask(c, d, month, by["name"], "name", "Al")
        assert got["unfiltered"] == ["name"]
        if table == "invoices":
            assert ask(c, d, rows, by["name"], "name", "Al")["rows"] == [[0]]
        c.headers.update(h(shop, "admin"))
        ok(c.delete(f"/api/governance/row-policies/{policy['id']}"))


def test_two_ways_are_no_way(c, shop):
    both = Relations([Relation("bronze.order.buyer", "bronze.customer.customer_id"), Relation("bronze.order.payer", "bronze.customer.customer_id")])
    place = both.place("bronze.customer", "name")
    assert both.way("bronze.order", place) is None and both.two_ways("bronze.order", place)
    assert relations.rows_of(both, "bronze.order", Pick("name", place, "dropdown", "Al")) is None


def test_the_value_is_a_value_and_the_query_keeps_its_names():
    there = Relations(list(RELATIONS))
    pick = Pick("name", there.place("bronze.customer", "name"), "dropdown", "O'Al'; DROP TABLE x")
    asked = relations.rows_of(there, "silver.invoices", pick)
    sql = relations.narrowed("SELECT silver.invoices.amount, j.day FROM silver.invoices JOIN silver.invoices AS j USING (invoice_id)", {"silver.invoices": Rows([asked])})
    conn = duckdb.connect()
    conn.execute(SETUP)
    conn.execute(f"CREATE TABLE silver.invoices AS {MODELS['silver/invoices']}")
    assert conn.execute(sql).fetchall() == []


def test_the_file_is_read_with_what_is_wrong_in_it(shop, c):
    got, problems = relations.read("relations:\n  - {many: a.b.c, one: d}\n  - {many: a.b.c, one: d.e.f, active: false}\ncolumns: {a.b.x: nothing}")
    assert [r.active for r in got.relations] == [False] and len(problems) == 2
    assert relations.read("relations: [")[1]
    # Nobody writes over what somebody else has changed.
    ok(c.get("/api/relations"))
    assert c.put("/api/relations", json={"relations": [], "stamp": "old"}).status_code == 409
    assert c.put("/api/relations", json={"relations": [{"many": "a.b.c", "one": "a.b.d"}]}).status_code == 400
    c.headers.update(h(shop, "vi"))
    assert c.put("/api/relations", json={"relations": []}).status_code == 403 and c.post("/api/relations/suggest").status_code == 403


def test_relations_are_suggested_from_models_names_and_what_columns_are_made_of(c, shop):
    relations.write(shop["project"], Relations())
    found = ok(c.post("/api/relations/suggest"))
    pairs = {(f["many"], f["one"]): f for f in found["relations"]}
    assert {("silver.invoices.customer_id", "bronze.customer.customer_id"), ("bronze.customer.region_id", "bronze.region.region_id"),
            ("bronze.cost.customer_id", "bronze.customer.customer_id")} <= set(pairs)
    cost = pairs[("bronze.cost.customer_id", "bronze.customer.customer_id")]
    assert (cost["rows"], cost["filled"], cost["missing"]) == (3, 2, 0)
    # What is suggested is not on, and what is in the file is not suggested again.
    assert not relations.path(shop["project"]).read_text().count("active: true")
    relations.write(shop["project"], Relations(list(RELATIONS)))
    assert ("silver.invoices.customer_id", "bronze.customer.customer_id") not in {(f["many"], f["one"]) for f in ok(c.post("/api/relations/suggest"))["relations"]}


def test_a_date_over_all_rows_is_found_among_all_of_them():
    models = upstream.Models({"gold.m": MODELS["gold/per_month"]}, {"gold.m": ["silver.invoices"]})
    sql = upstream.opened("gold.m", models, lambda t: "customer_id = 1" if t == "silver.invoices" else None)
    assert sql.count("customer_id = 1") == 1 and upstream.opened("gold.m", models, lambda t: None) is None
    with pytest.raises(upstream.CannotOpen):
        upstream.opened("gold.other", models, lambda t: "TRUE")


def test_the_rows_behind_a_mark(c, shop):
    d, (rows,), by = board(c, "SELECT 1 AS one")
    behind = lambda w, column, value, **more: c.post(f"/api/dashboards/{d}/widgets/{w['id']}/rows", json={"mark": {"column": column, "value": value}, "period": "all", **more})  # noqa: E731
    got = ok(behind(by["name"], "name", "Al"))
    assert got["row_count"] == 15 and "invoice_id" in got["columns"]
    # An answer has a query of its own for its rows: here for all the months of one customer, or all the customers of one month.
    per = widget(c, d, widget_type="chart", chart_type="bar", source="answer", source_ref="customers", config={"form": "bars"})
    assert ok(behind(per, "customer_id", 3))["rows"][0][0] == 99
    assert ok(behind(per, "month", "2025-02-01"))["row_count"] == 3
    assert ok(behind(per, "customer_id", 1, period="2026"))["row_count"] == 3
    # A line of a table that is split by two things is both of them.
    both = {"mark": {"column": "month", "value": "2025-02-01", "also": [{"column": "customer_id", "value": 1}]}, "period": "all"}
    one = ok(c.post(f"/api/dashboards/{d}/widgets/{per['id']}/rows", json=both))
    assert one["row_count"] == 1
    # A metric has the rows of its model.
    whole = widget(c, d, widget_type="chart", chart_type="line", source="metric", source_ref="revenue")
    assert ok(behind(whole, "month", "2026-02-01"))["rows"][0][0] == "2026-02-01"
    assert behind(per, "nothing", 1).status_code == 409
    # The page is asked with what is chosen on it.
    click = {"widget": by["name"]["id"], "column": "name", "value": "Bo"}
    assert ok(behind(per, "month", "2025-02-01", click=[click]))["row_count"] == 1
    tile = next(t for t in seen(c, d, "all")["tiles"] if t["id"] == per["id"])
    assert tile["mark_column"] == "month"
    c.headers.update(h(shop, "vi"))
    table = ok(c.post(f"/api/simple/dashboards/{d}/tiles/{per['id']}/rows", json={"mark": {"column": "month", "value": "2025-02-01"}, "period": "all"}))
    assert [x["name"] for x in table["columns"]] == ["invoice_id", "day", "amount"] and len(table["rows"]) == 3
