"""The model that comes with Tripletex and lists what looks odd in the books. The books here are made for each test."""

from __future__ import annotations

from datetime import date

import duckdb
import pytest

from havn.engine import judgements
from havn.engine.transform import run_transform
from havn.engine.transform.discovery import discover_all_models
from havn.engine.transform.quality import current_assertion_results
from havn.engine.wizard import library

FILE = next(f for f in library.source("tripletex").pack_files if f["path"].endswith("odd_postings.sql"))
ACCOUNTS = {1920: "Bank", 2400: "Suppliers", 3000: "Sales", 5000: "Wages", 6300: "Rent", 6540: "Equipment"}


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
                     "voucher_year INTEGER, date DATE, account_number INTEGER, amount DECIMAL(18, 2), description VARCHAR)")
        for i, (day, text, lines) in enumerate(vouchers, 1):
            conn.executemany("INSERT INTO landing.tripletex_ledger_posting VALUES (?, ?, ?, ?, ?, ?, ?)",
                             [(1000 + i, i, day.year, day, account, amount, text) for account, amount in lines])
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
    found = books([*rent, bill(date(2025, 10, 10), "Machine", 250_000, 6540), bill(date(2025, 10, 12), "Chair", 900, 5000)])
    assert found == {"far_above_normal": [("2025-08-01", "6300 Rent", 36000.0), ("2025-10-01", "6540 Equipment", 250000.0)]}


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
