"""An answer's file can be reviewed, and an account number is changed in one place."""

from __future__ import annotations

import yaml

from havn.engine.wizard.saved import answer_file, answers

BOOKS = "FROM bronze.acc_ledger_posting p WHERE p.account_number BETWEEN 3000 AND 4999 AND date_trunc('month', p.posting_date) = $period"
ANSWER = {
    "slug": "margin", "title": {"en": "Margin"},
    "assumptions": {"en": ["Cost of goods is accounts 4000 to 4999, in the data 4300.", "From 2025 to 2026."]},
    "spec": {"metrics": ["margin"], "limit": 5000},
    "drill": {"sql": f"SELECT p.posting_date, p.voucher_number, p.account_number, -p.amount AS profit, "
                     f"CASE WHEN p.account_number BETWEEN 3000 AND 3999 THEN -p.amount ELSE 0 END AS revenue {BOOKS}", "params": ["period"]},
    "controls": [
        {"id": "sales", "sql": "SELECT -SUM(amount) AS value FROM bronze.acc_ledger_posting WHERE account_number BETWEEN 3000 AND 3999 AND year(posting_date) = 2026"},
        {"id": "goods", "sql": "SELECT SUM(amount) AS value FROM bronze.acc_ledger_posting WHERE account_number BETWEEN 4000 AND 4999 AND posting_date "
                               "IN (SELECT max(posting_date) FROM bronze.acc_ledger_posting WHERE account_number BETWEEN 4000 AND 4999)"},
        {"id": "wages", "sql": "SELECT SUM(amount) FROM bronze.acc_ledger_posting WHERE account_number IN (5000, 5400) OR account_number NOT IN (5000, 5400)"},
    ],
    "written_for": {"gold.margin": "abc"}, "session_id": "ws_1", "change_set_id": "c1", "job": "nightly",
}


def _words(data):
    return answer_file._each_text(data, lambda s: "".join(s.split()))


def test_an_account_stands_once_and_is_changed_there():
    text = answer_file.dump(ANSWER)
    assert text.count("4999") == text.count("3000") == text.count("5400") == 1
    raw = yaml.safe_load(text)
    assert raw["accounts"] == {"sales_from": 3000, "sales_to": 3999, "goods_from": 4000, "goods_to": 4999, "wages": [5000, 5400]}
    assert raw["assumptions"]["en"][1] == "From 2025 to 2026."
    back = answer_file.load(text)
    assert _words({k: v for k, v in back.items() if k != "accounts"}) == _words(ANSWER)
    other = answer_file.load(text.replace("goods_to: 4999", "goods_to: 6100").replace("- 5400", "- 5400\n  - 5405"))
    assert "BETWEEN 3000 AND 6100" in other["drill"]["sql"] and "BETWEEN 4000 AND 6100" in other["controls"][1]["sql"]
    assert "IN (5000, 5400, 5405)" in other["controls"][2]["sql"]
    assert other["assumptions"]["en"][0] == "Cost of goods is accounts 4000 to 6100, in the data 4300."
    # The name somebody has seen in the file stays when havn writes it again.
    assert yaml.safe_load(answer_file.dump(other))["accounts"]["goods_to"] == 6100


def test_an_account_that_is_named_once_stays_where_it_is():
    one = {"controls": [{"id": "a", "sql": "SELECT SUM(amount) AS value FROM bronze.acc_ledger_posting WHERE account_number = 1500"}]}
    assert _words(answer_file.load(answer_file.dump(one))) == _words(one) and "accounts" not in answer_file.dump(one)


def test_sql_is_a_block_with_a_line_for_each_clause():
    text = answer_file.dump(ANSWER)
    assert "  sql: |-\n    SELECT\n      p.posting_date,\n      p.voucher_number,\n" in text
    assert answer_file.laid_out(ANSWER["controls"][1]["sql"]) == """SELECT SUM(amount) AS value
FROM bronze.acc_ledger_posting
WHERE account_number BETWEEN 4000 AND 4999
  AND posting_date IN (
    SELECT max(posting_date)
    FROM bronze.acc_ledger_posting
    WHERE account_number BETWEEN 4000 AND 4999
  )"""
    kept = "SELECT a,\n  b -- this\nFROM bronze.t"
    assert answer_file.laid_out(kept) == kept and answer_file.laid_out("SELECT 1 AS value") == "SELECT 1 AS value"


def test_what_only_havn_reads_is_last(tmp_path):
    keys = list(yaml.safe_load(answer_file.dump(ANSWER)))
    assert keys[-3:] == ["written_for", "change_set_id", "session_id"]
    answers.write_file(tmp_path, "margin", ANSWER)
    saved = answers.load_answer(tmp_path, "margin")
    assert saved["session_id"] == "ws_1" and _words(saved["controls"]) == _words(ANSWER["controls"])
