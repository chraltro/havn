"""What havn makes has no year in it that nobody asked for, so that it is right next year too."""

from __future__ import annotations

import copy
from datetime import date

import pytest
import yaml

from havn.engine.wizard.numbers import compare
from havn.engine.wizard.plans import fixed_dates
from havn.engine.wizard.saved import answers
from tests.test_wizard_new_question import ROUTE_BUILD, Scripted, ask_typed, built_plan, connect_sample
from tests.test_wizard_new_source import client_for, project, provider  # noqa: F401 - fixtures
from tests.wizard_plans import WHY_OCTOBER

TODAY = date(2026, 12, 28)
NEWEST = "(SELECT year(MAX(invoice_date)) FROM bronze.acc_invoice)"
MOVING = {"silver.wz_invoices": f"SELECT * FROM bronze.acc_invoice WHERE year(invoice_date) = {NEWEST}"}


@pytest.mark.parametrize("said,named", [
    ("hvor mye solgte vi for i går", False), ("What are the total costs this year", False), ("de 20 største kundene", False),
    ("Øker fraværet? Vis andel vakter per måned", False), ("overtid over 7.5 timer", False),
    ("Hva var resultatet i oktober 2026?", True), ("salg i desember", True), ("Q3 mot Q2", True), ("uke 47", True),
    ("skyldig per 31.10.2026", True), ("kostnader 2025", True), ("why did the margin fall in Oct", True), ("salg i jula", False),
])
def test_whether_a_question_names_a_time(said, named):
    assert fixed_dates.names_a_time(said) is named


@pytest.mark.parametrize("sql,years", [
    ("SELECT 1 FROM a.b WHERE d >= DATE '2026-01-01' AND d < '2027-01-01'", {2026, 2027}),
    ("SELECT 1 FROM a.b WHERE year(d) = 2026", {2026}),
    ("SELECT 1 FROM a.b WHERE EXTRACT(year FROM d) IN (2025, 2026)", {2025, 2026}),
    ("SELECT 1 FROM a.b WHERE d >= make_date(2026, 1, 1)", {2026}),
    ("SELECT 1 FROM a.b WHERE amount > 2026 AND account_number = 2000 AND d = $period", set()),
])
def test_the_years_written_into_sql(sql, years):
    assert fixed_dates.years_in(sql) == years


def parts(model: str, control: str) -> dict:
    return {"files": [{"path": "transform/gold/wz_x.sql", "content": f"@config schema=gold\n\n{model}"}],
            "controls": [{"id": "all", "sql": control}], "drill": {}}


def test_a_control_with_a_year_beside_a_model_that_follows_the_newest_is_out_of_step():
    model = f"SELECT SUM(amount) AS n FROM silver.wz WHERE year(d) = {NEWEST}"
    fixed = "SELECT SUM(amount) AS value FROM bronze.acc_invoice WHERE invoice_date >= DATE '2026-01-01'"
    [said] = fixed_dates.out_of_step(parts(model, fixed), {})
    assert "control all has 2026 written in" in said and "gold.wz_x follows the newest" in said
    # The same expression on both sides, and the same year on both sides, stay together.
    assert not fixed_dates.out_of_step(parts(model, f"SELECT SUM(amount) AS value FROM bronze.acc_invoice WHERE year(invoice_date) = {NEWEST}"), {})
    assert not fixed_dates.out_of_step(parts("SELECT SUM(amount) AS n FROM silver.wz WHERE year(d) = 2026", fixed), {})


def test_a_year_kept_in_a_table_that_moves_on_is_out_of_step():
    plan = parts("SELECT SUM(amount) AS n FROM silver.wz_invoices WHERE year(invoice_date) = 2026",
                 "SELECT SUM(amount) AS value FROM bronze.acc_invoice WHERE year(invoice_date) = 2026")
    assert "keeps only the newest period" in fixed_dates.out_of_step(plan, MOVING)[0]
    assert not fixed_dates.out_of_step(plan, {"silver.wz_invoices": "SELECT * FROM bronze.acc_invoice"})


def test_a_year_the_question_does_not_name_is_put_right():
    plan = parts("SELECT SUM(amount) AS n FROM silver.wz WHERE year(d) = 2026",
                 "SELECT SUM(amount) AS value FROM bronze.acc_invoice WHERE year(invoice_date) = 2026")
    plan["answer"] = {"period": "2026-12-27"}
    found = fixed_dates.problems(plan, {}, ["costs this year"], TODAY)
    assert len(found) == 3 and "answer.period" in found[2]
    assert not fixed_dates.problems(plan, {}, ["costs in 2026"], TODAY)


