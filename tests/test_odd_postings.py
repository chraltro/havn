"""The model that comes with Tripletex and lists what looks odd in the books. The books here are made for each test."""

from __future__ import annotations

from datetime import date, timedelta

import duckdb
import pytest

from havn.engine import judgements
from havn.engine.transform import run_transform
from havn.engine.transform.discovery import discover_all_models
from havn.engine.transform.quality import current_assertion_results
from havn.engine.wizard import library

FILE = next(f for f in library.source("tripletex").pack_files if f["path"].endswith("odd_postings.sql"))
ACCOUNTS = {1920: "Bank", 2400: "Suppliers", 3000: "Sales", 5000: "Wages", 6300: "Rent", 6540: "Equipment", 7000: "Car", 7140: "Travel",
            1700: "Paid ahead", 2050: "Equity", 2500: "Tax", 2700: "VAT", 2960: "Set aside", 1500: "Customers", 1200: "Machines", 8300: "Tax", 8960: "Result"}


@pytest.fixture
def books(tmp_path):
    """``books(bill=[...], ...)`` builds the model on these postings and gives ``{kind: [about]}``."""
    path = tmp_path / FILE["path"]
    path.parent.mkdir(parents=True)
    path.write_text(FILE["content"])
    (tmp_path / "project.yml").write_text("name: t\ndatabase:\n  path: w.duckdb\n")
    conn = duckdb.connect(str(tmp_path / "w.duckdb"))
    conn.execute("CREATE SCHEMA landing")
    conn.execute("CREATE TABLE landing.tripletex_ledger_account (number INTEGER, name VARCHAR)")
    conn.executemany("INSERT INTO landing.tripletex_ledger_account VALUES (?, ?)", list(ACCOUNTS.items()))

    def build(vouchers):
        conn.execute("CREATE OR REPLACE TABLE landing.tripletex_ledger_posting (voucher_id BIGINT, voucher_number INTEGER, "
                     "voucher_year INTEGER, date DATE, account_number INTEGER, amount DECIMAL(18, 2), description VARCHAR, "
                     "id BIGINT, supplier_id BIGINT, customer_id BIGINT, invoice_number VARCHAR, vat_type_id BIGINT, amount_gross DECIMAL(24, 6))")
        for i, (day, text, lines, *who) in enumerate(vouchers, 1):
            who = {"supplier": None, "customer": None, "number": None, "vat": {}, **(who[0] if who else {})}
            conn.executemany("INSERT INTO landing.tripletex_ledger_posting VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", [
                (1000 + i, who.get("nr", i), day.year, day, account, amount, text, 100 * i + n,
                 who["supplier"] if account == 2400 else None, who["customer"] if account == 1500 else None,
                 who["number"] if account in (1500, 2400) else None, round(100 * who["vat"].get(account, 0)),
                 amount * (1 + who["vat"].get(account, 0))) for n, (account, amount) in enumerate(lines)])
        assert set(run_transform(conn, tmp_path / "transform", force=True, project_dir=tmp_path).values()) == {"built"}
        found: dict[str, list] = {}
        for kind, day, about, amount in conn.execute("SELECT kind, day, about, amount FROM gold.odd_postings ORDER BY 1, 2").fetchall():
            found.setdefault(kind, []).append((str(day), about, float(amount)))
        return found

    build.conn, build.root = conn, tmp_path
    yield build
    conn.close()


def bill(day, text, amount, account=6300):
    return day, text, [(account, amount), (2400, -amount)]


def monthly(text, amount, account=6300, months=range(1, 13), day=1):
    return [bill(date(2025, m, day), text, amount, account) for m in months]


def test_ordinary_books_have_nothing_odd(books):
    assert books(monthly("Rent", 12_000) + monthly("Wages", 90_000, 5000)) == {}
    results = current_assertion_results(books.conn, discover_all_models(books.root))
    assert [r[2] for r in results] == [True, True]


def test_the_same_bill_twice_is_found_and_not_the_one_that_comes_every_month(books):
    rent = monthly("Rent", 12_000)
    twice = [bill(date(2025, 3, 4), "Paper AS 881", 4_100), bill(date(2025, 3, 19), " paper as 881 ", 4_100)]
    assert books(rent + twice) == {"same_bill": [("2025-03-19", "paper as 881", 4100.0)]}
    # The rent of June entered once more, five days after.
    assert [d for d, *_ in books(rent + [bill(date(2025, 6, 6), "Rent", 12_000)])["same_bill"]] == ["2025-06-06"]
    # Half a year apart, or another amount, is another bill.
    assert "same_bill" not in books([*rent, twice[0], bill(date(2025, 9, 19), "Paper AS 881", 4_100), bill(date(2025, 3, 6), "Paper AS 881", 4_200)])


