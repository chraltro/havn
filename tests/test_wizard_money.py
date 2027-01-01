"""Which numbers are money, and which of them are bad news below zero."""

from __future__ import annotations

import pytest

from havn.engine.semantic import MetricDef
from havn.engine.wizard.numbers import money


def metric(measure: str, name: str = "m") -> MetricDef:
    return MetricDef(name=name, model="gold.t", measure=measure)


@pytest.mark.parametrize("measure, label, said", [
    ("SUM(revenue)", None, True),
    ("SUM(sales) - SUM(cost_of_goods) - SUM(shipping_cost)", None, True),
    ("SUM(freight_cost) / NULLIF(SUM(orders), 0)", None, True),
    ("SUM(quantity * unit_price)", None, True),
    ("SUM(CASE WHEN account = 3000 THEN amount ELSE 0 END)", None, True),
    ("SUM(salgsinntekt)", None, True),
    ("SUM(units_sold)", None, False),
    ("COUNT(*)", None, False),
    ("SUM(CASE WHEN paid THEN 1 ELSE 0 END)", None, False),
    ("MAX(days_overdue)", None, False),
    ("SUM(overtime_hours)", None, False),
    ("100 * SUM(profit) / NULLIF(SUM(sales), 0)", None, False),
    ("SUM(sales_tnok)", None, False),
    ("SUM(amount_usd)", None, False),
    ("SUM(amount)", "Antall fakturaer", False),
    ("SUM(something)", None, False),
    ("SUM(freight)", None, True),
    ("SUM(frakt)", None, True),
    ("SUM(credit_notes)", "Credit notes", False),
    ("SUM(credit_note_amount)", None, True),
    ("SUM(hour_cost)", "Timekost", True),
    ("SUM(hour_cost_2)", None, True),
    ("SUM(timekost)", None, True),
    ("SUM(stock_value)", None, True),
    ("SUM(frokost)", None, False),
    ("SUM(hours_per_cost_center)", None, False),
    ("SUM(revenue) - SUM(labour_cost)", "Igjen etter timer og materialer", True),
    ("SUM(hours) - SUM(absence)", "Igjen etter kostnader", False),
    ("SUM(hours_cost)", "Kostnad timer", True),
    ("SUM(hours_cost)", "Hours cost", True),
    ("SUM(hours_cost)", "Kostnad i timer", False),
    ("SUM(hours)", "Kostnad timer", False),
    ("SUM(revenue)", "Antall etter rabatt", False),
])
def test_an_amount_is_told_from_what_is_counted(measure, label, said):
    assert money.is_money(metric(measure), label, "NOK") is said


@pytest.mark.parametrize("description, unit", [
    ("Number of overdue bills", ""), ("Antall forfalte krav", ""), ("What customers owe", "kr"),
])
def test_a_metric_that_says_it_counts_is_believed(description, unit):
    m = MetricDef(name="m", model="gold.t", measure="SUM(overdue)", description=description)
    assert money.units({"spec": {"metrics": ["m"]}}, {"m": m}, "nb", "NOK") == {"m": unit}


def test_the_currency_stands_after_an_amount_and_pieces_after_what_was_sold():
    metrics = {"sales": metric("SUM(revenue)", "sales"), "sold": metric("SUM(units_sold)", "sold"), "days": metric("SUM(cost)", "days")}
    answer = {"spec": {"metrics": ["sales", "sold", "days"]}, "units": {"days": {"nb": "tusen kr", "en": "thousand kr"}},
              "labels": {"nb": {"sales": "Salg (kr)"}}}
    assert money.units(answer, metrics, "nb", "NOK") == {"sales": "kr", "sold": "stk", "days": "tusen kr"}
    assert money.units(answer, metrics, "nb", "EUR")["sales"] == "EUR"
    assert money.units(answer, metrics, "nb", None)["sales"] is None, "no currency is better than a wrong one"
    assert money.named("Salg (kr)", "kr") == "Salg" and money.named("Salg (kr)", None) == "Salg (kr)"
    assert money.named("Timer (t)", "timer") == "Timer" and money.named("Salg (i butikk)", "kr") == "Salg (i butikk)"


@pytest.mark.parametrize("measure, name, label, bad", [
    ("SUM(result)", "result_per_month", None, True),
    ("SUM(sales) - SUM(other_costs)", "product_profit", "Resultat etter alle kostnader", True),
    ("SUM(actual_sales) - SUM(budget_sales)", "deviation", "Avvik", True),
    ("SUM(cost_change)", "cost_change", "Endring", False),
    ("SUM(revenue)", "revenue", "Omsetning", False),
])
def test_a_loss_is_told_from_a_cost_that_fell(measure, name, label, bad):
    assert money.is_earned(metric(measure, name), label) is bad
