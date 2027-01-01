"""A control of a part counts for every number of the answer the part is in (plans/shared_controls.py)."""

from __future__ import annotations

import pytest

from havn.engine.wizard.plans.plan import MAX_CONTROLS, nothing_strict
from havn.engine.wizard.plans.shared_controls import shared_controls

METRICS = """
metrics:
- {name: left, model: gold.m, measure: SUM(sales) - SUM(hours)}
- {name: sold, model: gold.m, measure: SUM(sales)}
- {name: worked, model: gold.m, measure: SUM(hours)}
- {name: elsewhere, model: gold.other, measure: SUM(hours)}
- {name: some, model: gold.m, measure: SUM(hours), filters: [paid]}
- {name: per_hour, model: gold.m, measure: SUM(sales) / SUM(hours)}
"""


def plan(metrics: list[str], *controls: dict) -> dict:
    return {"files": [{"path": "metrics/m.yml", "content": METRICS}], "answer": {"spec": {"metrics": metrics}},
            "controls": [{"id": f"c{i}", "sql": f"SELECT {i}", "strict": True, **c} for i, c in enumerate(controls)]}


def given(of: dict) -> list[tuple]:
    return [(c["metric"], c["of"], c["sql"]) for c in shared_controls(of)["controls"][len(of["controls"]):]]


def test_the_controls_of_the_parts_hold_for_what_is_left():
    before = plan(["left", "sold", "worked"], {"metric": "sold"}, {"metric": "worked", "of": "sum(hours)"})
    assert nothing_strict(before), "it was sent back to the language model for this"
    assert given(before) == [("left", "SUM(sales)", "SELECT 0"), ("left", "SUM(hours)", "SELECT 1")]
    after = shared_controls(before)
    assert not nothing_strict(after)
    assert len({c["id"] for c in after["controls"]}) == 4
    assert shared_controls(after) == after, "and only once"


def test_the_other_way_too():
    whole = plan(["left", "sold"], {"of": "SUM(sales)"}, {"of": "SUM(hours)"})
    assert given(whole) == [("sold", "SUM(sales)", "SELECT 0")]


def test_a_part_with_a_control_of_its_own_keeps_it():
    assert given(plan(["left", "sold"], {"of": "SUM(sales)"}, {"metric": "sold"})) == []


@pytest.mark.parametrize("other", ["elsewhere", "some", "per_hour", "gone"])
def test_only_the_same_sum_over_the_same_rows(other):
    assert given(plan(["left", other], {"metric": other})) == []


def test_a_plan_is_not_filled_past_what_it_may_hold():
    full = plan(["left", "sold"], *[{"metric": "sold"}] * MAX_CONTROLS)
    assert shared_controls(full) == full
    assert shared_controls({"answer": {"spec": {"metrics": ["a", "b"]}}, "controls": "no"})["controls"] == "no"
