"""Earlier versions of a file, with and without git."""

from __future__ import annotations

import stat
import subprocess

import duckdb
import pytest
from fastapi.testclient import TestClient

from havn.engine import file_history
from havn.together import sign_in

MODEL = "transform/gold/margin.sql"


@pytest.fixture
def people(tmp_path):
    import havn.server.app as server_app
    from havn.engine.database import ensure_meta_table
    from havn.server import deps

    (tmp_path / "project.yml").write_text("name: t\ndatabase:\n  path: w.duckdb\n")
    (tmp_path / "transform/gold").mkdir(parents=True)
    (tmp_path / MODEL).write_text("SELECT 1 AS margin\n")
    with duckdb.connect(str(tmp_path / "w.duckdb")) as c:
        ensure_meta_table(c)

    def forget():
        deps.reset_shared_conn()
        deps.clear_config_cache()
        sign_in.invalidate_token_cache()

    forget()
    old = server_app.PROJECT_DIR, server_app.AUTH_ENABLED
    server_app.PROJECT_DIR, server_app.AUTH_ENABLED = tmp_path, True
    anon = TestClient(server_app.app)

    def client_of(name):
        c = TestClient(server_app.app)
        c.headers["Authorization"] = "Bearer " + anon.post(
            "/api/auth/login", json={"username": name, "password": name + "pass123"}).json()["token"]
        return c

    anon.post("/api/auth/setup", json={"username": "admin", "password": "adminpass123"})
    admin = client_of("admin")
    for name, role in (("jonas", "editor"), ("ida", "viewer")):
        admin.post("/api/users", json={"username": name, "password": name + "pass123", "role": role})
    yield {"admin": admin, "jonas": client_of("jonas"), "ida": client_of("ida"), "root": tmp_path}
    forget()
    server_app.PROJECT_DIR, server_app.AUTH_ENABLED = old


def listed(client, path=MODEL):
    r = client.get("/api/file-versions", params={"path": path})
    assert r.status_code == 200, r.text
    return r.json()["versions"]


def text(client, version, path=MODEL):
    return client.get(f"/api/file-versions/{version['id']}", params={"path": path}).json()["content"]


def test_what_stood_there_before_the_first_save_is_kept_with_who_and_when(people):
    jonas = people["jonas"]
    assert jonas.put(f"/api/files/{MODEL}", json={"content": "SELECT 2 AS margin\n"}).status_code == 200
    assert jonas.put(f"/api/files/{MODEL}", json={"content": "SELECT 2 AS margin\n"}).status_code == 200
    now, before = listed(jonas)
    assert (now["by"], now["how"], now["current"]) == ("jonas", "saved", True)
    assert (before["by"], before["how"], before["current"]) == (None, "outside", False)
    assert text(jonas, before) == "SELECT 1 AS margin\n"

    # Putting it back is a save, so the text of today can be had again too.
    jonas.put(f"/api/files/{MODEL}", json={"content": text(jonas, before)})
    assert [text(jonas, v)[7] for v in listed(jonas)] == ["1", "2", "1"]
    assert [v["current"] for v in listed(jonas)] == [True, False, False]


def test_it_is_for_the_server_alone_and_follows_the_file(people):
    jonas, root = people["jonas"], people["root"]
    jonas.put(f"/api/files/{MODEL}", json={"content": "SELECT 2 AS margin\n"})
    kept = [f for f in (root / ".havn/versions").rglob("*") if f.is_file()]
    assert kept and all(stat.S_IMODE(f.stat().st_mode) == 0o600 for f in kept)
    moved = "transform/gold/gross_margin.sql"
    assert jonas.post(f"/api/files/{MODEL}/move", json={"destination": moved}).status_code == 200
    assert listed(jonas) == []
    assert len(listed(jonas, moved)) == 2
    assert jonas.delete(f"/api/files/{moved}").status_code == 200
    gone = listed(jonas, moved)
    assert (gone[0]["how"], gone[0]["by"]) == ("deleted", "jonas")
    assert text(jonas, gone[1], moved) == "SELECT 2 AS margin\n"


def test_a_password_is_never_kept(people):
    jonas = people["jonas"]
    path = "ingest/load.py"
    jonas.put(f"/api/files/{path}", json={"content": "url = 'postgres://ola:hemmelig123@db/x'\n"})
    jonas.put(f"/api/files/{path}", json={"content": "url = None\n"})
    versions = listed(jonas, path)
    assert [v["withheld"] for v in versions] == [False, True]
    assert jonas.get(f"/api/file-versions/{versions[1]['id']}", params={"path": path}).status_code == 404
    assert not [f for f in (people["root"] / ".havn/versions").rglob("*") if f.is_file() and "hemmelig123" in f.read_text()]
    for never in (".env", "secrets.yml", "conf/credentials.yml", "a.pem"):
        assert file_history.before(people["root"], never) is None


def test_a_setting_changed_from_a_page_is_a_version_of_project_yml(people):
    admin = people["admin"]
    (people["root"] / ".havn").mkdir(exist_ok=True)
    assert admin.put("/api/alerts/settings", json={"not_started_minutes": 20}).status_code == 200
    versions = listed(admin, "project.yml")
    assert [(v["how"], v["by"]) for v in versions] == [("saved", "admin"), ("outside", None)]
    assert "alerts" not in text(admin, versions[1], "project.yml")


def test_a_file_outside_the_project_or_with_a_dot_is_refused(people):
    for path in ("../x.sql", ".env", ".havn/a.yml", "w.duckdb"):
        assert people["admin"].get("/api/file-versions", params={"path": path}).status_code in (400, 403)
    assert people["admin"].get("/api/file-versions/..%2f..%2fproject", params={"path": MODEL}).status_code == 404


def test_the_commits_of_a_file_stand_in_the_same_list(people):
    root, jonas = people["root"], people["jonas"]
    git = ["git", "-C", str(root), "-c", "user.name=Kari", "-c", "user.email=k@example.com"]
    subprocess.run([*git, "init", "-q"], check=True)
    subprocess.run([*git, "add", MODEL], check=True)
    subprocess.run([*git, "commit", "-qm", "Margin of the year"], check=True)
    jonas.put(f"/api/files/{MODEL}", json={"content": "SELECT 2 AS margin\n"})
    commit = next(v for v in listed(jonas) if v["how"] == "commit")
    assert (commit["by"], commit["message"]) == ("Kari", "Margin of the year")
    assert text(jonas, commit) == "SELECT 1 AS margin\n"


def test_the_oldest_and_the_newest_stay_when_there_are_many(tmp_path):
    (tmp_path / "a.sql").write_text("0")
    for i in range(file_history.KEEP + 20):
        was = file_history.before(tmp_path, "a.sql")
        (tmp_path / "a.sql").write_text(str(i + 1))
        file_history.keep(tmp_path, "a.sql", was, "x")
    versions = file_history.versions(tmp_path, "a.sql")
    assert len(versions) == file_history.KEEP
    texts = [file_history.content(tmp_path, "a.sql", v["id"]) for v in versions]
    assert texts[: file_history.NEWEST] == [str(file_history.KEEP + 20 - i) for i in range(file_history.NEWEST)]
    assert texts[-1] == "0"
    assert len(list((tmp_path / ".havn/versions").rglob("*.txt"))) == file_history.KEEP
