"""The arithmetic of a comparison: periods, the formula over the parts, and what each part moved."""

from __future__ import annotations

import copy
import random
from datetime import date
from decimal import Decimal

import pytest

from havn.engine.wizard.numbers import compare
from tests.wizard_plans import WHY_OCTOBER

COLUMNS = ["month_start", "revenue", "wages", "other_costs"]
ANSWER = {"spec": {"grain": "month"}, "comparison": WHY_OCTOBER}


def rows(before: list, after: list) -> list:
    """What the comparison's query returns: each period with the number and its parts."""
    out = []
    for day, sums in ((date(2026, 9, 1), before), (date(2026, 10, 1), after)):
        nums = [Decimal(s) for s in sums]
        out.append((day, compare.formula(WHY_OCTOBER, nums), *nums))
    return out


@pytest.mark.parametrize("grain,first", [("day", (2026, 11, 18)), ("week", (2026, 11, 16)), ("month", (2026, 11, 1)),
                                         ("quarter", (2026, 10, 1)), ("year", (2026, 1, 1))])
def test_a_period_starts_where_date_trunc_has_it(grain, first):
    import duckdb

    day = date(2026, 11, 18)
    assert compare.bucket(day, grain) == date(*first)
    with duckdb.connect() as conn:  # the shared one, left with a result half read, fails whoever asks it next
        sql = f"SELECT CAST(date_trunc('{grain}', DATE '2026-11-18') AS DATE)"
        assert conn.execute(sql).fetchall() == [(date(*first),)]


def test_without_a_period_to_compare_with_it_is_the_one_before():
    assert compare.periods({"period": "2026-01-15"}, "month") == (date(2026, 1, 1), date(2025, 12, 1))
    assert compare.periods({"period": "2026-01-15"}, "quarter") == (date(2026, 1, 1), date(2025, 10, 1))


def test_a_premise_that_does_not_hold():
    got = compare.result(ANSWER, rows([1000, 150, 50], [1200, 130, 60]))
    assert got["previous"] == 80 and got["change"] == Decimal("4.17")
    assert got["holds"] is False and got["missing"] is False
    assert [p["label"] for p in got["parts"]] == ["Salgsinntekt", "Lønn", "Andre kostnader"]
    # Revenue first, alone: 100 * (1200 - 150 - 50) / 1200 = 83.33.
    assert [p["effect"] for p in got["parts"]] == [Decimal("3.33"), Decimal("1.67"), Decimal("-0.83")]
    assert sum(p["effect"] for p in got["parts"]) == got["change"]


@pytest.mark.parametrize("assumed,holds", [("down", False), ("up", True), (None, None)])
def test_whether_the_premise_holds(assumed, holds):
    answer = {**ANSWER, "comparison": {**WHY_OCTOBER, "assumed": assumed}}
    assert compare.result(answer, rows([1000, 150, 50], [1200, 130, 60]))["holds"] is holds


def test_effects_always_add_up_to_the_change_shown():
    rng = random.Random(7)
    for _ in range(300):
        before, after = ([rng.randint(1, 10**7), rng.randint(0, 10**6), rng.randint(0, 10**6)] for _ in range(2))
        got = compare.result(ANSWER, rows(before, after))
        assert sum(p["effect"] for p in got["parts"]) == got["change"]


def test_a_sum_has_no_denominator():
    comparison = {"period": "2026-10-01", "name": "resultatet", "parts": [
        {"column": "a", "label": "Inntekt", "numerator": 1}, {"column": "b", "label": "Kostnad", "numerator": -1}]}
    got = compare.result({"spec": {"grain": "month"}, "comparison": comparison},
                         [(date(2026, 9, 1), 60, 100, 40), (date(2026, 10, 1), 30, 90, 60)])
    assert got["change"] == -30 and [(p["label"], p["effect"]) for p in got["parts"]] == [("Kostnad", -20), ("Inntekt", -10)]


def test_a_part_that_is_nothing_in_both_periods_is_not_listed():
    c = {"period": "2026-11-01", "name": "fraværet", "parts": [
        {"column": "sick", "label": "Fravær oktober til november", "numerator": 1}, {"column": "older", "label": "Fravær juli til september", "numerator": 1}]}
    got = compare.result({"spec": {"grain": "month"}, "comparison": c}, [(date(2026, 10, 1), 10, 10, 0), (date(2026, 11, 1), 13, 13, 0)])
    assert [p["label"] for p in got["parts"]] == ["Fravær oktober til november"] and got["change"] == 3


