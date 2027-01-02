"""The rows behind a number: newest first, every one within reach, and a balance as on a bank statement."""

from __future__ import annotations

from datetime import date

import duckdb
import pytest

from havn.engine.semantic import MetricDef
from havn.engine.wizard.numbers import rows_behind
from havn.engine.wizard.saved import answers

SQL = ("SELECT posting_date, voucher, amount FROM gold.bank WHERE posting_date < CAST($period AS DATE) + INTERVAL 1 MONTH "
       "ORDER BY posting_date, voucher")
ADMIN = {"username": "a", "role": "admin"}


@pytest.fixture
def db():
    conn = duckdb.connect()
    conn.execute("CREATE SCHEMA gold")
    # 1,200 days from 1 January 2024, one krone in a day, and 300 out on 10 March 2027.
    conn.execute("CREATE TABLE gold.bank AS SELECT DATE '2024-01-01' + CAST(i AS INTEGER) AS posting_date, i AS voucher, "
                 "CAST(1 AS DECIMAL(18,2)) AS amount FROM range(1200) t(i)")
    conn.execute("INSERT INTO gold.bank VALUES (DATE '2027-03-10', 9999, -300)")
    yield conn
    conn.close()


def answer(sql=SQL, **more):
    return {"spec": {"grain": "month"}, "drill": {"sql": sql, "params": ["period"], "measure_column": "amount", "aggregate": "sum"}, **more}


def read(conn, a, params=None, skip=0, locale="nb"):
    def rows(sql, **kw):
        return answers.read_rows(conn, sql, ADMIN, **kw)

    return rows_behind.read(rows, a, {"period": "2027-03-01"} if params is None else params, locale, skip=skip)


def test_the_newest_come_first_and_every_row_is_counted_and_added_up(db):
    got = read(db, answer())
    assert got["row_count"] == 1187 and len(got["rows"]) == 500 and got["truncated"]
    assert str(got["rows"][0][0])[:10] == "2027-03-31"
    assert got["value"] == 1186 - 300
    seen = [r[1] for r in got["rows"]]
    while len(seen) < got["row_count"]:
        seen += [r[1] for r in read(db, answer(), skip=len(seen))["rows"]]
    assert len(seen) == len(set(seen)) == 1187


def test_rows_of_one_day_do_not_come_twice_on_the_next_page(db):
    db.execute("UPDATE gold.bank SET posting_date = DATE '2027-01-01'")
    a = answer(SQL.replace(", voucher\"", "").replace("ORDER BY posting_date, voucher", "ORDER BY posting_date"))
    seen = [r[1] for skip in (0, 500, 1000) for r in read(db, a, skip=skip)["rows"]]
    assert len(seen) == len(set(seen)) == 1201


def test_a_balance_says_what_it_was_before_the_month(db):
    got = read(db, answer(balance=True))
    assert got["opening"] == {"rows": 32, "text": (
        "Før mars 2027 var saldoen 1\u00a0155,00. 32 rader i mars 2027 endret den med \u2212269,00, til 886,00.")}
    assert all(str(r[0]) >= "2027-03" for r in got["rows"][:32]) and str(got["rows"][32][0]) < "2027-03"
    # The first month there is has nothing before it, and what is no balance has no such line.
    assert read(db, answer(balance=True), {"period": "2024-01-01"})["opening"] is None
    assert read(db, answer())["opening"] is None


@pytest.mark.parametrize("select, ending", [("SELECT", "ORDER BY posting_date"), ("SELECT", ""), ("SELECT DISTINCT", "ORDER BY posting_date")])
def test_the_vouchers_of_one_day_stand_in_the_order_of_the_ledger(db, select, ending):
    db.execute("CREATE TABLE gold.day AS SELECT DATE '2026-10-01' AS posting_date, n AS voucher_number, CAST(1 AS DECIMAL(18,2)) AS amount "
               "FROM (VALUES ('3202-26'), ('3200-26'), ('999-26'), ('3201-26')) v(n)")
    db.execute("INSERT INTO gold.day VALUES (DATE '2026-10-02', '1-26', 1)")
    a = answer(f"{select} posting_date, amount, voucher_number FROM gold.day {ending}")
    seen = [r[2].removesuffix("-26") for r in read(db, a, {})["rows"]]
    # Text as text where the rows are made unique first, which leaves nothing to work out.
    assert seen == (["1", "3202", "3201", "3200", "999"] if select == "SELECT" else ["1", "999", "3202", "3201", "3200"])


