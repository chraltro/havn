"""Plans as a language model would write them, for questions the ready ones do not cover."""

from __future__ import annotations


def margin_plan(**answer) -> dict:
    """The operating margin per month from the ledger, a ratio its rows can recompute."""
    return {
        "title": "Driftsmargin per måned",
        "summary": "Salgsinntekt minus lønn og andre kostnader, i prosent av salgsinntekten.",
        "steps": ["Deler føringene i inntekt, lønn og andre kostnader.", "Regner ut marginen per måned."],
        "assumptions": ["Måneden er bokføringsdatoens måned."],
        "files": [
            {"path": "transform/silver/wz_result_postings.sql", "content": (
                "@config materialized=table, schema=silver\n"
                "@description One row per posting on an income or cost account\n"
                "@assert unique(posting_id)\n\n"
                "SELECT posting_id, voucher_number, posting_date,\n"
                "       CASE WHEN account_number < 4000 THEN -amount ELSE 0 END AS revenue,\n"
                "       CASE WHEN account_number BETWEEN 5000 AND 5999 THEN amount ELSE 0 END AS wages,\n"
                "       CASE WHEN account_number >= 4000 AND account_number NOT BETWEEN 5000 AND 5999\n"
                "            THEN amount ELSE 0 END AS other_costs\n"
                "FROM bronze.acc_ledger_posting\n"
                "WHERE account_number BETWEEN 3000 AND 7999\n")},
            {"path": "transform/gold/wz_margin_by_month.sql", "content": (
                "@config materialized=table, schema=gold\n"
                "@description Income and costs per month\n"
                "@assert row_count > 0\n"
                "@assert unique(month_start)\n\n"
                "SELECT CAST(date_trunc('month', posting_date) AS DATE) AS month_start,\n"
                "       SUM(revenue) AS revenue, SUM(wages) AS wages, SUM(other_costs) AS other_costs\n"
                "FROM silver.wz_result_postings\n"
                "GROUP BY 1\n")},
            {"path": "metrics/wz_margin.yml", "content": (
                "metrics:\n"
                "  - name: wz_margin\n"
                "    description: Operating margin in percent\n"
                "    model: gold.wz_margin_by_month\n"
                "    measure: 100.0 * (SUM(revenue) - SUM(wages) - SUM(other_costs)) / NULLIF(SUM(revenue), 0)\n"
                "    dimensions: []\n"
                "    time_dimension: month_start\n")},
        ],
        "answer": {
            "slug": "driftsmargin-per-maaned",
            "spec": {"metrics": ["wz_margin"], "dimensions": [], "grain": "month", "filters": [],
                     "start": None, "end": None, "order_by": [], "limit": 5000},
            "chart": {"type": "line", "x": "month", "y": "wz_margin", "series": None},
            "unit": "%",
            "labels": {"month": "Måned", "wz_margin": "Driftsmargin (%)", "voucher_number": "Bilag",
                       "posting_date": "Dato", "result": "Resultat", "revenue": "Salgsinntekt"},
            **answer,
        },
        "drill": {
            "sql": ("SELECT voucher_number, posting_date, revenue - wages - other_costs AS result, revenue "
                    "FROM silver.wz_result_postings WHERE date_trunc('month', posting_date) = $period "
                    "ORDER BY posting_date, voucher_number"),
            "params": ["period"],
            "measure_column": "result",
            "denominator_column": "revenue",
            "scale": 100,
            "aggregate": "ratio",
        },
        "controls": [{"id": "ledger_margin", "label": "Marginen for hele perioden, rett fra hovedboken", "strict": True,
                      "sql": ("SELECT 100.0 * SUM(-amount) / SUM(CASE WHEN account_number < 4000 THEN -amount END) AS value "
                              "FROM bronze.acc_ledger_posting WHERE account_number BETWEEN 3000 AND 7999")}],
    }


#: "Why did the margin fall in October?": it did not.
WHY_OCTOBER = {
    "period": "2026-10-01", "compared_with": "2026-09-01", "assumed": "down", "name": "driftsmarginen", "scale": 100,
    "parts": [{"column": "revenue", "label": "Salgsinntekt", "numerator": 1, "denominator": 1},
              {"column": "wages", "label": "Lønn", "numerator": -1, "denominator": 0},
              {"column": "other_costs", "label": "Andre kostnader", "numerator": -1}],
}