def test_what_cannot_be_worked_out_is_left_out():
    september = rows([1000, 150, 50], [1200, 130, 60])[:1]
    assert compare.result(ANSWER, september)["missing"] is True
    # A period without income has no margin.
    assert compare.result(ANSWER, rows([0, 150, 50], [1200, 130, 60]))["missing"] is True
    masked = rows([1000, 150, 50], [1200, 130, 60])
    masked[1] = (*masked[1][:3], "***", masked[1][4])
    got = compare.result(ANSWER, masked)
    assert got["change"] == Decimal("4.17") and got["parts"] == []
    wrong = rows([1000, 150, 50], [1200, 130, 60])
    wrong[0] = (wrong[0][0], Decimal(70), *wrong[0][2:])
    assert compare.result(ANSWER, wrong)["parts"] == []


DISCOUNTS = {
    "period": "2026-10-01", "assumed": "down", "name": "marginen", "scale": 100, "relative_to": "list_sales",
    "by": {"column": "product_group", "label": "Varegruppe"},
    "parts": [{"column": "list_sales", "label": "Salg før rabatt", "numerator": 1, "denominator": 1},
              {"column": "discount", "label": "Rabatt", "numerator": -1, "denominator": -1},
              {"column": "cost", "label": "Varekostnad", "numerator": -1, "denominator": 0}],
}


def by_group(groups: dict) -> tuple[dict, list, list]:
    """An answer, its rows for everything, and its rows per group, from ``{name: (before, after)}``."""
    days = (date(2026, 9, 1), date(2026, 10, 1))
    each = [(day, name, None, *(Decimal(v) for v in sums)) for name, both in groups.items()
            for day, sums in zip(days, both) if sums]
    whole = []
    for day in days:
        sums = [sum(r[i] for r in each if r[0] == day) for i in (3, 4, 5)]
        whole.append((day, compare.formula(DISCOUNTS, sums), *sums))
    return {"spec": {"grain": "month"}, "comparison": DISCOUNTS}, whole, each


def test_the_group_and_the_part_behind_a_change():
    answer, whole, each = by_group({"Drills": ((1000, 30, 670), (2800, 840, 1880)), "Gloves": ((2000, 40, 1100), (2100, 42, 1155))})
    got = compare.result(answer, whole, each)
    assert got["holds"] is True and got["change"] < 0
    assert [(g["label"], g["part"]) for g in got["groups"]][0] == ("Drills", "Rabatt")
    assert sum(g["effect"] for g in got["groups"]) == sum(p["effect"] for p in got["parts"]) == got["change"]
    # Selling more at the same prices moves nothing by itself.
    parts = {p["label"]: p["effect"] for p in got["parts"]}
    assert parts["Salg før rabatt"] == 0 and got["parts"][0]["label"] == "Rabatt"


def test_more_of_the_same_is_no_effect():
    answer, whole, each = by_group({"Drills": ((1000, 30, 670), (3000, 90, 2010))})
    got = compare.result(answer, whole, each)
    assert got["change"] == 0 and got["groups"][0]["effect"] == 0


def test_a_group_in_one_period_only_and_the_groups_that_are_not_listed():
    groups = {f"G{i}": ((100, 1, 50 + i), (100, 1, 60 - i)) for i in range(8)}
    answer, whole, each = by_group({**groups, "New": (None, (500, 100, 390))})
    got = compare.result(answer, whole, each)
    assert got["groups"][0]["label"] == "New" and got["groups"][0]["from"] is None and got["groups"][0]["part"] is None
    assert len(got["groups"]) == compare.MAX_GROUPS and got["rest"]["count"] == 3
    assert sum(g["effect"] for g in got["groups"]) + got["rest"]["effect"] == got["change"]


def test_groups_that_do_not_add_up_or_are_masked_are_left_out():
    answer, whole, each = by_group({"Drills": ((1000, 30, 670), (2800, 840, 1880)), "Gloves": ((2000, 40, 1100), (2100, 42, 1155))})
    assert compare.result(answer, whole, each[:-1])["groups"] == []
    assert compare.result(answer, whole, [(r[0], "***", *r[2:]) for r in each])["groups"] == []


@pytest.mark.parametrize("change,expect", [
    (lambda c: c.update(by={"column": "colour", "label": "Colour"}), "not one of the first metric's dimensions"),
    (lambda c: c.update(by={"column": "product_group"}), "by must be {column, label}"),
    (lambda c: c.update(relative_to="profit"), "relative_to must be the column of a part"),
])
def test_what_the_group_and_the_base_must_be(change, expect):
    comparison = copy.deepcopy(DISCOUNTS)
    columns = ["list_sales", "discount", "cost", "product_group"]
    assert compare.problems(comparison, "month", columns, ["product_group"]) == []
    change(comparison)
    assert expect in " ".join(compare.problems(comparison, "month", columns, ["product_group"]))


