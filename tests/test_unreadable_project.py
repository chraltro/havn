"""A wrong value in project.yml is told in words, and does not stop a running server."""

from __future__ import annotations

import time

import duckdb
import pytest
from fastapi.testclient import TestClient

from havn.config import ProjectConfigError, check_memory_limit, load_project

GOOD = "name: harbour\ndatabase:\n  path: warehouse.duckdb\n"


@pytest.fixture
def project(tmp_path, monkeypatch):
    import havn.server.app as server_app
    from havn.server.deps import _clear_config_cache, _config_good, reset_shared_conn

    (tmp_path / "project.yml").write_text(GOOD)
    (tmp_path / "transform" / "bronze").mkdir(parents=True)
    duckdb.connect(str(tmp_path / "warehouse.duckdb")).execute("CREATE TABLE a AS SELECT 1 AS id").close()
    monkeypatch.setattr(server_app, "PROJECT_DIR", tmp_path)
    monkeypatch.setattr(server_app, "AUTH_ENABLED", False)
    monkeypatch.setattr(server_app, "ACTIVE_ENV", None)

    def forget():
        reset_shared_conn()
        _clear_config_cache()
        _config_good.update(config=None, path=None, problem=None)

    forget()
    yield tmp_path
    forget()


@pytest.fixture
def client(project):
    import havn.server.app as server_app

    return TestClient(server_app.app, raise_server_exceptions=False)


def _write(project, text):
    path = project / "project.yml"
    before = path.stat().st_mtime
    path.write_text(text)
    import os

    os.utime(path, (time.time(), before + 5))


@pytest.mark.parametrize("value", ["4GB", "4 gb", "1.5GiB", "512MB", "75%", "2T", "none"])
def test_a_size_or_a_share_is_a_memory_limit(value):
    assert check_memory_limit(value) == value


@pytest.mark.parametrize("value", ["nope", "4", "-1", "0GB", "10KB", "0%", "4GB'; DROP TABLE a; --", "99999999999TB"])
def test_what_no_warehouse_opens_with_is_refused(value):
    with pytest.raises(ValueError, match="memory_limit is"):
        check_memory_limit(value)


@pytest.mark.parametrize(("text", "said"), [
    ("database:\n  memory_limit: nope\n", "memory_limit is 'nope'"),
    ("database:\n  threads: many\n", "database.threads is 'many'"),
    ("streams:\n  a:\n    steps: 3\n", "'steps' of a stream must be a list"),
    ("streams:\n  a:\n    steps: [3]\n", "a step of a stream"),
    ("branches: 3\n", "'branches' must be a mapping"),
    ("rewind:\n  enabled: maybe\n", "enabled is 'maybe'"),
    ("name: [\n", "not valid YAML"),
])
def test_wrong_values_are_told_one_way(tmp_path, text, said):
    (tmp_path / "project.yml").write_text(text)
    with pytest.raises(ProjectConfigError) as told:
        load_project(tmp_path)
    assert said in str(told.value)
    assert "errors.pydantic.dev" not in str(told.value)


def test_a_project_can_be_called_2026(tmp_path):
    (tmp_path / "project.yml").write_text("name: 2026\n")
    assert load_project(tmp_path).name == "2026"


def test_settings_refuse_a_limit_that_stops_every_page(client, project):
    refused = client.put("/api/config/database", json={"memory_limit": "nope", "threads": 0})
    assert refused.status_code == 400
    assert "memory_limit is 'nope'" in refused.json()["detail"]
    assert (project / "project.yml").read_text() == GOOD
    assert client.get("/api/home").status_code == 200


def test_the_editor_does_not_save_a_project_file_that_cannot_be_read(client, project):
    for send in (
        lambda text: client.put("/api/files/project.yml", json={"content": text}),
        lambda text: client.put("/api/files", json={"files": [{"path": "./project.yml", "content": text}]}),
    ):
        refused = send("name: [\n")
        assert refused.status_code == 400
        assert refused.json()["detail"].startswith("Not saved. project.yml is not valid YAML")
        assert (project / "project.yml").read_text() == GOOD
        assert send(GOOD).status_code == 200
    moved = client.post("/api/files/project.yml/move", json={"destination": "old.yml"})
    assert moved.status_code == 400
    assert (project / "project.yml").exists()


