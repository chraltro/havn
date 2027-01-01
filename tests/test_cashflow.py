"""The count behind the cash flow: what is taken to be usual, what is known already, and how far off it is."""

from __future__ import annotations

import datetime as dt

from havn.engine.cashflow.forecast import (
    BILL,
    TERM,
    Invoice,
    Line,
    _bank_day,
    expected,
    forecast,
    misses,
    moved,
    open_bills,
)

END = dt.date(2026, 12, 31)


def voucher(day: dt.date, *lines: tuple[int, int]) -> list[Line]:
    """One voucher's lines, marked as the reading marks them."""
    accounts = [a for a, _ in lines]
    cash, sale = any(1900 <= a < 1950 for a in accounts), any(3000 <= a < 4000 for a in accounts)
    apart = any(1950 <= a < 1960 for a in accounts)
    return [Line(day, a, amount, cash, sale, apart) for a, amount in lines]


def months(first: dt.date, last: dt.date) -> list[dt.date]:
    return [dt.date(y, m, 1) for y in range(first.year, last.year + 1) for m in range(1, 13)
            if first <= dt.date(y, m, 1) <= last]


def every_month(day: int, *lines: tuple[int, int], since: dt.date = dt.date(2025, 1, 1)) -> list[Line]:
    return [x for m in months(since, END) for x in voucher(m.replace(day=day), *lines)]


def test_a_voucher_is_money_of_the_kinds_on_its_other_side():
    lines = [*voucher(END, (1920, -900), (2400, 800), (2710, 100)), *voucher(END, (1920, -500), (1930, 500))]
    assert moved(lines) == [(END, "suppliers", -800), (END, "vat", -100)]


def test_the_vat_of_a_sale_over_the_counter_came_in_with_the_sale():
    assert moved(voucher(END, (1920, 1250), (3000, -1000), (2700, -250))) == [(END, "customers", 1250)]


def test_what_is_paid_every_month_is_paid_on_its_day_again():
    found = forecast(1_000_000, every_month(15, (1920, -30_000), (6300, 30_000)), [], END)
    rent = [(f.day, f.amount) for f in found.flows]
    # The 15th of January and of March are week days, and so is that of February, moved to the Monday if it was not.
    assert rent == [(_bank_day(dt.date(2027, m, 15)), -30_000) for m in (1, 2, 3)]
    assert found.weeks()[-1] == 1_000_000 - 90_000 and found.ways == {"suppliers": "season"}


def test_no_money_moves_on_a_holiday():
    days = {dt.date(2027, 1, 1): dt.date(2027, 1, 4), dt.date(2027, 3, 25): dt.date(2027, 3, 30),
            dt.date(2026, 4, 2): dt.date(2026, 4, 7), dt.date(2026, 12, 25): dt.date(2026, 12, 28),
            dt.date(2027, 5, 6): dt.date(2027, 5, 7), dt.date(2027, 5, 17): dt.date(2027, 5, 18)}
    assert {day: _bank_day(day) for day in days} == days


def test_a_short_history_is_counted_by_its_last_months():
    lines = every_month(20, (1920, -10_000), (6300, 10_000), since=dt.date(2026, 9, 1))
    assert forecast(0, lines, [], END).ways == {"suppliers": "last_3"}


def test_what_happens_once_is_not_expected_again():
    lines = [*every_month(15, (1920, -100), (6300, 100)), *voucher(dt.date(2026, 2, 3), (1920, -90_000), (1200, 90_000)),
             *voucher(dt.date(2026, 2, 3), (1920, 90_000), (2220, -90_000))]
    assert {f.kind for f in forecast(0, lines, [], END).flows} == {"suppliers"}


def invoice(key: str, due: dt.date, paid: dt.date | None = None, customer: str = "a", amount: int = 1000) -> Invoice:
    return Invoice(key, customer, due, due - dt.timedelta(14), amount, paid)


def test_an_open_invoice_is_expected_when_that_customer_usually_pays():
    late = [invoice(f"l{m}", dt.date(2026, m, 1), dt.date(2026, m, 11)) for m in range(3, 9)]
    prompt = [invoice(f"p{m}", dt.date(2026, m, 1), dt.date(2026, m, 1), "b") for m in range(3, 9)]
    owed = [invoice("1", dt.date(2027, 1, 5)), invoice("2", dt.date(2027, 1, 5), customer="b"),
            invoice("old", dt.date(2026, 7, 1)), invoice("over", dt.date(2026, 12, 1))]
    there, given_up = expected([*late, *prompt, *owed], END)
    days = {i.key: day for day, i in there}
    assert (days["1"], days["2"]) == (dt.date(2027, 1, 15), dt.date(2027, 1, 5))
    assert [i.key for i in given_up] == ["old"]
    # One that should have come twenty days ago is not taken to come tomorrow.
    assert days["over"] == END + dt.timedelta(20)


def test_an_open_invoice_is_not_added_to_what_is_usual():
    lines = every_month(10, (1920, 50_000), (1500, -50_000))
    usual = sum(f.amount for f in forecast(0, lines, [], END).flows)
    found = forecast(0, lines, [invoice("1", dt.date(2027, 1, 8), amount=20_000)], END)
    assert sum(f.amount for f in found.flows) == usual
    assert [f.amount for f in found.flows if f.source == "1"] == [20_000]


def test_what_suppliers_are_owed_is_paid_the_oldest_first():
    lines = []
    for m in months(dt.date(2026, 1, 1), dt.date(2026, 11, 1)):
        lines += [Line(m, 2400, -1000), *voucher(m + dt.timedelta(20), (1920, -1000), (2400, 1000))]
    lines += [Line(dt.date(2026, 12, 20), 2400, -700)]
    assert open_bills(lines, END) == [(dt.date(2027, 1, 9), -700)]
    assert [(f.day, f.amount) for f in forecast(0, lines, [], END).flows if f.source == BILL] == [
        (dt.date(2027, 1, 11), -700)]


def test_vat_is_what_has_built_up_on_the_day_it_is_due():
    lines = every_month(5, (1500, -0), (2700, -4000), since=dt.date(2025, 1, 1))
    due = {1: (4, 10), 2: (6, 10), 3: (8, 31), 4: (10, 10), 5: (12, 10)}
    for year in (2025, 2026):
        for month, day in due.values():
            lines += voucher(dt.date(year, month, day), (1920, -8000), (2740, 8000))
    lines += voucher(dt.date(2026, 2, 10), (1920, -8000), (2740, 8000))
    found = forecast(0, lines, [], END)
    assert found.ways["vat"] == TERM
    assert [(f.day, f.amount) for f in found.flows if f.kind == "vat"] == [(dt.date(2027, 2, 10), -8000)]


def test_it_says_how_far_off_it_has_been():
    steady = every_month(15, (1920, -30_000), (6300, 30_000))
    assert [(m.weeks, m.amount) for m in misses(steady, [], END)] == [(4, 0), (13, 0)]
    # Two months of books are too few to try it on.
    assert misses(every_month(15, (1920, -1), (6300, 1), since=dt.date(2026, 11, 1)), [], END) == []


def test_without_movements_there_is_nothing_to_count():
    found = forecast(500, [], [], END)
    assert found.flows == [] and found.weeks() == [500] * 13 and misses([], [], END) == []
