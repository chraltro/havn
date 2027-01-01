"""Which rows of two lists are the same money, and that what is left is the whole difference."""

from __future__ import annotations

import datetime as dt
import random
import time

from havn.engine.matching.pair import AMOUNT, PARTS, REFERENCE, REFERENCE_SUM, REVERSED, UNEVEN, Row, apart, match

D = dt.date(2026, 11, 1)


def rows(*of, side="l") -> list[Row]:
    """``(day of November, amount, reference)``."""
    return [Row(f"{side}{n}", D + dt.timedelta(x[0] - 1), x[1], x[2] if len(x) > 2 else None) for n, x in enumerate(of)]


def keys(found) -> list[tuple]:
    return sorted((tuple(r.key for r in g.left), tuple(r.key for r in g.right), g.how) for g in found.groups)


def test_the_same_amount_some_days_apart_is_the_same_payment():
    found = match(rows((1, 500), (3, 700), (9, 900)), rows((2, 500), (20, 700), (9, 901), side="r"))
    assert keys(found) == [(("l0",), ("r0",), AMOUNT)]
    assert [r.key for r in found.left] == ["l1", "l2"] and [r.key for r in found.right] == ["r2", "r1"]


def test_a_reference_goes_before_the_day():
    found = match(rows((1, 500, "A"), (2, 500, "B")), rows((2, 500, "A"), (28, 500, "B"), side="r"))
    assert keys(found) == [(("l0",), ("r0",), REFERENCE), (("l1",), ("r1",), REFERENCE)]


def test_equal_amounts_are_paired_so_that_as_many_as_can_find_one():
    # Nearest first would take the 5th and the 6th, and leave the 1st and the 10th.
    found = match(rows((1, 500), (6, 500)), rows((5, 500), (10, 500), side="r"))
    assert len(found.groups) == 2 and not found.left and not found.right


def test_one_payout_of_several_sales_and_one_sale_in_several_payments():
    found = match(rows((4, 1000), (20, 250), (21, 350)),
                  rows((1, 300), (2, 450), (3, 250), (3, 77), (22, 600), side="r"))
    assert keys(found) == [(("l0",), ("r0", "r1", "r2"), PARTS), (("l1", "l2"), ("r4",), PARTS)]
    assert [r.key for r in found.right] == ["r3"]


def test_a_reference_shared_by_several_rows_is_one_sum():
    found = match(rows((1, 600, "P1"), (2, -100, "P1")), rows((9, 500, "P1"), side="r"))
    assert keys(found) == [(("l0", "l1"), ("r0",), REFERENCE_SUM)]


def test_a_whole_day_is_one_sum_however_many_rows():
    found = match(rows((8, 3000)), rows(*[(7, 100)] * 30, (8, 3), side="r"))
    assert [len(g.right) for g in found.groups] == [30] and [r.amount for r in found.right] == [3]


def test_nothing_is_guessed_when_it_can_be_done_in_several_ways():
    found = match(rows((3, 1000)), rows((1, 400), (2, 600), (4, 300), (5, 700), side="r"))
    assert found.groups == [] and len(found.right) == 4


def test_two_rows_or_three_is_also_two_ways():
    found = match(rows((3, 1000)), rows((1, 400), (2, 600), (4, 250), (5, 350), side="r"))
    assert found.groups == []


def test_a_day_with_money_back_is_still_one_sum():
    found = match(rows((4, 900)), rows((3, 700), (3, 500), (3, -300), side="r"))
    assert [(len(g.right), g.how) for g in found.groups] == [(3, PARTS)]


def test_a_reversal_goes_up_against_its_own_and_not_against_the_bank():
    books = rows((2, 800), (3, -800), (4, 800))
    found = match(books, rows((4, 800), side="r"))
    assert keys(found) == [(("l0", "l1"), (), REVERSED), (("l2",), ("r0",), AMOUNT)]
    # Taken back in the books and paid all the same: the payment has nothing in the books.
    assert [r.amount for r in match(rows((2, 800), (3, -800)), rows((28, 800), side="r")).right] == [800]


def test_the_difference_on_a_day_is_told_to_the_last_ore():
    books = rows((28, 1000), (30, 2000), (15, 55))
    bank = rows((28, 1000), (32, 2000), (16, -40), side="r")
    found = apart(match(books, bank), dt.date(2026, 11, 30))
    assert found.difference == 2000 + 55 + 40
    assert [r.amount for r in found.left] == [55] and [r.amount for r in found.right] == [-40]
    [(group, by)] = found.later
    assert by == 2000 and group.right[0].day == dt.date(2026, 12, 2)


