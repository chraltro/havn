"""What a model may see of a query's result: lineage down to the loaded tables, stand-ins, and refusals."""

from __future__ import annotations

import json

import duckdb
import pytest

from havn.engine.ai import gate
from havn.engine.database import ensure_meta_table

ADMIN = {"username": "kari", "role": "admin"}
SECRET = "CNRYkari"

MODELS = {
    "silver/orders.sql": (
        "@config materialized=table, schema=silver\n\n"
        "SELECT o.id, o.amount, o.day, c.name AS customer, upper(c.name) AS loud, c.city, c.salary,\n"
        "       CASE WHEN c.name LIKE 'CNRY%' THEN 'vip' ELSE 'other' END AS kind\n"
        "FROM bronze.orders AS o LEFT JOIN bronze.customers AS c ON c.id = o.customer_id\n"),
    "silver/only_kari.sql": (
        "@config materialized=table, schema=silver\n\n"
        "SELECT o.id, o.amount FROM bronze.orders AS o JOIN bronze.customers AS c ON c.id = o.customer_id\n"
        f"WHERE c.name = '{SECRET}1'\n"),
    "bronze/customers.sql": ("@config materialized=view, schema=bronze\n\n"
                             "SELECT id, trim(name) AS name, city, salary FROM landing.customers\n"),
    "bronze/orders.sql": "@config materialized=view, schema=bronze\n\nSELECT * FROM landing.orders\n",
}


def build(tmp_path):
    from havn.engine.transform import run_transform

    (tmp_path / "project.yml").write_text("name: x\ndatabase:\n  path: w.duckdb\n", encoding="utf-8")
    for path, text in MODELS.items():
        target = tmp_path / "transform" / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    db = duckdb.connect(str(tmp_path / "w.duckdb"))
    ensure_meta_table(db)
    db.execute("CREATE SCHEMA landing")
    db.execute("CREATE TABLE landing.customers (id INTEGER, name VARCHAR, city VARCHAR, salary INTEGER, note VARCHAR)")
    db.execute("CREATE TABLE landing.orders (id INTEGER, customer_id INTEGER, amount DECIMAL(18,2), day DATE)")
    for i in range(1, 6):
        db.execute("INSERT INTO landing.customers VALUES (?, ?, 'Oslo', ?, ?)", [i, f"{SECRET}{i}", 770000 + i, SECRET])
        db.execute("INSERT INTO landing.orders VALUES (?, ?, ?, DATE '2026-10-01')", [i, i, 100 * i])
    gate.set_visibility(db, "landing", "customers",
                        {"id": True, "name": False, "city": True, "salary": False, "note": False}, "kari")
    gate.set_visibility(db, "landing", "orders", {"id": True, "customer_id": True, "amount": True, "day": True}, "kari")
    results = run_transform(db, tmp_path / "transform")
    assert "error" not in json.dumps(results, default=str), results
    return tmp_path, db


@pytest.fixture
def project(tmp_path):
    path, db = build(tmp_path)
    yield path, db
    db.close()


@pytest.fixture(scope="module")
def same_project(tmp_path_factory):
    """For the tests that only read."""
    path, db = build(tmp_path_factory.mktemp("results"))
    yield path, db
    db.close()


def look(project, sql, **kw):
    path, db = project
    names = gate.StandIns()
    got = gate.result_rows(db, sql, ADMIN, project_dir=path, stand_ins=names, **kw)
    return got, names


def text_of(got) -> str:
    return json.dumps(got.payload(50, add_up=[c["name"] for c in got.columns]), default=str)


def test_a_hidden_label_becomes_a_stand_in_and_can_be_put_back(project):
    got, names = look(project, "SELECT customer, SUM(amount) AS total FROM silver.orders GROUP BY 1 ORDER BY 2 DESC")
    assert got.withheld is None
    assert [c["shown"] for c in got.columns] == ["stand_in", "value"]
    assert [r[0] for r in got.rows][:2] == ["[customer 1]", "[customer 2]"]
    assert float(got.rows[0][1]) == 500
    assert SECRET not in text_of(got) and SECRET not in repr(names)
    assert got.sent == ["bronze.orders.amount"]
    assert gate.put_back("[customer 1] er størst, [customer 9] finnes ikke", names.values()) == (
        f"{SECRET}5 er størst, [customer 9] finnes ikke")


