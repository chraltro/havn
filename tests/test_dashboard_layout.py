"""Where the widgets of a dashboard stand: the grid both views share."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from havn.engine.dashboards import layout

#: What the browser does with the same moves; ``gridLayout.test.js`` reads the file too.
MOVES = json.loads((Path(__file__).parent / "dashboard_moves.json").read_text())


def at(x, y, w=8, h=5):
    return {"x": x, "y": y, "w": w, "h": h}


def order(places):
    return "".join(sorted(places, key=lambda k: (places[k]["y"], places[k]["x"])))


def covered(places):
    return [(a, b) for a in places for b in places if a < b and layout._meet(places[a], places[b])]


@pytest.mark.parametrize("n", range(len(MOVES)))
def test_a_move_ends_where_the_browser_showed_it(n):
    m = MOVES[n]
    assert layout.put(m["places"], m["id"], m["to"], set(m["locked"])) == m["now"]


ROWS = {"a": at(1, 1), "b": at(9, 1), "c": at(17, 1), "d": at(1, 6, 16), "e": at(17, 6), "f": at(1, 11, 24)}


def test_a_line_across_the_page_moved_to_the_top_leaves_no_hole():
    places = {"a": {"x": 1, "y": 1, "w": 14, "h": 12}, "b": {"x": 15, "y": 1, "w": 10, "h": 12}, "line": {"x": 1, "y": 13, "w": 24, "h": 2}}
    now = layout.moved_to(places, "line", 0)
    assert {k: p["y"] for k, p in now.items()} == {"line": 1, "a": 3, "b": 3}
    lower = {k: {**p, "y": p["y"] + 10} for k, p in places.items()}
    assert layout.moved_to(lower, "line", 0)["line"]["y"] == 1


@pytest.mark.parametrize("widget", ROWS)
@pytest.mark.parametrize("index", range(6))
def test_a_widget_moved_to_a_number_stands_there_and_covers_nothing(widget, index):
    now = layout.moved_to(ROWS, widget, index)
    assert covered(now) == []
    assert {k: (p["w"], p["h"]) for k, p in now.items()} == {k: (p["w"], p["h"]) for k, p in ROWS.items()}
    was = order(ROWS)
    if index < was.index(widget):
        # There, or on a row of its own above the one that stood there.
        row = [i for i, k in enumerate(was) if ROWS[k]["y"] == ROWS[was[index]]["y"]]
        assert order(now).index(widget) in (index, row[0])


def test_widgets_of_one_size_change_places():
    now = layout.moved_to(ROWS, "c", 0)
    assert (order(now)[:3], now["c"], now["a"]) == ("cab", at(1, 1), at(9, 1)) and now["d"] == ROWS["d"]


def test_wider_than_the_room_beside_its_neighbours_it_goes_under_them():
    now = layout.resized({"a": at(1, 1, 16), "b": at(17, 1), "c": at(1, 6, 24)}, "b", 16, 5)
    assert now == {"a": at(1, 1, 16), "b": at(1, 6, 16), "c": at(1, 11, 24)}
    # To the left where nothing stands there.
    assert layout.resized({"b": at(17, 1)}, "b", 16, 5) == {"b": at(9, 1, 16)}


def test_what_is_added_stands_last_and_on_nothing():
    here = list(ROWS.values())
    assert layout.at_the_end(here, 24, 6) == at(1, 16, 24, 6)
    # Several that come together stand beside each other.
    first = layout.at_the_end(here, 8, 4)
    assert layout.at_the_end([*here, first], 8, 4, [first]) == at(9, 16, 8, 4)
    assert layout.at_the_end([], 24, 6) == at(1, 1, 24, 6)


def test_rows_that_hold_nothing_are_closed():
    rest = {k: p for k, p in ROWS.items() if k not in "de"}
    assert layout.closed(rest, at(1, 6, 24))["f"]["y"] == 6
    assert layout.closed({k: p for k, p in ROWS.items() if k != "d"}, ROWS["d"]) == {k: p for k, p in ROWS.items() if k != "d"}


def test_pages():
    d = {"settings": {"pages": [{"id": "p1", "name": "One"}, {"id": "p2"}]},
         "widgets": [{"id": i, "position": at(1, 1), "config": {"page_id": p} if p else {}} for i, p in (("a", "p2"), ("b", None), ("c", "gone"))]}
    assert [w["id"] for w in layout.in_reading_order({**d, "widgets": layout.on_pages(d)})] == ["b", "a"]
    assert [w["id"] for w in layout.on_no_page(d)] == ["c"]
    assert layout.pages_of({"settings": {}}) == [{"id": "main", "name": "Main"}]