def webshop_plan() -> dict:
    """Which share of each customer's revenue came through the webshop: invoices in the books, orders in a file.

    An order whose customer is not in the books stands under "Ukjent kunde", so no amount is lost in the join.
    """
    amount = "CAST(replace(belop_eks_mva, ',', '.') AS DECIMAL(18,2))"
    return {
        "title": "Nettbutikkens andel av omsetningen per kunde",
        "summary": "Ordrene i nettbutikken i prosent av det som er fakturert til kunden.",
        "steps": ["Finner kunden bak hver ordre.", "Deler ordrebeløpet på fakturert beløp."],
        "assumptions": ["Ordrene i nettbutikken er også fakturert i regnskapet."],
        "files": [
            {"path": "transform/silver/wz_sales_lines.sql", "content": (
                "@config materialized=table, schema=silver\n"
                "@description One row per invoice and one per webshop order, with the customer\n\n"
                "SELECT coalesce(c.customer_name, 'Ukjent kunde') AS customer_name, 'Faktura' AS kind,\n"
                "       i.invoice_id AS document, i.amount_ex_vat AS revenue, 0 AS web_revenue\n"
                "FROM bronze.acc_invoice AS i\n"
                "LEFT JOIN bronze.acc_customer AS c ON c.customer_id = i.customer_id\n"
                "UNION ALL\n"
                "SELECT coalesce(c.customer_name, 'Ukjent kunde'), 'Ordre', CAST(o.ordrenr AS VARCHAR), 0,\n"
                f"       {amount.replace('belop', 'o.belop')}\n"
                "FROM landing.nettbutikk_ordre AS o\n"
                "LEFT JOIN bronze.acc_customer AS c ON lower(trim(c.customer_name)) = lower(trim(o.kundenavn))\n")},
            {"path": "transform/gold/wz_web_share_by_customer.sql", "content": (
                "@config materialized=table, schema=gold\n"
                "@description Invoiced and ordered amount per customer\n"
                "@assert row_count > 0\n"
                "@assert unique(customer_name)\n\n"
                "SELECT customer_name, SUM(revenue) AS revenue, SUM(web_revenue) AS web_revenue\n"
                "FROM silver.wz_sales_lines\n"
                "GROUP BY customer_name\n")},
            {"path": "metrics/wz_web_share.yml", "content": (
                "metrics:\n"
                "  - name: wz_web_share\n"
                "    description: Webshop orders in percent of invoiced revenue\n"
                "    model: gold.wz_web_share_by_customer\n"
                "    measure: 100.0 * SUM(web_revenue) / NULLIF(SUM(revenue), 0)\n"
                "    dimensions: [customer_name]\n")},
        ],
        "answer": {
            "slug": "nettbutikkens-andel",
            "spec": {"metrics": ["wz_web_share"], "dimensions": ["customer_name"], "grain": None, "filters": [],
                     "start": None, "end": None, "order_by": ["wz_web_share desc"], "limit": 5000},
            "chart": {"type": "bar", "x": "customer_name", "y": "wz_web_share", "series": None},
            "unit": "%",
            "labels": {"customer_name": "Kunde", "wz_web_share": "Andel fra nettbutikken (%)", "kind": "Type",
                       "document": "Nummer", "revenue": "Fakturert", "web_revenue": "Fra nettbutikken"},
        },
        "drill": {
            "sql": ("SELECT kind, document, web_revenue, revenue FROM silver.wz_sales_lines "
                    "WHERE customer_name IS NOT DISTINCT FROM $customer_name ORDER BY kind, document"),
            "params": ["customer_name"],
            "measure_column": "web_revenue",
            "denominator_column": "revenue",
            "scale": 100,
            "aggregate": "ratio",
        },
        "controls": [
            {"id": "books_revenue", "label": "Omsetning i regnskapet", "strict": True, "of": "SUM(revenue)",
             "sql": "SELECT SUM(amount_ex_vat) AS value FROM bronze.acc_invoice"},
            {"id": "webshop_orders", "label": "Ordrer i nettbutikken", "strict": True, "of": "SUM(web_revenue)",
             "sql": f"SELECT SUM({amount}) AS value FROM landing.nettbutikk_ordre"},
        ],
        "links": [{"left": "landing.nettbutikk_ordre", "left_column": "kundenavn", "left_amount": amount,
                   "right": "bronze.acc_customer", "right_column": "customer_name", "right_amount": None,
                   "normalise": ["trim", "lower"], "rows": "ordrer", "finds": "en kunde i regnskapet"}],
    }


def load_orders(conn, unknown: int = 5) -> None:
    """``landing.nettbutikk_ordre`` as an uploaded file gives it: text amounts, and names typed by hand.

    One order for every second invoice, so the orders are part of what is invoiced; ``unknown`` of
    them carry a customer the books do not have.
    """
    conn.execute("CREATE SCHEMA IF NOT EXISTS landing")
    conn.execute(f"""CREATE OR REPLACE TABLE landing.nettbutikk_ordre AS
        SELECT 5000 + n AS ordrenr, d AS ordredato,
               CASE WHEN n <= {unknown} THEN 'Privatkunde' WHEN n % 3 = 0 THEN upper(name) || ' ' ELSE name END AS kundenavn,
               replace(CAST(amount AS VARCHAR), '.', ',') AS belop_eks_mva
        FROM (SELECT row_number() OVER (ORDER BY i.invoice_id) AS n, i.invoice_date AS d,
                     c.customer_name AS name, i.amount_ex_vat AS amount
              FROM bronze.acc_invoice i JOIN bronze.acc_customer c USING (customer_id)
              WHERE abs(hash(i.invoice_id)) % 2 = 0)""")
