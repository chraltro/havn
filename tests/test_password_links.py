"""An administrator's link to a new password: it works once, for a day, and leaves the old password alone until then."""

from __future__ import annotations

from datetime import timedelta

from test_dashboard_tiles import c, h, ok, shop  # noqa: F401 - the fixtures

from havn.together import password_links


def _in(c, password, user="vi"):  # noqa: F811
    return c.post("/api/auth/login", json={"username": user, "password": password}, headers={"Authorization": ""}).status_code


def _use(c, key, password=None):  # noqa: F811
    return c.post("/api/auth/new-password", json={"key": key, "password": password}, headers={"Authorization": ""})


def test_a_link_gives_a_new_password_once(c, shop, monkeypatch):  # noqa: F811
    assert c.post("/api/simple/people/vi/password-link", headers=h(shop, "ed")).status_code == 403
    assert c.post("/api/simple/people/nobody/password-link").status_code == 404
    first = ok(c.post("/api/simple/people/vi/password-link"))
    page, key = first["path"].split("#")
    assert (page, first["hours"]) == ("/simple/new-password", 24)
    # A new link takes the place of the old one, and nothing has changed for the person yet.
    second = ok(c.post("/api/simple/people/vi/password-link"))["path"].split("#")[1]
    assert _use(c, key).status_code == 410
    assert ok(_use(c, second)) == {"username": "vi"}
    assert c.get("/api/auth/me", headers=h(shop, "vi")).status_code == 200
    assert _use(c, second, "short").status_code == 422

    got = ok(_use(c, second, "a brand new one"))
    assert got["username"] == "vi" and c.get("/api/auth/me", headers={"Authorization": f"Bearer {got['token']}"}).json()["username"] == "vi"
    # The sessions from before have ended, the password works, and the link does not.
    assert c.get("/api/auth/me", headers=h(shop, "vi")).status_code == 401
    assert _in(c, "a brand new one") == 200
    assert _use(c, second, "another one again").status_code == 410
    said = c.get("/api/audit?limit=50").text
    assert "password link made" in said and second not in said


def test_a_link_ends_after_a_day(c, shop, monkeypatch):  # noqa: F811
    key = ok(c.post("/api/simple/people/ed/password-link"))["path"].split("#")[1]
    now = password_links._now()
    monkeypatch.setattr(password_links, "_now", lambda: now + timedelta(hours=23))
    assert _use(c, key).status_code == 200
    monkeypatch.setattr(password_links, "_now", lambda: now + timedelta(hours=25))
    assert _use(c, key, "a brand new one").status_code == 410


def test_somebody_new_chooses_a_password_and_none_is_sent(c, shop):  # noqa: F811
    made = ok(c.post("/api/users", json={"username": "mona"}))
    assert "password" not in made and made["link"]["hours"] == 24
    page, key = made["link"]["path"].split("#")
    assert page == "/simple/new-password"
    assert ok(_use(c, key, "chosen by mona"))["username"] == "mona" and _in(c, "chosen by mona", "mona") == 200
    assert key not in c.get("/api/audit?limit=50").text
    assert "link" not in ok(c.post("/api/users", json={"username": "per", "password": "chosen-by-ed"}))
