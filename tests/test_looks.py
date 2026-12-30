"""The company's look: colours, a font and a way of writing amounts that every dashboard, answer and report uses."""

from __future__ import annotations

import json

import pytest

from havn.engine import looks
from havn.engine.dashboards import themes
from tests.test_simple_api import SLUG, h, serve, world  # noqa: F401 - fixture

BRAND = {"name": "Nordlys", "colors": ["#12355B", "#E4572E", "#8a95a5"], "font": "Brandon Grotesque", "fallback": "serif", "amounts": "thousand"}


def test_a_look_is_kept_in_a_file_that_can_be_read(tmp_path):
    id, kept = looks.save(tmp_path, BRAND)
    looks.choose(tmp_path, id)
    text = looks.path(tmp_path).read_text()
    assert f"company: {id}" in text and "#12355b" in text and "Brandon Grotesque" in text
    company = looks.company(tmp_path)
    assert company["colors"] == ["#12355b", "#e4572e", "#8a95a5"] and company["name"] == "Nordlys"
    looks.delete(tmp_path, id)
    assert looks.company(tmp_path) is None and looks.load(tmp_path)["looks"] == {}


@pytest.mark.parametrize("wrong", [{"name": ""}, {"colors": ["red"]}, {"colors": ["#111111"] * 9}, {"font": "a;} body{x"}, {"amounts": "dozen"},
                                   {"background": "blue"}, {"fallback": "comic"}])
def test_what_makes_no_sense_is_refused(tmp_path, wrong):
    with pytest.raises(looks.LookError):
        looks.save(tmp_path, {**BRAND, **wrong})


def test_there_are_eight_different_colours_however_few_were_chosen():
    for colours in (["#12355b"], BRAND["colors"], [f"#{i}{i}4080" for i in range(10, 18)]):
        palette = looks.palette(colours)
        assert len(palette) == 8 and len(set(palette)) == 8


def test_a_dashboard_stands_on_the_company_another_its_own_or_none(tmp_path):
    first, _ = looks.save(tmp_path, BRAND)
    other, _ = looks.save(tmp_path, {"name": "Sommer", "colors": ["#2e8b57"]})
    looks.choose(tmp_path, first)
    assert looks.of_theme(None, tmp_path)["name"] == "Nordlys"
    assert looks.of_theme({"look": other}, tmp_path)["colors"] == ["#2e8b57"]
    assert not looks.of_theme({"look": looks.NONE}, tmp_path)
    own = looks.of_theme({"colors": ["#ff0000"], "face": "Lato"}, tmp_path)
    assert own["colors"] == ["#ff0000"] and own["font"] == "Lato" and own["amounts"] == "thousand"
    # One that was deleted since is the company's again.
    looks.delete(tmp_path, other)
    assert looks.of_theme({"look": other}, tmp_path)["name"] == "Nordlys"
    assert themes.shown({"theme": {"background": "#ffffff"}}, tmp_path)["base"]["name"] == "Nordlys"
    assert themes.shown({}, None) is None


def test_a_power_bi_theme_is_read_and_what_has_no_place_is_named():
    look, left_out = looks.read_power_bi(json.dumps({
        "name": "Nordlys PBI", "dataColors": ["#12355B", "#E4572E", "#8A95A5"], "background": "#FFFFFF", "foreground": "#1A1A1A",
        "tableAccent": "#E4572E", "maximum": "#000000",
        "textClasses": {"title": {"fontFace": "Brandon Grotesque", "fontSize": 14}, "label": {"fontFace": "Brandon Grotesque"}},
        "visualStyles": {"*": {"*": {"background": [{"show": True}]}}}}))
    assert look["name"] == "Nordlys PBI" and look["colors"] == ["#12355b", "#e4572e", "#8a95a5"]
    # A white page with dark text is what everybody has, and it is dark for those who want it dark.
    assert "background" not in look and "text" not in look and look["accent"] == "#e4572e"
    assert look["font"] == "Brandon Grotesque"
    assert any("visualStyles" in n for n in left_out) and any("maximum" in n for n in left_out)
    sand, _ = looks.read_power_bi(json.dumps({"dataColors": ["#12355B"], "background": "#F3EBDD", "foreground": "#3A2A1A"}))
    assert (sand["background"], sand["text"]) == ("#f3ebdd", "#3a2a1a")
    with pytest.raises(looks.LookError):
        looks.read_power_bi("not json")
    with pytest.raises(looks.LookError):
        looks.read_power_bi("[]")


def _written(widget, columns, types, amounts=("sales", "cost"), how="thousand"):
    return looks.written(widget, columns, types, {"amounts": how}, lambda c: c in amounts)


def test_amounts_are_written_the_way_of_the_look_until_somebody_chooses():
    chart = {"widget_type": "chart", "config": {}}
    assert _written(chart, ["month", "sales", "cost"], ["VARCHAR", "DOUBLE", "DOUBLE"]) == {"displayUnits": "thousands"}
    assert _written({"widget_type": "kpi", "config": {}}, ["sales"], ["DOUBLE"], how="ore") == {"kpiDecimals": 2}
    # A count beside the amounts is no amount, and one scale is one unit.
    assert _written(chart, ["month", "sales", "orders"], ["VARCHAR", "DOUBLE", "BIGINT"]) == {}
    assert _written({"widget_type": "chart", "config": {"numberFormat": "currency"}}, ["month", "sales"], ["VARCHAR", "DOUBLE"]) == {}
    table = {"widget_type": "table", "config": {"columnFormats": {"cost": {"format": "0"}}}}
    assert _written(table, ["name", "sales", "cost", "orders"], ["VARCHAR", "DOUBLE", "DOUBLE", "BIGINT"]) == {
        "columnFormats": {"cost": {"format": "0"}, "sales": {"units": "thousands", "decimals": 0}}}
    assert _written(chart, ["month", "sales"], ["VARCHAR", "DOUBLE"], how="whole") == {}


