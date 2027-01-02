"""The page where two lists are held against each other: which lists there are, and what it says of the difference."""

from __future__ import annotations

import pytest

from tests.test_simple_api import h, serve, world  # noqa: F401 - fixture

BOOKS = "bronze.acc_ledger_posting:1920"
#: The ledger's bank account as a bank would say it, two days later, without the largest payment of November, with a
#: fee nobody has booked, and with money out as a plus.
BANK = (
    "CREATE OR REPLACE TABLE landing.sheet_kontoutskrift AS "
    "WITH b AS (SELECT *, ROW_NUMBER() OVER (ORDER BY amount DESC, posting_id) AS n FROM bronze.acc_ledger_posting "
    "WHERE account_number = 1920 AND posting_date BETWEEN '2026-11-01' AND '2026-11-30' AND NOT is_opening_balance) "
    "SELECT posting_date + 2 AS dato, -amount AS beløp, 'Bank ' || n AS tekst FROM b WHERE n > 1 "
    "UNION ALL SELECT DATE '2026-11-15', 75.50, 'Gebyr'")


@pytest.fixture
def c(world):  # noqa: F811
    from havn.server.deps import get_shared_conn

    with serve(world["project"]) as client:
        get_shared_conn().cursor().execute(BANK)
        yield client


def ask(c, who: dict, status: int = 200, **given) -> dict:
    r = c.get("/api/simple/matching", params={"locale": "en", **given}, headers=who)
    assert r.status_code == status, r.text
    return r.json()


def lines(table: dict) -> list[dict]:
    return [dict(zip([c["name"] for c in table["columns"]], r, strict=True)) for r in table["rows"]]


def test_it_opens_on_the_bank_account_and_says_what_makes_the_difference(c, world):  # noqa: F811
    got = ask(c, h(world, "ed"))
    assert (got["left"], got["right"], got["month"]) == (BOOKS, "landing.sheet_kontoutskrift", "2026-11")
    names = {x["id"]: x["label"] for x in got["lists"]}
    assert names[BOOKS].startswith("The books, account 1920 ") and names[got["right"]] == "Kontoutskrift"
    # A source's own ledger is the books once more.
    assert not [x for x in names if x.startswith("landing.demo_ledger")]
    said = got["result"]
    [missing], [fee] = lines(said["only_left"]), lines(said["only_right"])
    assert fee["text"] == "Gebyr" and fee["amount"] == -75.5 and missing["voucher_number"] and missing["amount"] > 0
    assert said["difference"] == pytest.approx(said["left"] - said["right"])
    assert said["difference"] == pytest.approx(missing["amount"] + 75.5 + said["later"]["sum"])
    assert said["later"]["sum"] == pytest.approx(sum(x["amount"] for x in lines(said["later"])))
    assert said["matched"] > 10 and said["turned"]
    assert all(x["left_day"] <= "2026-11-30" < x["right_day"] for x in lines(said["later"]))


def test_the_lists_can_be_chosen_and_turned_about(c, world):  # noqa: F811
    who = h(world, "ed")
    there = ask(c, who)["result"]
    back = ask(c, who, left="landing.sheet_kontoutskrift", right=BOOKS, month="2026-11")["result"]
    assert back["only_left"]["row_count"] == there["only_right"]["row_count"]
    assert abs(back["difference"]) == pytest.approx(abs(there["difference"]))
    # A list that is not there gives the one the page opens on, and the page says so.
    for other in ("landing.demo_customer", "bronze.acc_ledger_posting:1920' OR 1=1"):
        got = ask(c, who, left=other)
        assert got["gone"] and got["left"] == BOOKS
    ask(c, who, 400, left=BOOKS, right=BOOKS)
    ask(c, who, 400, month="soon")
    # A month without rows in both gives the last that has.
    assert ask(c, who, month="2019-01")["month"] == "2026-11"


def test_with_one_list_there_is_nothing_to_hold_it_against(world):  # noqa: F811
    from havn.server.deps import get_shared_conn

    with serve(world["project"]) as client:
        for sheet in ("sheet_kontoutskrift", "sheet_annet"):
            get_shared_conn().cursor().execute(f"DROP TABLE IF EXISTS landing.{sheet}")
        got = ask(client, h(world, "ed"))
    assert got["left"] == BOOKS and got["result"] is None and got["months"] == []


