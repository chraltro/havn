"""An answer whose lines add up on the way down: the sums between them, and the list of accounts behind each line."""

from __future__ import annotations

import io
import zipfile
from decimal import Decimal

import duckdb
import pytest

from havn.engine.wizard import library
from havn.engine.wizard.meetings import report_file
from havn.engine.wizard.numbers import statement
from havn.files import SumAbove, write_xlsx

LINES = "transform/silver/result_lines.sql"


@pytest.fixture
def plan() -> dict:
    return library.plan_of(library.playbook("income_statement"))


def got(*rows, **more) -> dict:
    return {"columns": ["account_line", "result", "result_year_before"], "rows": [[r, 1, 1] for r in rows], "truncated": False, **more}


def names(plan, *rows, **more) -> list[tuple[int, str]]:
    return [(s["after"], s["name"]) for s in statement.stops(plan["answer"], got(*rows, **more), "nb")]


def test_a_sum_that_says_nothing_new_is_not_said(plan):
    assert names(plan, "1 Salgsinntekt", "3 Varekostnad", "4 Lønnskostnad", "6 Annen driftskostnad") == [(2, "Bruttofortjeneste"), (4, "Driftsresultat")]
    assert names(plan, "1 Salgsinntekt", "2 Annen driftsinntekt", "4 Lønnskostnad", "99 Ikke plassert") == [
        (2, "Sum driftsinntekter"), (3, "Driftsresultat"), (4, "Resultat med det som ikke er plassert")]
    assert names(plan, "1 Salgsinntekt") == []


def test_no_sums_between_rows_that_are_not_all_there_or_in_another_order(plan):
    rows = ("1 Salgsinntekt", "2 Annen driftsinntekt", "4 Lønnskostnad")
    assert names(plan, *rows) and not names(plan, *reversed(rows)) and not names(plan, *rows, truncated=True)
    assert not names(plan, *rows, None) and statement.stops({**plan["answer"], "statement": None}, got(*rows), "nb") == []


def test_an_account_is_on_the_narrowest_line_that_holds_it(plan):
    held = statement.ranges(plan)
    assert [statement.line_of(n, held) for n in (3000, 6000, 6100, 60001, 9100, 1920)] == [
        "1 Salgsinntekt", "5 Av- og nedskrivninger", "6 Annen driftskostnad", "5 Av- og nedskrivninger", None, "0 Ikke med i resultatet"]
    assert statement.unplaced(plan, [3000, 9110, 8700, 1920, 9100]) == [8700, 9100, 9110]
    assert statement.lines(held)[0] == "1 Salgsinntekt" and statement.lines(held)[-1] == "0 Ikke med i resultatet"


def test_a_placed_account_is_in_the_list_and_what_is_left_out_is_left_out_of_the_checks(plan):
    now = statement.place(plan, {(9150, 9150): "6 Annen driftskostnad", (9200, 9200): "3 Varekostnad"})
    now = statement.place(now, {(9100, 9199): "0 Ikke med i resultatet"})
    assert statement.unplaced(now, [9100, 9150, 9200]) == []
    conn = duckdb.connect()
    conn.execute("CREATE SCHEMA bronze; CREATE TABLE bronze.acc_ledger_posting AS SELECT * FROM (VALUES "
                 "(1920, 7), (3000, -1000), (9100, 50), (9150, 30), (91501, 5), (9200, 20)) t(account_number, amount)")
    control = next(c for c in now["controls"] if c["id"] == "ledger_result")
    held = statement.ranges(now)
    ours = -sum(amount for n, amount in conn.execute("FROM bronze.acc_ledger_posting").fetchall()
                if not str(statement.line_of(n, held)).startswith(statement.LEFT_OUT))
    assert conn.execute(control["sql"]).fetchone() == (ours,) == (945,)
    # Placed again, the account has moved and is there once.
    again = statement.place(now, {(9200, 9200): "4 Lønnskostnad"})
    assert [r for r in statement.ranges(again) if r[0] == 9200] == [(9200, 9200, "4 Lønnskostnad")]
    assert again["controls"] == now["controls"]
    with pytest.raises(ValueError):
        statement.place(plan, {(9100, 9100): "7' OR 1=1"})


def test_many_accounts_are_asked_about_by_the_hundred():
    from havn.engine.wizard.flows.question.accounts import _together

    assert list(_together([9100, 9110])) == [(9100, 9100), (9110, 9110)]
    assert _together([*range(9100, 9110), 9500, 91000, 91001]) == {
        (9100, 9199): [*range(9100, 9110)], (9500, 9500): [9500], (91000, 91999): [91000, 91001]}


def test_the_list_of_the_company_is_kept_and_a_model_that_only_has_its_name_is_left_alone(plan, tmp_path):
    assert statement.as_here(tmp_path, plan) == plan
    placed = statement.place(plan, {(9100, 9100): "3 Varekostnad"})
    there = tmp_path / LINES
    there.parent.mkdir(parents=True)
    there.write_text(next(f["content"] for f in placed["files"] if f["path"] == LINES), encoding="utf-8")
    assert statement.line_of(9100, statement.ranges(statement.as_here(tmp_path, plan))) == "3 Varekostnad"
    rewritten = "SELECT first_account, last_account, account_line FROM landing.our_lines"
    there.write_text(rewritten, encoding="utf-8")
    assert rewritten in [f["content"] for f in statement.as_here(tmp_path, plan)["files"]]
    with pytest.raises(statement.NotAList):
        statement.ranges(statement.as_here(tmp_path, plan))
    there.write_text("SELECT 1 AS something_else", encoding="utf-8")
    assert statement.as_here(tmp_path, plan) == plan


def test_excel_adds_up_the_lines_and_not_the_sums_between_them():
    table = {"columns": [{"name": "line", "type": "VARCHAR"}, {"name": "result", "type": "DOUBLE", "adds": True}],
             "rows": [["Salg", 100], ["Annet", 10], ["Varer", -40], ["Lønn", -30]], "row_count": 4, "truncated": False,
             "stops": [{"after": 2, "name": "Sum inntekter"}, {"after": 3, "name": "Brutto"}, {"after": 4, "name": "Resultat"}]}
    head, *rows = report_file._table(table, None, "nb")
    assert [r[0] for r in rows] == ["Salg", "Annet", "Sum inntekter", "Varer", "Brutto", "Lønn", "Resultat"]
    assert [r[1].value for r in rows if isinstance(r[1], SumAbove)] == [Decimal(110), Decimal(70), Decimal(40)]
    out = io.BytesIO()
    write_xlsx(out, {"A": (head, rows)}, filters=True)
    sheet = zipfile.ZipFile(out).read("xl/worksheets/sheet1.xml").decode()
    for formula in ("SUM(B2:B3)", "SUM(B2:B3,B5:B5)", "SUM(B2:B3,B5:B5,B7:B7)"):
        assert f"<f>{formula}</f>" in sheet
    assert "autoFilter" not in sheet, "sorting would tear the lines from their sums"
