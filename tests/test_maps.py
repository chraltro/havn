"""Maps: which place a name is, where it is drawn, and when a map is offered."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from havn.engine.dashboards import forms, look, pictures
from havn.geo.drawing import map_of, path
from havn.geo.gazetteer import areas, group, level_of, locate, looks_like_places
from havn.geo.groups import CONTINENTS, GROUPS, joined


def called(names, **how) -> list[str | None]:
    return [p and f"{p.level}:{p.name}:{p.country}" for p in locate(names, **how)[0]]


@pytest.mark.parametrize("names, column, want", [
    (["Oslo", "Bergen"], "city", ["town:Oslo:NO", "town:Bergen:NO"]),
    (["NO", "se", "Tyskland", "DEU"], "country", ["Norway:NO", "Sweden:SE", "Germany:DE", "Germany:DE"]),
    (["0301", "4601"], "kommune", ["municipality:Oslo:NO", "municipality:Bergen:NO"]),
    (["Vestland", "Trøndelag"], "fylke", ["region:Vestland:NO", "region:Trøndelag:NO"]),
    (["Blaablarg"], "city", [None]),
    (["Europa", "Asia", "Nord-Amerika", "Australia"], "verdensdel",
     ["continent:Europe:", "continent:Asia:", "continent:North America:", "continent:Oceania:"]),
    (["Norden", "Midtøsten", "EMEA", "eu"], "region",
     ["continent:Nordics:", "continent:Middle East:", "continent:EMEA:", "continent:EU:"]),
    (["Norway", "Asia"], "market", ["country:Norway:NO", "continent:Asia:"]),
])
def test_a_name_is_the_place_its_column_says(names, column, want):
    for got, place in zip(called(names, column=column), want):
        assert got == place if place is None else got.endswith(place)


def test_a_number_is_a_municipality_or_a_postcode_by_its_column():
    assert locate(["0301"], column="kommunenummer")[1] == "municipality"
    assert locate(["0301"], column="postnummer")[1] == "postcode"


def test_the_country_beside_a_town_tells_which_one_it_is():
    assert [p.country for p in locate(["Paris", "Paris"], within=["US", "FR"])[0]] == ["US", "FR"]


@pytest.mark.parametrize("column, level", [
    ("customer_country", "country"), ("land", "country"), ("landing_page", None), ("poststed", "town"), ("amount", None),
])
def test_a_column_says_what_it_holds(column, level):
    assert level_of(column) == level


def test_a_map_is_offered_for_places_and_not_for_other_names():
    assert looks_like_places(["Oslo", "Bergen", "Sted 4 på Østlandet"], "city")
    assert not looks_like_places(["Nice", "Good", "Bad"], "review")
    assert not looks_like_places(["Consulting", "Hardware"], "department")
    assert not looks_like_places(["1", "2", "3"], "rating")


def test_towns_are_points_and_can_be_counted_in_the_county_they_are_in():
    towns = map_of(["Oslo", "Bergen", "Voss"], column="city")
    assert [m.area for m in towns.marks] == [None] * 3 and towns.level == "town"
    assert all(0 <= m.x <= towns.width and 0 <= m.y <= towns.height for m in towns.marks)
    counties = map_of(["Oslo", "Bergen", "Voss"], column="city", by="region")
    oslo, bergen, voss = (m.area for m in counties.marks)
    assert bergen == voss != oslo and all(m.rings for m in counties.marks)


def test_places_and_countries_are_counted_in_the_continent_they_are_in():
    asked = ["Oslo", "Paris", "Tokyo", "Lima", "Nicosia", "Sydney", "Cayenne"]
    assert [m.name for m in map_of(asked, column="city", by="continent").marks] == [
        "Europe", "Europe", "Asia", "South America", "Europe", "Oceania", "South America"]
    assert [m.name for m in map_of(["Norge", "Brasil", "Kina"], by="continent").marks] == ["Europe", "South America", "Asia"]


def test_a_group_of_countries_is_one_area_without_the_borders_inside_it():
    # Two squares with a side in common, and one apart from them.
    left, right, far = (0, 0, 2, 0, 2, 2, 0, 2), (2, 0, 4, 0, 4, 2, 2, 2), (9, 9, 10, 9, 10, 10)
    assert sorted(len(r) // 2 for r in joined([left, right, far])) == [3, 6]
    countries = (next(a for a in areas("country") if a.id == code) for code in ("NO", "SE", "DK"))
    assert sum(map(len, group("scandinavia").rings)) < sum(len(r) for c in countries for r in c.rings)


def test_every_group_has_countries_and_lies_on_a_map_of_its_own():
    # The whole world is drawn without the Antarctic.
    for one in (*CONTINENTS[:-1], *GROUPS):
        found = map_of([one.name], level="continent")
        assert found.marks[0].rings and not found.unknown, one.name
        assert 0 <= found.marks[0].x <= found.width and 0 <= found.marks[0].y <= found.height, one.name


def test_north_is_up_and_the_world_can_be_shown_whole():
    near = map_of(["Tromsø", "Oslo"], column="city")
    assert near.marks[0].y < near.marks[1].y
    world = map_of(["Oslo", "Sydney"], column="city")
    assert world.width > world.height * 1.5 and world.marks[0].x < world.marks[1].x
    assert map_of(["Oslo"], column="city", view="world").width == pytest.approx(world.width)


def test_points_of_the_rows_themselves_are_drawn_without_knowing_their_names():
    found = map_of(["Shop A", "Shop B", "Shop C"], points=[(59.9, 10.7), (60.4, 5.3), (None, None)])
    assert [m.at for m in found.marks] == [0, 1] and found.unknown == [2]
    assert "GeoNames" not in found.credit


def test_whoever_the_data_is_from_is_named():
    assert map_of(["Oslo"], column="kommune").credit == "Kartverket, Natural Earth"
    assert "GeoNames" in map_of(["Oslo"], column="city").credit
    assert map_of(["Spain"], column="country").credit == "Natural Earth"


def test_outlines_are_written_in_steps():
    assert path([[0.2, 0.1, 10, 0, 10.2, 0.1, 10, 9.6]]) == "M0 0l10 0 0 10z"


@pytest.fixture
def client(tmp_path):
    from havn.server.routes.geo import router
    from fastapi import FastAPI

    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


def test_the_map_of_a_chart_is_fetched_and_its_limits_hold(client):
    got = client.post("/api/geo/map", json={"names": ["Norge", "Spania", "Nowhere"], "column": "land"}).json()["map"]
    assert [m["nb"] for m in got["marks"]] == ["Norge", "Spania"] and got["unknown"] == [2]
    assert set(got["areas"]) == {m["area"] for m in got["marks"]}
    assert client.post("/api/geo/map", json={"names": ["Blaablarg"]}).json() == {"map": None}
    assert client.post("/api/geo/map", json={"names": ["x"] * 1001}).status_code == 422
    assert client.post("/api/geo/map", json={"names": ["Oslo"], "points": [[1, 2], [3, 4]]}).status_code == 400


def drawn(names: list, x: str = "city") -> dict:
    return {"form": "bars", "x": x, "adds": True, "rows": [[n, 1] for n in names]}


def test_a_chart_of_names_that_are_no_places_stays_bars_and_says_why():
    assert pictures.as_way(drawn(["Oslo", "Blaablarg"]), "map")["kind"] == "map"
    refused = pictures.as_way(drawn(["Ola Nordmann", "Fjell og Fjord AS"], "customer"), "map")
    assert refused["not_as"] == "map" and "kind" not in refused


def test_the_menu_has_a_map_only_where_the_names_are_places():
    shape = {"spec": {"metrics": ["m"], "dimensions": ["city"]}}
    ways = forms.ways_for(shape)
    assert "map" in ways
    assert "map" in forms.offered(ways, shape, "bars", drawn(["Oslo", "Bergen"]))
    shape = {"spec": {"metrics": ["m"], "dimensions": ["color"]}}
    assert "map" not in forms.offered(ways, shape, "bars", drawn(["Red", "Blue"], "color"))
    # What somebody has chosen is not taken out of its own menu.
    assert "map" in forms.offered(ways, shape, "map", drawn(["Red", "Blue"], "color"))


def test_what_a_map_shows_can_be_said_in_words():
    shape = {"spec": {"metrics": ["m"], "dimensions": ["city"]}}
    said = {"map_view": "nordics", "map_by": "region", "map_names": False}
    settings, unread = look.read(said, shape)
    assert settings == {"mapView": "nordics", "mapBy": "region", "mapNames": False} and not unread
    assert look.misplaced(settings, "bars", shape) == []
    assert set(look.misplaced(settings, "pie", shape)) == set(said)
