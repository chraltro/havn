"""What is done to a dashboard as a whole: copied, deleted and brought back, dressed, dated, with texts and pictures of one's own."""

from __future__ import annotations

import base64
import struct
import zlib
from datetime import date, timedelta

import pytest
from test_dashboard_tiles import c, made, ok, seen, shop  # noqa: F401 - the fixtures

from havn.engine.dashboards import stills, store, themes


def chunk(kind: bytes, body: bytes) -> bytes:
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))


def png(*extra: tuple[bytes, bytes], side: int = 1) -> bytes:
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", side, side, 8, 2, 0, 0, 0)) + b"".join(
        chunk(*x) for x in extra) + chunk(b"IDAT", zlib.compress(b"\0\xff\0\0")) + chunk(b"IEND", b"")


def jpeg(*extra: tuple[int, bytes]) -> bytes:
    def part(kind: int, body: bytes) -> bytes:
        return bytes([0xFF, kind]) + struct.pack(">H", len(body) + 2) + body

    return b"\xff\xd8" + b"".join(part(*x) for x in extra) + part(0xC0, b"\x08\x00\x01\x00\x01\x01\x01\x11\x00") + part(
        0xDA, b"\x01\x01\x00\x00\x3f\x00") + b"\x12\x34\xff\xd9"


def uri(data: bytes, kind: str = "image/png") -> str:
    return f"data:{kind};base64,{base64.b64encode(data).decode()}"


def test_a_picture_is_kept_without_what_a_camera_or_a_program_wrote_in_it():
    dirty = png((b"tEXt", b"Comment\0where I live"), (b"eXIf", b"gps"))
    assert stills.cleaned(uri(dirty)) == uri(png())
    dirty = jpeg((0xE1, b"Exif\0\0gps here"), (0xFE, b"a comment"))
    assert stills.cleaned(uri(dirty + b"<script>", "image/jpeg")) == uri(jpeg(), "image/jpeg")
    # What it says it is does not count, only what it is.
    assert stills.cleaned(uri(png(), "image/jpeg")) == uri(png())


@pytest.mark.parametrize("given,why", [
    (uri(b"<svg xmlns='http://www.w3.org/2000/svg'/>", "image/svg+xml"), "picture.kind"),
    (uri(b"<svg/>"), "picture.kind"),
    ("https://example.com/a.png", "picture.kind"),
    (uri(png()[:-20]), "picture.wrong"),
    (uri(png(side=100_000)), "picture.wrong"),
    (uri(b"\xff\xd8\xff" + b"\0" * 40, "image/jpeg"), "picture.wrong"),
    ("data:image/png;base64,####", "picture.wrong"),
    (uri(b"\x89PNG\r\n\x1a\n" + b"\0" * (stills.MOST_BYTES + 10)), "picture.large"),
])
def test_what_is_not_a_picture_is_refused(given, why):
    with pytest.raises(stills.PictureError, match=why):
        stills.cleaned(given)


def test_a_text_and_a_picture_are_tiles(c):  # noqa: F811
    d = made(c, "margin")
    at = f"/api/simple/dashboards/{d}"
    text = ok(c.post(f"{at}/tiles", json={"text": "Count the stock \U0001F384"}))["added"]
    ok(c.post(f"{at}/tiles", json={"picture": uri(png((b"tEXt", b"x\0secret"))), "title": "The shop"}))
    _, note, picture = seen(c, d)["tiles"]
    assert (note["form"], note["text"]) == ("text", "Count the stock \U0001F384")
    assert picture["image"]["src"] == uri(png()) and picture["title"] == "The shop"
    ok(c.patch(f"{at}/tiles/{text}", json={"text": "Done"}))
    assert seen(c, d)["tiles"][1]["text"] == "Done"
    refused = c.post(f"{at}/tiles?locale=nb", json={"picture": uri(b"<svg/>", "image/svg+xml")})
    assert refused.status_code == 400 and refused.json()["detail"] == "Bruk et bilde i PNG eller JPEG."
    assert c.post(f"{at}/tiles", json={}).status_code == 400
    assert c.patch(f"{at}/tiles/{seen(c, d)['tiles'][0]['id']}", json={"text": "no"}).status_code == 400


