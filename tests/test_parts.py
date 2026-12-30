"""havn finds what is for more than one person through havn.parts, and works without it."""
from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

import duckdb

SRC = Path(__file__).parent.parent / "src" / "havn"


def _imports(path: Path) -> set[str]:
    found = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            found |= {node.module, *(f"{node.module}.{a.name}" for a in node.names)}
    return found


def test_nothing_in_havn_imports_the_part_for_several_people():
    outside = [p for p in SRC.rglob("*.py") if "together" not in p.relative_to(SRC).parts]
    assert not [str(p) for p in outside if any(m.split(".")[:2] == ["havn", "together"] for m in _imports(p))]


def test_havn_alone_serves_one_person(tmp_path):
    """Without any part: the pages answer, whoever asks is the one person, and nothing asks for a password."""
    (tmp_path / "project.yml").write_text("name: alone\ndatabase:\n  path: w.duckdb\nsimple_view:\n  enabled: true\n")
    code = f"""
import sys
from pathlib import Path
from havn import parts
parts.OWN = ()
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
assert not [m for m in sys.modules if m.startswith("havn.together")]
"""
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr[-3000:]


def test_havn_alone_does_not_open_the_warehouse_of_several_people(tmp_path):
    """Without the part that asks who somebody is, accounts would mean nothing: everybody would be the administrator."""
    (tmp_path / "project.yml").write_text("name: shared\ndatabase:\n  path: w.duckdb\n")
    conn = duckdb.connect(str(tmp_path / "w.duckdb"))
    conn.execute("CREATE SCHEMA _havn; CREATE TABLE _havn.users (username VARCHAR); INSERT INTO _havn.users VALUES ('ida')")
    conn.close()
    code = f"""
from pathlib import Path
from havn import parts
parts.OWN = ()
from havn.cli import app
app(["serve", "--project", {str(tmp_path)!r}, "--port", "39871"])
"""
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
    assert done.returncode == 1, done.stdout + done.stderr
    assert "This warehouse has accounts" in done.stdout and "Starting havn" not in done.stdout


def test_a_part_with_pages_of_its_own_has_them_served(tmp_path):
    pages = tmp_path / "built"
    pages.mkdir()
    (pages / "index.html").write_text("pages with sign-in")
    code = f"""
import sys, types
from pathlib import Path
from havn import parts
beside = types.ModuleType("beside")
beside.pages = lambda: Path({str(pages)!r})
beside.PART = parts.Part("beside", pages="beside:pages")
sys.modules["beside"] = beside
parts.OWN = ("beside:PART",)
import havn.server.app as server
from fastapi.testclient import TestClient
server.PROJECT_DIR = Path({str(tmp_path)!r})
assert TestClient(server.app).get("/simple").text == "pages with sign-in"
"""
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr[-3000:]
