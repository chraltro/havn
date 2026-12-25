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