@pytest.mark.parametrize("sql, older_gone", [
    ("SELECT * FROM s WHERE year(d) = (SELECT year(MAX(d)) FROM s)", True),
    ("SELECT * FROM s WHERE account > 3000 AND YEAR(d) = (SELECT MAX(YEAR(d)) FROM s) - 1", True),
    ("WITH l AS (SELECT MAX(d) AS last FROM s) SELECT s.* FROM s JOIN l ON date_trunc('month', s.d) = date_trunc('month', l.last)", True),
    ("SELECT * FROM s WHERE d > (SELECT MAX(d) FROM s) - INTERVAL 12 MONTH", True),
    # Up to the newest day, one day of its own, long ago, and the summer: nothing that a dashboard would miss.
    ("SELECT * FROM s WHERE d <= (SELECT MAX(d) FROM s)", False),
    ("SELECT * FROM s WHERE d = (SELECT MAX(d) FROM s)", False),
    ("SELECT * FROM s WHERE d < (SELECT MAX(d) FROM s) - INTERVAL 12 MONTH", False),
    ("WITH y AS (SELECT year(MAX(d)) AS yr FROM s) SELECT * FROM s, y WHERE year(d) = y.yr AND month(d) BETWEEN 6 AND 8", False),
    ("SELECT SUM(CASE WHEN year(d) = (SELECT year(MAX(d)) FROM s) THEN a END) AS now, SUM(a) AS whole FROM s", False),
])
def test_whether_a_table_throws_away_the_older_rows(sql, older_gone):
    assert fixed_dates.drops_older(sql) is older_gone


def test_a_table_of_this_year_only_is_sent_back_whatever_the_question_names():
    cut = "SELECT month(d) AS m, SUM(a) AS a FROM silver.s WHERE year(d) = (SELECT year(MAX(d)) FROM silver.s) GROUP BY 1"
    whole = "SELECT d, SUM(a) AS a FROM silver.s GROUP BY 1"
    said = ["sales per month in 2026"]
    found = [p for p in fixed_dates.problems(parts(cut, "SELECT 1 AS value"), {}, said, date(2026, 12, 29)) if "keeps only the newest" in p]
    assert len(found) == 1 and "answer.window" in found[0]
    # Built on one that somebody made before: half the history was gone in a file nobody had asked about.
    below = {"silver.s": "SELECT * FROM bronze.s WHERE year(d) = (SELECT year(MAX(d)) FROM bronze.s)"}
    found = fixed_dates.problems(parts(whole, "SELECT 1 AS value"), below, said, date(2026, 12, 29))
    assert any("silver.s keeps only the newest" in p for p in found)
    assert not fixed_dates.problems(parts(whole, "SELECT 1 AS value"), {"silver.s": "SELECT * FROM bronze.s"}, said, date(2026, 12, 29))


def test_a_dashboard_is_about_this_year_and_not_the_year_it_was_made():
    raw = {"period": "2026", "tiles": [{"question": "Hva er kostnadene per type i 2026?", "title": None}, {"question": "Salg i 2025"}]}
    named = copy.deepcopy(raw)
    fixed_dates.without_the_year(raw, "vis meg kostnadene", TODAY)
    assert raw["period"] == "this_year"
    assert [t["question"] for t in raw["tiles"]] == ["Hva er kostnadene per type i år?", "Salg i fjor"]
    fixed_dates.without_the_year(before := copy.deepcopy(named), "vis meg kostnadene i 2026", TODAY)
    assert before == named


def save(project, **data) -> None:  # noqa: F811
    path = project / "simple" / "answers" / "x.yml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump({"spec": {"grain": "day"}, "title": {"nb": "Salg per dag"}, **data}), encoding="utf-8")


def test_the_day_of_a_saved_answer_follows_the_data(tmp_path):
    save(tmp_path, goal="hvor mye solgte vi for i går", period="2026-12-27")
    assert "period" not in answers.load_answer(tmp_path, "x")
    assert "period" not in answers.list_answers(tmp_path)[0]
    save(tmp_path, goal="hvor mye solgte vi 27. desember", period="2026-12-27")
    assert answers.load_answer(tmp_path, "x")["period"] == "2026-12-27"


def test_a_change_to_a_saved_answer_keeps_what_its_file_says(tmp_path):
    save(tmp_path, goal="hvorfor falt marginen", period="2026-10-01", comparison=WHY_OCTOBER)
    assert answers.load_answer(tmp_path, "x")["comparison"]["moves"] is True
    answers.update_answer(tmp_path, "x", title={"nb": "Ny"})
    kept = yaml.safe_load((tmp_path / "simple" / "answers" / "x.yml").read_text(encoding="utf-8"))
    assert kept["period"] == "2026-10-01" and kept["comparison"] == WHY_OCTOBER