def test_a_table_never_mixes_thousands_with_numbers_nobody_knows_the_size_of():
    from havn.engine.wizard.numbers import money

    def cells(*columns):
        got = looks.written({"widget_type": "table", "config": {}}, list(columns), ["DOUBLE"] * len(columns), {"amounts": "thousand"},
                            lambda c: money.amount_column(c, "NOK", list(columns)), money.no_amount)
        return sorted(got.get("columnFormats") or {})

    assert cells("actual", "budget", "variance", "variance_pct", "orders") == ["actual", "budget", "variance"]
    assert cells("revenue", "last_year") == ["last_year", "revenue"]
    assert cells("budget", "limits") == [] and cells("actual", "variance") == []


@pytest.fixture
def c(world):  # noqa: F811
    looks.path(world["project"]).unlink(missing_ok=True)
    with serve(world["project"]) as client:
        yield client


def test_what_the_company_looks_like_is_for_an_administrator(c, world):  # noqa: F811
    admin, viewer = h(world, "admin"), h(world, "vi")
    empty = c.get("/api/simple/looks", headers=viewer).json()
    assert empty == {"company": None, "looks": [], "can": {"save": False, "company": False}}
    assert c.put("/api/simple/looks", json={"look": BRAND}, headers=viewer).status_code == 403
    assert c.post("/api/simple/looks/read", json={"text": "{}"}, headers=viewer).status_code == 403
    saved = c.put("/api/simple/looks", json={"look": BRAND, "company": True}, headers=admin).json()
    assert saved["company"] == saved["id"] and len(saved["looks"][0]["palette"]) == 8
    assert c.put("/api/simple/looks/company", json={"id": None}, headers=viewer).status_code == 403
    assert c.delete(f"/api/simple/looks/{saved['id']}", headers=viewer).status_code == 403
    # Everybody sees what it is.
    assert c.get("/api/simple/looks", headers=viewer).json()["looks"][0]["name"] == "Nordlys"
    wrong = c.put("/api/simple/looks?locale=nb", json={"look": {**BRAND, "colors": ["red"]}}, headers=admin)
    assert wrong.status_code == 400 and "farge" in wrong.json()["detail"].lower()


def test_every_dashboard_stands_on_it_in_both_views_and_in_a_link(c, world):  # noqa: F811
    admin = h(world, "admin")
    made = c.post("/api/simple/dashboards", json={"title": "Sales"}, headers=admin).json()["id"]
    assert c.post(f"/api/simple/dashboards/{made}/tiles", json={"answer": SLUG}, headers=admin).status_code == 200
    at = [f"/api/simple/dashboards/{made}", f"/api/dashboards/{made}"]
    assert not any((c.get(a, headers=admin).json().get("theme") or {}).get("base") for a in at)
    c.put("/api/simple/looks", json={"look": BRAND, "company": True}, headers=admin)
    for a in at:
        assert c.get(a, headers=admin).json()["theme"]["base"]["colors"][0] == "#12355b"
    key = c.post(f"/api/simple/share/dashboard/{made}", json={}, headers=admin).json()["path"][3:]
    assert c.get(f"/api/simple/shared/{key}").json()["theme"]["base"]["name"] == "Nordlys"
    key = c.post(f"/api/simple/share/answer/{SLUG}", json={}, headers=admin).json()["path"][3:]
    assert c.get(f"/api/simple/shared/{key}").json()["look"]["name"] == "Nordlys"
    # Colours of its own, and then none of the company's.
    for theme, first in (({"colors": ["#ff0000"]}, "#ff0000"), ({"look": "none"}, None)):
        r = c.patch(f"/api/simple/dashboards/{made}", json={"theme": theme}, headers=admin)
        assert r.status_code == 200, r.text
        shown = [(c.get(a, headers=admin).json()["theme"].get("base") or {}).get("colors", [None])[0] for a in at]
        assert shown == [first, first]


def test_a_tile_writes_its_amounts_that_way_until_it_is_told_otherwise(c, world):  # noqa: F811
    admin = h(world, "admin")
    made = c.post("/api/simple/dashboards", json={"title": "Sales"}, headers=admin).json()["id"]
    c.post(f"/api/simple/dashboards/{made}/tiles", json={"answer": SLUG}, headers=admin)
    c.put("/api/simple/settings/house", json={"currency": "NOK"}, headers=admin)
    c.put("/api/simple/looks", json={"look": BRAND, "company": True}, headers=admin)

    def tile() -> dict:
        return c.get(f"/api/simple/dashboards/{made}", headers=admin).json()["tiles"][0]

    first = tile()
    assert first["unit"] == "kr", first["unit"]
    assert first["usual_amounts"] == "thousand" and first["look"]["amounts"] == "thousand" and "amounts" not in first["chosen"]
    r = c.patch(f"/api/simple/dashboards/{made}/tiles/{first['id']}", json={"look": {"amounts": "whole"}}, headers=admin)
    assert r.status_code == 200, r.text
    own = tile()
    assert own["look"]["amounts"] == "whole" and own["chosen"]["amounts"] == "whole" and own["usual_amounts"] == "thousand"
