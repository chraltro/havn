"""The total of a difference is all of the one less all of the other, for the months that have both, the same in the browser
(frontend/src/table/differences.test.js) as here."""

from __future__ import annotations

import json
from pathlib import Path

import duckdb
import pytest

from havn.engine import differences

CASES = json.loads((Path(__file__).parent / "differences.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("case", CASES["settled"], ids=lambda c: c["name"])
def test_the_total_of_a_difference_follows_from_the_two_beside_it_or_says_why_not(case):
    totals, gaps, dropped = differences.settled(case["called"], case["numbers"], case["totals"], case["hows"], case["periods"])
    assert totals == [None if v is None else pytest.approx(v) for v in case["out"]]
    assert (gaps, dropped) == (case["gaps"], case["dropped"])


@pytest.mark.parametrize("case", CASES["text"], ids=lambda c: c["en"][:30])
@pytest.mark.parametrize("locale", ["nb", "en"])
def test_the_line_under_the_table_names_the_rows_with_only_one_of_the_two(case, locale):
    assert differences.text(case["gaps"], locale, lambda c: c, lambda c, v: v) == case[locale]


def test_what_is_sent_along_names_the_first_rows_and_counts_the_others():
    rows = [[f"m{i}", 1.0, None, None] for i in range(5)]
    assert differences.told([{"of": 3, "has": 1, "lacks": 2, "rows": [0, 1, 2, 3, 4], "counted": False}], ["month", "budget", "actual", "variance"], rows, [0]) == [
        {"of": "variance", "has": "budget", "lacks": "actual", "by": ["month"], "names": [["m0"], ["m1"], ["m2"]], "count": 5, "counted": False}]


def test_a_month_that_is_left_out_whole_is_named_once():
    columns = ["month", "group", "actual", "budget", "variance"]
    rows = [["Nov", "A", 1, 1, 0], ["Nov", "B", 1, 1, 0], ["Dec", "A", 1, None, None], ["Dec", "B", 1, None, None]]
    gap = {"of": 4, "has": 2, "lacks": 3, "counted": False}
    said = lambda at: [(g["by"], g["names"], g["count"]) for g in differences.told([{**gap, "rows": at}], columns, rows, [0, 1])]  # noqa: E731
    assert said([2, 3]) == [(["month"], [["Dec"]], 1)]
    assert said([3]) == [(["month", "group"], [["Dec", "B"]], 1)]


MODEL = """@config materialized=table, schema=gold

SELECT s.month, s.grp, s.sales, b.budget, CASE WHEN b.budget IS NOT NULL THEN s.sales - b.budget END AS deviation
FROM silver.sales AS s LEFT JOIN silver.budget AS b ON b.month = s.month AND b.grp = s.grp
"""
METRICS = """metrics:
- {name: sales, model: gold.sales_vs_budget, measure: SUM(sales), time_dimension: month, dimensions: [grp]}
- {name: budget, model: gold.sales_vs_budget, measure: SUM(budget), time_dimension: month, dimensions: [grp]}
- {name: deviation, model: gold.sales_vs_budget, measure: SUM(deviation), time_dimension: month, dimensions: [grp]}
- {name: deviation_percent, model: gold.sales_vs_budget, measure: 100 * SUM(deviation) / SUM(budget), time_dimension: month, dimensions: [grp]}
- {name: in_one, label: Deviation in one, model: gold.sales_vs_budget, measure: SUM(sales) - SUM(budget), time_dimension: month, dimensions: [grp]}
"""


def test_a_metric_asked_for_all_at_once_says_what_its_rows_come_to(tmp_path):
    from havn.engine.semantic import compile_metric, load_metrics

    (tmp_path / "metrics").mkdir()
    (tmp_path / "metrics" / "m.yml").write_text(METRICS, encoding="utf-8")
    (tmp_path / "transform" / "gold").mkdir(parents=True)
    (tmp_path / "transform" / "gold" / "sales_vs_budget.sql").write_text(MODEL, encoding="utf-8")
    metrics, _ = load_metrics(tmp_path)
    assert {n: m.apart for n, m in metrics.items()} == {
        "sales": None, "budget": None, "deviation": ("deviation", "sales", "budget"), "deviation_percent": ("deviation", "sales", "budget"),
        "in_one": (None, "sales", "budget")}

    conn = duckdb.connect()
    conn.execute("CREATE SCHEMA gold")
    # November has sales nobody has budgeted a group for. December has no budget at all.
    conn.execute("""CREATE TABLE gold.sales_vs_budget AS SELECT * FROM (VALUES
        (DATE '2026-11-01', 'A', 120, 100, 20), (DATE '2026-11-01', NULL, 50, NULL, NULL),
        (DATE '2026-12-01', 'A', 70, NULL, NULL)) t(month, grp, sales, budget, deviation)""")

    def asked(name: str, **how):
        return conn.execute(compile_metric(metrics[name], **how)).fetchall()

    assert asked("deviation") == asked("in_one") == [(70,)] and asked("deviation_percent") == [(70.0,)]
    assert [v for _, v in asked("deviation", grain="month")] == [70, None]
    # A row by itself is what the table says of it.
    assert dict(asked("deviation", dimensions=["grp"], start="2026-11-01", end="2026-12-01")) == {"A": 20, None: None}
    assert asked("sales") == [(240,)] and asked("deviation", start="2026-12-01") == [(None,)]