def cases(books) -> list[tuple[str, int, float]]:
    """``(the kinds in it, its rows, what may be wrong)`` for each case."""
    return [(k, n, float(a)) for k, n, a in books.conn.execute(
        "SELECT STRING_AGG(DISTINCT kind, '+' ORDER BY kind), COUNT(*), ANY_VALUE(case_amount) FROM gold.odd_postings "
        "GROUP BY case_id ORDER BY 1, 2").fetchall()]


def test_a_bill_that_was_reversed_is_no_longer_there_twice(books):
    day, paper = date(2025, 3, 4), 4_100
    other_way = [(6300, -paper), (2400, paper)]
    twice = [bill(day, "Paper AS 881", paper), bill(date(2025, 3, 19), "Paper AS 881", paper)]
    back = (date(2025, 3, 20), "Reversal of 2-2025", other_way)
    rest = [bill(date(2025, 4, 5), "Pens", 10)]
    assert "same_bill" in books(twice + rest) and "same_bill" not in books([*twice, back, *rest])
    # Three times and reversed once is still twice. A payment, or a reversal of something else, takes nothing back.
    assert len(books([*twice, bill(date(2025, 3, 19), "Paper AS 881", paper), back, *rest])["same_bill"]) == 1
    paid = (date(2025, 3, 25), "Paid", [(2400, paper), (1920, -paper)])
    another = (date(2025, 3, 25), "Reversal", [(6540, -paper), (2400, paper)])
    assert len(books([*twice, paid, another, *rest])["same_bill"]) == 1
    # Entered again after the reversal, it is there twice.
    assert len(books([*twice, back, bill(date(2025, 3, 28), "Paper AS 881", paper), *rest])["same_bill"]) == 1
    # A bill of every month with one too many, taken back again.
    rent = monthly("Rent", 12_000)
    extra = [bill(date(2025, 6, 6), "Rent", 12_000), (date(2025, 6, 9), "Rent", [(6300, -12_000), (2400, 12_000)])]
    assert "same_bill" in books([*rent, extra[0]]) and "same_bill" not in books([*rent, *extra])


def test_what_belongs_together_is_one_case(books):
    rent, wages = monthly("Rent", 12_000), [w for w in monthly("Wages", 90_000, 5000) if w[0].month not in (9, 10)]
    # The same bill three times is one case with two bills too many.
    books([*rent, *(bill(date(2025, 3, d), "Paper", 4_100, 6540) for d in (4, 9, 19))])
    assert cases(books) == [("same_bill", 2, 8_200)]
    # A cost that comes a month late is missing first and high after.
    books([*rent, *wages, bill(date(2025, 10, 1), "Wages", 180_000, 5000)])
    assert cases(books) == [("cost_missing+far_above_normal", 2, 90_000)]
    # Two bills too many are why the month is high.
    books([*rent, bill(date(2025, 8, 5), "Roof", 40_000), bill(date(2025, 8, 9), "Roof", 40_000)])
    assert cases(books) == [("far_above_normal+same_bill", 2, 80_000)]
    # Payments of one kind are one case. Another account, or another time of the year, is another case.
    paid = [(date(2025, m, 5), f"Card payout {m}", [(1920, 1_000), (3000, -1_000)]) for m in (3, 4, 5)]
    books([*rent, *paid, *(w for w in monthly("Wages", 90_000, 5000) if w[0].month not in (6, 9))])
    assert cases(books) == [("cost_missing", 1, 90_000)] * 2 + [("payment_as_sale", 3, 3_000)]


def test_each_row_names_its_vouchers(books):
    books([*monthly("Rent", 12_000), bill(date(2025, 8, 5), "Roof", 40_000), bill(date(2025, 8, 9), "Roof", 41_000), bill(date(2025, 8, 9), "Roof", 40_000)])
    assert books.conn.execute("SELECT kind, voucher_numbers FROM gold.odd_postings ORDER BY 1").fetchall() == [
        ("far_above_normal", "14-2025"), ("same_bill", "13-2025, 15-2025")]