@pytest.mark.parametrize("change,expect", [
    (lambda c: c.update(period="oktober"), "must be dates"),
    (lambda c: c.update(compared_with="2026-10-31"), "is the same period as period"),
    (lambda c: c.update(assumed="fell"), "assumed must be"),
    (lambda c: c.update(name=""), "a few words"),
    (lambda c: c.update(parts=[]), "one to 6 parts"),
    (lambda c: c["parts"][0].update(column="turnover"), "names the column turnover"),
    (lambda c: c["parts"][0].update(numerator=2), "must be -1, 0 or 1"),
    (lambda c: c["parts"][1].update(numerator=0), "one of them not 0"),
    (lambda c: c.update(scale=0), "scale must be a number above 0"),
    (lambda c: c.update(why="x"), "must be an object with"),
])
def test_what_a_comparison_must_say(change, expect):
    comparison = copy.deepcopy(WHY_OCTOBER)
    assert compare.problems(comparison, "month", COLUMNS) == []
    change(comparison)
    found = compare.problems(comparison, "month", COLUMNS)
    assert found and expect in " ".join(found), found


def test_a_comparison_needs_periods():
    assert "needs a spec.grain" in compare.problems(WHY_OCTOBER, None, COLUMNS)[0]
    assert compare.problems(None, None, COLUMNS) == []


# ---------------------------------------------------------------------------
# Equal parts of two periods
# ---------------------------------------------------------------------------


def held(first: tuple, last: tuple, step: int = 1) -> compare.Months:
    out = [date(*first, 1)]
    while out[-1] < date(*last, 1):
        out.append(compare.add_months(out[-1], step))
    return compare.Months(out[0], step, tuple(out))


CHRISTMAS = date(2026, 12, 25)


@pytest.mark.parametrize("grain, asked, before, months, expect", [
    # December of the year before is not held against nothing.
    ("year", (2026, 1), (2025, 1), held((2024, 12), (2026, 11)), ((2026, 1), (2026, 12), (2025, 1), (2025, 12))),
    # The running month is no month yet.
    ("year", (2026, 1), (2025, 1), held((2024, 12), (2026, 12)), ((2026, 1), (2026, 12), (2025, 1), (2025, 12))),
    ("quarter", (2026, 10), (2025, 10), held((2024, 12), (2026, 11)), ((2026, 10), (2026, 12), (2025, 10), (2025, 12))),
    # The data begins in April last year.
    ("year", (2026, 1), (2025, 1), held((2025, 4), (2026, 11)), ((2026, 4), (2026, 12), (2025, 4), (2025, 12))),
    ("year", (2025, 1), (2024, 1), held((2024, 1), (2026, 11)), "whole"),
    ("quarter", (2026, 7), (2026, 4), held((2024, 12), (2026, 11)), "whole"),
    # Only December of 2024: 2025 has no December of its own to hold against it if it ends before.
    ("year", (2026, 1), (2024, 1), held((2024, 12), (2026, 11)), "uneven"),
    # A row for a whole year cannot be cut.
    ("year", (2026, 1), (2025, 1), held((2023, 1), (2026, 1), 12), "uneven"),
    ("year", (2025, 1), (2024, 1), held((2023, 1), (2026, 1), 12), "whole"),
    ("month", (2026, 12), (2026, 11), None, "uneven"), ("month", (2026, 11), (2026, 10), None, "whole"),
])
def test_only_equal_parts_are_compared(grain, asked, before, months, expect):
    got = compare.window(date(*asked, 1), date(*before, 1), grain, months, CHRISTMAS)
    if isinstance(expect, str):
        assert (got.even, got.cut) == (expect == "whole", False)
    else:
        assert got.even and got.cut and (*got.now, *got.then) == tuple(date(*x, 1) for x in expect)


@pytest.fixture
def ledger(tmp_path):
    """Sales and wages per month to November 2026: 100 and 40 a month in 2025, 100 and 50 in 2026, and a December in 2025."""
    import duckdb

    from havn.engine.migrations import apply_migrations
    from havn.engine.semantic import parse_metric

    (tmp_path / "project.yml").write_text("name: t\n")
    conn = duckdb.connect(str(tmp_path / "w.duckdb"))
    apply_migrations(conn)
    conn.execute("CREATE SCHEMA gold")
    conn.execute("CREATE TABLE gold.result AS SELECT m::DATE AS month, 100 AS sales, CASE WHEN m < DATE '2026-01-01' THEN 40 ELSE 50 END AS wages "
                 "FROM range(DATE '2024-12-01', DATE '2026-12-01', INTERVAL 1 MONTH) t(m)")
    metrics = {"result": parse_metric({"name": "result", "model": "gold.result", "measure": "SUM(sales - wages)", "time_dimension": "month"},
                                       tmp_path / "m.yml")}
    yield conn, metrics, tmp_path
    conn.close()