def test_payouts_with_a_fee_taken_off_are_the_same_payments():
    sales = [(2, 10_000_00), (3, 7_350_50), (4, 12_499_00), (9, 3_200_00)]
    books = rows(*sales, (12, 500_00))
    bank = rows(*((day + 2, round(a * 0.9725)) for day, a in sales), (20, -99_00), side="r")
    for one, other in ((books, bank), (bank, books)):
        found = match(one, other)
        assert [g.how for g in found.groups] == [UNEVEN] * 4
        why = apart(found, dt.date(2026, 11, 30))
        fees = sum(a - round(a * 0.9725) for _, a in sales)
        assert abs(sum(by for _, by in why.uneven)) == fees and not why.later
        assert why.difference == sum(r.amount for r in one) - sum(r.amount for r in other)
    # The half that came in the month after is not a fee.
    why = apart(match(books, bank), dt.date(2026, 11, 10))
    assert len(why.uneven) == 3 and [by for _, by in why.later] == [3_200_00]


def test_two_payments_near_each_other_are_not_a_fee():
    # Two with the same share off can be chance, and so can many with a share each.
    assert match(rows((2, 1000_00), (9, 2000_00)), rows((2, 970_00), (9, 1940_00), side="r")).groups == []
    found = match(rows((2, 1000_00), (9, 2000_00), (16, 3000_00), (23, 4000_00)),
                  rows((2, 970_00), (9, 1900_00), (16, 2950_00), (23, 3650_00), side="r"))
    assert found.groups == []
    rng = random.Random(11)
    for size in (10, 100, 1000, 5000):
        lists = ([Row(f"{s}{n}", D + dt.timedelta(rng.randrange(60)), round(rng.lognormvariate(12, 1)))
                  for n in range(size)] for s in "lr")
        assert not [g for g in match(*lists).groups if g.how == UNEVEN]


def test_the_same_reference_with_two_amounts_is_one_payment():
    found = match(rows((2, 1000, "A"), (3, 500, "B")), rows((20, 1200, "A"), (3, -400, "B"), side="r"))
    assert keys(found) == [(("l0",), ("r0",), UNEVEN)]


def test_whatever_the_lists_hold_each_row_is_in_one_place_and_the_rest_is_the_difference():
    rng = random.Random(7)
    for _ in range(150):
        sides = [[Row(f"{s}{n}", D + dt.timedelta(rng.randrange(40)), rng.choice([-1, 1]) * rng.randrange(1, 12) * 50,
                      rng.choice([None, None, "A", "B"])) for n in range(rng.randrange(25))] for s in "lr"]
        found = match(*sides)
        for side, name in enumerate(("left", "right")):
            placed = [r.key for g in found.groups for r in getattr(g, name)] + [r.key for r in getattr(found, name)]
            assert sorted(placed) == sorted(r.key for r in sides[side])
        assert all(sum(r.amount for r in g.left) == sum(r.amount for r in g.right)
                   for g in found.groups if g.how != UNEVEN)
        until = D + dt.timedelta(rng.randrange(40))
        want = [sum(r.amount for r in side if r.day <= until) for side in sides]
        assert apart(found, until).difference == want[0] - want[1]


def test_a_year_of_payments_takes_seconds_and_finds_what_was_planted():
    rng = random.Random(3)
    year = [Row(f"b{n}", dt.date(2026, 1, 1) + dt.timedelta(rng.randrange(360)), rng.randrange(1_00, 90_000_00))
            for n in range(20_000)]
    books = [Row(f"l{r.key}", r.day + dt.timedelta(rng.randrange(-1, 3)), r.amount) for r in year[25:]]
    at = time.monotonic()
    found = match(books, year)
    assert time.monotonic() - at < 20
    assert {r.key for r in year[:25]} >= {r.key for r in found.right} and len(found.right) >= 22 and not found.left


def test_lists_of_equal_amounts_and_lists_with_nothing_in_common_are_no_slower():
    day = [dt.date(2026, 1, 1) + dt.timedelta(n % 360) for n in range(12_000)]
    at = time.monotonic()
    same = match(*([Row(f"{side}{n}", d, 100_00) for n, d in enumerate(day)] for side in "lr"))
    assert len(same.groups) == 12_000
    rng = random.Random(5)
    none = match([Row(f"l{n}", d, 2 * rng.randrange(1, 10**7)) for n, d in enumerate(day)],
                 [Row(f"r{n}", d, 2 * rng.randrange(1, 10**7) + 10**9) for n, d in enumerate(day)])
    assert not none.groups and time.monotonic() - at < 20
