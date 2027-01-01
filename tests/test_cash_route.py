"""The page with the next thirteen weeks: what it says, what a person adds to it, and who sees it."""

from __future__ import annotations

import datetime as dt

import pytest

from tests.test_simple_api import h, serve, world  # noqa: F401 - fixture

URL = "/api/simple/cash"


@pytest.fixture
def c(world):  # noqa: F811
    with serve(world["project"]) as client:
        yield client


def sql(text: str) -> list:
    from havn.server.deps import get_shared_conn

    return get_shared_conn().cursor().execute(text).fetchall()


def ask(c, who: dict, locale: str = "en") -> dict:
    r = c.get(URL, params={"locale": locale}, headers=who)
    assert r.status_code == 200, r.text
    return r.json()


def test_the_weeks_add_up_from_what_the_books_say(c, world):  # noqa: F811
    got = ask(c, h(world, "ed"))
    [(held, last)] = sql("SELECT SUM(amount), MAX(posting_date) FROM bronze.acc_ledger_posting "
                         "WHERE account_number BETWEEN 1900 AND 1949")
    assert got["balance"] == pytest.approx(float(held)) and got["start"] == str(last)
    assert len(got["weeks"]) == 13 and got["problem"] is None
    now = got["balance"]
    for w in got["weeks"]:
        now += w["in"] + w["out"]
        assert w["balance"] == pytest.approx(now)
        assert sum(x["amount"] for x in w["lines"]) == pytest.approx(w["in"] + w["out"])
    assert got["lowest"]["balance"] == min(w["balance"] for w in got["weeks"])
    assert got["weeks"][0]["start"] == str(last + dt.timedelta(1))
    assert all(dt.date.fromisoformat(w["end"]).weekday() == 6 for w in got["weeks"])
    assert [m["weeks"] for m in got["misses"]] == [4, 13]
    invoices = [w["invoices"] for w in got["weeks"] if w["invoices"]["row_count"]]
    assert invoices and [x["name"] for x in invoices[0]["columns"]][0] == "invoice_number"
    words = {x["label"] + x["how"] for w in got["weeks"] for x in w["lines"]}
    assert not [x for x in words if "cash." in x]


def test_a_line_is_added_for_everybody_and_taken_away(c, world):  # noqa: F811
    who = h(world, "ed")
    before = ask(c, who)
    day = dt.date.fromisoformat(before["start"]) + dt.timedelta(10)
    body = {"day": str(day), "amount": -250_000, "text": " Ny varebil "}
    r = c.post(f"{URL}/lines", params={"locale": "nb"}, json=body, headers=who)
    assert r.status_code == 200, r.text
    after = r.json()
    [line] = after["own"]
    assert line["text"] == "Ny varebil" and line["amount"] == -250_000
    n = next(i for i, w in enumerate(after["weeks"]) if w["start"] <= str(day) <= w["end"])
    assert after["weeks"][n - 1]["balance"] == before["weeks"][n - 1]["balance"]
    assert after["weeks"][-1]["balance"] == pytest.approx(before["weeks"][-1]["balance"] - 250_000)
    assert [x for x in after["weeks"][n]["lines"] if x["label"] == "Ny varebil" and x["how"].startswith("Lagt til av ")]
    # How far off the count has been is about the books, and not about what was added.
    assert after["misses"] == before["misses"]
    seen = ask(c, h(world, "vi"))
    assert seen["own"] and not seen["can_change"]
    assert c.delete(f"{URL}/lines/{line['id']}", headers=h(world, "vi")).status_code == 403
    assert c.delete(f"{URL}/lines/{line['id']}", headers=who).json()["own"] == []
    assert c.delete(f"{URL}/lines/{line['id']}", headers=who).status_code == 200


def test_what_cannot_be_added_says_why(c, world):  # noqa: F811
    who = h(world, "ed")
    start = ask(c, who)["start"]
    for body in ({"day": start, "amount": 1, "text": "a"}, {"day": "2099-01-01", "amount": 0.001, "text": "a"},
                 {"day": "2099-01-01", "amount": 5, "text": "  "}):
        r = c.post(f"{URL}/lines", params={"locale": "en"}, json=body, headers=who)
        assert r.status_code == 400 and r.json()["detail"], body
    given = {"day": "2099-01-01", "amount": 5, "text": "x"}
    assert c.post(f"{URL}/lines", json=given, headers=h(world, "vi")).status_code == 403


def test_what_is_hidden_is_not_counted_from(c, world):  # noqa: F811
    def hide(table: str, column: str) -> dict:
        r = c.post("/api/masking/policies", headers=h(world, "admin"), json={
            "schema_name": "bronze", "table_name": table, "column_name": column, "method": "redact",
            "exempted_roles": ["admin"]})
        assert r.status_code == 200, r.text
        return ask(c, h(world, "ed"))

    got = hide("acc_customer", "customer_name")
    invoices = next(w["invoices"] for w in got["weeks"] if w["invoices"]["row_count"])
    assert "customer_name" not in [x["name"] for x in invoices["columns"]]
    assert hide("acc_ledger_posting", "voucher_number")["problem"] == "hidden"
    got = hide("acc_ledger_posting", "amount")
    assert got["problem"] == "hidden" and "weeks" not in got and "balance" not in got
    given = {"day": "2099-01-01", "amount": 5, "text": "x"}
    assert c.post(f"{URL}/lines", json=given, headers=h(world, "ed")).json()["problem"] == "hidden"
    got = ask(c, h(world, "admin"))
    assert got["problem"] is None and got["own"] == []


def test_without_enough_books_it_says_so(c, world):  # noqa: F811
    # The last one, as it takes the books away.
    who = h(world, "admin")
    sql("CREATE TABLE kept_postings AS FROM bronze.acc_ledger_posting")
    made = sql("SELECT table_type FROM information_schema.tables WHERE table_schema = 'bronze' "
               "AND table_name = 'acc_ledger_posting'")[0][0]
    drop = f"DROP {'VIEW' if made == 'VIEW' else 'TABLE'} bronze.acc_ledger_posting"
    sql(drop)
    assert ask(c, who)["problem"] == "no_books"
    sql("CREATE TABLE bronze.acc_ledger_posting AS FROM kept_postings WHERE posting_date >= '2026-11-15'")
    assert ask(c, who)["problem"] == "too_short"
