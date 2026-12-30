"""Two people save the same thing: whoever comes last is shown both versions, and nothing is lost unseen."""

from __future__ import annotations

import pytest

from tests.test_simple_api import SLUG, h, serve, world  # noqa: F401


@pytest.fixture
def c(world):  # noqa: F811
    with serve(world["project"]) as client:
        yield client


def as_(world, who: str, page: str, **more) -> dict:  # noqa: F811
    return {**h(world, who), "X-Havn-Page": page, **{f"X-Havn-{k.title()}": str(v) for k, v in more.items()}}


def ok(r):
    assert r.status_code == 200, r.text
    return r.json()


def clash(r) -> dict:
    assert r.status_code == 409, r.text
    return r.json()["clash"]


@pytest.fixture
def board(c, world):  # noqa: F811
    d = ok(c.post("/api/dashboards", json={"name": "Ours", "settings": {"simple": True}}, headers=h(world, "admin")))["id"]
    ids = [ok(c.post(f"/api/dashboards/{d}/widgets", headers=h(world, "admin"),
                     json={"widget_type": "kpi", "title": t, "source": "sql", "sql_query": "SELECT 1 AS a", "position": {"x": 1, "y": 1, "w": 4, "h": 2}}))["id"] for t in ("One", "Two")]
    yield d, ids
    c.delete(f"/api/dashboards/{d}", headers=h(world, "admin"))


def rev(c, world, d) -> int:  # noqa: F811
    return ok(c.get(f"/api/dashboards/{d}", headers=h(world, "admin")))["steps"]["rev"]


def named(c, world, d, w) -> str:  # noqa: F811
    return next(x["title"] for x in ok(c.get(f"/api/dashboards/{d}", headers=h(world, "admin")))["widgets"] if x["id"] == w)


@pytest.mark.parametrize("at", ["/api/simple/dashboards/{d}/tiles/{w}", "/api/dashboards/{d}/widgets/{w}"])
def test_two_who_name_the_same_tile(c, world, board, at):  # noqa: F811
    d, (one, two) = board
    seen = rev(c, world, d)
    method = "patch" if "simple" in at else "put"

    def name(who, page, title, w=one, **more):
        return getattr(c, method)(at.format(d=d, w=w), json={"title": title}, headers=as_(world, who, page, seen=seen, **more))

    ok(name("admin", "a" * 8, "Sales"))
    # The page that made the first change has seen it, whatever number it sends.
    ok(name("admin", "a" * 8, "Sales in all"))
    said = clash(name("ed", "b" * 8, "Turnover"))
    [change] = said["changes"]
    assert (change["what"], change["theirs"], change["yours"]) == ("title", "Sales in all", "Turnover")
    assert said["who"] == "admin" and said["at"]
    assert named(c, world, d, one) == "Sales in all"
    # The other tile is not what they disagree about.
    got = ok(name("ed", "b" * 8, "Costs", w=two))
    assert got["steps"]["others"]["who"] == "admin"
    # A third change in between is a new clash; the version that was shown is not the one that would go.
    ok(name("admin", "a" * 8, "Sales, all of it"))
    again = clash(name("ed", "b" * 8, "Turnover", over=said["token"]))
    assert again["changes"][0]["theirs"] == "Sales, all of it"
    ok(name("ed", "b" * 8, "Turnover", over=again["token"]))
    assert named(c, world, d, one) == "Turnover"


def test_the_same_person_in_two_tabs_is_asked_too(c, world, board):  # noqa: F811
    d, (one, _) = board
    seen = rev(c, world, d)
    at = f"/api/dashboards/{d}/widgets/{one}"
    ok(c.put(at, json={"title": "Left"}, headers=as_(world, "ed", "left0000", seen=seen)))
    clash(c.put(at, json={"title": "Right"}, headers=as_(world, "ed", "right000", seen=seen)))
    # Agreeing is no clash, and a program that says nothing writes as before.
    ok(c.put(at, json={"title": "Left"}, headers=as_(world, "ed", "right000", seen=seen)))
    ok(c.put(at, json={"title": "Program"}, headers=h(world, "ed")))
    assert named(c, world, d, one) == "Program"


def test_a_tile_that_is_taken_away_is_said_with_who(c, world, board):  # noqa: F811
    d, (one, two) = board
    seen = rev(c, world, d)
    ok(c.delete(f"/api/simple/dashboards/{d}/tiles/{two}", headers=as_(world, "admin", "a" * 8, seen=seen)))
    steps = f"/api/simple/dashboards/{d}/steps?locale=en&seen={seen}&page="
    others = ok(c.get(steps + "bbbbbbbb", headers=h(world, "ed")))["others"]
    assert others["who"] == "admin" and "Two" in others["what"] and not others["undone"]
    assert "others" not in ok(c.get(steps + "aaaaaaaa", headers=h(world, "admin")))


def test_undo_is_there_after_a_restart(c, world, board):  # noqa: F811
    import havn.server.deps as deps

    d, (one, _) = board
    ok(c.patch(f"/api/simple/dashboards/{d}/tiles/{one}", json={"title": "New"}, headers=h(world, "admin")))
    deps.reset_shared_conn()
    ok(c.post(f"/api/simple/dashboards/{d}/undo", headers=h(world, "admin")))
    assert named(c, world, d, one) == "One"


