"""havn finds what is for more than one person through havn.parts, and works without it."""
from __future__ import annotations

import subprocess
import sys

import duckdb
import pytest

from havn import parts, wiki


#: For a havn started here: as if nothing was installed beside it.
ALONE = "from havn import parts\nparts.every = tuple\n"


def test_havn_alone_serves_one_person(tmp_path):
    """Without any part: the pages answer, whoever asks is the one person, and nothing asks for a password."""
    (tmp_path / "project.yml").write_text("name: alone\ndatabase:\n  path: w.duckdb\nsimple_view:\n  enabled: true\n")
    code = f"""{ALONE}
from pathlib import Path
import havn.server.app as server
from fastapi.testclient import TestClient
server.PROJECT_DIR = Path({str(tmp_path)!r})
with TestClient(server.app) as c:
    assert c.get("/api/auth/status").json() == {{"auth_enabled": False, "needs_setup": False}}
    assert c.get("/api/auth/me").json()["role"] == "admin"
    for path in ("/api/home", "/api/simple/home", "/api/backups", "/api/secrets", "/api/tables"):
        got = c.get(path)
        assert got.status_code == 200, (path, got.text)
    assert c.post("/api/secrets", json={{"key": "A", "value": "b"}}).status_code == 200
    assert c.post("/api/query", json={{"sql": "SELECT 1 AS a"}}).json()["rows"] == [[1]]
    assert c.get("/api/users").status_code == 404
"""
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr[-3000:]


@pytest.mark.parametrize("command", [["serve", "--port", "39871"], ["transform"]])
def test_havn_alone_does_not_open_the_warehouse_of_several_people(command, tmp_path):
    """Without the part that asks who somebody is, accounts would mean nothing: everybody would be the administrator.
    The file is left as it was, for the havn that people sign in to."""
    (tmp_path / "project.yml").write_text("name: shared\ndatabase:\n  path: w.duckdb\n")
    conn = duckdb.connect(str(tmp_path / "w.duckdb"))
    conn.execute("CREATE SCHEMA _havn; CREATE TABLE _havn.users (username VARCHAR); INSERT INTO _havn.users VALUES ('ida')")
    conn.close()
    before = (tmp_path / "w.duckdb").read_bytes()
    code = f"""{ALONE}
from havn.cli import app
app([*{command!r}, "--project", {str(tmp_path)!r}])
"""
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
    assert done.returncode == 1, done.stdout + done.stderr
    assert "This warehouse has accounts" in done.stdout and "Starting havn" not in done.stdout
    assert (tmp_path / "w.duckdb").read_bytes() == before and not (tmp_path / "_backups").exists()


def test_a_package_beside_havn_is_found_by_its_name():
    """The people the other tests are about come this way (tests/people.py)."""
    assert [part.name for part in parts.every()] == [parts.the("people").__module__.split(".")[0]]


@pytest.fixture
def beside(monkeypatch):
    def bring(*brought):
        monkeypatch.setattr(parts, "every", lambda: brought)
        parts.the.cache_clear()
    yield bring
    parts.the.cache_clear()


def test_two_packages_cannot_both_say_who_is_asking(beside):
    beside(parts.Part("havn_a", people="a:people"), parts.Part("havn_b", people="b:people"))
    with pytest.raises(RuntimeError, match="havn_a and havn_b both say people"):
        parts.the("people")


def test_the_pages_of_a_package_stand_last_in_the_wiki(beside, tmp_path, monkeypatch):
    (tmp_path / "locks.md").write_text("# Locks and keys\n\nWho has which.\n")
    monkeypatch.setattr(sys.modules[__name__], "PAGES", tmp_path, raising=False)
    beside(parts.Part("havn_a", wiki=(f"{__name__}:PAGES",)))
    assert wiki.list_pages()[-1] == {"slug": "locks", "title": "Locks and keys", "category": "Other"}
    assert wiki.read_page("locks").endswith("Who has which.\n")
