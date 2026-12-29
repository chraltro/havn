"""What a new tile takes after the tiles that are on the dashboard already."""

from __future__ import annotations

from havn.engine.dashboards import look

ONE = {"slug": "a", "spec": {"metrics": ["revenue"], "dimensions": ["product"]}}
TWO = {"slug": "b", "spec": {"metrics": ["revenue", "cost"], "dimensions": []}}


def chart(**config) -> dict:
    return {"widget_type": "chart", "config": config}


RED = chart(seriesColors={"margin": "#800020"}, bgColor="#ffe4ec")


def test_a_new_tile_wears_the_colour_most_of_the_board_wears():
    assert look.of_board([RED, RED, chart()], ONE, "bars") == {"bgColor": "#ffe4ec", "seriesColors": {"revenue": "#800020"}}
    # Of several numbers each has a shade of it, or there would be nothing to tell them apart by.
    assert look.of_board([RED], TWO, "line") == {"bgColor": "#ffe4ec", "palette": ["#800020"]}


def test_it_is_as_usual_where_the_board_has_no_colour_of_its_own():
    assert look.of_board([], ONE, "bars") == {}
    assert look.of_board([RED, chart(), chart()], ONE, "bars") == {}
    # One colour per name is that chart's own, not the board's.
    assert look.of_board([chart(seriesColors={"Bor": "#800020", "Drill": "#112233"})], ONE, "bars") == {}


def test_an_answer_that_was_asked_for_in_a_colour_keeps_it():
    own = {**ONE, "chart": {"look": {"colors": [{"of": "revenue", "color": "blue"}]}}}
    assert look.of_board([RED], own, "bars") == {"bgColor": "#ffe4ec"}


def test_the_number_of_a_tile_can_be_very_large():
    settings, _ = look.read({"text": "huge"}, ONE)
    assert settings == {"textSize": "huge"}
    assert look.misplaced(settings, "figure", ONE) == []
    assert look.misplaced(settings, "table", ONE) == ["text"]
    assert look.said(settings, ONE, "nb") == ["Veldig stor tekst"]