def test_an_answer_keeps_what_was_saved_meanwhile(c, world):  # noqa: F811
    at = f"/api/simple/answers/{SLUG}?locale=en"
    before = ok(c.get(at, headers=h(world, "admin")))
    text = (before["explanation"] or {}).get("text", "")
    ok(c.patch(at, json={"text": "Called them.", "was": {"text": text}}, headers=as_(world, "admin", "a" * 8)))
    said = clash(c.patch(at, json={"text": "Not called.", "was": {"text": text}}, headers=as_(world, "ed", "b" * 8)))
    assert said["changes"] == [{"what": "text", "theirs": "Called them.", "yours": "Not called."}] and said["who"] == "admin"
    assert ok(c.get(at, headers=h(world, "admin")))["explanation"]["text"] == "Called them."
    ok(c.patch(at, json={"text": "Not called.", "was": {"text": text}}, headers=as_(world, "ed", "b" * 8, over=said["token"])))
    assert ok(c.get(at, headers=h(world, "admin")))["explanation"]["text"] == "Not called."
    # The name is another thing.
    ok(c.patch(at, json={"title": before["answer"]["title"] + " now", "was": {"title": before["answer"]["title"]}}, headers=as_(world, "admin", "a" * 8)))
    clash(c.patch(at, json={"title": "Else", "was": {"title": before["answer"]["title"]}}, headers=as_(world, "ed", "b" * 8)))
    ok(c.patch(at, json={"title": before["answer"]["title"], "text": ""}, headers=h(world, "admin")))


def test_the_rules_are_joined_line_by_line(c, world):  # noqa: F811
    at, admin = "/api/simple/rules?locale=en", h(world, "admin")
    was = {"words": [{"word": "sales", "means": "without VAT"}], "groups": []}
    ok(c.put(at, json=was, headers=admin))
    ok(c.put(at, json={**was, "words": [*was["words"], {"word": "crew", "means": "the installers"}], "was": was}, headers=as_(world, "admin", "a" * 8)))
    # Another line: both are kept.
    got = ok(c.put(at, json={**was, "words": [*was["words"], {"word": "site", "means": "a project"}], "was": was}, headers=as_(world, "admin", "b" * 8)))
    assert {w["word"] for w in got["words"]} == {"sales", "crew", "site"}
    # The same line: asked.
    ok(c.put(at, json={"words": [{"word": "sales", "means": "with VAT"}], "groups": [], "was": was}, headers=as_(world, "admin", "a" * 8)))
    said = clash(c.put(at, json={"words": [{"word": "sales", "means": "invoiced"}], "groups": [], "was": was}, headers=as_(world, "admin", "b" * 8)))
    assert said["changes"] == [{"what": "words:sales", "theirs": "with VAT", "yours": "invoiced"}]
    assert {w["word"]: w["means"] for w in ok(c.get(at, headers=admin))["words"]}["sales"] == "with VAT"
    ok(c.put(at, json={"words": [], "groups": []}, headers=admin))


def test_a_setting_and_the_name_of_a_source(c, world):  # noqa: F811
    at = "/api/simple/settings/house?locale=en"
    ok(c.put(at, json={"smallest_group": 7, "was": {"smallest_group": 5}}, headers=as_(world, "admin", "a" * 8)))
    assert clash(c.put(at, json={"smallest_group": 9, "was": {"smallest_group": 5}}, headers=as_(world, "admin", "b" * 8)))["changes"][0]["theirs"] == 7
    ok(c.put(at, json={"smallest_group": 5}, headers=h(world, "admin")))


def test_the_comment_in_a_report(c, world):  # noqa: F811
    made = ok(c.post("/api/simple/reports?locale=en", json={"title": "Board", "answers": [SLUG], "period": "month:2026-11"}, headers=h(world, "ed")))
    at = f"/api/simple/reports/{made['id']}?locale=en"
    ok(c.patch(at, json={"comments": {SLUG: "Good."}, "was": {f"comment:{SLUG}": ""}}, headers=as_(world, "admin", "a" * 8)))
    # The summary is another box.
    ok(c.patch(at, json={"summary": "All well.", "was": {"summary": ""}}, headers=as_(world, "ed", "b" * 8)))
    said = clash(c.patch(at, json={"comments": {SLUG: "Bad."}, "was": {f"comment:{SLUG}": ""}}, headers=as_(world, "ed", "b" * 8)))
    assert said["changes"][0]["theirs"] == "Good."
    now = ok(c.get(at, headers=h(world, "ed")))
    assert now["summary"] == "All well." and now["sections"][0]["comment"] == "Good."


def test_an_engineers_report_schedule(c, world, board):  # noqa: F811
    d, _ = board
    made = ok(c.post("/api/reports", json={"name": "Weekly", "dashboard_id": d, "schedule": "0 7 * * 1", "recipients": {"email": ["a@b.no"], "slack": []}, "formats": ["pdf"]}, headers=h(world, "admin")))
    at = f"/api/reports/{made['id']}"
    ok(c.put(at, json={"name": "Every week", "was": {"name": "Weekly"}}, headers=as_(world, "admin", "a" * 8)))
    clash(c.put(at, json={"name": "Mondays", "was": {"name": "Weekly"}}, headers=as_(world, "admin", "b" * 8)))
    ok(c.put(at, json={"schedule": "0 8 * * 1", "was": {"schedule": "0 7 * * 1"}}, headers=as_(world, "admin", "b" * 8)))
    c.delete(at, headers=h(world, "admin"))