def test_a_month_without_a_cost_that_always_comes(books):
    found = books(monthly("Rent", 12_000) + monthly("Wages", 90_000, 5000, [m for m in range(1, 13) if m != 9]))
    assert found == {"cost_missing": [("2025-09-01", "5000 Wages", 90000.0)]}


def test_a_month_far_above_and_a_first_large_amount(books):
    rent = [bill(d, t, a * 3 if d.month == 8 else a) for d, t, ((_, a), _) in monthly("Rent", 12_000)]
    found = books([*rent, bill(date(2025, 10, 10), "Machine", 250_000, 7000), bill(date(2025, 10, 12), "Chair", 900, 5000)])
    assert found == {"far_above_normal": [("2025-08-01", "6300 Rent", 36000.0), ("2025-10-01", "7000 Car", 250000.0)]}
    # Also in a month that is not over. Tax, and what is done with the result, come once a year and are not judged.
    assert set(books([*rent, bill(date(2025, 12, 10), "Repairs", 250_000, 7000)])) == {"far_above_normal"}
    year_end = [(date(2025, 12, 31), "Tax", [(8300, 300_000), (2500, -300_000)]), (date(2025, 12, 31), "Result", [(8960, 900_000), (2050, -900_000)])]
    assert books([*monthly("Rent", 12_000), *year_end]) == {}


def test_a_payment_entered_as_a_sale(books):
    day = date(2025, 5, 5)
    found = books([*monthly("Rent", 12_000), (day, "Paid by card", [(1920, 1_250), (3000, -1_250)])])
    assert found == {"payment_as_sale": [("2025-05-05", "Paid by card", 1250.0)]}


def test_it_warns_and_stops_nothing_and_says_the_same_again(books):
    (books.root / "transform/gold/after.sql").write_text(
        "@config materialized=table, schema=gold\n\nSELECT COUNT(*) AS n FROM gold.odd_postings\n")
    vouchers = [bill(date(2025, 3, 4), "Paper", 100), bill(date(2025, 3, 5), "Paper", 100), bill(date(2025, 4, 5), "Pens", 10)]
    books(vouchers)
    ids = books.conn.execute("SELECT flag_id FROM gold.odd_postings").fetchall()
    assert ids == [("same_bill:1002-1001",)] and books.conn.execute("SELECT n FROM gold.after").fetchall() == [(1,)]
    warned = [r for r in current_assertion_results(books.conn, discover_all_models(books.root)) if not r[2]]
    assert [(r[1], r[4]) for r in warned] == [("judged(flag_id, amount)", "warn")]
    books(vouchers)
    assert books.conn.execute("SELECT flag_id FROM gold.odd_postings").fetchall() == ids


def test_one_that_was_judged_comes_back_only_with_another_amount(books):
    wages = [w for w in monthly("Wages", 90_000, 5000) if w[0].month != 6]
    assert books([*wages, *monthly("Rent", 100)]) == {"cost_missing": [("2025-06-01", "5000 Wages", 90_000.0)]}
    model = next(m for m in discover_all_models(books.root) if m.name == "odd_postings")
    judgements.judge(books.conn, model, ["cost_missing:5000-2025-06"], "fine", reason="Holiday pay", by=None)

    def waiting():
        return judgements.count(books.conn, model, ["flag_id", "amount"])

    books([*wages, *monthly("Rent", 100)])
    assert waiting() == (0, 1)
    books([*[(d, t, [(a, n * 2) for a, n in lines]) for d, t, lines in wages], *monthly("Rent", 100)])
    assert waiting() == (1, 1)


def test_empty_books(books):
    assert books([]) == {}


def from_supplier(day, number, amount, account=6300, supplier=7, text="Bill", **more):
    return day, text, [(account, amount), (2400, -amount)], {"supplier": supplier, "number": number, **more}


def paid(day, number, amount, supplier=7):
    return day, "Payment", [(2400, amount), (1920, -amount)], {"supplier": supplier, "number": number}


def invoice(day, number, amount, customer=3, vat=0.25):
    return day, f"Invoice {number}", [(1500, amount), (3000, -amount)], {"customer": customer, "number": number, "vat": {3000: vat} if vat else {}}


def came_in(day, number, amount, customer=3):
    return day, "From customer", [(1920, amount), (1500, -amount)], {"customer": customer, "number": number}


