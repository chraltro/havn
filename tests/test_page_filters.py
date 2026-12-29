"""A filter that stands on the page: where it is, what it starts with, who follows it, and who may see its value."""

from __future__ import annotations

import datetime as dt
import json

import pytest

from havn.engine.dashboards.filter_choices import in_words, starting
from tests.test_dashboard_sharing import _h, _public, client, dashboard, project  # noqa: F401

TODAY = dt.date(2026, 11, 20)


@pytest.fixture
def c(client, project):  # noqa: F811
    from havn.server.deps import _clear_config_cache

    config = project / "project.yml"
    config.write_text(config.read_text(encoding="utf-8") + "simple_view:\n  enabled: true\n  locale: en\n", encoding="utf-8")
    _clear_config_cache()
    client.headers.update(_h(project, "ada"))
    return client


def ok(r):
    assert r.status_code == 200, r.text
    return r.json()


def filters_of(c, d: str) -> list[dict]:
    """The filters, without the second one on the same column."""
    return [f for f in ok(c.get(f"/api/dashboards/{d}"))["filters"] if f["id"] != "f_multi"]


def put(c, d: str, **more) -> dict:
    """The dashboard with its filter on the region changed."""
    return ok(c.put(f"/api/dashboards/{d}", json={"filters": [{**f, **more} if f["id"] == "f_region" else f for f in filters_of(c, d)]}))


def drawn(of: dict) -> list[dict]:
    return [w for w in of["widgets"] if w["widget_type"] == "filter"]


def total(c, d: str, **params) -> float:
    [tile] = [x for x in ok(c.get(f"/api/simple/dashboards/{d}", params=params))["tiles"] if x["title"] == "Revenue"]
    return tile["result"]["rows"][0][0]


def test_starting_values_are_read_with_the_days():
    kinds = [{"column": "day", "type": "date_range", "start": "this_quarter"}, {"column": "a", "type": "dropdown", "start": "x"},
             {"column": "n", "type": "number_range", "start": {"min": 3}}, {"column": "bad", "type": "date_range", "start": "x"}, {"column": "no", "type": "dropdown"}]
    assert starting(kinds, TODAY) == {"day": {"from": "2026-10-01", "to": "2026-11-20"}, "a": "x", "n": {"min": 3, "max": None}}
    assert starting([{"column": "day", "type": "date_range", "start": "last_7"}], TODAY)["day"]["from"] == "2026-11-13"


@pytest.mark.parametrize("of,value,nb,en", [
    ({"type": "multi_select"}, list("abcdefg"), "X: a, b, c, d, e og 2 til", "X: a, b, c, d, e and 2 more"),
    ({"type": "number_range"}, {"min": 1200, "max": None}, "X: fra 1\u00a0200", "X: from 1,200"),
    ({"type": "date_range"}, {"from": "2026-01-01", "to": "2026-02-03"}, "X: 1. jan. 2026 til 3. feb. 2026", "X: 1 Jan 2026 to 3 Feb 2026"),
    ({"type": "toggle"}, True, "X: ja", "X: yes"),
    ({"type": "dropdown"}, None, "X: skjult for deg", "X: hidden from you"),
])
def test_what_is_chosen_is_said_in_words(of, value, nb, en):
    assert [in_words({"label": "X", **of}, value, lang) for lang in ("nb", "en")] == [nb, en]


def test_a_filter_is_put_on_the_page_and_back_in_the_strip(c, dashboard):  # noqa: F811
    d = dashboard["id"]
    before = len(ok(c.get(f"/api/dashboards/{d}"))["widgets"])
    got = put(c, d, shown="buttons", place="page")
    [w] = drawn(got)
    assert w["config"]["filter"] == "f_region" and len(got["widgets"]) == before + 1
    # Where it stands is kept with the widget, not twice.
    assert next(f for f in got["filters"] if f["id"] == "f_region")["shown"] == "buttons" and "place" not in str(got["filters"])
    [tile] = [t for t in ok(c.get(f"/api/simple/dashboards/{d}"))["tiles"] if t.get("filter")]
    assert tile["title"] == "Region" and tile["filter"]["shown"] == "buttons" and "SELECT" not in str(tile)
    # Saving the filters again leaves it where it is.
    assert [x["id"] for x in drawn(put(c, d, place="page"))] == [w["id"]]
    assert [x["id"] for x in drawn(put(c, d))] == [w["id"]]
    assert not drawn(put(c, d, place="strip")) and len(filters_of(c, d)) == 3
    # One press of Undo is one change of the filters.
    ok(c.post(f"/api/dashboards/{d}/undo", json={}))
    assert len(drawn(ok(c.get(f"/api/dashboards/{d}")))) == 1
    # A filter that is taken away takes its box with it.
    got = ok(c.put(f"/api/dashboards/{d}", json={"filters": [f for f in filters_of(c, d) if f["id"] != "f_region"]}))
    assert not drawn(got)