def test_what_is_kept_with_a_text_only_confirms_a_value_the_reader_has(project):
    _, names = look(project, "SELECT customer FROM silver.orders ORDER BY id")
    marks = names.marks("[customer 2] skylder mest", "salt")
    assert list(marks) == ["[customer 2]"] and SECRET not in json.dumps(marks)
    assert gate.find_values(marks, "salt", [f"{SECRET}1", f"{SECRET}2", None, 7]) == {"[customer 2]": f"{SECRET}2"}
    assert gate.find_values(marks, "salt", [f"{SECRET}1"]) is None
    assert gate.find_values({}, "salt", []) == {}
    # Names nobody sees have other stars after a restart: the text stands, without a name.
    assert gate.find_values(marks, "salt", ["*** 3f9a1c2e", "*** 00aa11bb"]) == {"[customer 2]": "***"}


#: Everything a hidden name or salary could hide in, and that must not come out as a value.
LEAKS = [
    "SELECT * FROM silver.orders",
    "SELECT customer AS city FROM silver.orders",
    "SELECT loud FROM silver.orders",
    "SELECT name || '' AS x FROM bronze.customers",
    "SELECT x.y FROM (SELECT customer AS y FROM silver.orders) AS x",
    "WITH a AS (SELECT customer AS b FROM silver.orders), c AS (SELECT b AS d FROM a) SELECT max(d) AS e FROM c",
    "SELECT o.id, (SELECT c.name FROM bronze.customers AS c WHERE c.id = o.id) AS who FROM silver.orders AS o",
    "SELECT city FROM silver.orders UNION ALL SELECT customer FROM silver.orders",
    "SELECT string_agg(customer, ',') AS x FROM silver.orders",
    "SELECT list(customer) AS x FROM silver.orders",
    "SELECT to_json(o) AS x FROM silver.orders AS o",
    "SELECT o AS x FROM silver.orders AS o",
    "SELECT {'a': customer} AS x FROM silver.orders",
    "SELECT COLUMNS('cust.*') FROM silver.orders",
    "SELECT * EXCLUDE (id) FROM silver.orders",
    "SELECT * REPLACE (customer AS city) FROM silver.orders",
    "SELECT #4 FROM silver.orders",
    "SELECT u.x FROM silver.orders AS o, unnest([o.customer]) AS u(x)",
    "SELECT u.x FROM silver.orders AS o, LATERAL (SELECT o.customer AS x) AS u",
    "SELECT substr(customer, 1, 6) AS x FROM silver.orders",
    "SELECT salary FROM silver.orders",
    "SELECT SUM(salary) AS x FROM silver.orders",
    "SELECT AVG(salary) - 1 AS x FROM bronze.customers",
    "SELECT amount + salary AS x FROM silver.orders",
    "SELECT CASE WHEN id > 0 THEN customer ELSE 'x' END AS x FROM silver.orders",
    "SELECT note FROM landing.customers",
    "PIVOT silver.orders ON customer USING SUM(amount)",
    "FROM silver.orders",
]


@pytest.mark.parametrize("sql", LEAKS)
def test_no_hidden_value_comes_out(same_project, sql):
    got, _ = look(same_project, sql)
    sent = text_of(got)
    assert SECRET not in sent and SECRET.upper() not in sent and "77000" not in sent and "3850015" not in sent, sent