def days(found, kind):
    return [d for d, *_ in found.get(kind, [])]


RENT = monthly("Rent", 12_000)


@pytest.mark.parametrize("first, second, same", [
    ("44447", "44447", True), ("26976", "26976-1", True), ("F 1048", "f-1048", True), ("41875", "F-41875", True), ("66801", "P66801", True), ("10482", "10428", True), ("10482", None, True),
    ("10482", "10483", False), ("10482", "20482", False), ("10482", "104821", False)])
def test_a_bill_typed_in_again_with_another_text(books, first, second, same):
    twice = [from_supplier(date(2025, 3, 4), first, 4_100, 6540, text="Invoice from Paper AS"), from_supplier(date(2025, 3, 19), second, 4_100, 6540, text="paper")]
    assert days(books([*RENT, *twice]), "same_bill") == (["2025-03-19"] if same else [])
    # Another supplier may well use the same number and ask for the same amount.
    other = from_supplier(date(2025, 3, 19), second, 4_100, 6540, supplier=8, text="paper")
    assert books([*RENT, twice[0], other]) == {}


def test_the_same_number_with_another_amount_is_the_same_bill(books):
    found = books([*RENT, from_supplier(date(2025, 3, 4), "881", 4_100, 6540), from_supplier(date(2025, 6, 19), "881", 4_010, 6540)])
    assert days(found, "same_bill") == ["2025-06-19"]


def test_a_customer_invoiced_twice_unless_both_are_paid(books):
    two = [invoice(date(2025, 3, 4), "11", 8_000), invoice(date(2025, 3, 20), "12", 8_000)]
    assert days(books([*RENT, *two, came_in(date(2025, 4, 1), "11", 8_000)]), "invoiced_twice") == ["2025-03-20"]
    assert books([*RENT, *two, came_in(date(2025, 4, 1), "11", 8_000), came_in(date(2025, 4, 9), "12", 8_000)]) == {}
    assert books([*RENT, *(invoice(date(2025, m, 4), str(m), 8_000) for m in range(1, 13))]) == {}
    assert books([*RENT, two[0], invoice(date(2025, 3, 20), "12", 8_000, customer=4)]) == {}


def test_a_voucher_entered_twice_in_a_month(books):
    def depreciation(day):
        return day, "Depreciation", [(7000, 3_600), (1200, -3_600)]
    each_month = [depreciation(date(2025, m, 28)) for m in range(1, 13)]
    assert books([*RENT, *each_month]) == {}
    assert days(books([*RENT, *each_month, depreciation(date(2025, 8, 30))]), "same_voucher") == ["2025-08-30"]
    assert books([*RENT, depreciation(date(2025, 8, 31)), depreciation(date(2025, 9, 30))]) == {}
    # Money moved between two accounts is no cost and no sale.
    assert books([*RENT, *[(date(2025, 3, 3), "Moved", [(1920, -5_000), (1950, 5_000)])] * 2]) == {}


def test_the_same_cost_from_the_card_and_from_an_expense_claim(books):
    card = (date(2025, 3, 4), "Hotel", [(7140, 2_580), (2700, 300), (1920, -2_880)])
    claim = (date(2025, 3, 20), "Claim", [(7140, 2_580), (7140, 410), (2700, 300), (2960, -3_290)])
    reversed_ = (date(2025, 3, 25), "Back", [(2960, 3_290), (7140, -2_990), (2700, -300)])
    assert days(books([*RENT, card, claim]), "cost_twice") == ["2025-03-20"]
    assert days(books([*RENT, card, claim, reversed_]), "cost_twice") == []
    bought = (date(2025, 3, 20), "Paid", [(6540, 23_750), (1920, -23_750)])
    assert days(books([*RENT, from_supplier(date(2025, 3, 4), "5", 23_750, 6540), bought]), "cost_twice") == ["2025-03-20"]


def test_paid_more_than_the_bill(books):
    one = from_supplier(date(2025, 3, 4), "5", 4_000, 6540)
    half, whole = paid(date(2025, 3, 10), "5", 2_000), paid(date(2025, 3, 20), "5", 4_000)
    assert books([*RENT, one, half, half]) == {}
    assert books([*RENT, one, whole, paid(date(2025, 3, 24), "5", 4_000)])["paid_too_much"] == [("2025-03-24", "Payment", 4000.0)]
    # It came back. And a bill from before these books is not known, so neither is what was too much.
    assert books([*RENT, one, whole, whole, paid(date(2025, 4, 2), "5", -4_000)]) == {}
    assert books([*RENT, whole]) == {}


