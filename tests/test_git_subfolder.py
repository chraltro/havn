"""A project that is a folder in its repository, and files with letters git escapes."""

from __future__ import annotations

import json
import subprocess

import duckdb
import pytest
from typer.testing import CliRunner

from havn.cli import app
from havn.engine import git
from havn.engine.database import ensure_meta_table


def _git(cwd, *args):
    subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True)


@pytest.fixture
def project(tmp_path):
    inner = tmp_path / "data" / "shop"
    (inner / "transform/gold").mkdir(parents=True)
    (inner / "project.yml").write_text("name: t\ndatabase:\n  path: w.duckdb\n")
    (inner / ".gitignore").write_text("*.duckdb\n*.wal\n.havn/\n")
    (inner / "seeds").mkdir()
    (inner / "seeds/kjøp.csv").write_text("n\n1\n")
    (inner / "transform/gold/a.sql").write_text("SELECT 1 AS n\n")
    (inner / "transform/gold/other.sql").write_text("SELECT 1 AS n\n")
    (tmp_path / "README.md").write_text("x\n")
    _git(tmp_path, "init", "-b", "main")
    for key, value in (("user.email", "t@havn.dev"), ("user.name", "T"), ("commit.gpgsign", "false")):
        _git(tmp_path, "config", key, value)
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-m", "first")
    return inner


def _branch_changes(project):
    _git(project, "checkout", "-b", "feat")
    (project / "transform/gold/a.sql").write_text("SELECT 2 AS n\n")
    (project / "transform/gold/new.sql").write_text("SELECT n + 1 AS n FROM gold.a\n")
    (project.parent.parent / "README.md").write_text("y\n")
    _git(project, "add", "-A", str(project.parent.parent))
    _git(project, "commit", "-m", "change")


def test_files_are_named_from_the_project(project):
    (project / "seeds/kjøp.csv").write_text("SELECT 5 AS n\n")
    (project / "seeds/to ord.csv").write_text("SELECT 6 AS n\n")
    assert git.changed_files(project) == ["seeds/kjøp.csv", "seeds/to ord.csv"]
    assert git.git_status_detailed(project) == [
        {"path": "seeds/kjøp.csv", "status": "M", "staged": False},
        {"path": "seeds/to ord.csv", "status": "U", "staged": False},
    ]
    # And the same names are taken back.
    assert "SELECT 5" in git.git_diff(project, "seeds/kjøp.csv")
    assert git.git_stage(project, ["seeds/kjøp.csv", "seeds/to ord.csv"])
    assert {(f["path"], f["staged"]) for f in git.git_status_detailed(project)} == {
        ("seeds/kjøp.csv", True), ("seeds/to ord.csv", True)}
    assert git.git_unstage(project, ["seeds/kjøp.csv"])
    assert git.git_discard_changes(project, ["seeds/kjøp.csv"])
    assert git.changed_files(project) == ["seeds/to ord.csv"]


def test_a_renamed_file_has_its_new_name(project):
    _git(project, "mv", "transform/gold/a.sql", "transform/gold/b.sql")
    assert git.git_status_detailed(project) == [{"path": "transform/gold/b.sql", "status": "R", "staged": True}]


def test_a_pull_request_builds_the_project_in_the_branch(project):
    from havn.together.pr import build_pr, create_pr

    conn = duckdb.connect(str(project / "w.duckdb"))
    ensure_meta_table(conn)
    conn.execute("CREATE SCHEMA gold")
    conn.execute("CREATE TABLE gold.a AS SELECT 1 AS n")
    _branch_changes(project)
    _git(project, "checkout", "main")
    pr = create_pr(project, title="t", description="", base_ref="main", head_ref="feat", author="me")
    record = build_pr(project, pr.id, conn)
    conn.close()
    assert record["status"] == "success", record["error"]
    # Views are compared too, and a table that has become a view is not a table that is gone.
    diff = record["data_diff"]
    assert diff["gold.new"]["status"] == "added" and diff["gold.a"]["status"] == "modified"
    assert {"gold.a", "gold.new"} <= set(record["lineage_impact"]["changed"])
    assert not (project / ".havn/pr-build" / pr.id).exists()


def test_only_the_named_files_are_committed(project):
    (project / "transform/gold/a.sql").write_text("SELECT 9 AS n\n")
    (project / "transform/gold/other.sql").write_text("SELECT 9 AS n\n")
    (project / "transform/gold/new.sql").write_text("SELECT 1 AS n\n")
    (project / "left.csv").write_text("n\n")
    _git(project, "add", "transform/gold/other.sql")
    made = git.commit_files(project, ["transform/gold/new.sql", "transform/gold/a.sql", "w.duckdb"], "Answer: new", "Kari Nordmann")
    assert made == git.last_commit_hash(project)
    said = subprocess.run(["git", "show", "--name-only", "--format=%an|%s"], cwd=project, capture_output=True, text=True).stdout.split()
    assert said == ["Kari", "Nordmann|Answer:", "new", "data/shop/transform/gold/a.sql", "data/shop/transform/gold/new.sql"]
    # What somebody had staged is still staged, and what they had not is still not.
    assert git.git_status_detailed(project) == [{"path": "transform/gold/other.sql", "status": "M", "staged": True},
                                                {"path": "left.csv", "status": "U", "staged": False}]
    assert git.commit_files(project, ["transform/gold/new.sql"], "Answer: new") is None, "nothing has changed in it"
    _git(project, "checkout", "--detach")
    assert git.commit_files(project, ["left.csv"], "x") is None


def test_a_pull_joins_an_answer_committed_here_with_what_others_did(project, tmp_path_factory):
    there = tmp_path_factory.mktemp("remote")
    _git(there, "clone", str(project.parent.parent), "work")
    _git(project, "remote", "add", "origin", str(there / "work"))
    (there / "work/README.md").write_text("theirs\n")
    _git(there / "work", "-c", "user.name=B", "-c", "user.email=b@havn.dev", "commit", "-am", "theirs")
    (project / "transform/gold/new.sql").write_text("SELECT 1 AS n\n")
    assert git.commit_files(project, ["transform/gold/new.sql"], "Answer: new")
    pulled = git.git_pull(project, branch="main")
    assert pulled["success"], pulled
    assert (project.parent.parent / "README.md").read_text() == "theirs\n" and (project / "transform/gold/new.sql").is_file()


def test_a_deploy_builds_the_project_in_the_ref(project):
    from havn.engine.deploy import new_record, run_deploy

    _branch_changes(project)
    conn = duckdb.connect(str(project / "prod.duckdb"))
    ensure_meta_table(conn)
    record = run_deploy(project, new_record("prod", "feat", deployed_by="a"), conn, db_path=str(project / "prod.duckdb"))
    assert record["status"] == "success", record
    assert conn.execute("SELECT n FROM gold.new").fetchall() == [(3,)]
    conn.close()


def test_diff_against_a_branch_finds_the_changed_models(project):
    assert CliRunner().invoke(app, ["transform", "-p", str(project)]).exit_code == 0
    _branch_changes(project)
    result = CliRunner().invoke(app, ["diff", "--against", "main", "--format", "json", "-p", str(project)])
    assert result.exit_code == 0, result.output
    names = {row["model"] for row in json.loads(result.output)}
    assert names == {"gold.a", "gold.new"}


def test_diff_against_something_that_is_not_there(project):
    assert CliRunner().invoke(app, ["transform", "-p", str(project)]).exit_code == 0
    result = CliRunner().invoke(app, ["diff", "--against", "nope", "-p", str(project)])
    assert result.exit_code == 1 and "nope" in result.output
