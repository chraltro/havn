"""A sample project that has got work of its own is no longer just the sample."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from havn.cli import app
from havn.templates import SAMPLE_CLEARED_DIRS, SAMPLE_FILES, files_beside_the_sample, name_a_few

OWN = "ingest/connector_tripletex.py"


@pytest.fixture
def sample(tmp_path, monkeypatch) -> Path:
    monkeypatch.chdir(tmp_path)
    try:
        app(args=["init", "shop"], standalone_mode=False)
    except SystemExit as e:
        assert not e.code
    return tmp_path / "shop"


@pytest.fixture
def client(sample, monkeypatch):
    import havn.server.app as server_app
    from havn.server import deps

    def reset():
        deps.reset_shared_conn()
        deps._clear_config_cache()

    reset()
    monkeypatch.setattr(server_app, "PROJECT_DIR", sample)
    monkeypatch.setattr(server_app, "AUTH_ENABLED", False)
    yield TestClient(server_app.app)
    reset()


def test_a_new_sample_project_holds_nothing_but_the_sample(sample):
    assert files_beside_the_sample(sample) == []
    written = {
        p.relative_to(sample).as_posix()
        for folder in SAMPLE_CLEARED_DIRS
        for p in (sample / folder).rglob("*")
        if p.is_file()
    }
    assert written == set(SAMPLE_FILES)


def test_own_files_are_found_and_named_briefly(sample):
    for rel in (OWN, "transform/gold/overdue.sql", "transform/silver/a.sql", "transform/silver/b.sql"):
        (sample / rel).write_text("-- mine\n", encoding="utf-8")
    (sample / "ingest" / "__pycache__").mkdir()
    (sample / "ingest" / "__pycache__" / "x.pyc").write_bytes(b"")
    own = files_beside_the_sample(sample)
    assert own == [OWN, "transform/gold/overdue.sql", "transform/silver/a.sql", "transform/silver/b.sql"]
    assert name_a_few(own) == f"{OWN}, transform/gold/overdue.sql, transform/silver/a.sql and 1 more"
    assert name_a_few(own[:2]) == f"{OWN}, transform/gold/overdue.sql"


def test_home_calls_it_the_sample_only_while_it_is(client, sample):
    assert client.get("/api/home").json()["is_sample"] is True
    assert client.get("/api/overview").json()["is_sample"] is True
    (sample / OWN).write_text("print('mine')\n", encoding="utf-8")
    assert client.get("/api/home").json()["is_sample"] is False
    assert client.get("/api/overview").json()["is_sample"] is False


def test_starting_fresh_is_refused_once_there_is_work_of_your_own(client, sample):
    (sample / OWN).write_text("print('mine')\n", encoding="utf-8")
    refused = client.post("/api/project/clear-sample")
    assert refused.status_code == 409
    assert OWN in refused.json()["detail"]
    assert (sample / OWN).exists()
    assert (sample / "transform" / "bronze" / "earthquakes.sql").exists()
    assert "sample: true" in (sample / "project.yml").read_text(encoding="utf-8")


def test_starting_fresh_still_clears_an_untouched_sample(client, sample):
    assert client.post("/api/project/clear-sample").status_code == 200
    assert not (sample / "transform" / "bronze" / "earthquakes.sql").exists()
    assert "sample" not in (sample / "project.yml").read_text(encoding="utf-8")


def test_the_command_line_says_which_of_your_own_files_would_go(sample, monkeypatch, capsys):
    (sample / OWN).write_text("print('mine')\n", encoding="utf-8")
    asked: list[str] = []

    def confirm(text, *a, **k):
        asked.append(text)
        return False

    monkeypatch.setattr("typer.confirm", confirm)
    with pytest.raises(BaseException):
        app(args=["clear", "--project", str(sample)], standalone_mode=False)
    assert asked == [
        f"This will delete all sample files, 1 file of your own ({OWN}) and the warehouse database. Continue?"
    ]
    assert (sample / OWN).exists()
