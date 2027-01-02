"""What is said of the columns of the models a plan writes."""

from __future__ import annotations

from havn.engine.descriptions import Described
from havn.engine.sql_analysis import parse_column_docs
from havn.engine.wizard.plans import column_texts

SILVER = ("@config materialized=table, schema=silver\n@description One row per invoice\n@col amount_kr: Without VAT\n\n"
          "SELECT i.invoice_id, i.cust AS customer, i.amount AS amount_kr, i.amount > 0 AS is_sale FROM bronze.invoice AS i\n")
GOLD = ("@config materialized=table, schema=gold\n@description One row per customer\n\n"
        "SELECT customer, SUM(amount_kr) AS revenue, COUNT(*) AS n FROM silver.invoices GROUP BY 1\n")
PLAN = {"files": [{"path": "transform/gold/revenue.sql", "content": GOLD}, {"path": "transform/silver/invoices.sql", "content": SILVER},
                  {"path": "metrics/revenue.yml", "content": "metrics: []"}],
        "answer": {"labels": {"revenue": "Invoiced without VAT", "n": "N"}}}
KNOWN = {"bronze.invoice": Described(columns={"cust": "Who the invoice is to", "amount": "Something else"})}


def said(plan: dict, name: str) -> dict:
    return parse_column_docs(next(f["content"] for f in plan["files"] if name in f["path"]))


def test_what_is_passed_on_and_what_has_a_name_is_filled_in():
    plan = column_texts.filled(PLAN, {}, KNOWN, "en")
    assert said(plan, "silver/invoices") == {"amount_kr": "Without VAT", "customer": "Who the invoice is to"}
    assert said(plan, "gold/revenue") == {"customer": "Who the invoice is to", "revenue": "Invoiced without VAT"}
    gold = plan["files"][0]["content"]
    assert gold.startswith("@config materialized=table, schema=gold\n@description One row per customer\n@col ")
    assert column_texts.undescribed(gold) == ["n"]
    assert column_texts.filled(plan, {}, KNOWN, "en") == plan


def test_a_model_that_is_not_changed_stays_as_it_is():
    assert column_texts.filled(PLAN, {"files": PLAN["files"]}, KNOWN, "en") == PLAN
