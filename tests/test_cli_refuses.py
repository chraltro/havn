"""Commands that used to say all was well when they had done nothing, or the wrong thing."""

from __future__ import annotations

import json
import subprocess
import threading

import duckdb
import pytest
from typer.testing import CliRunner

from havn.cli import app
from havn.engine.database import connect, ensure_meta_table


@pytest.fixture
def project(tmp_path):
    (tmp_path / "project.yml").write_text("name: t\ndatabase:\n  path: w.duckdb\n")
    (tmp_path / "transform/gold").mkdir(parents=True)
    conn = duckdb.connect(str(tmp_path / "w.duckdb"))
    ensure_meta_table(conn)
    conn.execute("CREATE SCHEMA gold")
    conn.execute("CREATE TABLE gold.people AS SELECT 1 AS id, 'a' AS name")
    conn.close()
    return tmp_path


def havn(project, *args):
    result = CliRunner().invoke(app, [*args, "-p", str(project)])
    return result.exit_code, " ".join(result.output.split())


def test_promote_does_not_take_a_missing_file_for_sql(project):
    code, out = havn(project, "promote", "queries/top.sql", "--name", "top")
    assert code == 1 and "File not found" in out
    assert not list(project.rglob("top.sql"))


@pytest.mark.parametrize(("table", "column", "said"), [
    ("people", "name", None),
    ("people", "nmae", "has no column nmae"),
    ("poeple", "name", "There is no table gold.poeple yet"),
])
def test_a_mask_on_something_that_is_not_there(project, table, column, said):
    code, out = havn(project, "mask", "add", "--schema", "gold", "--table", table, "--column", column, "--method", "hash")
    assert code == 0
    assert (said in out) if said else ("There is no" not in out and "has no" not in out)


def test_the_api_says_it_too(project, monkeypatch):
    from fastapi.testclient import TestClient

    import havn.server.app as server

    monkeypatch.setattr(server, "PROJECT_DIR", project)
    client = TestClient(server.app)
    body = {"schema_name": "gold", "table_name": "people", "method": "hash"}
    assert not client.post("/api/masking/policies", json={**body, "column_name": "name"}).json().get("warning")
    answer = client.post("/api/masking/policies", json={**body, "column_name": "nmae"}).json()
    assert "has no column nmae" in answer["warning"]


def test_a_version_of_nothing(tmp_path):
    (tmp_path / "project.yml").write_text("name: t\ndatabase:\n  path: w.duckdb\n")
    duckdb.connect(str(tmp_path / "w.duckdb")).close()
    code, out = havn(tmp_path, "version", "create")
    assert code == 1 and "No version was made" in out


def test_a_folder_is_not_a_backup(project):
    result = CliRunner().invoke(app, ["backup-verify", str(project), "-p", str(project)])
    assert result.exit_code == 1 and "is a folder" in " ".join(result.output.split())


def test_words_that_are_no_choice(project):
    assert havn(project, "pr", "--status", "opne")[0] == 1
    assert havn(project, "diff", "--format", "jsn")[0] == 1
    assert havn(project, "cdc", "reset", "--connector", "nope")[0] == 1


def test_query_json_is_json_whatever_the_numbers_are(project):
    result = CliRunner().invoke(app, [
        "query", "SELECT 'inf'::DOUBLE AS a, 'nan'::DOUBLE AS b, [1, 2] AS c, {'k': 1} AS d", "--json", "-p", str(project)])
    assert result.exit_code == 0, result.output
    text = result.output
    assert "Infinity" not in text and "NaN" not in text
    assert '"c"' in text and json.loads(text)


def test_init_from_something_that_is_not_there_leaves_no_folder(tmp_path):
    result = CliRunner().invoke(app, ["init", str(tmp_path / "new"), "--from", str(tmp_path / "nope")])
    assert result.exit_code != 0
    assert not (tmp_path / "new").exists()


def test_the_first_checkpoint_leaves_the_secrets_out(project):
    (project / ".env").write_text("KEY=x\n")
    for args in (("init",), ("config", "user.email", "t@havn.dev"), ("config", "user.name", "T"),
                 ("config", "commit.gpgsign", "false")):
        subprocess.run(["git", *args], cwd=project, check=True, capture_output=True)
    code, out = havn(project, "checkpoint", "-m", "first")
    assert code == 0, out
    files = subprocess.run(["git", "ls-files"], cwd=project, capture_output=True, text=True).stdout.split()
    assert "project.yml" in files and ".env" not in files


def test_a_failed_model_names_the_line_of_its_file(project):
    (project / "transform/gold/bad.sql").write_text(
        "@config materialized=table, schema=gold\n\nSELECT id,\n       nmae\nFROM gold.people\n")
    result = CliRunner().invoke(app, ["transform", "--skip-check", "-p", str(project)])
    assert result.exit_code == 1
    assert "LINE 4:" in result.output, result.output


def test_every_macro_in_a_file_from_several_threads(project):
    (project / "macros").mkdir()
    (project / "macros/m.sql").write_text(
        "CREATE OR REPLACE MACRO one(x) AS x + 1;\nCREATE OR REPLACE MACRO two(x) AS x + 2;\n")
    from havn.engine.macros import register_macros

    conn = connect(str(project / "w.duckdb"), project_dir=project)
    failed = []

    def again():
        cursor = conn.cursor()
        try:
            for _ in range(20):
                register_macros(cursor, project, force_reload=True)
                assert cursor.execute("SELECT one(1), two(1)").fetchall() == [(2, 3)]
        except Exception as e:
            failed.append(e)

    threads = [threading.Thread(target=again) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    conn.close()
    assert not failed
