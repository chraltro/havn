"""A project has its history from the first day, without its secrets or its data."""

import subprocess

import pytest
from typer.testing import CliRunner

from havn.engine.git import git_commit, git_log, git_stage, start_history


def _git(where, *args):
    return subprocess.run(["git", *args], cwd=where, capture_output=True, text=True, check=True).stdout


@pytest.fixture(autouse=True)
def nobody(monkeypatch, tmp_path):
    """A machine where nobody has told git who they are."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "none"))
    monkeypatch.setenv("EMAIL", "")
    for name in ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL"):
        monkeypatch.delenv(name, raising=False)


def test_a_new_project_has_its_first_commit(tmp_path):
    from havn.cli import app

    where = tmp_path / "shop"
    done = CliRunner().invoke(app, ["init", "shop", "--dir", str(where)])
    assert done.exit_code == 0, done.output
    kept = _git(where, "ls-files").splitlines()
    assert "project.yml" in kept and any(f.startswith("transform/") for f in kept)
    assert ".env" not in kept
    assert _git(where, "status", "--porcelain") == ""


def test_an_older_project_leaves_out_what_must_not_be_shared(tmp_path):
    for name in ("transform/gold/sales.sql", "data/customers.csv", "warehouse.duckdb", ".env", ".env.prod",
                 "ingest/private.pem", ".havn/wizard/files/pay.xlsx", ".havn/serve.key", "project.yml"):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x")
    (tmp_path / "seeds").mkdir()
    (tmp_path / "seeds" / "large.csv").write_bytes(b"x" * (3 * 1024 * 1024))
    (tmp_path / ".gitignore").write_text("mine/")
    done = start_history(tmp_path, author="Jonas Lindqvist")
    assert done["success"] and done["committed"] == 3
    assert _git(tmp_path, "ls-files").splitlines() == [".gitignore", "project.yml", "transform/gold/sales.sql"]
    assert (tmp_path / ".gitignore").read_text().startswith("mine/\n")
    assert not start_history(tmp_path)["success"]


def test_a_commit_names_the_person_and_not_the_server(tmp_path):
    (tmp_path / "project.yml").write_text("name: x\n")
    start_history(tmp_path, author="Jonas Lindqvist")
    (tmp_path / "project.yml").write_text("name: y\n")
    assert git_stage(tmp_path, ["project.yml"])
    assert git_commit(tmp_path, "Rename", author="Eva <x@y.no>\nLunde")
    assert _git(tmp_path, "log", "-1", "--format=%an|%ae").strip() == "Eva  x@y.no  Lunde|havn@localhost"
    assert [c["message"] for c in git_log(tmp_path)][0] == "Rename"


def test_without_git_on_the_machine_a_project_is_still_made(tmp_path, monkeypatch):
    from havn.cli import app

    monkeypatch.setenv("PATH", str(tmp_path))
    where = tmp_path / "shop"
    done = CliRunner().invoke(app, ["init", "shop", "--dir", str(where), "--empty"])
    assert done.exit_code == 0 and (where / "project.yml").is_file()
    assert "Git is not installed" in " ".join(done.output.split())