def test_a_tile_is_as_wide_as_the_page_and_its_chart_higher(c):  # noqa: F811
    d = made(c, "revenue", "owed")
    at, there = f"/api/simple/dashboards/{d}", f"/api/dashboards/{d}"
    tile = seen(c, d)["tiles"][0]
    ok(c.patch(f"{at}/tiles/{tile['id']}", json={"form": "column", "size": "full", "height": "high"}))
    now = seen(c, d)["tiles"][0]
    assert now["size"] == "full"

    def size():
        at = next(w["position"] for w in ok(c.get(there))["widgets"] if w["id"] == tile["id"])
        return at["w"], at["h"]

    assert size() == (24, 9)
    ok(c.patch(f"{at}/tiles/{tile['id']}", json={"height": ""}))
    assert size() == (24, 6)
    ok(c.patch(f"{at}/tiles/{tile['id']}", json={"w": 10, "h": 7}))
    assert size() == (10, 7)
    assert c.patch(f"{at}/tiles/{tile['id']}", json={"height": "huge"}).status_code == 400


def test_the_look_of_a_board_is_kept_and_taken_back(c):  # noqa: F811
    d = made(c, "margin")
    at = f"/api/simple/dashboards/{d}"
    ok(c.patch(at, json={"theme": {"name": "night", "background": "#AABBCC", "font": "serif"}}))
    assert seen(c, d)["theme"] == {"name": "night", "background": "#aabbcc", "font": "serif"}
    ok(c.post(f"{at}/undo"))
    assert seen(c, d)["theme"] is None
    for wrong in ({"name": "neon"}, {"background": "red; url(x)"}, {"font": "Comic Sans"}):
        assert c.patch(at, json={"theme": wrong}).status_code == 400
    assert themes.of({"theme": {"background": "url(x)"}}) is None


def test_the_look_of_a_chart_with_sql_of_its_own_is_set_in_the_simple_view(c):  # noqa: F811
    d = made(c, "revenue")
    engine = f"/api/dashboards/{d}/widgets"
    of_engineer = {"seriesColors": {"Oslo": "#112233", "Gone": "#445566"}, "numberFormat": "#,##0", "palette": "colorblind"}
    w = ok(c.post(engine, json={"widget_type": "chart", "chart_type": "bar", "title": "Own", "config": of_engineer, "position": {"x": 1, "y": 40, "w": 12, "h": 6},
                                "sql_query": "SELECT 'Oslo' AS city, 1 AS n UNION ALL SELECT 'Bergen', 2"}))["id"]
    at = f"/api/simple/dashboards/{d}/tiles/{w}"

    def config() -> dict:
        return next(x for x in ok(c.get(f"/api/dashboards/{d}"))["widgets"] if x["id"] == w)["config"]

    ok(c.patch(at, json={"look": {"colors": [{"of": "Bergen", "color": "#aabbcc"}], "values": True, "text": "large", "legend_at": "right"}}))
    now = config()
    assert now["seriesColors"] == {"Oslo": "#112233", "Gone": "#445566", "Bergen": "#aabbcc"}
    assert (now["showDataLabels"], now["textSize"], now["legendPosition"]) == (True, "large", "right")
    assert (now["numberFormat"], now["palette"]) == ("#,##0", "colorblind")
    # Only the one that is taken back goes.
    ok(c.patch(at, json={"look": {"colors": [{"of": "Oslo", "color": ""}], "auto": ["values", "palette", "min"]}}))
    now = config()
    assert now["seriesColors"] == {"Gone": "#445566", "Bergen": "#aabbcc"} and "showDataLabels" not in now
    assert now["palette"] == "colorblind"
    assert c.patch(at, json={"look": {"colors": [{"of": "Oslo", "color": "url(x)"}]}}).status_code == 400
    ok(c.post(f"/api/simple/dashboards/{d}/undo"))
    assert config()["showDataLabels"] is True


