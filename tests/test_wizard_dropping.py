"""What a company loses money on: whether to drop a product, said from the numbers."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
import yaml

from havn.engine.wizard import changes, dropping, openings
from havn.engine.wizard.pricing import Price

ANSWER = {"spec": {"metrics": ["contribution", "shared"], "dimensions": ["product"]},
          "drop": {"saves": "contribution", "carries": "shared", "about": None}}
COLUMNS = ["product", "contribution", "shared"]
SHOP = [["Plugger", 65_000, 48_917.4], ["Drill 18 V", 165_256, 233_880], ["Skruer", 400_000, 90_000]]


LOSS = {"spec": {"metrics": ["loss", "contribution", "shared"], "dimensions": ["product"], "order_by": ["loss desc"]}, "drop": ANSWER["drop"]}
LOSS_COLUMNS = ["product", "loss", "contribution", "shared"]
LOSERS = [["Drill 18 V", 101_482, 312_376, 413_858], ["Batteri 5 Ah", 101_151, 300_000, 401_151], ["Vinkelsliper", 97_327, 329_721, 427_048],
          ["Borsett", 88_614, 232_178, 320_792]]


class Behind:
    """How many were sold, and what each must cost, given."""

    def __init__(self, units, must):
        self.units, self.must = units, must

    def sold(self):
        return self.units

    def prices(self, keys, freight):
        return {k: Price(Decimal(2390), date(2026, 12, 27), Decimal(2191), Decimal(self.must), Decimal(2536), 8, 16, date(2026, 1, 1), True)
                for k in keys if k in self.units and self.must}


def opened(rows, locale="nb", answer=ANSWER, columns=COLUMNS, question=None, sold=None, must=None, **drop):
    asked = {**answer, "question": question, "drop": {**answer["drop"], **drop}}
    got = openings.opening(asked, columns, rows, locale, form="bars", unit=None, at=None, behind=Behind(sold, must) if sold else None)
    if not got:
        return None
    plain = {k: v.replace("\u00a0", " ") if isinstance(v, str) else v for k, v in got.items()}
    return {**plain, "details": [r["detail"] for r in got["rows"]], "rows": [f"{r['label']} {r['text']}".replace("\u00a0", " ") for r in got["rows"]],
            "why": [w.replace("\u00a0", " ") for w in got["why"]]}


@pytest.mark.parametrize("sign", [1, -1])
def test_a_loss_opens_with_the_names_the_worst_first_and_no_sum_of_them(sign):
    rows = [[n, sign * loss, s, c] for n, loss, s, c in reversed(LOSERS)]
    got = opened(rows, answer=LOSS, columns=LOSS_COLUMNS, question="hva taper vi penger på", sold={"Drill 18 V": 549}, must=2755)
    assert got["rows"] == ["Drill 18 V −101 482 kr", "Batteri 5 Ah −101 151 kr", "Vinkelsliper −97 327 kr", "Borsett −88 614 kr"]
    assert got["rest"] is None and got["first"] is None
    assert got["said"] == ("Bør dere slutte med dem? Ikke nå. Lønn og husleie må betales uansett. "
                           "Slutter dere med de fire, mangler det 1 174 275 kr til dem."), "of all four, and not of the first alone"
    drill, battery = got["details"][:2]
    assert drill["price"]["said"].replace("\u00a0", " ") == "Selges for 2 390 kr nå. Må koste 2 755 kr for å gå i null."
    assert drill["price"]["vat"] == {"now": "2\u00a0988\u00a0kr", "must": "3\u00a0444\u00a0kr", "label": "Med 25 % mva"}
    assert battery["price"] is None and battery["lines"][0].replace("\u00a0", " ").startswith("Batteri 5 Ah gir 300 000 kr etter innkjøp, men bærer 401 151 kr")
    assert got["why"][0] == "Drill 18 V: 549 solgt. Hver gir 569 kr etter innkjøp, men bærer 754 kr av lønn og husleie. Selges for 2 390 kr nå. Må koste 2 755 kr for å gå i null."
    assert got["where"].lower().endswith("når lønn og husleie er med."), "what is taken off stands where the numbers do"


def test_as_many_names_as_were_asked_for_and_one_line_for_the_others():
    got = opened(LOSERS, answer=LOSS, columns=LOSS_COLUMNS, question="hvilke 3 varer skal vi slutte å selge og hva sparer vi", sold={"Drill 18 V": 549}, must=2755)
    assert [r.split(" −")[0] for r in got["rows"]] == ["Drill 18 V", "Batteri 5 Ah", "Vinkelsliper"]
    assert got["rest"] == "1 annen går også i minus."
    assert got["first"] == "Ingen av dem nå.", "yes or no comes first when that is what was asked"
    assert got["asked"] == "hvilke 3 varer skal vi slutte å selge og hva sparer vi", "and the question stands over it"
    assert got["said"].endswith("Slutter dere med de tre, mangler det 942 097 kr til dem.")
    many = [*LOSERS, *([f"Vare {i}", 10, 5, 15] for i in range(3)), ["Lim", -50, 60, 10]]
    got = opened(many, answer=LOSS, columns=LOSS_COLUMNS)
    assert len(got["rows"]) == openings.LISTED and got["rest"] == "2 andre går også i minus, og 1 går i pluss."


def test_a_loss_that_is_made_of_rent_is_no_reason_to_drop_anything():
    got = opened(SHOP)
    assert got["rows"] == ["Drill 18 V −68 624 kr"] and got["rest"] == "2 andre går i pluss."
    assert got["said"] == ("Bør dere slutte med Drill 18 V? Ikke nå. Lønn og husleie må betales uansett. Slutter dere med Drill 18 V, mangler det 165 256 kr til dem.")
    assert "mangler det 165 256 kr til det." in opened(SHOP, split={"costs": "husleie", "accounts": "6300-6319"})["said"]
    assert got["why"][-1] == "Ingen av de 3 går i minus før lønn og husleie er med."
    asked = opened(SHOP, about="drill 18 v", question="Bør vi slutte med Drill 18 V?")
    assert asked["first"] == "Ikke nå." and asked["rest"] is None and asked["rows"] == got["rows"]


def test_the_costs_are_called_what_they_are():
    """Two questions that count different costs give different losses, so each says which it counted."""
    got = opened(SHOP, split={"costs": None, "accounts": "5000-7999"})
    assert got["why"][-1] == "Ingen av de 3 går i minus før lønn, husleie og andre felles kostnader er med."
    assert "Lønn må betales uansett." in opened(SHOP, about="Drill 18 V", split={"costs": "lønn", "accounts": "5000-5499"})["said"]


def test_a_product_that_loses_money_by_itself_gets_a_yes_and_what_each_one_costs():
    rows = [*SHOP, ["Kabel", -12_400, 3_000]]
    got = opened(rows, about="Kabel", question="Bør vi slutte med kabel?", sold={"Kabel": 100}, must=200)
    assert got["first"] == "Ja." and got["said"].startswith("Hver solgte koster dere 124 kr.") and "12 400 kr" in got["said"]
    assert "koste 200" not in got["said"], "a higher price is not the way out of a loss before the rent"
    # Books without shared costs, or none asked for.
    assert "husleie" not in str(opened(rows, carries=None))
    assert opened([["Plugger", None, None]]) is None
    both = opened([*rows, ["Lim", -100, None]], "en")
    assert both["rows"][0] == "Drill 18 V −68,624 NOK" and "Kabel" in both["said"]


def test_sums_of_different_things_are_not_held_against_each_other():
    assert dropping.alike(ANSWER, COLUMNS, SHOP)
    assert not dropping.alike(ANSWER, COLUMNS, [*SHOP, ["Utenfor nettbutikken", None, 2_000_000]])
    assert dropping.alike({"spec": ANSWER["spec"]}, COLUMNS, [["x", None, 2]])


def plan(drop, metrics=("contribution",), order=("contribution asc",)):
    made = {"contribution": "SUM(sales) - SUM(cost)", "shared": "SUM(shared)"}
    entries = [{"name": n, "model": "gold.p", "measure": m, "dimensions": ["product"]} for n, m in made.items()]
    return {"files": [{"path": "metrics/p.yml", "content": yaml.safe_dump({"metrics": entries})}],
            "answer": {"slug": "p", "spec": {"metrics": list(metrics), "dimensions": ["product"], "order_by": list(order)}, "labels": {"shared": "Felles"}, "drop": drop}}


def test_the_server_puts_right_what_it_can_and_adds_the_result():
    got = dropping.fitted(plan({"saves": "Contribution", "carries": "shared", "why": "x"}), "nb")
    assert got["answer"]["spec"]["metrics"] == ["contribution", "shared", "after_shared_costs"]
    assert got["answer"]["drop"] == {"saves": "contribution", "carries": "shared", "about": None}
    assert got["answer"]["spec"]["order_by"] == ["after_shared_costs asc"], "those that lose money are on top"
    added = yaml.safe_load(got["files"][0]["content"])["metrics"][-1]
    assert added["measure"] == "(SUM(sales) - SUM(cost)) - (SUM(shared))" and added["model"] == "gold.p"
    assert got["answer"]["labels"]["after_shared_costs"].startswith("Etter lønn")
    assert dropping.fitted(got, "nb") == got, "and once is enough"
    assert dropping.problems(got["answer"]["drop"], got["answer"]["spec"]["metrics"], ["product"]) == []


@pytest.mark.parametrize("drop", [{"saves": "profit", "carries": "shared"}, "contribution", {"saves": None}])
def test_what_cannot_be_put_right_is_left_out_and_not_asked_for_again(drop):
    assert "drop" not in dropping.fitted(plan(drop), "nb")["answer"]


def test_a_metric_that_gets_a_free_name_has_it_in_the_drop_too():
    renamed = changes._rename_metric(plan({"saves": "contribution", "carries": "shared", "about": "contribution"}), "contribution", "contribution_2")
    assert renamed["answer"]["drop"] == {"saves": "contribution_2", "carries": "shared", "about": "contribution"}


@pytest.mark.parametrize("drop,why", [
    ({"saves": "profit"}, "saves"), ({"saves": "contribution", "carries": "contribution"}, "carries"),
    ({"saves": "contribution", "note": 1}, "object"), ("contribution", "object"), ({"saves": "contribution", "about": 3}, "about"),
])
def test_a_plan_that_cannot_say_it_is_sent_back(drop, why):
    assert why in " ".join(dropping.problems(drop, ANSWER["spec"]["metrics"], ["product"]))
    assert dropping.problems(ANSWER["drop"], ANSWER["spec"]["metrics"], ["product"]) == []
    assert dropping.problems(ANSWER["drop"], ANSWER["spec"]["metrics"], ["product", "month"]) != []


SILVER = """@config materialized=table, schema=silver
SELECT l.product, l.month, l.amount AS sales, l.amount - l.cost AS contribution, l.amount * COALESCE(r.rate, 0) AS shared
FROM bronze.line l LEFT JOIN bronze.rate r USING (month)
"""


@pytest.mark.parametrize("left,taken", [
    ("SUM(contribution) - SUM(shared)", True), ("ROUND(SUM(contribution - shared), 2)", True), ("SUM(contribution)", False), ("SUM(sales - shared)", False),
])
def test_what_is_left_is_not_shown_twice(left, taken):
    from havn.engine.wizard.parts import SourceMap

    metrics = [{"name": n, "model": "gold.p", "measure": f"SUM({n})", "dimensions": ["product"]} for n in ("contribution", "shared", "left_over")]
    gold = ("@config materialized=table, schema=gold\nSELECT product, month, SUM(contribution) AS contribution, SUM(shared) AS shared, "
            f"{left} AS left_over FROM silver.p GROUP BY product, month")
    plan = {"files": [{"path": "transform/silver/p.sql", "content": SILVER}, {"path": "transform/gold/p.sql", "content": gold},
                      {"path": "metrics/p.yml", "content": yaml.safe_dump({"metrics": metrics})}],
            "answer": {"spec": {"metrics": ["contribution", "shared", "left_over"], "dimensions": ["product"]}, "drop": ANSWER["drop"]}}
    known = SourceMap(source_of={"bronze.line": "shop", "bronze.rate": "books"}, names={},
                      columns={"bronze.line": {"product", "month", "amount", "cost"}, "bronze.rate": {"month", "rate"}})
    got = dropping.fitted(plan, "nb", known.with_plan(plan))["answer"]["spec"]
    assert (dropping.AFTER in got["metrics"]) is not taken
    assert got["order_by"] == [f"{'left_over' if taken else dropping.AFTER} asc"]


def test_how_the_shared_costs_are_divided_stays_with_the_answer():
    split = {"month": "m", "sales": "sales", "accounts": "5000-7999"}
    plan = {"files": [], "answer": {**ANSWER, "drop": {**ANSWER["drop"], "split": split}}}
    assert dropping.fitted(plan, "nb")["answer"]["drop"]["split"] == split
    assert dropping.problems({**ANSWER["drop"], "split": split}, ANSWER["spec"]["metrics"], ["product"]) == []


def test_a_group_beside_the_product_does_not_take_the_verdict_away():
    made = plan(ANSWER["drop"])
    made["answer"]["spec"].update(dimensions=["product_group", "product"], order_by=["product_group", "contribution asc"])
    made["drill"] = {"sql": "SELECT * FROM gold.p AS p WHERE p.product IS NOT DISTINCT FROM $product AND p.product_group IS NOT DISTINCT FROM $product_group ORDER BY 1",
                     "params": ["product", "product_group"]}
    got = dropping.fitted(made, "nb")
    assert got["answer"]["spec"]["dimensions"] == ["product"] and got["answer"]["drop"]["saves"] == "contribution"
    assert got["answer"]["spec"]["order_by"] == ["after_shared_costs asc"]
    assert " ".join(got["drill"]["sql"].split()) == "SELECT * FROM gold.p AS p WHERE p.product IS NOT DISTINCT FROM $product ORDER BY 1"
    assert got["drill"]["params"] == ["product"]
    # Where the rows cannot be found without the group, the plan is sent back and not shown without its verdict.
    made["drill"]["sql"] = "SELECT * FROM gold.p WHERE product || product_group = $product || $product_group"
    left = dropping.fitted(made, "nb")["answer"]
    assert "one dimension" in " ".join(dropping.problems(left["drop"], left["spec"]["metrics"], left["spec"]["dimensions"]))


def test_the_columns_have_the_same_names_whatever_the_model_called_them():
    from havn.engine.wizard.plan import column_labels

    drop = {"saves": "contribution_3", "carries": "shared", "split": {"accounts": "5000-7999"}}
    answer = {"spec": {"metrics": ["contribution_3", "shared", "result"], "dimensions": ["product"]}, "drop": drop,
              "labels": {"nb": {"product": "Vare", "contribution_3": "Igjen etter innkjøp og frakt", "shared": "Del av felles kostnader", "result": "Igjen etter alt"}}}
    assert column_labels(answer, "nb") == {
        "product": "Vare", "contribution_3": "Tjener etter innkjøp og frakt", "contribution": "Tjener etter innkjøp og frakt",
        "shared": "Del av lønn og husleie", "result": "Tjener etter lønn og husleie"}
    lost = {**answer, "labels": {"nb": {**answer["labels"]["nb"], "result": "Taper"}}}
    assert column_labels(lost, "nb")["result"] == "Taper", "an amount above 0 that is lost is not something they earn"
