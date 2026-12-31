"""Settings in project.yml that havn does not know are told, by name, line and what was probably meant."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from havn.config import PROJECT_YML_TEMPLATE
from havn.engine.project_check import known_settings, unknown_settings

DOCS = Path(__file__).parent.parent / "docs"
WRONG = """name: shop
database:
  memory_limt: 4GB
streams:
  nightly:
    shedule: "0 3 * * *"
    steps:
      - ingest: [all]
reports:
  smtp:
    pasword: hunter2
sources:
  - name: crm
quite_other: 1
"""


def test_a_misspelled_setting_is_told_with_its_line_and_what_was_meant():
    assert [(u.path, u.line, u.col, u.meant) for u in unknown_settings(WRONG)] == [
        ("database.memory_limt", 3, 3, "memory_limit"),
        ("streams.nightly.shedule", 6, 5, "schedule"),
        ("reports.smtp.pasword", 11, 5, "password"),
        ("sources", 12, 1, None),
        ("quite_other", 14, 1, None),
    ]
    said = " ".join(u.message for u in unknown_settings(WRONG))
    assert "hunter2" not in said and "It belongs in sources.yml." in said


@pytest.mark.parametrize("text", [
    "", "- a\n- b\n", "name: [unclosed\n", "branches: true\n", "database:\n",
    "connections:\n  shop:\n    type: postgres\n    anything: 1\n",
    "x-both: &both\n  threads: 4\ndatabase:\n  <<: *both\n  path: a.duckdb\n",
    PROJECT_YML_TEMPLATE.format(name="shop"),
])
def test_what_is_right_or_is_told_elsewhere_gives_nothing(text):
    assert unknown_settings(text) == []


def test_every_setting_in_the_docs_is_known():
    checked = 0
    for page in DOCS.glob("*.md"):
        for block in re.findall(r"```ya?ml\n(.*?)```", page.read_text(encoding="utf-8"), re.DOTALL):
            try:
                top = yaml.safe_load(block)
            except yaml.YAMLError:
                continue
            if isinstance(top, dict) and top and set(top) <= set(known_settings()) - {"models", "description"}:
                assert unknown_settings(block) == [], page.name
                checked += 1
    assert checked > 25


def test_the_command_the_editor_and_the_save_all_say_it(tmp_path, monkeypatch):
    import havn.server.app as app
    from havn.cli import app as cli
    from havn.server import deps

    (tmp_path / "transform").mkdir()
    (tmp_path / "project.yml").write_text("name: shop\n", encoding="utf-8")
    monkeypatch.setattr(app, "PROJECT_DIR", tmp_path)
    monkeypatch.setattr(deps, "PROJECT_DIR", tmp_path, raising=False)
    client = TestClient(app.app)
    text = "name: shop\ndatabase:\n  thread: 2\n"
    said = "'database.thread' is not a setting havn knows, so it does nothing. Did you mean 'threads'?"

    found = client.post("/api/lint/file", json={"path": "project.yml", "content": text}).json()["violations"]
    assert [(v["line"], v["col"], v["end_col"], v["description"]) for v in found] == [(3, 3, 9, said)]
    assert client.put("/api/files/project.yml", json={"content": text}).json()["notes"] == [f"Line 3: {said}"]
    assert client.put("/api/files/transform/a.sql", json={"content": "SELECT 1 AS a"}).json()["notes"] == []

    monkeypatch.setenv("COLUMNS", "200")
    out = CliRunner().invoke(cli, ["validate", "--project", str(tmp_path)]).output
    assert "line 3" in out and "database.thread" in out
