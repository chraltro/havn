"""One way to divide shared costs between products, held against the books."""

from __future__ import annotations

from types import SimpleNamespace

import duckdb
import pytest

from havn.engine.wizard import rules, splitting

CHART = [{"number": n, "name": a} for n, a in ((3000, "Salgsinntekt"), (4300, "Innkjøp"), (5000, "Lønn"), (5400, "Arbeidsgiveravgift"),
                                               (6100, "Frakt og transport ved salg"), (6300, "Leie lokale"), (6340, "Lys, varme"))]
COLUMNS = {splitting.LEDGER: {"posting_date", "account_number", "amount"}, "bronze.shop_order": {"order_id", "shipping_cost"}}


@pytest.mark.parametrize("question,accounts", [
    ("hva taper vi penger på", "5000-6099, 6101-7999"),
    ("Hva taper vi penger på når lønn og husleie er med?", "5000-5499, 6300-6319"),
    ("Which products lose money after wages?", "5000-5499"),
])
def test_the_question_says_which_costs(question, accounts):
    got = splitting.offer(None, COLUMNS, CHART, question)
    assert got["accounts"] == accounts and "account_number BETWEEN 5000 AND" in got["rate"]


def test_freight_is_a_shared_cost_only_when_no_product_has_carried_it():
    assert splitting.offer(None, {splitting.LEDGER: COLUMNS[splitting.LEDGER]}, CHART, "hva taper vi på")["accounts"] == "5000-7999"
    assert splitting.offer(None, {"bronze.shop_order": {"shipping_cost"}}, CHART, "hva taper vi på") is None, "there are no books"


def a_plan(**split):
    return {"answer": {"drop": {"saves": "left", "carries": "shared", "split": {
        "month": "order_month", "sales": "sales", "costs": None, "accounts": "5000-6099, 6101-7999", "own": None, **split}}}}


def wrong(plan, question="hva taper vi penger på", said=(), groups=()):
    return splitting.problems(plan, splitting.offer(None, COLUMNS, CHART, question), [question, *said], list(groups), CHART)


def test_the_plan_is_held_to_the_costs_of_the_question():
    assert wrong(a_plan()) == []
    assert wrong(a_plan(accounts="5000, 5400, 6300, 6340")) == [], "the same accounts, written another way"
    assert "5000-6099" in wrong(a_plan(accounts="5000-5499"))[0]
    named = "hva taper vi på når lønn og husleie er med"
    assert wrong(a_plan(costs="lønn og husleie", accounts="5000, 5400, 6300"), named) == []
    assert "5000-5499, 6300-6319" in wrong(a_plan(costs="lønn og husleie"), named)[0]
    # What havn has no accounts for, the language model finds.
    more = "hva taper vi på når lønn og strøm er med"
    assert wrong(a_plan(costs="lønn og strøm", accounts="5000, 5400, 6340"), more) == []
    assert "5000-5499" in wrong(a_plan(costs="lønn og strøm", accounts="6340"), more)[0]
    assert "as they are written" in wrong(a_plan(costs="husleie"))[0]
    assert "must say how" in splitting.problems({"answer": {"drop": {"carries": "shared"}}}, {"accounts": "5000"}, [], [], CHART)[0]


def test_a_group_of_the_companys_own_counts_first():
    groups = [{"name": "Lønn", "accounts": "5000"}]
    assert splitting.named("når lønn og husleie er med", groups) == [(5000, 5000), (6300, 6319)]


def test_only_a_person_can_choose_another_way():
    assert "own words" in wrong(a_plan(own="by the number of pieces"))[0]
    assert wrong(a_plan(own="del på antall solgte"), said=["Del på  antall solgte"]) == []


@pytest.fixture
def books():
    db = duckdb.connect()
    db.execute("CREATE SCHEMA bronze; CREATE SCHEMA gold")
    db.execute(f"CREATE TABLE {splitting.LEDGER} (posting_date DATE, account_number INTEGER, amount DECIMAL(18,2))")
    # January: 1000 sold in all and 300 in wages. February: 500 and 100. March has costs and no income.
    db.execute(f"INSERT INTO {splitting.LEDGER} VALUES ('2026-01-05', 3000, -1000), ('2026-01-31', 5000, 300), ('2026-02-05', 3000, -500), "
               "('2026-02-28', 5000, 100), ('2026-03-31', 5000, 50)")
    db.execute("CREATE TABLE gold.p (product VARCHAR, m DATE, sales DECIMAL(18,2), shared DOUBLE)")
    db.execute("INSERT INTO gold.p VALUES ('Drill', '2026-01-01', 400, 120), ('Saw', '2026-01-01', 100, 30), ('Drill', '2026-02-01', 250, 50)")
    return db


