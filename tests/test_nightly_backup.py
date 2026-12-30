"""The backup `havn serve` takes every night, and the button for one now."""

from __future__ import annotations

import datetime as dt

import duckdb
import pytest
from fastapi.testclient import TestClient

from havn.config import load_project
from havn.engine.backup import create_backup, list_backups, verify_backup
from havn.server import backups
from havn.together import nightly_backup, sign_in

DAY = dt.timedelta(days=1)


class Clock:
    def __init__(self, now: dt.datetime):
        self.now = now

    def __call__(self) -> dt.datetime:
        return self.now


@pytest.fixture
def project(tmp_path, monkeypatch):
    import havn.server.app as server_app
    from havn.server import deps

    (tmp_path / "project.yml").write_text("name: t\n", encoding="utf-8")
    conn = duckdb.connect(str(tmp_path / "warehouse.duckdb"))
    conn.execute("CREATE SCHEMA gold; CREATE TABLE gold.a AS SELECT range AS id FROM range(5)")
    conn.close()
    monkeypatch.setattr(server_app, "PROJECT_DIR", tmp_path)
    monkeypatch.setattr(server_app, "AUTH_ENABLED", False)
    monkeypatch.setattr(server_app, "ACTIVE_ENV", None)
    deps.reset_shared_conn()
    deps.clear_config_cache()
    yield tmp_path
    nightly_backup._running = None
    deps.reset_shared_conn()
    deps.clear_config_cache()


@pytest.fixture
def night(monkeypatch):
    """The thread's work, driven by hand: started at noon yesterday."""
    clock = Clock(dt.datetime.now().astimezone().replace(hour=12, minute=0) - DAY)
    worker = nightly_backup.NightlyBackup(clock)
    monkeypatch.setattr(nightly_backup, "_running", worker)
    return clock, worker


def test_one_backup_a_night_and_seven_kept(project, night, monkeypatch):
    clock, worker = night
    db_path = project / "warehouse.duckdb"
    own = create_backup(project, db_path, note="before the move")
    # Nothing the minute the server starts.
    assert not worker.tick()

    from havn.engine import backup as engine

    class At(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return clock.now if tz else clock.now.replace(tzinfo=None)

    monkeypatch.setattr(engine, "datetime", At)
    clock.now += dt.timedelta(minutes=11)
    assert worker.tick()
    for n in range(9):
        clock.now = clock.now.replace(hour=3, minute=29) + DAY
        assert not worker.tick()
        clock.now = clock.now.replace(minute=31)
        assert worker.tick()
        assert not worker.tick()
    entries = list_backups(project)
    assert len([e for e in entries if e.get("nightly")]) == 7
    # The one somebody took is still there, though it is the oldest.
    assert own["filename"] in [e["filename"] for e in entries]
    assert all(verify_backup(engine.Path(e["path"]), project_dir=project)["valid"] for e in entries)
    assert (project / "_backups" / ".gitignore").read_text() == "*\n"


def test_a_missed_night_is_made_up_for_a_little_after_the_start(project, night):
    clock, worker = night
    clock.now += dt.timedelta(minutes=5)
    assert not worker.tick()
    clock.now += dt.timedelta(minutes=6)
    assert worker.tick()
    (made,) = list_backups(project)
    assert made["note"].startswith("nightly, for 20") and made["nightly"], "it says which night it stands in for"


@pytest.mark.parametrize("settings", ["name: t\n", "name: t\nscheduler: {timezone: Europe/Oslo}\n"])
def test_its_own_clock_can_be_compared_with_the_backups_there_are(project, settings):
    """A project without a time zone has a clock too: the look after the first backup broke off."""
    (project / "project.yml").write_text(settings, encoding="utf-8")
    keeper = nightly_backup.NightlyBackup()
    keeper._since -= DAY
    assert keeper.tick()
    assert not keeper.due()


def test_too_little_room_removes_nothing_and_says_so(project, night, monkeypatch):
    clock, worker = night
    clock.now += dt.timedelta(minutes=11)
    monkeypatch.setattr(backups.shutil, "disk_usage", lambda _: type("U", (), {"free": 100 * 1024**2})())
    assert not worker.tick()
    assert list_backups(project) == []
    import havn.server.app as server_app

    client = TestClient(server_app.app)
    home = client.get("/api/home").json()
    assert "too little room" in home["tiles"]["warehouse"]["backup"]["problem"]
    assert [a["kind"] for a in home["attention"]] == ["backup"]
    # Not again at once, and it works when there is room.
    monkeypatch.undo()
    nightly_backup._running = worker
    server_app.PROJECT_DIR = project
    assert not worker.tick()
    clock.now += dt.timedelta(minutes=31)
    assert worker.tick() and worker.problem is None


def test_it_can_be_turned_off_and_taken_by_hand(project, night):
    import havn.server.app as server_app

    clock, worker = night
    client = TestClient(server_app.app)
    assert client.get("/api/backup/nightly").json()["nightly"] is True
    assert client.put("/api/backup/nightly", json={"nightly": True, "at": "25:00", "keep": 7}).status_code == 422
    now = client.put("/api/backup/nightly", json={"nightly": False, "at": "02:15", "keep": 3}).json()
    assert (now["nightly"], now["at"], now["keep"], now["next"]) == (False, "02:15", 3, None)
    assert load_project(project).backup.keep == 3
    clock.now += DAY
    assert not worker.tick()

    assert client.post("/api/backup", json={}).status_code == 200
    [taken] = client.get("/api/backups").json()
    assert taken["verified"] and not taken.get("nightly")


def test_only_an_administrator_changes_it(project, monkeypatch):
    import havn.server.app as server_app

    monkeypatch.setattr(server_app, "AUTH_ENABLED", True)
    sign_in.invalidate_token_cache()
    anon = TestClient(server_app.app)
    boss = {"Authorization": "Bearer " + anon.post(
        "/api/auth/setup", json={"username": "admin", "password": "adminpass1"}).json()["token"]}
    login = {"username": "lise", "password": "langt-passord-1"}
    anon.post("/api/users", json={**login, "role": "editor"}, headers=boss)
    lise = {"Authorization": "Bearer " + anon.post("/api/auth/login", json=login).json()["token"]}
    off = {"nightly": False, "at": "03:30", "keep": 7}
    assert anon.put("/api/backup/nightly", json=off, headers=lise).status_code == 403
    assert anon.get("/api/backup/nightly", headers=lise).json()["nightly"] is True
    assert anon.put("/api/backup/nightly", json=off, headers=boss).json()["nightly"] is False