def test_the_period_of_a_board_is_for_everybody_who_has_not_chosen(c):  # noqa: F811
    d = made(c, "revenue")
    assert seen(c, d)["usual_period"] == "last12"
    ok(c.patch(f"/api/simple/dashboards/{d}", json={"period": "last_year"}))
    now = seen(c, d)
    assert now["period"]["id"] == now["usual_period"] == "last_year"
    own = seen(c, d, "all")
    assert (own["period"]["id"], own["usual_period"]) == ("all", "last_year")
    assert c.patch(f"/api/simple/dashboards/{d}", json={"period": "soon"}).status_code == 400


def test_a_copy_is_a_board_of_its_own(c):  # noqa: F811
    d = made(c, "margin", "revenue", title="Shop")
    at = f"/api/simple/dashboards/{d}"
    ok(c.patch(at, json={"theme": {"name": "sea"}, "front": True}))
    a, b = (t["id"] for t in seen(c, d)["tiles"])
    ok(c.patch(at, json={"order": [b, a]}))
    new = ok(c.post(f"{at}/copy?locale=nb", json={}))
    assert new["title"] == "Shop (kopi)"
    copied, first = seen(c, new["id"]), seen(c, d)
    assert [t["title"] for t in copied["tiles"]] == [t["title"] for t in first["tiles"]] and copied["theme"] == {"name": "sea"}
    assert first["front"] and not copied["front"]
    ok(c.delete(f"/api/simple/dashboards/{new['id']}/tiles/{copied['tiles'][0]['id']}"))
    assert len(seen(c, d)["tiles"]) == 2


@pytest.mark.parametrize("view", ["simple/dashboards", "dashboards"])
def test_a_deleted_board_can_be_brought_back(c, view):  # noqa: F811
    d = made(c, "margin", "revenue", title=f"Gone from {view}")
    before = [(t["id"], t["title"]) for t in seen(c, d)["tiles"]]
    ok(c.delete(f"/api/{view}/{d}"))
    assert c.get(f"/api/simple/dashboards/{d}").status_code == 404
    here = next(x for x in ok(c.get("/api/simple/dashboards"))["bin"] if x["id"] == d)
    assert here["title"] == f"Gone from {view}" and here["until"] > here["deleted_at"]
    assert ok(c.post(f"/api/simple/dashboards/{d}/take-out"))["id"] == d
    assert [(t["id"], t["title"]) for t in seen(c, d)["tiles"]] == before
    assert d not in [x["id"] for x in ok(c.get("/api/simple/dashboards"))["bin"]]
    assert c.post(f"/api/simple/dashboards/{d}/take-out").status_code == 404


def test_the_answers_that_are_nowhere_else_go_and_come_back_with_the_board(c):  # noqa: F811
    for d in ok(c.get("/api/simple/dashboards"))["dashboards"]:
        ok(c.delete(f"/api/simple/dashboards/{d['id']}"))
    one, two = made(c, "margin", "revenue", title="One"), made(c, "revenue", title="Two")
    only = ok(c.get(f"/api/simple/dashboards/{one}/only-here"))["answers"]
    there = lambda: {a["slug"] for a in ok(c.get("/api/simple/home"))["answers"]}  # noqa: E731
    before, shown = there(), [(t["title"], t["value"]) for t in seen(c, one)["tiles"]]
    ok(c.delete(f"/api/simple/dashboards/{one}?answers=true"))
    assert len(only) == 1 and before - there() == {"margin"}, "the other is on the second dashboard"
    ok(c.post(f"/api/simple/dashboards/{one}/take-out"))
    assert there() == before and [(t["title"], t["value"]) for t in seen(c, one)["tiles"]] == shown
    ok(c.delete(f"/api/simple/dashboards/{one}"))
    assert there() == before, "without the question they stay"
    ok(c.delete(f"/api/simple/dashboards/{two}"))