def test_an_order_with_a_meaning_of_its_own_is_kept(db):
    by_size = answer("SELECT voucher, posting_date, amount FROM gold.bank ORDER BY amount DESC, voucher")
    assert [r[0] for r in read(db, by_size, {})["rows"][:2]] == [0, 1]
    db.execute("CREATE TABLE gold.owed AS SELECT posting_date AS due_date, amount FROM gold.bank")
    longest_due = answer("SELECT due_date, amount FROM gold.owed ORDER BY due_date")
    assert str(read(db, longest_due, {})["rows"][0][0])[:10] == "2024-01-01"


UNPAID = "SELECT invoice, due_date, amount_outstanding FROM gold.unpaid WHERE customer IS NOT DISTINCT FROM $customer ORDER BY due_date"


@pytest.fixture
def owed(db):
    db.execute("CREATE TABLE gold.unpaid AS SELECT * FROM (VALUES "
               "('A', 1, DATE '2026-10-31', 100.00), ('A', 2, DATE '2026-10-30', 10.00), ('A', 3, DATE '2026-10-01', 5.00), "
               "('A', 4, DATE '2026-09-30', 7.00), ('A', 5, DATE '2025-08-15', 1000.50), ('A', 6, DATE '2026-11-20', 50.00), "
               "('B', 7, DATE '2026-11-20', 50.00)) t(customer, invoice, due_date, amount_outstanding)")
    return db


def aged(conn, customer, locale="nb", **drill):
    a = {"spec": {}, "drill": {"sql": UNPAID, "params": ["customer"], "measure_column": "amount_outstanding", "aggregate": "sum", **drill}}

    def rows(sql, **kw):
        return answers.read_rows(conn, sql, ADMIN, **kw)

    return rows_behind.read(rows, a, {"customer": customer}, locale, today=lambda: date(2026, 10, 31))["ages"]


def test_how_old_the_unpaid_bills_are(owed):
    assert aged(owed, "A") == ("Forbi forfallsdato per 31. oktober 2026: 1\u00a0022,50. 1 til 30 dager: 15,00, 31 til 60 dager: 7,00, "
                               "over 90 dager: 1\u00a0000,50.")
    assert aged(owed, "B", "en") == "Nothing is past its due date as of 31 October 2026."


def test_paid_bills_have_no_age(owed):
    paid = UNPAID.replace("amount_outstanding FROM", "amount_outstanding AS amount FROM")
    assert aged(owed, "A", sql=paid, measure_column="amount") is None
    assert aged(owed, "A", aggregate="avg") is None


def test_the_age_is_counted_over_every_row_and_not_the_first_page(owed):
    owed.execute("INSERT INTO gold.unpaid SELECT 'A', 100 + i, DATE '2026-10-01', 1 FROM range(600) t(i)")
    assert "1 til 30 dager: 615,00" in aged(owed, "A")


def test_a_number_has_the_rows_that_add_to_it():
    sql = "SELECT day, voucher, october, september FROM gold.costs WHERE account = $account ORDER BY day DESC, voucher"
    own = rows_behind.its_own({"sql": sql, "measure_column": "september", "aggregate": "sum", "params": ["account"]})
    conn = duckdb.connect()
    conn.execute("CREATE SCHEMA gold")
    conn.execute("CREATE TABLE gold.costs AS SELECT * FROM (VALUES (1, DATE '2026-09-02', 7, 0, 5), (1, DATE '2026-10-02', 8, 9, 0), "
                 "(1, DATE '2026-09-20', 9, 0, 2)) t(account, day, voucher, october, september)")
    assert [r[1] for r in conn.execute(own["sql"], {"account": 1}).fetchall()] == [9, 7]
    # An average counts its zeros, and an order by something that is not shown cannot be kept.
    assert rows_behind.its_own({"sql": sql, "measure_column": "september", "aggregate": "avg"}) is None
    assert rows_behind.its_own({"sql": sql.replace("SELECT day, ", "SELECT "), "measure_column": "september", "aggregate": "sum"}) is None