def test_a_bill_paid_with_another_amount(books):
    slip = [from_supplier(date(2025, 3, 4), "5", 7_268, 6540), paid(date(2025, 3, 10), "5", 6_480)]
    assert books([*RENT, *slip])["paid_otherwise"] == [("2025-03-10", "Payment", 788.0)]
    # The rest may come later, and in the last weeks it is not late.
    assert books([*RENT, *slip, paid(date(2025, 8, 1), "5", 788)]) == {}
    assert books([*RENT[:4], *slip]) == {}


def test_a_payment_that_is_what_another_customer_owes(books):
    two = [invoice(date(2025, 5, 4), "11", 8_000), invoice(date(2025, 5, 6), "12", 9_050, customer=4), invoice(date(2025, 5, 30), "13", 9_900)]
    assert days(books([*RENT, *two, came_in(date(2025, 6, 1), None, 9_050)]), "wrong_customer") == ["2025-06-01"]
    assert "wrong_customer" not in books([*RENT, *two, came_in(date(2025, 6, 1), None, 9_050), came_in(date(2025, 6, 9), "12", 9_050, customer=4)])


def test_a_customer_who_was_not_invoiced_one_month(books):
    each = [invoice(date(2025, m, 1), str(m), 4_000 + m) for m in range(1, 13) if m != 9]
    assert books([*RENT, *each])["not_invoiced"] == [("2025-09-01", "Invoice 8", 4008.0)]
    # One who does not come back has left.
    assert books([*RENT, *each[:8]]) == {}


def test_a_customer_with_money_to_his_credit(books):
    one, other = invoice(date(2025, 5, 4), "11", 8_000), invoice(date(2025, 6, 4), "12", 9_000, customer=4)
    wrong = came_in(date(2025, 6, 20), None, 9_000)
    assert books([*RENT, one, other, came_in(date(2025, 5, 20), "11", 8_000), wrong])["customer_credit"] == [("2025-06-20", "From customer", 9000.0)]
    # Invoiced afterwards, it was only early. Without any invoice before it, the invoice may be older than the books.
    assert books([*RENT, one, came_in(date(2025, 5, 20), "11", 8_000), wrong, invoice(date(2025, 7, 1), "13", 9_000)]) == {}
    assert books([*RENT, wrong]) == {}


def test_sales_through_a_till_are_no_mistake(books):
    def takings(d):
        return date(2025, 3, 1) + timedelta(d), "Till", [(1900, 1_000 + d), (3000, -1_000 - d)]
    assert books([*RENT, *(takings(d) for d in range(40))]) == {}
    deposit = (date(2025, 4, 2), "Deposit", [(1920, 9_000), (3000, -9_000)])
    assert days(books([*RENT, *(takings(d) for d in range(40)), deposit]), "payment_as_sale") == ["2025-04-02"]


def test_vat_that_is_not_as_usual(books):
    food = [from_supplier(date(2025, m, 3), str(m), 1_000 + m, 6540, vat={6540: 0.15}) for m in range(1, 13)]
    much, none = (from_supplier(date(2025, 7, 9), "90", 1_500, 6540, supplier=8, vat=v) for v in ({6540: 0.25}, {}))
    assert books([*RENT, *food]) == {}
    assert days(books([*RENT, *food, much]), "unusual_vat") == ["2025-07-09"]
    # A new supplier who is too small to charge VAT is ordinary. The usual one without it is not.
    assert books([*RENT, *food, none]) == {}
    assert days(books([*RENT, *food, from_supplier(date(2025, 7, 9), "90", 1_010, 6540)]), "unusual_vat") == ["2025-07-09"]
    sales, abroad = [invoice(date(2025, m, 3), str(m), 1_000 + m) for m in (2, 3, 5)], invoice(date(2025, 7, 9), "90", 6_000, customer=9, vat=None)
    assert books([*RENT, *sales, abroad]) == {}
    assert days(books([*RENT, *sales, invoice(date(2025, 7, 9), "90", 6_000, vat=None)]), "unusual_vat") == ["2025-07-09"]


