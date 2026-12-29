"""The total of a difference covers the rows that have both of its numbers, the same in the browser
(frontend/src/table/differences.test.js) as here."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from havn.engine import differences

CASES = json.loads((Path(__file__).parent / "differences.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("case", CASES["settled"], ids=lambda c: c["name"])
def test_the_total_of_a_difference_follows_from_the_two_beside_it_or_says_why_not(case):
    totals, gaps, dropped = differences.settled(case["called"], case["numbers"], case["totals"], case["hows"])
    assert totals == [None if v is None else pytest.approx(v) for v in case["out"]]
    assert (gaps, dropped) == (case["gaps"], case["dropped"])


@pytest.mark.parametrize("case", CASES["text"], ids=lambda c: c["en"][:30])
@pytest.mark.parametrize("locale", ["nb", "en"])
def test_the_line_under_the_table_names_the_rows_that_are_left_out(case, locale):
    assert differences.text(case["gaps"], locale, lambda c: c, lambda c, v: v) == case[locale]


def test_what_is_sent_along_names_the_first_rows_and_counts_the_others():
    rows = [[f"m{i}", 1.0, None, None] for i in range(5)]
    assert differences.told([{"of": 3, "has": 1, "lacks": 2, "rows": [0, 1, 2, 3, 4]}], ["month", "budget", "actual", "variance"], rows, [0]) == [
        {"of": "variance", "has": "budget", "lacks": "actual", "by": ["month"], "names": [["m0"], ["m1"], ["m2"]], "count": 5}]


def test_a_month_that_is_left_out_whole_is_named_once():
    columns = ["month", "group", "actual", "budget", "variance"]
    rows = [["Nov", "A", 1, 1, 0], ["Nov", "B", 1, 1, 0], ["Dec", "A", 1, None, None], ["Dec", "B", 1, None, None]]
    gap = {"of": 4, "has": 2, "lacks": 3}
    said = lambda at: [(g["by"], g["names"], g["count"]) for g in differences.told([{**gap, "rows": at}], columns, rows, [0, 1])]  # noqa: E731
    assert said([2, 3]) == [(["month"], [["Dec"]], 1)]
    assert said([3]) == [(["month", "group"], [["Dec", "B"]], 1)]