def test_it_opens_on_the_list_that_has_the_same_amounts(c, world):  # noqa: F811
    from havn.server.deps import get_shared_conn

    get_shared_conn().cursor().execute(
        "CREATE OR REPLACE TABLE landing.sheet_annet AS SELECT DATE '2026-11-02' AS dato, 12.34 AS beløp")
    got = ask(c, h(world, "ed"))
    assert got["right"] == "landing.sheet_kontoutskrift"
    # A list with other money in it is left for the reader to choose.
    get_shared_conn().cursor().execute("DROP TABLE landing.sheet_kontoutskrift")
    alone = ask(c, h(world, "ed"))
    assert alone["left"] == BOOKS and alone["right"] is None and len(alone["lists"]) > 1
    assert got["lists"].index({"id": "landing.sheet_annet", "label": "Annet"}) < len(got["lists"]) - 1


def test_a_statement_that_stops_in_the_month_says_which_day(c, world):  # noqa: F811
    from havn.server.deps import get_shared_conn

    get_shared_conn().cursor().execute("DELETE FROM landing.sheet_kontoutskrift WHERE dato > DATE '2026-11-16'")
    said = ask(c, h(world, "ed"))["result"]
    assert set(said["ends"]) == {"right"} and said["ends"]["right"] <= "2026-11-16"


def test_what_is_hidden_from_somebody_is_not_shown_and_puts_nothing_together(c, world):  # noqa: F811
    r = c.post("/api/masking/policies", headers=h(world, "admin"), json={
        "schema_name": "landing", "table_name": "sheet_kontoutskrift", "column_name": "tekst", "method": "redact",
        "exempted_roles": ["admin"]})
    assert r.status_code == 200, r.text
    hidden = ask(c, h(world, "ed"))["result"]["only_right"]
    assert "Gebyr" not in str(hidden) and hidden["row_count"] == 1
    r = c.post("/api/masking/policies", headers=h(world, "admin"), json={
        "schema_name": "landing", "table_name": "sheet_kontoutskrift", "column_name": "beløp", "method": "redact",
        "exempted_roles": ["admin"]})
    assert r.status_code == 200, r.text
    got = ask(c, h(world, "ed"), right="landing.sheet_kontoutskrift")
    assert got["problem"] == "hidden" and got["result"] is None and len(got["lists"]) > 1


def test_more_rows_than_can_be_compared_leaves_the_choices(c, world, monkeypatch):  # noqa: F811
    from havn.engine.matching import lists

    monkeypatch.setattr(lists, "MOST_ROWS", 3)
    got = ask(c, h(world, "admin"))
    assert got["problem"] == "too_many" and got["month"] == "2026-11" and got["right"] and got["months"]


def test_payouts_less_a_fee_are_said_to_be_the_same_payments(c, world):  # noqa: F811
    from havn.server.deps import get_shared_conn

    get_shared_conn().cursor().execute(
        "CREATE OR REPLACE TABLE landing.sheet_utbetalinger AS SELECT posting_date + 1 AS dato, "
        "ROUND(amount * 0.985, 2) AS beløp FROM bronze.acc_ledger_posting WHERE account_number = 1920 AND amount > 0 "
        "AND posting_date BETWEEN '2026-11-01' AND '2026-11-25' AND NOT is_opening_balance")
    said = ask(c, h(world, "ed"), right="landing.sheet_utbetalinger", month="2026-11")["result"]
    got = lines(said["uneven"])
    assert len(got) >= 3 and not said["turned"]
    for x in got:
        assert x["right_amount"] == pytest.approx(x["left_amount"] * 0.985, abs=0.01)
        assert x["amount"] == pytest.approx(x["left_amount"] - x["right_amount"])
    parts = (said["only_left"]["sum"], -said["only_right"]["sum"], said["later"]["sum"], said["uneven"]["sum"])
    assert said["difference"] == pytest.approx(sum(parts))
