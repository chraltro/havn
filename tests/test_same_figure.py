"""One amount under two names: whoever saves the second is told of the first."""

from __future__ import annotations

import pytest

from havn.engine.wizard.plans import same_figure
from tests.test_wizard_new_question import (  # noqa: F401 - fixtures
    ROUTE_BUILD,
    Scripted,
    built,
    built_plan,
    client_for,
    connect_sample,
    project,
    provider,
    step_to,
)


def save_total(project) -> None:  # noqa: F811
    """Somebody else's saved answer with the total of the same invoices, as a number of its own."""
    (project / "metrics").mkdir(exist_ok=True)
    (project / "metrics/invoiced.yml").write_text(
        "metrics:\n- name: invoiced\n  model: bronze.acc_invoice\n  measure: SUM(amount_ex_vat)\n")
    folder = project / "simple/answers"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "invoiced.yml").write_text(
        "title: {nb: Alt vi har fakturert, en: All we have invoiced}\nspec: {metrics: [invoiced], dimensions: [], grain: null}\n"
        "models: [bronze.acc_invoice]\nsources: [landing.acc_invoice]\norigin: by_hand\ncreated_by: somebody\n")


def test_the_number_is_named_where_it_already_is(project, provider):  # noqa: F811
    provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[built_plan()])
    with client_for(project) as c:
        connect_sample(c)
        save_total(project)
        step = built(c)["step"]
        # A detail, and not what the answer opens with.
        assert step["body"] is None
        said = "The same number is already in the answer “All we have invoiced”."
        assert step["props"]["answer"]["assumptions"][-1] == said


def test_an_answer_saved_meanwhile_is_told_of_before_the_second_is_saved(project, provider):  # noqa: F811
    provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[built_plan()])
    with client_for(project) as c:
        connect_sample(c)
        body = built(c)
        assert body["step"]["body"] is None
        save_total(project)
        body = step_to(c, body, "confirm", expect="result")
        assert "“All we have invoiced” was saved just now" in body["step"]["error"]
        step_to(c, body, "confirm", expect="question_done")


@pytest.mark.parametrize(("value", "says"), [(2925013.0, True), (1234.5, True), (120000.0, False), (42, False), (None, False), ("12345", False)])
def test_a_round_number_is_no_sign(value, says):
    assert same_figure.tells(value) is says
