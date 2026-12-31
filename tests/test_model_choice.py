"""Which language model works out answers, chosen on the Settings page."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import havn.server.app as server_app
from havn.config import load_project
from havn.engine.wizard.config import load_wizard_config, model_choice, provider_for
from havn.server.deps import clear_config_cache, reset_shared_conn


@pytest.fixture
def project(tmp_path):
    (tmp_path / "project.yml").write_text(
        "name: t # mine\ndatabase:\n  path: w.duckdb\nai:\n  wizard:\n    sample_rows: 3  # enough\n")
    reset_shared_conn()
    clear_config_cache()
    server_app.PROJECT_DIR, server_app.AUTH_ENABLED = tmp_path, False
    return tmp_path


def test_the_choice_is_written_and_used_by_the_next_question(project, monkeypatch):
    monkeypatch.setattr("havn.engine.ai.providers.shutil.which", lambda name: f"/usr/bin/{name}")
    api = TestClient(server_app.app)
    usual = load_wizard_config(load_project(project))
    now = api.get("/api/config/model").json()
    assert (now["model"], now["effort"]) == (usual.builder_model, usual.builder_effort)
    assert {"id": "claude-haiku-5-5", "name": "Haiku 5.5"} in now["models"]
    kept = api.put("/api/config/model", json={"model": "claude-haiku-5-5", "effort": "high"}).json()
    assert (kept["model"], kept["effort"]) == ("claude-haiku-5-5", "high")
    written = (project / "project.yml").read_text()
    assert "name: t # mine" in written and "sample_rows: 3  # enough" in written
    provider = provider_for("builder", load_project(project))
    assert (provider.model, provider.effort) == ("claude-haiku-5-5", "high")
    # What sorts the questions is quick work, and stays with its own model.
    assert provider_for("router", load_project(project)).model == usual.router_model


@pytest.mark.parametrize("body", [
    {"model": "--dangerously-skip-permissions", "effort": "low"},
    {"model": "", "effort": "low"},
    {"model": "a b", "effort": "low"},
    {"model": "claude-haiku-5-5\n", "effort": "low"},
    {"model": "claude-haiku-5-5", "effort": "all"},
])
def test_only_the_name_of_a_model_is_taken(project, body):
    before = (project / "project.yml").read_text()
    assert TestClient(server_app.app).put("/api/config/model", json=body).status_code == 422
    assert (project / "project.yml").read_text() == before


def test_a_model_nobody_listed_is_among_the_choices_and_another_service_has_none(project):
    (project / "project.yml").write_text("name: t\nai:\n  wizard:\n    builder_model: claude-new-9\n")
    assert model_choice(load_project(project))["models"][-1] == {"id": "claude-new-9", "name": "claude-new-9"}
    (project / "project.yml").write_text("name: t\nai:\n  provider: gemini\n  wizard:\n    builder_model: g-1\n")
    other = model_choice(load_project(project))
    assert (other["model"], other["models"]) == ("g-1", [])
