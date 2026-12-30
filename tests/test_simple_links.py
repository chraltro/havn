"""Links to answers, dashboards and reports: what the reader gets, and who may make one."""

from __future__ import annotations

import pytest

from tests.test_simple_api import SLUG, h, serve, world  # noqa: F401 - fixture


@pytest.fixture
def c(world):  # noqa: F811
    with serve(world["project"]) as client:
        yield client


def test_nothing_beside_a_hidden_name_gives_it_away():
    from havn.engine.ai.gate import give_away
    from havn.engine.wizard.flows.question.result import table_payload

    columns = ["customer_name", "org_number", "Kundenr", "invoice_number", "e_mail", "account_number", "product_name", "due_date", "amount"]
    assert give_away(columns, ["customer_name"]) == {"org_number", "Kundenr", "invoice_number", "e_mail"}
    # A hidden amount says nothing about who, so the number stands beside it.
    assert give_away(["org_number", "salary"], ["salary"]) == set()

    got = {"columns": ["customer_name", "org_number", "amount"], "column_types": ["VARCHAR", "VARCHAR", "DOUBLE"],
           "rows": [["*** 3f9a1c2e", "915273846", 10.0], [None, None, 2.0]], "row_count": 2, "truncated": False}
    table = table_payload({**got, "masked": ["customer_name"]})
    assert table["rows"] == [["*** 3f9a1c2e", "***", 10.0], [None, None, 2.0]]
    assert [c.get("hidden") for c in table["columns"]] == [True, True, None]
    assert table_payload(got)["rows"][0][1] == "915273846"