#: Questions about a hidden value whose answer is only a number.
ASKING = [
    f"SELECT COUNT(*) AS n FROM bronze.customers WHERE name = '{SECRET}1'",
    "SELECT COUNT(*) AS n FROM silver.orders WHERE customer LIKE 'CNRY%'",
    "SELECT COUNT(*) AS n FROM silver.orders HAVING max(salary) > 1000",
    f"SELECT SUM(o.amount) AS n FROM silver.orders AS o JOIN (VALUES ('{SECRET}1')) AS v(x) ON v.x = o.customer",
    f"SELECT COUNT(*) AS n FROM bronze.customers JOIN (SELECT '{SECRET}1' AS name) AS v USING (name)",
    f"SELECT COUNT(*) AS n FROM bronze.customers NATURAL JOIN (SELECT '{SECRET}1' AS name) AS v",
    f"SELECT COUNT(*) AS n FROM (SELECT name FROM bronze.customers INTERSECT SELECT '{SECRET}1')",
    f"SELECT COUNT(*) AS n FROM bronze.orders WHERE '{SECRET}1' IN (SELECT name FROM bronze.customers)",
    f"SELECT COUNT(*) AS n FROM bronze.orders WHERE EXISTS (SELECT 1 FROM bronze.customers WHERE name = '{SECRET}1')",
    f"SELECT amount FROM silver.orders ORDER BY customer = '{SECRET}1' DESC LIMIT 1",
    "SELECT kind, COUNT(*) AS n FROM silver.orders GROUP BY kind",
    "SELECT salary > 770003 AS high, COUNT(*) AS n FROM bronze.customers GROUP BY 1",
]


@pytest.mark.parametrize("sql", ASKING)
def test_a_question_about_a_hidden_value_gets_no_answer(same_project, sql):
    got, _ = look(same_project, sql)
    if got.withheld:
        assert got.withheld in ("hidden_filter", "not_followed")
        assert got.rows == [] and "row_count" not in got.payload(10)
    else:
        # Grouping by what a CASE on the name gives shows the groups' sizes, and never which is which.
        assert "kind" in sql and [c["shown"] for c in got.columns] == ["stand_in", "value"], got


def test_a_join_or_a_null_test_on_a_hidden_column_says_nothing_about_it(project):
    for sql in ("SELECT COUNT(*) AS n FROM bronze.customers AS a JOIN bronze.customers AS b ON lower(a.name) = lower(b.name)",
                "SELECT COUNT(*) AS n FROM bronze.customers WHERE name IS NOT NULL",
                "SELECT SUM(amount) AS n FROM silver.orders GROUP BY customer ORDER BY customer"):
        got, _ = look(project, sql)
        assert got.withheld is None and got.rows[0][0] is not None, sql


def test_functions_that_cannot_be_followed(project):
    path, db = project
    db.execute("CREATE MACRO main.who(x) AS (SELECT name FROM landing.customers WHERE id = x)")
    db.execute("CREATE MACRO main.twice(x) AS x * 2")
    db.create_function("py_lookup", lambda x: f"{SECRET}{x}", ["INTEGER"], "VARCHAR")
    db.execute(f"SET VARIABLE v = '{SECRET}'")
    for sql in ("SELECT who(id) AS x FROM silver.orders", "SELECT py_lookup(id) AS x FROM silver.orders",
                "SELECT getvariable('v') AS x, amount FROM silver.orders"):
        got, _ = look(project, sql)
        assert SECRET not in text_of(got), sql
    got, _ = look(project, "SELECT twice(amount) AS x FROM silver.orders ORDER BY 1")
    assert float(got.rows[0][0]) == 200


def test_masked_and_classified_columns_are_hidden_whatever_was_decided(project):
    from havn.engine.masking import create_policy

    path, db = project
    gate.set_visibility(db, "landing", "customers", {"name": True, "city": True}, "kari")
    got, _ = look(project, "SELECT customer, city FROM silver.orders")
    assert [c["shown"] for c in got.columns] == ["value", "value"]
    create_policy(db, schema_name="bronze", table_name="customers", column_name="name", method="redact",
                  exempted_roles=["admin"])
    got, _ = look(project, "SELECT customer, city FROM silver.orders")
    assert [c["shown"] for c in got.columns] == ["stand_in", "value"]
    model = path / "transform" / "bronze" / "customers.sql"
    model.write_text(model.read_text(encoding="utf-8").replace("SELECT", "@pii city\n\nSELECT", 1), encoding="utf-8")
    got, _ = look(project, "SELECT customer, city FROM silver.orders")
    assert [c["shown"] for c in got.columns] == ["stand_in", "stand_in"]


