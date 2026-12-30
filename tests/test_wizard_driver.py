"""Which account, customer or product moved a number, worked out from the rows behind it."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import duckdb
import pytest

from havn.engine.wizard.numbers import biggest_mover
from havn.engine.wizard.numbers.figures import Figure
from havn.engine.wizard.texts import explain, facts
from havn.engine.wizard.texts.text_check import Sentence

SEPTEMBER, OCTOBER, JULY = date(2026, 9, 1), date(2026, 10, 1), date(2026, 7, 1)
SQL = "SELECT day, voucher, customer_name, account_number, amount, sales, profit FROM line WHERE date_trunc('month', day) = $period ORDER BY day"
HIDDEN = {"seller"}


@pytest.fixture
def rows():
    conn = duckdb.connect()
    conn.execute("CREATE TABLE line (day DATE, voucher INT, customer_name VARCHAR, account_number INT, amount DECIMAL(18,2), "
                 "sales DECIMAL(18,2), profit DECIMAL(18,2))")
    conn.execute("""INSERT INTO line VALUES
        ('2026-08-03', 1, 'Aas', 3000, 500, 500, 100), ('2026-09-03', 2, 'Aas', 3000, 500, 500, 200), ('2026-09-04', 3, 'Bakke', 3000, 300, 300, 120),
        ('2026-10-03', 4, 'Aas', 3000, 100, 100, 40), ('2026-10-09', 5, 'Bakke', 3000, 310, 310, 31), ('2026-10-10', 6, 'Dal', 3000, 40, 40, 16)""")

    def read(sql, params):
        got = conn.execute(sql, params)
        return SimpleNamespace(columns=[{"name": d[0], "shown": "hidden" if d[0] in HIDDEN else "value"} for d in got.description], rows=[list(r) for r in got.fetchall()],
                               truncated=False)

    def columns(sql, params):
        return [(d[0], str(d[1])) for d in conn.execute(sql, params).description]

    return lambda drill, now, then, grain="month", **answer: biggest_mover.groups(
        {"drill": {"sql": SQL, "params": ["period"], "aggregate": "sum", "measure_column": "amount", **drill}, **answer}, grain, now, then, columns, read)


def test_the_customer_who_moved_a_sum(rows):
    column, groups = rows({}, (OCTOBER, Decimal(450)), (SEPTEMBER, Decimal(800)))
    assert column == "customer_name"
    assert [(g["label"], g["from"], g["to"], g["effect"]) for g in groups] == [("Aas", 500, 100, -400), ("Dal", None, 40, 40), ("Bakke", 300, 310, 10)]


def test_a_quarter_is_all_of_its_months(rows):
    column, groups = rows({}, (OCTOBER, Decimal(450)), (JULY, Decimal(1300)), "quarter")
    assert (groups[0]["label"], groups[0]["effect"]) == ("Aas", -900)


def test_any_column_with_text_can_say_it_but_never_a_hidden_one_or_one_that_is_different_in_every_row(rows):
    by = "CASE customer_name WHEN 'Aas' THEN 'Kai 1' ELSE 'Kai 2' END AS berth, customer_name AS seller"
    many = "(SELECT string_agg(CAST(n AS VARCHAR)) FROM range(1) t(n)) || uuid() AS note"
    sql = SQL.replace("customer_name, account_number", f"{by}, {many}")
    column, groups = rows({"sql": sql}, (OCTOBER, Decimal(450)), (SEPTEMBER, Decimal(800)))
    assert column == "berth" and (groups[0]["label"], groups[0]["effect"]) == ("Kai 1", -400)
    assert rows({"sql": sql.replace(by, "customer_name AS seller")}, (OCTOBER, Decimal(450)), (SEPTEMBER, Decimal(800))) is None


def test_the_customer_who_moved_a_share(rows):
    ratio = {"aggregate": "ratio", "measure_column": "profit", "denominator_column": "sales", "scale": 100}
    column, groups = rows(ratio, (OCTOBER, Decimal(8700) / 450), (SEPTEMBER, Decimal(40)))
    assert groups[0]["label"] == "Bakke" and groups[0]["effect"] < -20


def test_nothing_is_said_when_the_rows_give_another_number_or_nobody_stands_out(rows):
    assert rows({}, (OCTOBER, Decimal(451)), (SEPTEMBER, Decimal(800))) is None
    assert rows({"params": ["period", "customer_name"]}, (OCTOBER, Decimal(450)), (SEPTEMBER, Decimal(800))) is None
    assert rows({"sql": SQL.replace("customer_name, account_number", "account_number")}, (OCTOBER, Decimal(450)), (SEPTEMBER, Decimal(800))) is None


def test_a_text_about_a_fall_says_when_the_figures_do_not_show_why():
    figures = [Figure("f1", "Margin", "34,5 %", "percent"), Figure("f2", "Margin, change", "-6,2 prosentpoeng", "points", change=True)]
    fell, plain = Sentence("Marginen falt med 6,2 prosentpoeng.", ["f2"]), Sentence("Marginen var 34,5 %.", ["f1"])
    assert explain.without_a_reason([fell], {"not_shown_why": True}, figures, "nb") == "Tallene viser ikke hvorfor."
    assert explain.without_a_reason([fell], {}, figures, "nb") is None
    assert explain.without_a_reason([plain], {"not_shown_why": True}, figures, "nb") is None


def test_a_number_that_has_fallen_for_months():
    words = facts.FigureWords("kr", "nb", "month")
    found = [(Decimal(v), date(2026, m, 1)) for m, v in ((7, 100), (8, 200), (9, 180), (10, 150))]
    row = facts._same_way(found, OCTOBER, words)
    assert (row["number_of_periods"], row["way"], row["from"]) == (2, "fell", "august 2026") and "50" in row["change"]
    assert facts._same_way(found, SEPTEMBER, words) is None