def year_answer(**more) -> dict:
    return {"slug": "r", "title": "Resultat", "spec": {"metrics": ["result"], "dimensions": [], "grain": "year", "filters": [], "order_by": [],
                                                       "limit": 5000}, "models": ["gold.result"], "sources": [], **more}


WHY_THIS_YEAR = {"period": "2026-01-01", "compared_with": None, "assumed": None, "name": "resultatet", "scale": 1, "parts": [
    {"column": "sales", "label": "Salg", "numerator": 1, "denominator": 0}, {"column": "wages", "label": "Lønn", "numerator": -1, "denominator": 0}]}


def test_a_running_year_is_held_against_the_same_months(ledger):
    conn, metrics, _ = ledger
    got = compare.read(year_answer(comparison=WHY_THIS_YEAR), metrics, lambda sql: conn.execute(sql).fetchall(), CHRISTMAS)
    assert (got["value"], got["previous"], got["change"]) == (550, 660, -110)
    assert [(p["label"], p["from"], p["to"], p["effect"]) for p in got["parts"]] == [("Lønn", 440, 550, -110), ("Salg", 1100, 1100, 0)]
    assert got["spans"] == {"period": [date(2026, 1, 1), date(2026, 12, 1)], "previous_period": [date(2025, 1, 1), date(2025, 12, 1)]}


def test_what_cannot_be_cut_is_not_compared(ledger):
    conn, metrics, _ = ledger
    conn.execute("CREATE OR REPLACE TABLE gold.result AS SELECT date_trunc('year', month)::DATE AS month, sum(sales) AS sales, sum(wages) AS wages "
                 "FROM gold.result GROUP BY 1")
    got = compare.read(year_answer(comparison=WHY_THIS_YEAR), metrics, lambda sql: conn.execute(sql).fetchall(), CHRISTMAS)
    assert got["uneven"] and got["value"] == 550 and got["change"] is None and got["parts"] == []


@pytest.mark.parametrize("comparison", [WHY_THIS_YEAR, None])
def test_the_page_and_what_is_sent_have_the_same_figures(ledger, comparison):
    from havn.engine.ai import gate
    from havn.engine.wizard.saved import answers
    from havn.engine.wizard.texts import explain

    conn, metrics, root = ledger
    gate.set_visibility(conn, "gold", "result", {"month": True, "sales": True, "wages": True}, "kari", project_dir=root)
    user = {"username": "kari", "role": "admin", "simple_view": True}
    answer = year_answer(**({"comparison": comparison} if comparison else {}))
    table = answers.read_rows(conn, "SELECT 2026 AS year, 550 AS result", user)
    head = answers.headline(conn, answer, metrics, user, table, "nb")
    assert (head["value"], head["previous"]) == (550, 660)
    assert head["span"] == [date(2026, 1, 1), date(2026, 12, 1)]
    got = explain.prepare(conn, answer, metrics, user, question="Går det bedre?", about={}, locale="nb", project_dir=root, today=CHRISTMAS)
    sent = {(f.period, f.value) for f in got.figures if f.about is None}
    assert {("januar til november 2026", "550"), ("januar til november 2025", "660")} <= sent
    assert ("2025", "720") not in sent, "the whole of last year would be held against a part of this"
    assert got.valid_until == "2027-01-01", "and one month more then"


def test_a_month_that_is_running_is_not_what_the_answer_is_about():
    days, today = [date(2026, 12, 1), date(2026, 11, 1), date(2026, 10, 1)], date(2026, 12, 29)
    assert compare.newest_whole(days, "month", None, today) == 1
    assert compare.newest_whole(days, "month", None, date(2027, 1, 1)) == 0
    assert compare.newest_whole(days, "month", "running", today) == 0
    assert compare.newest_whole(days, "month", "this_year", today) == 1
    assert compare.newest_whole(days, "month", None, today, stands=True) == 0
    assert compare.newest_whole([days[0], days[2]], "month", None, today) == 0, "nothing stands right before it"
    assert compare.newest_whole([date(2026, 1, 1), date(2025, 1, 1)], "year", None, today) == 0