def measured(db, **split):
    answer = {"spec": {"dimensions": ["product"]}, "scope": {"nb": "i nettbutikken"},
              "drop": {"carries": "shared", "split": {"month": "m", "sales": "sales", "accounts": "5000-5499", "costs": "lønn", **split}}}
    metric = SimpleNamespace(measure="SUM(shared)", model="gold.p", filters=[])
    return answer, splitting.measure(lambda sql: db.execute(sql).fetchall(), answer, {"shared": metric})


def test_each_part_is_worked_out_again_month_by_month(books):
    answer, got = measured(books)
    assert got == {"off": 0, "rows": 3, "share": 0.5}
    assert splitting.sentence(answer, got["share"], "nb") == "Varene i nettbutikken bærer 50 % av lønn, like stor del som de er av salget."
    assert splitting.sentence(answer, 1.0, "nb") == "Lønn er delt på varene etter hvor mye de selger for."
    # Divided over the whole time, or so that the products carry everything: the sums may look right, the parts are not.
    books.execute("UPDATE gold.p SET shared = sales * 400.0 / 1500")
    assert measured(books)[1]["off"] == 3
    books.execute("UPDATE gold.p SET shared = CASE product WHEN 'Saw' THEN 60 ELSE 170 END")
    assert measured(books)[1]["off"] == 3
    assert measured(books, own="del på antall")[1] is None, "nobody holds a way they chose against another"


def test_a_way_somebody_chose_is_one_of_the_companys_rules(tmp_path):
    def answer(own):
        return {"drop": {"split": {"own": own}}}

    assert splitting.keep(tmp_path, answer("del på antall solgte"), True, "nb")
    assert rules.load(tmp_path)["words"] == [{"word": "Fordeling av felleskostnader", "means": "del på antall solgte"}]
    offered = splitting.offer(tmp_path, COLUMNS, CHART, "hva taper vi på")
    assert (offered["accounts"], offered["own_way"]) == ("5000-6099, 6101-7999", "del på antall solgte")
    said = ["hva taper vi på", "del på antall solgte"]
    assert "own_way" in splitting.problems(a_plan(), offered, said, [], CHART)[0]
    assert splitting.problems(a_plan(own="del på antall solgte"), offered, said, [], CHART) == []
    assert "5000-6099" in splitting.problems(a_plan(own="del på antall solgte", accounts="5000"), offered, said, [], CHART)[0], "which costs, all the same"
    assert splitting.problems(a_plan(), offered, said, [], CHART, usual=True) == [], "back to the usual way, in words"
    assert not splitting.keep(tmp_path, answer("del på antall solgte"), True, "nb"), "it is there already"
    assert not splitting.keep(tmp_path, answer(None), False, "nb"), "nobody asked for the usual way"
    assert splitting.keep(tmp_path, answer(None), True, "nb") and rules.load(tmp_path)["words"] == []


def test_a_part_the_server_has_worked_out_is_not_said_to_be_unchecked(books):
    from havn.engine.semantic import MetricDef
    from havn.engine.wizard.reconcile import reconcile

    def metric(name, measure):
        return MetricDef(name=name, model="gold.p", measure=measure, description="", dimensions=["product"], time_dimension="m", filters=[],
                         source_path="", from_sql="")

    metrics = {n: metric(n, m) for n, m in (("loss", "SUM(shared) - SUM(sales)"), ("left_over", "SUM(sales)"), ("shared", "SUM(shared)"))}
    split = {"month": "m", "sales": "sales", "accounts": "5000-5499", "costs": "lønn", "own": None}
    plan = {"answer": {"spec": {"metrics": ["loss", "left_over", "shared"], "dimensions": ["product"], "order_by": [], "limit": 5000},
                       "drop": {"saves": "left_over", "carries": "shared", "about": None, "split": split}, "labels": {}},
            "drill": {"aggregate": "none"},
            "controls": [{"id": "s", "label": "Salg", "sql": "SELECT 750 AS value", "strict": True, "metric": "loss", "of": "SUM(sales)"}]}

    def checked():
        return {c["id"]: c for c in reconcile(books, plan, metrics, seed="s")}

    got = checked()
    assert [got[c]["status"] for c in ("split", "parts", "metric_shared")] == ["pass"] * 3
    books.execute("UPDATE gold.p SET shared = shared * 2")
    got = checked()
    assert [got[c]["status"] for c in ("split", "parts", "metric_shared")] == ["fail", "warn", "warn"]