@pytest.mark.parametrize("today,asked,before", [
    (date(2026, 12, 28), "2026-11-01", "2026-10-01"), (date(2027, 1, 20), "2026-12-01", "2026-11-01")])
def test_a_comparison_nobody_dated_is_of_the_newest_month_that_is_over(today, asked, before):
    answer = {"spec": {"metrics": ["m"], "grain": "month"}, "comparison": {**WHY_OCTOBER, "moves": True}}
    months = [(date(2026, m, 1), 1) for m in (12, 11, 10, 9)]
    if today.year == 2027:
        months.insert(0, (date(2027, 1, 1), 1))

    class M:
        dimensions: list = []

    import havn.engine.ai.spec as spec
    real, spec.compile_spec = spec.compile_spec, lambda *a, **k: ""
    try:
        got = compare.moved_on(answer, {}, lambda sql: months, today)["comparison"]
    finally:
        spec.compile_spec = real
    assert (got["period"], got["compared_with"]) == (asked, before)


def with_control(where: str) -> dict:
    plan = built_plan()
    plan["files"][0]["content"] += f"WHERE year(i.invoice_date) = {NEWEST}\n"
    plan["controls"][0]["sql"] += f" WHERE {where}"
    return plan


@pytest.mark.parametrize("repaired", [True, False])
def test_the_builder_is_asked_to_take_out_a_year_and_a_plan_is_not_lost_over_it(project, provider, repaired):  # noqa: F811
    fixed = with_control("invoice_date >= DATE '1900-01-01' AND invoice_date < DATE '2100-01-01'")
    better = with_control(f"year(invoice_date) = {NEWEST}") if repaired else built_plan(files=[])
    fake = provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[fixed], repair_plan=[better])
    with client_for(project) as c:
        connect_sample(c)
        body = ask_typed(c, "revenue per customer this year")
    [repair] = [x for x in fake.calls if x["purpose"] == "repair_plan"]
    assert {f["check"] for f in repair["payload"]["failures"]} == {"plan_fixed_date"}
    assert body["step"]["state"] == "plan_review", body["step"]


@pytest.mark.parametrize("title,window", [
    ("Resultat oktober 2026", "2026-10"),
    ("Costs in October 2026 against September 2026", "2026-10"),
    ("Kundefordringer 31. oktober 2026", "2026-10-31_2026-10-31"),
    ("Omsetning i 2026 mot 2025", "2026"),
    ("Salg 3. kvartal 2026", "2026-Q3"),
    ("Omsetning januar til november 2026", "2026-01-01_2026-11-30"),
    ("Varer med tap siste \u00e5r", "last12"),
    ("Sales last year", "last_year"),
    ("Revenue per month this year against the same month last year", "this_year"),
    ("Omsetning i år mot i fjor", "this_year"),
    ("Omsetning hittil i \u00e5r", "this_year"),
    ("Salg i g\u00e5r", "2026-12-27_2026-12-27"),
    ("Omsetning per m\u00e5ned", None),
    # Against last year, and not of it: the time is the page's.
    ("Salg per måned mot i fjor", None),
    ("Salg per avdeling sammenlignet med samme måned i fjor", None),
    ("Revenue per month compared with the same period last year", None),
    ("Salg per måned i fjor", "last_year"),
    ("Omsetning siden mars 2026", None),
    ("Utvikling 2024 til 2026", None),
    ("De 20 st\u00f8rste kundene", None),
])
def test_the_period_a_name_gives(title, window):
    assert fixed_dates.window_of(title, date(2026, 12, 28), date(2026, 12, 27)) == window


def test_the_one_time_a_question_names():
    assert fixed_dates.the_time("Hva skyldte kundene per 31.10.2026?") == ("day", date(2026, 10, 31), date(2026, 11, 1))
    assert fixed_dates.the_time("Costs in October 2026") == ("month", date(2026, 10, 1), date(2026, 11, 1))
    assert fixed_dates.the_time("Oktober og november 2026") is None and fixed_dates.the_time("Hva skylder kundene oss?") is None


@pytest.mark.parametrize("said,left", [
    ("Ingen periode var valgt, så tallet gjelder hele perioden med data, fra 31.12.2024 til 27.12.2026.", ""),
    ("Salg er uten mva. «I går» er siste dag med fakturaer, 27. desember 2026.", "Salg er uten mva."),
    ("No period was named, so this covers all orders. Freight before 1 March 2025 is missing.", "Freight before 1 March 2025 is missing."),
    # About the data, and true whatever period is chosen.
    ("Uken regnes fra mandag til siste ordredato, ikke til dagens dato.", "Uken regnes fra mandag til siste ordredato, ikke til dagens dato."),
    ("Kreditnotaer fra 2025 er ikke med.", "Kreditnotaer fra 2025 er ikke med."),
])
def test_a_note_does_not_say_which_period_a_number_was_of_when_it_was_made(said, left):
    from havn.engine.wizard.plans import plan

    assert (plan.caveat({"caveat": {"nb": said}}, "nb") or "") == left
    assert plan.caveat({"caveat": {"nb": said}}, "nb", as_planned=True) == said