def test_it_starts_with_a_value_until_somebody_empties_it(c, dashboard):  # noqa: F811
    d = dashboard["id"]
    everything = total(c, d)
    got = put(c, d, start="north")
    assert got["starts"] == {"region": "north"} and ok(c.get(f"/api/dashboards/{d}"))["starts"] == {"region": "north"}
    north = total(c, d)
    assert north == 1100 and everything == 2100
    page = ok(c.get(f"/api/simple/dashboards/{d}"))
    assert page["starts"] == {"region": "north"} and page["said"] == ["Region: north"]
    assert total(c, d, picked=json.dumps({"filters": {"region": ""}})) == everything
    assert total(c, d, picked=json.dumps({"filters": {"region": "south"}})) == 1000
    # Another choice leaves this one as it starts.
    assert total(c, d, picked=json.dumps({"filters": {"revenue": {"min": 100}}})) == sum(range(100, 201, 20))


def test_a_link_opens_with_it_and_can_be_emptied(c, client, project, dashboard):  # noqa: F811
    d = dashboard["id"]
    put(c, d, start="north")
    key = _public(client, project, dashboard)["token"]
    assert ok(c.get(f"/api/published/{key}"))["dashboard"]["starts"] == {"region": "north"}

    def revenue(filters: dict) -> float:
        return ok(c.post(f"/api/published/{key}/query", json={"filters": filters}))["results"][dashboard["kpi"]]["rows"][0][0]

    assert [revenue({}), revenue({"region": ""}), revenue({"region": "south"})] == [1100, 2100, 1000]


def test_a_name_the_reader_may_not_see_is_not_told(c, client, project, dashboard):  # noqa: F811
    d = dashboard["id"]
    one = {"id": "f_mail", "label": "Mail", "type": "dropdown", "column": "email", "start": "user2@example.com",
           "options_sql": "SELECT DISTINCT email FROM landing.customers ORDER BY 1", "place": "page"}
    ok(c.put(f"/api/dashboards/{d}", json={"filters": [*filters_of(c, d), one]}))
    mine = ok(c.get(f"/api/simple/dashboards/{d}"))
    assert mine["starts"] == {"email": "user2@example.com"}
    theirs = c.get(f"/api/simple/dashboards/{d}", headers=_h(project, "vic"))
    assert theirs.status_code == 200 and "user2@" not in theirs.text
    [tile] = [t for t in theirs.json()["tiles"] if t.get("filter")]
    assert tile["filter"]["unseen"] and tile["filter"]["value"] is None and theirs.json()["starts"] == {"email": None}
    key = _public(client, project, dashboard)["token"]
    assert "user2@" not in c.get(f"/api/published/{key}").text


def test_the_figures_that_do_not_follow_are_chosen_with_the_filter(c, dashboard):  # noqa: F811
    d, kpi = dashboard["id"], dashboard["kpi"]
    got = put(c, d, start="north", ignored_by=[kpi])
    assert {w["id"]: (w["config"].get("ignores") or {}).get("filters") for w in got["widgets"]}[kpi] == ["region"]
    assert total(c, d) == 2100
    # Saying nothing of it changes nothing.
    put(c, d)
    assert total(c, d) == 2100
    got = put(c, d, ignored_by=[])
    assert "ignores" not in next(w for w in got["widgets"] if w["id"] == kpi)["config"] and total(c, d) == 1100


def test_how_far_a_range_goes_is_read(c, dashboard):  # noqa: F811
    d = dashboard["id"]
    ok(c.put(f"/api/dashboards/{d}", json={"filters": [{**f, "table": "landing.customers", "shown": "slider"} if f["id"] in ("f_rev", "f_signup") else f for f in filters_of(c, d)]}))
    at = f"/api/simple/dashboards/{d}/filters"
    assert ok(c.get(f"{at}/f_rev/options")) == {"options": [], "low": 10.0, "high": 200.0}
    assert ok(c.get(f"{at}/f_signup/options")) == {"options": [], "low": "2024-01-02", "high": "2024-01-21"}


def test_a_report_says_what_its_dashboard_opens_with(c, project, dashboard):  # noqa: F811
    from havn.engine.governed_query import QueryIdentity
    from havn.engine.report_render import render_html
    from havn.engine.reports import collect_report_data
    from havn.server.deps import _get_shared_conn

    d = dashboard["id"]
    put(c, d, start="north", place="page")
    conn = _get_shared_conn()
    data = collect_report_data(conn, {"dashboard_id": d, "name": "Weekly"}, QueryIdentity(username="ada", role="admin"))
    assert data["chosen"] == ["Region: north"] and "Region: north" in render_html(data)
    assert not [w for w in data["widgets"] if w["widget_type"] == "filter"]
    data = collect_report_data(conn, {"dashboard_id": d, "name": "Weekly", "filters": {"region": "south"}}, QueryIdentity(username="ada", role="admin"))
    assert data["chosen"] == ["Region: south"]


def test_a_report_can_be_of_everything_when_the_dashboard_starts_with_something(c, dashboard):  # noqa: F811
    d = dashboard["id"]
    put(c, d, start="north")
    made = ok(c.post("/api/reports", json={"name": "All", "dashboard_id": d, "recipients": {"email": ["a@example.com"]}, "filters": {"region": None}}))
    assert made["filters"] == {"region": None}
    assert ok(c.post("/api/reports", json={"name": "As it opens", "dashboard_id": d, "recipients": {"email": ["a@example.com"]}}))["filters"] == {}