def test_rows_kept_from_the_role_ai_are_in_no_figure(project):
    from havn.engine.row_policies import create_row_policy

    path, db = project
    create_row_policy(db, schema_name="landing", table_name="orders", name="small", filter_sql="amount < 300",
                      applies_to_roles=["ai"])
    got, _ = look(project, "SELECT SUM(amount) AS n FROM silver.orders")
    assert got.withheld == "row_policy"


def test_a_table_is_what_its_model_said_when_it_was_built(project):
    path, _ = project
    model = path / "transform" / "silver" / "orders.sql"
    model.write_text(model.read_text(encoding="utf-8").replace("c.name AS customer", "c.city AS customer"), encoding="utf-8")
    got, _ = look(project, "SELECT customer FROM silver.orders")
    assert [c["shown"] for c in got.columns] == ["stand_in"]


def test_with_nothing_hidden_behind_it_everything_is_sent(project):
    """A query that cannot be followed is only held back by the tables it reads."""
    for sql in ("SELECT list(city) AS x FROM bronze.customers", "PIVOT bronze.orders ON id USING SUM(amount)"):
        got, _ = look(project, sql)
        assert got.withheld == ("not_followed" if "PIVOT" not in sql else None) or got.rows, sql
    got, _ = look(project, "PIVOT bronze.orders ON id USING SUM(amount)")
    assert got.withheld is None and {c["shown"] for c in got.columns} == {"value"}
    path, db = project
    gate.set_visibility(db, "landing", "customers", {"name": True, "salary": True, "note": True}, "kari")
    got, _ = look(project, "SELECT customer, loud, kind, salary FROM silver.orders WHERE customer LIKE 'CNRY%'")
    assert got.withheld is None and {c["shown"] for c in got.columns} == {"value"} and SECRET in text_of(got)


def test_an_answer_someone_asked_for_may_be_filtered_by_a_hidden_column(project):
    sql = f"SELECT customer, SUM(amount) AS n FROM silver.orders WHERE customer = '{SECRET}1' GROUP BY 1"
    assert look(project, sql)[0].withheld == "hidden_filter"
    got, _ = look(project, sql, asked=True)
    assert got.withheld is None and got.rows[0][0] == "[customer 1]" and SECRET not in text_of(got)


@pytest.mark.parametrize("sql", ["SELECT * FROM _havn.users", "SELECT count(*) AS n FROM _havn.ai_column_visibility",
                                 "SELECT current_setting('threads') AS x", "SELECT * FROM duckdb_settings()",
                                 "SELECT * FROM read_text('.env')", "SELECT * FROM '.env'"])
def test_what_is_not_data_is_never_sent(project, sql):
    path, db = project
    gate.set_visibility(db, "landing", "customers", {"name": True, "salary": True, "note": True}, "kari")
    try:
        got, _ = look(project, sql)
    except Exception as e:  # noqa: BLE001 - the governed read path refuses it first
        assert "read" in str(e).lower() or "not" in str(e).lower()
    else:
        assert got.withheld and got.rows == []


def test_rows_past_the_limit_are_added_up_by_the_server(project):
    got, _ = look(project, "SELECT customer, amount, id FROM silver.orders ORDER BY amount DESC")
    sent = got.payload(2, add_up=["amount"])
    assert len(sent["rows"]) == 2 and sent["row_count"] == 5
    assert sent["not_listed"] == {"rows": 3, "sums": {"amount": 600.0}}
    assert "not_listed" not in got.payload(5)


def test_a_model_reads_the_rows_the_pages_show(project, monkeypatch):
    """A locked month, or the books as they stood on a day, hold for what a model is given too."""
    from havn.engine.wizard.saved import answers

    monkeypatch.setattr(answers, "holding", lambda conn, live=False: lambda sql: f"SELECT * FROM ({sql}) WHERE id < 3")
    got = gate.result_rows(project[1], "SELECT id, amount FROM silver.orders ORDER BY id", ADMIN, project_dir=project[0], stand_ins=gate.StandIns())
    assert [r[0] for r in got.rows] == [1, 2]
