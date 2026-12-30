"""Closing the first-account window: HAVN_SETUP_CODE and HAVN_SETUP=off."""

from __future__ import annotations

import logging
import os

import duckdb
import pytest
from fastapi.testclient import TestClient

from havn.together import sign_in

CODE = "correct-horse-battery-æ"
ADMIN = {"username": "kari", "password": "a-long-password"}


@pytest.fixture
def serve(tmp_path, monkeypatch):
    """Start an empty server the way uvicorn does, with the given environment."""
    import havn.server.app as server_app
    from havn.server import deps, setup_guard

    (tmp_path / "project.yml").write_text("name: t\ndatabase:\n  path: warehouse.duckdb\n")
    duckdb.connect(str(tmp_path / "warehouse.duckdb")).close()
    monkeypatch.setattr(server_app, "PROJECT_DIR", tmp_path)
    monkeypatch.setattr(server_app, "AUTH_ENABLED", True)
    started = []

    def reset():
        setup_guard.reset()
        deps.reset_shared_conn()
        deps.clear_config_cache()
        sign_in.invalidate_token_cache()
        with sign_in._login_attempts_lock:
            sign_in._login_attempts.clear()

    def start(dotenv: str = "", **env) -> TestClient:
        reset()
        for name in ("HAVN_SETUP", "HAVN_SETUP_CODE"):
            monkeypatch.delenv(name, raising=False)
        for name, value in env.items():
            monkeypatch.setenv(name, value)
        if dotenv:
            (tmp_path / ".env").write_text(dotenv, encoding="utf-8")
        client = TestClient(server_app.app)
        client.__enter__()
        started.append(client)
        return client

    yield start
    for client in started:
        client.__exit__(None, None, None)
    reset()


def _status(client) -> dict:
    return client.get("/api/auth/status").json()


def test_without_settings_the_first_caller_becomes_admin(serve):
    client = serve()
    assert _status(client) == {"auth_enabled": True, "needs_setup": True}
    assert client.post("/api/auth/setup", json=ADMIN).status_code == 200


def test_setup_needs_the_code_and_never_logs_it(serve, caplog):
    client = serve(HAVN_SETUP_CODE=CODE)
    assert _status(client) == {"auth_enabled": True, "needs_setup": True, "setup_code_required": True}
    with caplog.at_level(logging.DEBUG):
        for body in (ADMIN, {**ADMIN, "setup_code": CODE[:-1]}, {**ADMIN, "setup_code": ""}):
            refused = client.post("/api/auth/setup", json=body)
            assert (refused.status_code, refused.json()) == (403, {"detail": "The setup code is missing or wrong"})
        made = client.post("/api/auth/setup", json={**ADMIN, "setup_code": CODE})
    assert made.status_code == 200 and made.json()["role"] == "admin"
    assert "correct-horse" not in caplog.text and "correct-horse" not in made.text
    # Once there is an account the code says nothing about the server.
    assert _status(client) == {"auth_enabled": True, "needs_setup": False}


def test_guesses_are_rate_limited(serve):
    client = serve(HAVN_SETUP_CODE=CODE)
    codes = [client.post("/api/auth/setup", json={**ADMIN, "setup_code": f"guess-{i}"}).status_code for i in range(6)]
    assert codes == [403] * 5 + [429]
    assert client.post("/api/auth/setup", json={**ADMIN, "setup_code": CODE}).status_code == 429


@pytest.mark.parametrize("where", ["environment", "dotenv"])
def test_a_script_cannot_read_the_code(serve, where):
    client = serve(HAVN_SETUP_CODE=CODE) if where == "environment" else serve(dotenv=f'HAVN_SETUP_CODE="{CODE}"\n')
    assert _status(client)["setup_code_required"] is True  # also loads the config, and .env with it
    assert "HAVN_SETUP_CODE" not in os.environ


def test_setup_off_refuses_everyone(serve):
    client = serve(HAVN_SETUP="off", HAVN_SETUP_CODE=CODE)
    assert _status(client) == {"auth_enabled": True, "needs_setup": False}
    refused = client.post("/api/auth/setup", json={**ADMIN, "setup_code": CODE})
    assert refused.status_code == 403
    assert "turned off" in refused.json()["detail"]


@pytest.mark.parametrize("env, says", [
    ({"HAVN_SETUP_CODE": "hemmelig"}, "HAVN_SETUP_CODE must be at least 12 characters"),
    ({"HAVN_SETUP": "offf"}, "HAVN_SETUP must be on or off"),
])
def test_a_setting_that_cannot_be_used_stops_the_start(serve, tmp_path, monkeypatch, env, says):
    from typer.testing import CliRunner

    from havn.cli import app
    from havn.server import setup_guard

    with pytest.raises(setup_guard.SetupGuardError):
        serve(**env)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    ran = CliRunner().invoke(app, ["serve", "--auth", "--project", str(tmp_path)])
    assert ran.exit_code == 1
    assert says in " ".join(ran.output.split())
    assert "hemmelig" not in ran.output
