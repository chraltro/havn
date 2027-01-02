"""A company's financial year can begin in another month than January, and a question about it means those dates."""

from __future__ import annotations

from datetime import date as D

import pytest
from test_dashboard_tiles import c, made, ok, seen, shop  # noqa: F401 - the fixtures

from havn.engine.dashboards import windows
from havn.engine.dashboards.windows import Range
from havn.engine.wizard import house, rules
from havn.engine.wizard.numbers import shown_period
from havn.engine.wizard.plans import fixed_dates

JULY = 7


@pytest.mark.parametrize("today,starts,period,first,end", [
    (D(2027, 1, 2), JULY, "book_year", D(2026, 7, 1), D(2027, 7, 1)),
    (D(2026, 6, 30), JULY, "book_year", D(2025, 7, 1), D(2026, 7, 1)),
    (D(2026, 7, 1), JULY, "last_book_year", D(2025, 7, 1), D(2026, 7, 1)),
    (D(2026, 12, 31), 12, "book_year", D(2026, 12, 1), D(2027, 12, 1)),
    (D(2027, 1, 2), 1, "book_year", D(2027, 1, 1), D(2028, 1, 1)),
])
def test_the_financial_year_is_the_one_today_is_in(today, starts, period, first, end):
    assert windows.resolve(period, today, D(2026, 12, 30), 0, starts).range == Range(first, end)


def test_the_months_so_far_are_held_against_the_same_months_of_the_year_before():
    w = windows.resolve("book_year", D(2027, 1, 2), D(2026, 12, 30), 0, JULY)
    assert w.now == Range(D(2026, 7, 1), D(2027, 1, 1)) and w.then == Range(D(2025, 7, 1), D(2026, 1, 1))
    assert windows.valid_period("book_year") and windows.valid_period("last_book_year")
    assert windows.book_year_name(2026, JULY) == "2026/27" and windows.book_year_name(2099, JULY) == "2099/00"
    assert windows.book_year_name(2026, 1) == "2026"


@pytest.mark.parametrize("title,period", [
    ("Salg hittil i regnskapsåret", "book_year"), ("Sales this financial year", "book_year"),
    ("Salg forrige regnskapsår", "last_book_year"), ("Sales last fiscal year", "last_book_year"),
    ("Salg i år", "this_year"), ("Salg regnskapsåret 2025", "2025"),
])
def test_a_name_says_which_year_it_is_about(title, period):
    assert fixed_dates.window_of(title, D(2027, 1, 2), D(2026, 12, 30)) == period


def test_per_month_in_a_financial_year_nothing_has_come_from_yet_follows_the_page():
    answer = {"spec": {"metrics": ["n"], "dimensions": [], "grain": "month"}, "window": "book_year"}
    assert shown_period.of_steps(answer, D(2027, 1, 2), D(2026, 12, 30), JULY) == "book_year"
    assert shown_period.of_steps(answer, D(2026, 7, 2), D(2026, 6, 30), JULY) is None


def test_it_is_decided_with_the_rules_and_a_dashboard_can_be_seen_in_it(c, shop, monkeypatch):  # noqa: F811
    project = shop["project"]
    assert "financial year" not in rules.for_model(project)
    board = made(c, "revenue")
    assert seen(c, board, "all")["period"]["book_years"] == []
    editor = {"Authorization": f"Bearer {shop['tokens']['ed']}"}
    ok(c.put("/api/simple/settings/house", json={"year_starts": JULY}, headers=editor))
    assert c.put("/api/simple/settings/house", json={"year_starts": 13}).status_code == 400
    said = rules.for_model(project)
    assert "begins on 1 July" in said and "INTERVAL 6 MONTH" in said and '"book_year"' in said
    monkeypatch.setattr("havn.engine.dashboards.tiles.workspace_today", lambda _config: D(2026, 12, 10))
    got = seen(c, board, "book_year")["period"]
    assert got["id"] == "book_year" and str(got["start"])[:10] == "2026-07-01" and str(got["end"])[:10] == "2027-07-01"
    assert got["book_years"] == ["book_year", "last_book_year"]
    tile = seen(c, board, "book_year")["tiles"]
    [one] = tile.values() if isinstance(tile, dict) else tile
    assert one["from"][:10] >= "2026-07-01" and one["to"][:10] <= "2027-01-01", "a year that is not over is of its months so far"
    house.save(project, {"year_starts": 1})
