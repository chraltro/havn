"""The sentence a ready question has for a number, in place of its name and a line with holes in it."""

from __future__ import annotations

import datetime as dt

import duckdb
import pytest
import yaml

from havn.engine.dashboards.chart_rows import full_of_gaps
from havn.engine.semantic import load_metrics
from havn.engine.wizard import library
from havn.engine.wizard.numbers import own_words
from havn.engine.wizard.saved import answers

USER = {"username": "x", "role": "admin"}
READY = library.playbook("bank_balance_per_month")
ANSWER = {"slug": "a", "origin": "playbook:bank_balance_per_month", "models": sorted(READY.models()),
          **{k: v for k, v in READY.plan["answer"].items() if k != "slug"}}


def bank(tmp_path, balances, withheld=0):
    """A company with ``balances`` at the end of each month of 2026, and its metrics."""
    conn = duckdb.connect()
    conn.execute("CREATE SCHEMA bronze; CREATE SCHEMA silver; CREATE SCHEMA gold")
    conn.execute("CREATE TABLE bronze.acc_ledger_posting (posting_id VARCHAR, voucher_number VARCHAR, posting_date DATE, "
                 "account_number INTEGER, amount DECIMAL(18,2), description VARCHAR, is_opening_balance BOOLEAN)")
    before = 0
    for i, now in enumerate(balances):
        conn.execute("INSERT INTO bronze.acc_ledger_posting VALUES (?, 'v', ?, 1920, ?, '', ?)",
                     [str(i), dt.date(2025, i + 1, 9), now - before - (withheld if i == 0 else 0), i == 0])
        before = now
    if withheld:
        conn.execute("INSERT INTO bronze.acc_ledger_posting VALUES ('w', 'v', DATE '2025-01-09', 1950, ?, '', false)", [withheld])
    for f in READY.plan["files"]:
        if f["path"].endswith(".sql"):
            sql = "\n".join(ln for ln in f["content"].split("\n") if not ln.startswith("@"))
            conn.execute(f"CREATE TABLE {f['path'].split('/')[1]}.{f['path'].split('/')[2][:-4]} AS {sql}")
    (tmp_path / "metrics").mkdir()
    (tmp_path / "metrics" / "m.yml").write_text(next(f["content"] for f in READY.plan["files"] if f["path"].startswith("metrics/")))
    return conn, load_metrics(tmp_path)[0]


def head(made, locale="en", user=USER, **more):
    conn, metrics = made
    answer = {**ANSWER, **more}
    table = answers.read_answer(conn, answer, metrics, user, locale)
    return answers.headline(conn, answer, metrics, user, table, locale)


@pytest.mark.parametrize("balances,said", [
    ([900, 880, 860, 840, 820, 700, 600, 500], "this lasts about 8 months."),  # 380 in six months: 63 a month
    ([900, 900, 900, 900, 900, 900, 400, 150], "this lasts about one month."),
    ([900, 900, 900, 900, 900, 900, 400, 50], "this lasts less than a month."),
    ([900, 900, 900, 900, 900, 900, 900, 890], "this lasts more than three years."),
    ([900, 900, 900, 900, 900, 900, 900, 900], "this lasts more than three years."),
    ([500, 520, 500, 500, 500, 500, 600, 700], "The balance is higher than it was six months ago."),
])
def test_how_long_the_money_lasts_is_a_sentence(tmp_path, balances, said):
    got = head(bank(tmp_path, balances))
    assert got["told"]["lines"] == [got["told"]["lines"][0]] and got["told"]["lines"][0].endswith(said)
    assert got["told"]["page"] == "cash" and got["also"] == []


@pytest.mark.parametrize("balances", [[900, 800, 700], [900, 900, 900, 900, 900, 900, 100, -50]])
def test_nothing_is_said_of_a_short_history_or_an_overdrawn_account(tmp_path, balances):
    assert head(bank(tmp_path, balances))["told"] is None


def test_the_number_told_is_not_drawn_too(tmp_path):
    got = head(bank(tmp_path, [900, 880, 860, 840, 820, 700, 600, 500]))
    assert got["picture"] is None and len(got["periods"]) == 8


def test_withheld_tax_in_the_balance_is_said(tmp_path):
    got = head(bank(tmp_path, [90000, 88000, 86000, 84000, 82000, 70000, 60000, 50000], withheld=12000), "nb")
    assert got["told"]["lines"][1] == "12\u00a0000 av dette er skattetrekk fra lønn, som ikke kan brukes til annet.".replace("\u00a0", " ")


def test_a_changed_answer_and_one_with_other_tables_keep_the_number_by_its_name(tmp_path):
    made = bank(tmp_path, [900, 880, 860, 840, 820, 700, 600, 500])
    for more in ({"origin": "model"}, {"models": ["gold.bank_balance_by_month_2"]}):
        got = head(made, **more)
        assert got["told"] is None and [a["metric"] for a in got["also"]] == ["months_left"]


def test_rows_that_cannot_be_read_leave_the_number_by_its_name(tmp_path):
    conn, metrics = made = bank(tmp_path, [900, 880, 860, 840, 820, 700, 600, 500])
    conn.execute("ALTER TABLE gold.bank_balance_by_month DROP COLUMN fall_per_month")
    got = head(made)
    assert got["told"] is None and [a["metric"] for a in got["also"]] == ["months_left"]


def test_every_sentence_of_the_ready_questions_has_both_languages():
    for ready in library.playbooks().values():
        names = {m.lower() for m in ready.plan["answer"]["spec"]["metrics"][1:]}
        for s in ready.sentences:
            assert s.get("metric") is None or s["metric"] in names
            assert all(set(text) == {"nb", "en"} for text in s["texts"].values()), yaml.safe_dump(s)
    assert own_words.told(ANSWER) == {"months_left"}


@pytest.mark.parametrize("values,loose", [
    ([None, None, 21, 16, None, 28, None, None, None, None, 15, 3], True),
    ([None, None, None, 4, 5, 6, 7], False),  # it began late
    ([1, None, None, 2, None, None, 3], False),  # once a quarter
    ([1, 2, 3, None, 5, 6, 7, 8], False),  # one month is missing
    ([None, 4, None], False),
    ([None, None], False),
])
def test_loose_ends_are_told_from_a_late_start_and_a_slower_rhythm(values, loose):
    assert full_of_gaps(values) is loose