def test_the_opening_balance_is_no_bill(books):
    opening = (date(2025, 1, 1), "Opening", [(1200, 9_000), (1920, 90_000), (2400, -12_000), (2050, -87_000)], {"supplier": 7})
    assert books([opening, *(from_supplier(date(2025, m, 1), str(m), 12_000) for m in range(1, 13))]) == {}


def test_the_account_and_the_amount_a_supplier_usually_has(books):
    power = [from_supplier(date(2025, m, 3), str(m), 3_000 + 100 * m) for m in range(1, 13) if m != 9]
    assert books([*power, from_supplier(date(2025, 9, 3), "9", 3_900)]) == {}
    assert days(books([*power, from_supplier(date(2025, 9, 3), "9", 3_900, 6540)]), "unusual_account") == ["2025-09-03"]
    assert days(books([*power, from_supplier(date(2025, 9, 3), "9", 39_000)]), "unusual_bill") == ["2025-09-03"]


def test_a_price_that_changes_is_not_a_slip(books):
    rent = {m: 12_000 for m in range(1, 13)}

    def found(**other):
        return days(books([from_supplier(date(2025, m, 3), str(m), other.get(f"m{m}", a)) for m, a in rent.items()]), "unusual_bill")
    assert found() == [] and found(m9=12_900) == ["2025-09-03"]
    assert found(m9=12_900, m10=12_900, m11=12_900, m12=12_900) == []


def test_a_bill_that_did_not_come_on_an_account_others_use_too(books):
    store = [from_supplier(date(2025, m, 5), f"s{m}", 2_000, supplier=8) for m in range(1, 13)]
    rent = [from_supplier(date(2025, m, 3), str(m), 30_000, text=f"Rent {m}") for m in range(1, 13) if m != 9]
    assert books([*store, *rent])["bill_missing"] == [("2025-09-01", "Rent 8", 30000.0)]
    assert "bill_missing" not in books([*store, *rent, from_supplier(date(2025, 9, 3), "x", 29_000, supplier=9)])


def test_what_is_written_off_and_what_is_a_cost(books):
    assert days(books([*RENT, from_supplier(date(2025, 3, 3), "1", 45_000, 6540)]), "asset_or_cost") == ["2025-03-03"]
    assert days(books([*RENT, from_supplier(date(2025, 3, 3), "1", 9_000, 1200)]), "asset_or_cost") == ["2025-03-03"]
    assert books([*RENT, from_supplier(date(2025, 3, 3), "1", 9_000, 6540), from_supplier(date(2025, 3, 4), "2", 90_000, 1200)]) == {}


def test_a_date_long_before_those_entered_around_it(books):
    wrong = bill(date(2025, 2, 3), "Plumber", 5_000, 6540)
    assert days(books([*RENT, wrong]), "unusual_date") == ["2025-02-03"]
    assert books([*RENT[:3], wrong, *RENT[3:]]) == {}


def test_money_set_aside_and_forgotten(books):
    aside = (date(2025, 3, 31), "Audit", [(7000, 9_000), (2960, -9_000)])
    used = (date(2025, 5, 5), "Audit", [(7000, -9_000), (2960, 9_000)])
    assert books([*RENT, aside])["left_standing"] == [("2025-03-31", "2960 Set aside", 9000.0)]
    assert books([*RENT, aside, used]) == {}


def test_costs_that_vary_and_months_to_come_are_not_missing(books):
    travel = [bill(date(2025, m, 9), "Trip", a, 7140) for m, a in enumerate((900, 7_000, 2_500, 9_000, 1_200, 4_000), 1)]
    assert books([*RENT, *travel]) == {}
    # Spread over months that have not come.
    ahead = [(date(date.today().year + 1, m, 1), "Insurance", [(7000, 700), (1700, -700)]) for m in range(1, 13)]
    assert books([*RENT, *ahead]) == {}


def test_a_month_that_is_empty_every_year_is_not_missing(books):
    def wages(year):
        return [bill(date(year, m, 20), "Wages", 90_000, 5000) for m in range(1, 13) if m != 6]
    assert days(books([*wages(2024), *wages(2025)]), "cost_missing") == ["2024-06-01"]


def test_one_voucher_that_makes_two_accounts_high_is_one_case(books):
    found = books([*RENT, (date(2025, 8, 5), "Import", [(6540, 90_000), (7000, 70_000), (1920, -160_000)])])
    assert len(found["far_above_normal"]) == 2 and cases(books) == [("far_above_normal", 2, 90_000)]