@pytest.mark.parametrize("asked, said, left", [
    ("Driftsresultat per måned", "Inntekter minus kostnader. Oktober 2026 vises først, med kostnader ved siden av.", "Inntekter minus kostnader."),
    ("Result per month", "November 2026 is shown first.", "November 2026 is shown first."),
    ("Costs by type", "Costs for the latest year in the ledger (2026).", "Costs for the latest year in the ledger (2026)."),
    ("Salg per måned", "Rader fra januar 2024. Budsjettet gjelder desember 2025 til november 2026.",
     "Rader fra januar 2024. Budsjettet gjelder desember 2025 til november 2026."),
    ("Kostnader i oktober 2026", "Kostnadene i oktober 2026.", "Kostnadene i oktober 2026."),
    ("Result per month", "October 2026 is shown first.", None),
])
def test_what_an_answer_says_of_another_month_is_not_said_over_this_one(asked, said, left):
    assert fixed_dates.without_another_time(said, {"goal": "The result in October 2026", "title": {"en": asked}}, date(2026, 11, 1), date(2026, 12, 1)) == left
    assert fixed_dates.without_another_time(said, {"title": {"en": asked}}, None, None) == said


def test_what_is_left_on_a_bill_today_is_no_control_of_an_earlier_day():
    model = "SELECT SUM(overdue_amount) AS n FROM silver.open_items"
    below = {"silver.open_items": "SELECT * FROM bronze.acc_invoice WHERE invoice_date <= DATE '2026-10-31'"}
    today = "SELECT SUM(amount_outstanding) AS value FROM bronze.acc_invoice WHERE due_date < DATE '2026-10-31'"
    plan = {**parts(model, today), "title": {"nb": "Forfalt per kunde 31. oktober 2026"}}
    assert fixed_dates.of_another_time(plan, below) == {"all"}
    # The books of that day, and a question about what is left today.
    ledger = "SELECT SUM(amount) AS value FROM bronze.acc_ledger_posting WHERE posting_date <= DATE '2026-10-31'"
    assert not fixed_dates.of_another_time({**parts(model, ledger), "title": plan["title"]}, below)
    assert not fixed_dates.of_another_time({**parts(model, today), "title": {"nb": "Hva kundene skylder nå"}}, below)


def test_the_plan_tells_of_a_time_without_a_date():
    assert not fixed_dates.names_a_time("salg i jula")
    plan = {"files": [], "answer": {"spec": {"metrics": ["sales"]}, "period": "2026-12-01"}}
    said = fixed_dates.problems(plan, {}, ["salg i jula"], TODAY)
    assert len(said) == 1 and "answer.period is a fixed date" in said[0]
    assert fixed_dates.problems({**plan, "answer": {**plan["answer"], "fixed_time": True}}, {}, ["salg i jula"], TODAY) == []
    saved = {"goal": "salg i jula", "spec": {"metrics": ["sales"]}, "period": "2026-12-01"}
    assert "period" not in fixed_dates.with_the_data(saved) and fixed_dates.with_the_data({**saved, "fixed_time": True})["period"] == "2026-12-01"


NEWEST_ORDER = "(SELECT MAX(x.order_date) FROM gold.orders AS x)"


@pytest.mark.parametrize("where, picks", [
    (f"o.order_date + INTERVAL 1 YEAR <= {NEWEST_ORDER}", False),
    (f"date_trunc('month', {NEWEST_ORDER}) >= date_trunc('month', o.order_date) + INTERVAL 1 YEAR", False),
    (f"o.order_date = {NEWEST_ORDER}", True),
    (f"o.order_date > {NEWEST_ORDER} - INTERVAL 1 YEAR", True),
    (f"o.order_date <= {NEWEST_ORDER} AND year(o.order_date) = year({NEWEST_ORDER})", True),
    ("o.order_date <= CURRENT_DATE", True),
])
def test_the_year_before_stops_at_the_newest_day_and_picks_no_dates_by_it(where, picks):
    sql = f"SELECT o.order_date, o.amount FROM gold.orders AS o WHERE {where} AND o.customer IS NOT DISTINCT FROM $customer"
    assert fixed_dates.picks_the_newest(sql) is picks