def test_a_running_server_keeps_the_settings_it_could_read(client, project):
    assert client.get("/api/home").json()["attention"] == []
    _write(project, "name: [\n")
    home = client.get("/api/home")
    assert home.status_code == 200
    assert home.json()["project_name"] == "harbour"
    first = home.json()["attention"][0]
    assert first["title"] == "project.yml cannot be read"
    assert first["path"] == "project.yml"
    assert "not valid YAML" in first["detail"]

    _write(project, GOOD.replace("harbour", "quay"))
    home = client.get("/api/home").json()
    assert (home["project_name"], home["attention"]) == ("quay", [])


def test_a_server_started_with_a_broken_file_says_why(client, project, monkeypatch):
    import havn.server.app as server_app

    _write(project, "database: 3\n")
    said = client.get("/api/home")
    assert said.status_code == 500
    assert "'database' must be a mapping" in said.json()["detail"]
    # With sign-in on nobody can be recognised yet, and the message quotes the file.
    monkeypatch.setattr(server_app, "AUTH_ENABLED", True)
    said = client.get("/api/home", headers={"Authorization": "Bearer x"})
    assert said.status_code == 500
    assert "mapping" not in said.text and "log says why" in said.json()["detail"]


def test_switching_to_an_environment_that_cannot_be_read_goes_back(client, project):
    environments = "environments:\n  dev: {}\n  prod:\n    database:\n      memory_limit: nope\n"
    _write(project, GOOD + environments)
    refused = client.put("/api/environment/prod")
    assert refused.status_code == 400
    assert "memory_limit is 'nope'" in refused.json()["detail"]
    assert client.get("/api/environment").json()["active"] == "dev"


@pytest.mark.parametrize("path", [
    "/api/history?limit=-1", "/api/history?limit=99999999999999999999", "/api/history/runs?limit=-1",
    "/api/alerts?limit=-1", "/api/anomalies?limit=-1", "/api/rewind/runs?limit=-1", "/api/job-runs?limit=-1",
])
def test_a_strange_limit_is_the_requests_mistake(client, path):
    assert client.get(path).status_code == 422


def test_names_no_file_can_have(client):
    assert client.get("/api/files/" + "x" * 300).status_code == 400
    assert client.get("/api/files/a%00b").status_code == 400
    assert client.post("/api/lint/file", json={"path": "a\x00b.sql"}).status_code == 400
    assert client.get("/api/prs/-1").status_code == 404
    assert client.get("/" + "x" * 300).status_code == 400


def test_a_file_that_cannot_be_imported_is_told_why(client, project):
    (project / "data").mkdir()
    (project / "data" / "sales.csv").write_text("id\n1\n")
    body = {"file_path": "data/sales.csv", "target_schema": "landing"}
    refused = client.post("/api/import/file", json={**body, "target_table": "2024_sales"})
    assert refused.status_code == 400
    assert "2024_sales" in refused.json()["detail"]
    assert client.post("/api/import/file", json={**body, "file_path": "data/none.csv", "target_table": "a"}).status_code == 404
    assert client.post("/api/import/file", json={**body, "target_table": "sales"}).json()["rows"] == 1


def test_a_rename_fix_only_touches_models(client, project):
    (project / ".env").write_text("SECRET=a\n")
    (project / "transform" / "bronze" / "c.sql").write_text("SELECT email FROM a\n")
    fix = {"old_name": "email", "new_name": "mail"}
    for path in (".env", "../outside.sql", "project.yml", "transform/../.env"):
        refused = client.post("/api/sentinel/apply-fix", json={"model_path": path, "old_name": "SECRET", "new_name": "x"})
        assert refused.status_code == 400
    assert (project / ".env").read_text() == "SECRET=a\n"
    at = "transform/bronze/c.sql"
    assert client.post("/api/sentinel/apply-fix", json={**fix, "model_path": at, "new_name": "1; DROP"}).status_code == 400
    assert client.post("/api/sentinel/apply-fix", json={**fix, "model_path": at}).status_code == 200
    assert (project / at).read_text() == "SELECT mail FROM a\n"


def test_questions_to_check_are_read_from_yml_files_only(client, project):
    (project / ".env").write_text("SECRET: [a\n")
    refused = client.post("/api/ask/eval", json={"paths": [".env"]})
    assert refused.status_code == 400
    assert "SECRET" not in refused.text
