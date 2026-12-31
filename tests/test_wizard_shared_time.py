"""A change over a shorter time than the number beside it is said, and one that adds up is not spoken of."""

from __future__ import annotations

import pytest

from havn.engine.semantic import MetricDef
from havn.engine.wizard.numbers import shared_time

CHANGE = "SUM(sales) FILTER (WHERE sales_last_year IS NOT NULL) - SUM(sales_last_year)"


def metric(name: str, measure: str) -> MetricDef:
    return MetricDef(name=name, model="gold.sales", measure=measure, time_dimension="month")


MEASURES = {"sales": "SUM(sales)", "year_before": "SUM(sales_last_year)", "change": CHANGE}
METRICS = {name: metric(name, measure) for name, measure in MEASURES.items()}


def table(*rows: list) -> dict:
    labels = {"customer": "Customer", "sales": "Sales", "year_before": "Sales the year before", "change": "Change"}
    return {"columns": [{"name": n, "label": label} for n, label in labels.items()], "rows": list(rows)}


@pytest.mark.parametrize(("row", "says"), [
    (["Nordbygg AS", 3_245_654, 3_556_036, -774_278], True),
    (["Nordbygg AS", 3_245_654, 3_556_036, -310_382], False),
    (["Nordbygg AS", 3_245_654, None, None], False),
])
def test_a_row_that_does_not_add_up_is_explained(row, says):
    said = shared_time.said(["sales", "year_before", "change"], METRICS, table(row), "en")
    assert bool(said) == says
    if says:
        assert said.startswith("“Sales” covers a longer time than “Sales the year before”.")


def test_it_needs_both_numbers_on_the_page():
    assert shared_time.said(["sales", "change"], METRICS, table(["A", 5, 2, 1]), "en") is None