def test_the_bin_is_emptied_after_thirty_days(c):  # noqa: F811
    from contextlib import contextmanager

    from havn.engine.dashboards import bin as deleted
    from havn.server.deps import get_db

    d = made(c, "margin", title="Old")
    ok(c.delete(f"/api/simple/dashboards/{d}"))
    with contextmanager(get_db)() as conn:
        conn.execute("UPDATE _havn.dashboard_bin SET deleted_at = deleted_at - INTERVAL 31 DAY WHERE id = ?", [d])
        assert d not in [x["id"] for x in deleted.content(conn)]
        deleted.empty(conn)
        assert not conn.execute("SELECT 1 FROM _havn.dashboard_bin WHERE id = ?", [d]).fetchone()


def test_a_board_with_days_has_the_front_page_on_those_days_only():
    def board(i: str, **settings) -> dict:
        return {"id": i, "settings": settings, "widgets": [{"source": "answer", "source_ref": "a", "config": {}}]}

    usual, season = board("usual", front="2026-01-01"), board("season", front_dates=["2026-12-01", "2026-12-24"])
    week = board("week", front_dates=["2026-12-14", "2026-12-20"])
    for day, want in ((date(2026, 11, 30), "usual"), (date(2026, 12, 1), "season"), (date(2026, 12, 15), "week"),
                      (date(2026, 12, 24), "season"), (date(2026, 12, 25), "usual")):
        assert store.front_of([usual, season, week], {"a"}, day)["id"] == want
    # One that is there on some days only does not take the place of one nobody chose.
    assert store.front_of([season, board("plain")], {"a"}, date(2026, 11, 30))["id"] == "plain"


def test_the_days_are_set_and_taken_away(c):  # noqa: F811
    d, other = made(c, "margin"), made(c, "revenue")
    at, today = f"/api/simple/dashboards/{d}", date.today()
    ok(c.patch(f"/api/simple/dashboards/{other}", json={"front": True}))
    days = [(today - timedelta(days=1)).isoformat(), (today + timedelta(days=1)).isoformat()]
    ok(c.patch(at, json={"front_dates": days}))
    assert ok(c.get("/api/simple/dashboards"))["front"] == d and seen(c, d)["front_dates"] == days
    assert c.patch(at, json={"front_dates": days[::-1]}).status_code == 400
    ok(c.patch(at, json={"front_dates": []}))
    assert ok(c.get("/api/simple/dashboards"))["front"] == other and seen(c, d)["front_dates"] is None


def test_the_editor_keeps_what_the_simple_view_has_in_the_settings(c):  # noqa: F811
    d = made(c, "margin")
    ok(c.patch(f"/api/simple/dashboards/{d}", json={"theme": {"name": "sea"}}))
    ok(c.put(f"/api/dashboards/{d}", json={"settings": {"period": "all"}}))
    now = seen(c, d)
    assert now["theme"] == {"name": "sea"} and now["usual_period"] == "all"


def test_how_the_amounts_of_a_tile_are_written(c):  # noqa: F811
    d = made(c, "margin")
    at, tile = f"/api/simple/dashboards/{d}", seen(c, d)["tiles"][0]["id"]
    for form in ("figure", "table"):
        ok(c.patch(f"{at}/tiles/{tile}", json={"form": form, "look": {"amounts": "thousand"}}))
        assert seen(c, d)["tiles"][0]["look"]["amounts"] == "thousand"
        ok(c.patch(f"{at}/tiles/{tile}", json={"look": {"auto": ["amounts"]}}))
        assert "amounts" not in (seen(c, d)["tiles"][0]["look"] or {})
