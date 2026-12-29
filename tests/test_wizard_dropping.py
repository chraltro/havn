"""What a company loses money on: whether to drop a product, said from the numbers."""

from __future__ import annotations

import pytest
import yaml

from havn.engine.wizard import changes, dropping

ANSWER = {"spec": {"metrics": ["contribution", "shared"], "dimensions": ["product"]},
          "drop": {"saves": "contribution", "carries": "shared", "about": None}}
COLUMNS = ["product", "contribution", "shared"]
SHOP = [["Plugger", 65_000, 48_917.4], ["Drill 18 V", 165_256, 233_880], ["Skruer", 400_000, 90_000]]


def said(rows, locale="nb", answer=ANSWER, columns=COLUMNS, **drop):
    got = dropping.said({**answer, "drop": {**answer["drop"], **drop}}, columns, rows, {}, locale)
    return got and (got["text"].replace("\u00a0", " "), got.get("lead", "own"))


def test_a_loss_that_is_made_of_rent_is_no_reason_to_drop_anything():
    text, lead = said(SHOP)
    assert text == ("Ingen av de 3 går i minus før lønn og husleie er med. Drill 18 V går 68 624 kr i minus når de deles på varene. "
                    "De må betales uansett: slutter dere med Drill 18 V, sitter dere igjen med 165 256 kr mindre.")
    assert lead is None, "nobody loses money, so nobody stands there as the one who does"
    text, lead = said(SHOP, about="drill 18 v")
    assert text == ("Nei, ikke slutt med Drill 18 V for å spare penger. Da mister dere 165 256 kr. "
                    "Drill 18 V går 68 624 kr i minus når lønn og husleie deles på varene, men de må betales uansett.")
    assert lead["label"] == "Drill 18 V"


def test_the_costs_are_called_what_they_are():
    """Two questions that count different costs give different losses, so each says which it counted."""
    text, _ = said(SHOP, split={"costs": None, "accounts": "5000-7999"})
    assert text.startswith("Ingen av de 3 går i minus før lønn, husleie og andre felles kostnader er med. Drill 18 V går 68 624 kr i minus når de deles")
    text, _ = said(SHOP, about="Drill 18 V", split={"costs": "lønn", "accounts": "5000-5499"})
    assert "i minus når lønn deles på varene" in text


def test_what_is_saved_is_the_loss_that_goes_with_it():
    rows = [*SHOP, ["Kabel", -12_400, 3_000], ["Lim", -100, None]]
    text, lead = said(rows, "en")
    assert text.startswith("2 of 5 lose money. Dropping Kabel saves 12,400 NOK. Drill 18 V loses 68,624 NOK when wages and rent are divided")
    assert lead == {"label": "Kabel", "value": -12_400}
    text, _ = said(rows, about="Kabel")
    assert text == ("Ja, Kabel går i minus. Slutter dere, sparer dere 12 400 kr. Kabel bærer også 3 000 kr av felles kostnader "
                    "som lønn og husleie. De blir igjen uansett.")
    # Books without shared costs, or none asked for.
    assert "husleie" not in said(rows, carries=None)[0]
    assert said([["Plugger", None, None]]) is None


LOSS = {"spec": {"metrics": ["loss", "contribution", "shared"], "dimensions": ["product"], "order_by": ["loss desc"]}, "drop": ANSWER["drop"]}
LOSERS = [["Drill 18 V", 101_482, 312_376, 413_858], ["Batteri 5 Ah", 101_151, 300_000, 401_151], ["Vinkelsliper", 97_327, 329_721, 427_048],
          ["Borsett", 88_614, 232_178, 320_792]]


@pytest.mark.parametrize("sign", [1, -1])
def test_the_loss_after_all_costs_is_told_with_what_is_left_without_it(sign):
    rows = [[n, sign * loss, s, c] for n, loss, s, c in LOSERS]
    text, lead = said(rows, answer=LOSS, columns=["product", "loss", "contribution", "shared"])
    assert text == ("4 går i minus når lønn og husleie deles på varene: Drill 18 V med 101 482 kr, Batteri 5 Ah med 101 151 kr, "
                    "Vinkelsliper med 97 327 kr og Borsett med 88 614 kr. "
                    "De må betales uansett: slutter dere med Drill 18 V, sitter dere igjen med 312 376 kr mindre.")
    short = dropping.said(LOSS, ["product", "loss", "contribution", "shared"], rows, {}, "nb")["short"].replace("\u00a0", " ")
    assert short.startswith("4 går i minus når lønn og husleie deles på varene. De må betales uansett: slutter dere med Drill 18 V")
    assert lead == "own", "the first in the answer's own order, with its own number"
    more = [*rows, *([f"Vare {i}", sign * 10, 5, 15] for i in range(3))]
    assert "7 går i minus når lønn og husleie deles på varene, mest Drill 18 V med" in said(more, answer=LOSS, columns=["product", "loss", "contribution", "shared"])[0]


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
