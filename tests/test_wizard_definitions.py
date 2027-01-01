"""One name, several numbers: what keeps them apart, and whether the words still fit the calculation."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import duckdb
import pytest
import yaml

from havn.engine.dashboards.windows import Range
from havn.engine.semantic import MetricDef
from havn.engine.wizard.plans import definitions
from havn.engine.wizard.saved import written_for

ADMIN = {"username": "a", "role": "admin"}
OCTOBER = Range(date(2026, 10, 1), date(2026, 11, 1))
QUERIES = {
    "gold.shop": "SELECT date_trunc('month', o.placed) AS month, SUM(l.line_amount) AS sales FROM bronze.shop_order_line l "
                 "JOIN bronze.shop_order o USING (order_id) GROUP BY 1",
    "gold.books": "SELECT date_trunc('month', posting_date) AS month, SUM(CASE WHEN account_number BETWEEN 3000 AND 3999 THEN -amount ELSE 0 END) AS sales, "
                  "SUM(CASE WHEN account_number BETWEEN 4000 AND 4999 THEN amount ELSE 0 END) AS goods FROM bronze.acc_ledger_posting GROUP BY 1",
    "gold.costs": "SELECT date_trunc('month', posting_date) AS month, CASE WHEN account_number IN (4300, 6100) THEN 'Varekostnad' ELSE 'Annet' END AS kind, "
                  "SUM(amount) AS amount FROM bronze.acc_ledger_posting WHERE account_number BETWEEN 4000 AND 8999 GROUP BY 1, 2",
}
METRICS = {
    "shop_sales": MetricDef(name="shop_sales", model="gold.shop", measure="SUM(sales)", time_dimension="month"),
    "book_sales": MetricDef(name="book_sales", model="gold.books", measure="SUM(sales)", time_dimension="month"),
    "margin": MetricDef(name="margin", model="gold.books", measure="100 * (SUM(sales) - SUM(goods)) / SUM(sales)", time_dimension="month"),
    "costs": MetricDef(name="costs", model="gold.costs", measure="SUM(amount)", time_dimension="month", dimensions=["kind"]),
}


def answer(slug, metric, title, label, model):
    return {"slug": slug, "title": {"nb": title}, "labels": {"nb": {metric: label}}, "models": [model],
            "spec": {"metrics": [metric], "dimensions": [], "grain": "month"}}


SHOP = answer("shop", "shop_sales", "Salg mot budsjett", "Faktisk salg (kr)", "gold.shop")
BOOKS = answer("books", "book_sales", "Resultat oktober 2026", "Salgsinntekter", "gold.books")
MARGIN = answer("margin", "margin", "Margin per måned", "Bruttomargin (%)", "gold.books")
COSTS = answer("costs", "costs", "Kostnader per gruppe", "Beløp", "gold.costs")


@pytest.fixture
def db(tmp_path, monkeypatch):
    conn = duckdb.connect()
    for schema in ("bronze", "gold"):
        conn.execute(f"CREATE SCHEMA {schema}")
    conn.execute("CREATE TABLE bronze.shop_order AS SELECT 1 AS order_id, DATE '2026-10-05' AS placed UNION ALL SELECT 2, DATE '2026-11-05'")
    conn.execute("CREATE TABLE bronze.shop_order_line AS SELECT 1 AS order_id, 700.0 AS line_amount UNION ALL SELECT 2, 50.0")
    conn.execute("CREATE TABLE bronze.acc_ledger_posting AS SELECT * FROM (VALUES (DATE '2026-10-03', 3000, -1000.0), (DATE '2026-10-04', 4300, 600.0), "
                 "(DATE '2026-10-04', 6100, 40.0), (DATE '2026-11-04', 3000, -90.0)) t(posting_date, account_number, amount)")
    for name, sql in QUERIES.items():
        conn.execute(f"CREATE TABLE {name} AS {sql}")
    found = SimpleNamespace(queries=QUERIES, source_of={"bronze.shop_order_line": "shop", "bronze.acc_ledger_posting": "acc"},
                            names={"shop": {"nb": "Nettbutikken"}, "acc": {"nb": "Tripletex"}})
    monkeypatch.setattr("havn.engine.wizard.plans.parts.sources_now", lambda *a, **k: found)
    yield conn
    conn.close()


def elsewhere(db, tmp_path, monkeypatch, own, *saved):
    monkeypatch.setattr("havn.engine.wizard.saved.answers.list_answers", lambda p: [own, *saved])
    return definitions.elsewhere(db, tmp_path, own, METRICS, ADMIN, "nb", OCTOBER)


@pytest.mark.parametrize("label,key", [
    ("Omsetning (kr)", "sales"), ("Salg uten mva", "sales"), ("Revenue this year", "sales"), ("Gross margin (%)", "gross_margin"),
    ("Revenue last year", None), ("Budsjettert salg", None), ("Salg per ordre", None), ("Endring", None), (None, None),
])
def test_which_names_are_the_same(label, key):
    assert definitions.concept(label) == key


def test_two_sales_are_told_apart_with_the_amount_between_them(db, tmp_path, monkeypatch):
    (got,) = elsewhere(db, tmp_path, monkeypatch, SHOP, BOOKS)
    assert (got["name"], got["span"], got["difference"]) == ("Salg", "oktober 2026", 300.0)
    assert [(i["title"], i["value"], i["from"]) for i in got["items"]] == [
        ("Resultat oktober 2026", 1000.0, "Tripletex (hovedboken)"), ("Salg mot budsjett", 700.0, "Nettbutikken (ordrene)")]
    assert "forskjellige steder" in got["why"][0]


def test_the_same_number_twice_is_no_news(db, tmp_path, monkeypatch):
    assert elsewhere(db, tmp_path, monkeypatch, BOOKS, {**BOOKS, "slug": "copy"}) == []


@pytest.fixture
def cities(db, monkeypatch):
    """Sales of everything, of one city in a model, a filter and a measure of its own, and an older count of that city."""
    db.execute("CREATE TABLE bronze.acc_invoice AS SELECT * FROM (VALUES (DATE '2026-10-03', 'Stavanger', 'sent', 100.0), "
               "(DATE '2026-10-04', 'Stavanger', 'paid', 20.0), (DATE '2026-10-05', 'Molde', 'paid', 900.0)) t(day, city, state, amount)")
    made = {"gold.city": "SELECT day, city, amount FROM bronze.acc_invoice",
            "gold.stavanger": "SELECT day, amount FROM gold.city WHERE city = 'Stavanger'",
            "gold.stavanger_paid": "SELECT day, amount FROM bronze.acc_invoice WHERE lower(city) = 'stavanger' AND state = 'paid'"}
    for name, sql in made.items():
        db.execute(f"CREATE TABLE {name} AS {sql}")
        monkeypatch.setitem(QUERIES, name, sql)
        metric = name.replace("gold.", "") + "_sales"
        monkeypatch.setitem(METRICS, metric, MetricDef(name=metric, model=name, measure="SUM(amount)", time_dimension="day", dimensions=["city"]))
    monkeypatch.setitem(METRICS, "in_measure", MetricDef(
        name="in_measure", model="gold.city", measure="SUM(CASE WHEN city = 'Stavanger' THEN amount END)", time_dimension="day"))
    return db


CITY = answer("city", "city_sales", "Omsetning per by", "Omsetning (kr)", "gold.city")
STAVANGER = answer("stavanger", "stavanger_sales", "Omsetning per kunde i Stavanger", "Omsetning (kr)", "gold.stavanger")


def test_sales_in_one_city_are_no_other_number_for_all_the_sales(cities, tmp_path, monkeypatch):
    filtered = {**CITY, "slug": "f", "title": {"nb": "Stavangersalget"},
                "spec": {**CITY["spec"], "filters": [{"dimension": "city", "op": "=", "value": "Stavanger"}]}}
    measured = answer("m", "in_measure", "Omsetning i Stavanger", "Omsetning (kr)", "gold.city")
    for own in (STAVANGER, filtered, measured):
        assert elsewhere(cities, tmp_path, monkeypatch, own, CITY) == []
        assert elsewhere(cities, tmp_path, monkeypatch, CITY, own) == []
    shown = [{"answer": a, "start": OCTOBER.start, "end": OCTOBER.end} for a in (CITY, STAVANGER)]
    assert definitions.in_report(cities, tmp_path, shown, METRICS, ADMIN, "nb") == {}


def test_two_numbers_for_the_one_city_are_told_apart(cities, tmp_path, monkeypatch):
    paid = answer("paid", "stavanger_paid_sales", "Salg i Stavanger", "Omsetning (kr)", "gold.stavanger_paid")
    (got,) = elsewhere(cities, tmp_path, monkeypatch, STAVANGER, CITY, paid)
    assert (got["name"], [i["value"] for i in got["items"]]) == ("Salg (Stavanger)", [120.0, 20.0])
    assert got["why"] == ["«Salg i Stavanger» (Omsetning) regner bare med en del av kilden."]


def test_a_number_that_does_not_say_it_is_of_one_city_is_told_of(cities, tmp_path, monkeypatch):
    (got,) = elsewhere(cities, tmp_path, monkeypatch, {**STAVANGER, "title": {"nb": "Omsetning per kunde"}}, CITY)
    assert (got["name"], got["difference"]) == ("Salg", 900.0)
    assert got["why"] == ["«Omsetning per kunde» regner bare med en del av kilden."]


def test_a_margin_without_the_freight_that_another_answer_counts(db, tmp_path, monkeypatch):
    (got,) = elsewhere(db, tmp_path, monkeypatch, COSTS, MARGIN)
    assert got["name"] == "Varekostnad"
    assert got["why"] == ["«Kostnader per gruppe» regner konto 6100 med i varekostnaden. «Margin per måned» gjør det ikke."]


def test_a_report_says_it_in_the_later_section(db, tmp_path):
    shown = [{"answer": a, "start": OCTOBER.start, "end": OCTOBER.end} for a in (BOOKS, MARGIN, SHOP, COSTS)]
    said = definitions.in_report(db, tmp_path, shown, METRICS, ADMIN, "nb")
    assert said["shop"] == ("Faktisk salg er ikke det samme her som i «Resultat oktober 2026»: her fra Nettbutikken (ordrene), "
                            "der fra Tripletex (hovedboken).")
    assert "konto 6100" in said["costs"] and set(said) == {"shop", "costs"}


def test_an_answer_knows_that_its_model_was_changed(tmp_path):
    from havn.engine.wizard.saved import answers

    path = tmp_path / "transform" / "gold" / "books.sql"
    path.parent.mkdir(parents=True)
    path.write_text(f"@config(materialized='table')\n@description Books\n\n{QUERIES['gold.books']}", encoding="utf-8")
    plan = {"title": {"nb": "Resultat"}, "answer": {"slug": "books", "spec": BOOKS["spec"]}}
    slug = answers.write_answer(tmp_path, plan, origin="built", user="a", session_id="ws_1", change_set_id=None, models=["gold.books"], sources=[])
    saved = answers.load_answer(tmp_path, slug)
    assert written_for.changed(tmp_path, saved) == []
    # Another layout and a comment are not another calculation.
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace(" FROM ", "\n  -- where from\n  FROM "), encoding="utf-8")
    assert written_for.changed(tmp_path, saved) == []
    path.write_text(text.replace("BETWEEN 4000 AND 4999", "IN (4300, 6100)"), encoding="utf-8")
    assert written_for.changed(tmp_path, saved) == ["gold.books"]


def test_an_answer_from_before_the_text_was_stamped_is_told_of_from_now_on(tmp_path):
    from havn.engine.wizard.saved import answers

    path = tmp_path / "transform" / "gold" / "books.sql"
    path.parent.mkdir(parents=True)
    path.write_text(QUERIES["gold.books"], encoding="utf-8")
    plan = {"title": {"nb": "Resultat"}, "answer": {"slug": "books", "spec": BOOKS["spec"]}}
    slug = answers.write_answer(tmp_path, plan, origin="built", user="a", session_id="ws_1", change_set_id=None, models=["gold.books"], sources=[])
    file = next((tmp_path / "simple" / "answers").glob("books.yml"))
    before = yaml.safe_load(file.read_text(encoding="utf-8"))
    del before["written_for"]
    file.write_text(yaml.safe_dump(before), encoding="utf-8")
    saved = answers.load_answer(tmp_path, slug)
    assert "written_for" not in saved and written_for.changed(tmp_path, saved) == []
    written_for.remember(tmp_path)
    path.write_text(QUERIES["gold.books"].replace("BETWEEN 4000 AND 4999", "IN (4300, 6100)"), encoding="utf-8")
    assert written_for.changed(tmp_path, saved) == ["gold.books"]
    # The next start of the server does not take the change for how it was.
    written_for.remember(tmp_path)
    assert written_for.changed(tmp_path, saved) == ["gold.books"]


@pytest.mark.parametrize("text, sql, newest, year", [
    ("This year is the latest year with postings, which is 2026.", "SELECT max(posting_date) AS d FROM bronze.x", date(2027, 1, 1), 2027),
    ("This year is the latest year with postings, which is 2026.", "SELECT max(posting_date) AS d FROM bronze.x", date(2026, 12, 1), None),
    ("People employed in 2026.", "SELECT * FROM bronze.x WHERE d >= DATE '2026-01-01'", date(2027, 1, 1), None),
    ("The figures begin in January 2025.", "SELECT * FROM bronze.x", date(2027, 1, 1), None),
    ("Account 20260 counts.", "SELECT * FROM bronze.x", date(2027, 1, 1), None),
    ("Which is 2026.", "SELECT * FROM bronze.x", None, None),
])
def test_a_year_in_the_text_grows_old_when_the_data_goes_into_the_next(tmp_path, text, sql, newest, year):
    path = tmp_path / "transform" / "gold" / "books.sql"
    path.parent.mkdir(parents=True)
    path.write_text(sql, encoding="utf-8")
    saved = {**BOOKS, "created_at": "2026-12-28T12:44:50+00:00"}
    assert written_for.aged(tmp_path, saved, ["Costs", [text]], newest) == year


def test_a_changed_measure_is_told_as_that_and_not_as_an_error(tmp_path):
    from havn.engine.wizard.saved import answers

    (tmp_path / "metrics").mkdir()
    path = tmp_path / "metrics" / "m.yml"
    text = "metrics:\n  - {name: margin, model: gold.books, measure: 100.0 * SUM(profit) / SUM(revenue)}\n"
    path.write_text(text, encoding="utf-8")
    plan = {"title": {"nb": "Margin"}, "answer": {"slug": "margin", "spec": {"metrics": ["margin"], "grain": "month"}}}
    slug = answers.write_answer(tmp_path, plan, origin="built", user="a", session_id="ws_1", change_set_id=None, models=[], sources=[])
    saved = answers.load_answer(tmp_path, slug)
    conn = duckdb.connect()
    checks = [{"id": "answer_runs", "label": "Runs", "status": "pass"}, {"id": "drill_sums_match", "label": "Sums", "status": "fail", "detail": "40 and 41"}]

    def told():
        return [(c["id"], c["status"]) for c in answers.shown_checks(conn, tmp_path, checks, saved, ADMIN, "nb")]

    assert written_for.changed(tmp_path, saved) == [] and told()[-1] == ("drill_sums_match", "fail")
    path.write_text(text.replace("SUM(profit)", "SUM(profit - freight)"), encoding="utf-8")
    assert written_for.changed(tmp_path, saved) == ["metric:margin"]
    assert told() == [("calculation_changed", "warn"), ("answer_runs", "pass"), ("drill_sums_match", "warn")]


def test_an_answer_made_with_a_dashboard_knows_what_its_words_were_written_for(tmp_path):
    """Several answers of one session, from before each kept it itself: only its change set has the files as they were."""
    from havn.engine.changesets import apply_change_set, create_change_set
    from havn.engine.wizard.saved import answers

    model, sql = "transform/silver/books.sql", "SELECT month, SUM(amount) AS cost FROM bronze.ledger WHERE account BETWEEN 4000 AND 4999 GROUP BY 1\n"
    cs = create_change_set(tmp_path, [{"path": model, "content": sql}], source="wizard", title="Margin", session="ws_1")
    apply_change_set(tmp_path, cs.id, user="a", force=True)
    plan = {"title": {"nb": "Margin"}, "answer": {"slug": "margin", "spec": {"metrics": ["margin"], "grain": "month"}}}
    slug = answers.write_answer(tmp_path, plan, origin="built", user="a", session_id="ws_1", change_set_id=cs.id, models=["silver.books"], sources=[])
    saved = {k: v for k, v in answers.load_answer(tmp_path, slug).items() if k != "written_for"}
    assert written_for.changed(tmp_path, saved) == []
    (tmp_path / model).write_text(sql.replace("BETWEEN 4000 AND 4999", "BETWEEN 4000 AND 4999 OR account = 6100"), encoding="utf-8")
    assert written_for.changed(tmp_path, saved) == ["silver.books"]
    assert written_for.changed(tmp_path, {**saved, "change_set_id": "../x"}) == written_for.changed(tmp_path, {**saved, "change_set_id": None}) == []


def test_a_table_is_told_by_the_answers_that_show_it(tmp_path):
    from havn.engine.wizard.saved import answers

    (tmp_path / "metrics").mkdir()
    (tmp_path / "metrics" / "m.yml").write_text("metrics:\n  - {name: margin, model: gold.Books, measure: SUM(profit)}\n", encoding="utf-8")
    for title in ("Margin per måned", "Margin i oktober"):
        plan = {"title": {"nb": title, "en": "Margin"}, "answer": {"slug": "margin", "spec": {"metrics": ["margin"], "grain": "month"}}}
        answers.write_answer(tmp_path, plan, origin="built", user="a", session_id="ws_1", change_set_id=None, models=[], sources=[])
    assert sorted(a["nb"] for a in answers.titles_by_table(tmp_path)["gold.books"]) == ["Margin i oktober", "Margin per måned"]


def test_the_accounts_a_number_counts_now(db, tmp_path):
    assert definitions.counted(db, tmp_path, MARGIN, METRICS, "nb") == "Nå regnes det med konto 3000 og 4300 fra Tripletex (hovedboken)."