def test_every_number_with_rows_behind_it_opens_its_own():
    a = {"spec": {"metrics": ["october", "september", "budget", "share"]}, "drill": {
        "sql": "SELECT 1", "params": [], "measure_column": "o", "aggregate": "ratio", "denominator_column": "d", "scale": 100,
        "also": [{"metric": "september", "measure_column": "s", "aggregate": "sum"},
                 {"metric": "budget", "sql": "SELECT 2", "measure_column": "b", "aggregate": "sum"}]}}
    assert answers.opens(a) == ["october", "september", "budget"] and answers.opens({**a, "drill": {}}) == []
    got = answers.drill_of(a, "september")["drill"]
    assert (got["sql"], got["measure_column"], got["denominator_column"], got["scale"]) == ("SELECT 1", "s", None, None)
    assert answers.drill_of(a, "budget")["drill"]["sql"] == "SELECT 2" and answers.drill_of(a, "october") is a
    with pytest.raises(KeyError):
        answers.drill_of(a, "share")


@pytest.mark.parametrize("sql, more, days", [
    ("SELECT customer, invoice_date, amount FROM t WHERE amount > 1 AND customer = $customer", {}, ([date(2026, 1, 5), date(2026, 3, 2)], None)),
    ("SELECT customer, invoice_date, amount FROM t", {"balance": True}, None),
    ("SELECT customer, invoice_date, paid_date, amount FROM t", {}, None),
    ("SELECT customer, invoice_date, due_date, amount FROM t", {}, None),
    ("SELECT customer, invoice_date, amount FROM t LIMIT 1", {}, None),
    # What an account of the balance sheet adds up to is what is there now. What came in on it is of some days.
    ("SELECT customer, invoice_date, amount FROM t WHERE account_number = 1500", {}, None),
    ("SELECT customer, invoice_date, amount FROM t WHERE account_number = 1500 AND amount > 1", {}, ([date(2026, 1, 5), date(2026, 3, 2)], None)),
])
def test_a_number_without_a_date_is_of_the_days_of_the_rows_behind_it(sql, more, days):
    conn = duckdb.connect()
    conn.execute("CREATE TABLE t AS SELECT * FROM (VALUES ('A', DATE '2025-01-01', DATE '2025-02-01', DATE '2025-02-01', 1), "
                 "('A', DATE '2026-01-05', DATE '2026-02-01', DATE '2026-02-01', 5), ('B', DATE '2026-03-01', NULL, DATE '2026-04-01', 7)) "
                 "x(customer, invoice_date, paid_date, due_date, amount)")
    conn.execute("ALTER TABLE t ADD COLUMN account_number INTEGER DEFAULT 1500")
    answer = {"slug": "x", "drill": {"sql": sql, "aggregate": "sum"}, **more}
    assert answers._held_behind(conn, answer, {"username": "local", "role": "admin"}) == days


@pytest.mark.parametrize("moved, before, percent", [
    (50, 100, 50.0), (-100, 100, -100.0), (100, 100, 100.0), (900, 100, None), (1000, 100, None), (5, 0, None), (5, -10, None), (-150, 100, None),
])
def test_percent_is_left_out_where_it_says_nothing(moved, before, percent):
    from havn.engine.wizard.numbers.figures import percent_of

    assert percent_of(moved, before) == percent


def test_a_report_says_a_large_percent_too():
    from havn.engine.wizard.numbers.figures import percent_of

    assert percent_of(900, 100, 999) == 900.0 and percent_of(1000, 100, 999) is None


def test_the_parts_come_from_the_table_of_the_number(db):
    from havn.engine.semantic import MetricDef

    db.execute("""CREATE TABLE gold.goods AS SELECT * FROM (VALUES
        ('Drill', DATE '2026-01-01', 4, 2000.0, 1400.0, 750.0), ('Drill', DATE '2026-02-01', 3, 1500.0, 1300.0, 300.0), ('Saw', DATE '2026-01-01', 1, 900.0, 100.0, 90.0)
        ) t(product, month, quantity, sales, cost, shared_costs)""")
    metrics = {"result": MetricDef(name="result", model="gold.goods", measure="SUM(sales) - SUM(cost) - SUM(shared_costs)",
                                   dimensions=["product"], time_dimension="month")}
    asked = {"spec": {"metrics": ["result"], "dimensions": ["product"]}, "drill": {"params": ["product"]}}

    def beside(value, **params):
        return rows_behind.beside(lambda sql: answers.read_rows(db, sql, ADMIN), asked, metrics, "result", params, value)

    got = beside(-250, product="Drill")
    assert got["parts"] == [{"name": "sales", "value": 3500.0}, {"name": "cost", "value": -2700.0}, {"name": "shared_costs", "value": -1050.0}]
    assert beside(-249, product="Drill") == {}, "another number than the one that was pressed"


