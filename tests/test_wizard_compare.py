"""The arithmetic of a comparison: periods, the formula over the parts, and what each part moved."""

from __future__ import annotations

import copy
import random
from datetime import date
from decimal import Decimal

import pytest

from havn.engine.wizard import compare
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
    assert duckdb.execute(f"SELECT CAST(date_trunc('{grain}', DATE '2026-11-18') AS DATE)").fetchone()[0] == date(*first)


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