def test_a_check_that_failed_and_then_agreed_says_what_was_done(tmp_path):
    def check(status, cid="cost_total", **more):
        return {"id": cid, "label": {"nb": "Kostnader i regnskapet", "en": "Costs in the ledger"}, "status": status, "detail": {"nb": "10 mot 12.", "en": "10 against 12."}, **more}

    answers.save_checks(tmp_path, "a", [check("fail"), check("fail", "other")], built={"gold.a": "1"})
    saved = answers.save_checks(tmp_path, "a", [check("pass"), check("fail", "other")], built={"gold.a": "2"})
    (line,) = answers.mended(saved, "nb", figures=True)
    assert line.startswith("Kostnader i regnskapet: stemte ikke ") and "Tallene ble oppdatert" in line and line.endswith("Da sto det: 10 mot 12.")
    assert "10 mot 12" not in answers.mended(saved, "nb", figures=False)[0]
    # It stays said, and is gone when the check fails once more.
    again = answers.save_checks(tmp_path, "a", [check("pass"), check("pass", "other")], built={"gold.a": "2"})
    assert len(again["mended"]) == 2 and "calculation or the sources were changed" in answers.mended(again, "en", figures=False)[1]
    assert [c["id"] for c in answers.save_checks(tmp_path, "a", [check("fail"), check("pass", "other")], built={"gold.a": "3"})["mended"]] == ["other"]


@pytest.mark.parametrize("measure,how,belongs", [
    ("LENGTH(city)", "max", True),
    ("LENGTH(city)", "avg", True),
    # Two orders of the same amount are still two orders, and another city's are not alike.
    ("amount", "max", False),
    ("amount", "avg", False),
    ("LENGTH(city)", "sum", False),
])
def test_a_number_of_the_whole_group_is_told_from_one_made_of_its_rows(db, measure, how, belongs):
    db.execute("CREATE TABLE gold.sale AS SELECT * FROM (VALUES ('Hamar', 'A', 5), ('Hamar', 'B', 5), ('Oslo', 'C', 7), "
               "('Oslo', 'D', 9), ('Bodø', 'E', 3)) t(city, customer, amount)")
    metrics = {"size": MetricDef(name="size", model="gold.sale", measure=f"{how}({measure})", dimensions=["city"])}
    a = {"spec": {"metrics": ["size"], "dimensions": ["city"]}, "drill": {
        "sql": f"SELECT customer, {measure} AS size FROM gold.sale WHERE city IS NOT DISTINCT FROM $city ORDER BY customer",
        "params": ["city"], "measure_column": "size", "aggregate": how}}

    def told(city, **more):
        def rows(sql, **kw):
            return answers.read_rows(db, sql, ADMIN, **kw)

        return rows_behind.of_the_group(rows, a, metrics, {**rows_behind.read(rows, a, {"city": city}, "en"), **more})

    assert told("Hamar") is belongs
    # One row says nothing by itself. The other groups do.
    assert told("Bodø") is belongs
    assert told("Hamar", masked=["size"]) is False


@pytest.mark.parametrize("times", [2, 500])
def test_rows_of_several_kinds_in_one_column_say_what_the_number_is_made_of(times):
    """Also where there are more rows than are shown at once, and the first of them are all of one kind."""
    conn = duckdb.connect()
    conn.execute(f"""CREATE TABLE r AS SELECT d, what, amount, 'j' || i AS job FROM range({times}) t(i), (VALUES
        (DATE '2026-03-09', 'Invoice', 900.0), (DATE '2026-03-02', 'Hours', -300.5),
        (DATE '2026-03-01', 'Materials', -20.0)) v(d, what, amount)""")
    a = {"drill": {"sql": "SELECT * FROM r", "measure_column": "amount", "aggregate": "sum", "params": []}}
    got = rows_behind.read(lambda sql, **how: answers.read_rows(conn, sql, {"role": "admin"}, **how), a, {}, "en")
    assert got["truncated"] is (times > 2) and float(got["value"]) == 579.5 * times
    assert got["parts"] == [{"label": "Invoice", "value": 900.0 * times}, {"label": "Hours", "value": -300.5 * times},
                            {"label": "Materials", "value": -20.0 * times}]
