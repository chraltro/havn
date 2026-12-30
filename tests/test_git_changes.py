"""Reading what a commit, a branch or an edited file changes, line by line, and taking it back."""

import subprocess
from pathlib import Path

import duckdb
import pytest

from havn.engine import git
from havn.engine.git_changes import commit_changes, file_change, read_changes, undo_commit
from havn.together.pr import create_pr, get_pr, keep_review, merge_pr, pr_changed_lines, undo_merge


def _git(where: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=where, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture(params=["", "part/havn"])
def project(tmp_path, request, monkeypatch):
    """A project that is a repository, and one that is a folder in it."""
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "none"))
    root = tmp_path / "repo"
    here = root / request.param
    (here / "transform").mkdir(parents=True)
    _git(root, "init", "-q", "-b", "master")
    _git(root, "config", "user.email", "server@x")
    _git(root, "config", "user.name", "The Server")
    (here / "project.yml").write_text("name: t\n")
    (here / ".gitignore").write_text(".env\nwarehouse.duckdb\n")
    (here / "transform" / "salg på nett.sql").write_text("SELECT 1 AS a,\n       2 AS b\nFROM x\n")
    _git(root, "add", ".")
    _git(root, "commit", "-qm", "start")
    return here


def _commit(project: Path, name: str, text: str, message: str) -> str:
    (project / name).write_text(text)
    assert git.git_stage(project, [name])
    done = git.git_commit(project, message, "Kari Holm")
    assert done
    return done["hash"]


def test_an_edited_a_staged_and_a_new_file_can_all_be_read(project):
    name = "transform/salg på nett.sql"
    (project / name).write_text("SELECT 1 AS a,\n       3 AS b\nFROM x\n")
    change = file_change(project, name)
    assert (change["path"], change["added"], change["removed"]) == (name, 1, 1)
    assert "+       3 AS b" in change["patch"] and change["patch"].startswith("@@")
    assert file_change(project, name, staged=True) is None

    (project / "transform" / "new.sql").write_text("SELECT 1\n-- diff --git a b\n@@ x\n")
    fresh = file_change(project, "transform/new.sql")
    assert (fresh["status"], fresh["added"], fresh["removed"]) == ("U", 3, 0)

    git.git_stage(project, [name, "transform/new.sql"])
    assert file_change(project, name, staged=True)["added"] == 1
    assert file_change(project, "transform/new.sql", staged=True)["added"] == 3, "the page said that there was no diff"
    assert {f["path"] for f in read_changes(project, "diff", "--cached")} == {name, "transform/new.sql"}


def test_what_git_ignores_and_what_is_outside_is_never_shown(project, tmp_path):
    (project / ".env").write_text("KEY=secret\n")
    (tmp_path / "outside.txt").write_text("secret\n")
    (project / "link.txt").symlink_to(tmp_path / "outside.txt")
    up = "../" * (len(project.relative_to(tmp_path).parts))
    for path in (".env", "link.txt", f"{up}outside.txt", str(tmp_path / "outside.txt"), "--output=x"):
        found = file_change(project, path)
        assert found is None or "secret" not in found["patch"], path


def test_lines_of_a_file_that_is_kept_from_the_reader_are_left_out(project):
    (project / "seed.csv").write_text("name,salary\nKari,600000\n")
    kept = {"withheld": lambda p: p.suffix == ".csv"}
    for staged in (False, True):
        change = file_change(project, "seed.csv", staged=staged, **kept)
        assert (change["withheld"], change["patch"], change["added"]) == (True, "", None)
        git.git_stage(project, ["seed.csv"])
    sha = git.git_commit(project, "seed")["hash"]
    assert "600000" not in str(commit_changes(project, sha, **kept))


def test_renamed_binary_and_long_files(project, monkeypatch):
    _git(project, "mv", "transform/salg på nett.sql", "transform/nett.sql")
    (project / "logo.png").write_bytes(b"\x89PNG\0\0\1")
    monkeypatch.setattr("havn.engine.git_changes.LONGEST_PATCH", 200)
    (project / "long.sql").write_text("SELECT 1\n" * 100)
    _git(project, "add", ".")
    sha = git.git_commit(project, "many\n\nWhy this was done.", "Kari Holm")["hash"]
    found = commit_changes(project, sha[:7])
    assert (found["author"], found["message"], found["merge"]) == ("Kari Holm", "many\n\nWhy this was done.", False)
    by = {f["path"]: f for f in found["files"]}
    assert (by["transform/nett.sql"]["status"], by["transform/nett.sql"]["old_path"]) == ("R", "transform/salg på nett.sql")
    assert by["logo.png"]["binary"] and not by["logo.png"]["patch"]
    assert by["long.sql"]["cut"] and by["long.sql"]["added"] == 100 and len(by["long.sql"]["patch"]) <= 200
    assert commit_changes(project, "HEAD; ls") is None and commit_changes(project, "deadbeef") is None


def test_a_commit_is_taken_back_in_the_name_of_who_did_it(project):
    sha = _commit(project, "a.sql", "SELECT 1\n", "Add a")
    done = undo_commit(project, sha, "Ola Nord")
    assert done["success"] and done["files"] == ["a.sql"] and not (project / "a.sql").exists()
    assert git.git_log(project, 1)[0]["author"] == "Ola Nord"
    assert "undone already" in undo_commit(project, sha)["error"]
    assert undo_commit(project, done["hash"])["success"] and (project / "a.sql").exists(), "an undo can be undone"


def test_nothing_is_changed_when_a_commit_cannot_be_taken_back(project):
    first = _commit(project, "a.sql", "SELECT 1\n", "Add a")
    _commit(project, "a.sql", "SELECT 2\n", "Change a")
    (project / "project.yml").write_text("name: other\n")
    (project / "scratch.txt").write_text("mine")
    before = git.last_commit_hash(project)
    assert "a.sql has been changed since" in undo_commit(project, first)["error"]
    assert git.last_commit_hash(project) == before
    assert (project / "a.sql").read_text() == "SELECT 2\n"
    assert (project / "project.yml").read_text() == "name: other\n" and (project / "scratch.txt").exists()
    git.git_stage(project, ["project.yml"])
    assert "staged" in undo_commit(project, before)["error"]


def _merged(project):
    git.git_create_branch(project, "feature")
    _commit(project, "gold.sql", "SELECT 1\n", "Add gold")
    (project / ".havn/prs").mkdir(parents=True)
    _commit(project, ".havn/prs/other.json", "{}", "The record of another change")
    pr = create_pr(project, "Gold", "", "master", "feature", "kari", require_approval=False)
    assert git.git_checkout_branch(project, "master")["success"]
    result = merge_pr(project, pr.id, "ola", duckdb.connect(), author="Ola Nord")
    assert result["success"], result
    return pr.id


def test_a_merge_is_signed_and_can_be_undone(project):
    pr_id = _merged(project)
    assert git.git_log(project, 1)[0]["author"] == "Ola Nord", "the merge had the server's name"
    assert [f["path"] for f in pr_changed_lines(project, get_pr(project, pr_id)) if ".havn" not in f["path"]] == ["gold.sql"]

    done = undo_merge(project, pr_id, "kari", author="Kari Holm")
    assert done["success"], done
    assert not (project / "gold.sql").exists()
    assert (project / ".havn/prs/other.json").exists(), "a record says what was done, and is no part of it"
    pr = get_pr(project, pr_id)
    assert (pr.status, pr.undone_by, pr.undo_commit) == ("merged", "kari", done["commit"]), "the record of it stays"
    assert git.current_branch(project) == "master"
    assert "already" in undo_merge(project, pr_id, "kari")["error"]


def test_an_open_change_has_nothing_to_undo_and_edits_stand_in_the_way(project):
    pr_id = _merged(project)
    (project / "project.yml").write_text("name: other\n")
    assert "not committed" in undo_merge(project, pr_id, "kari")["error"]
    assert (project / "gold.sql").exists()
    git.git_create_branch(project, "next", checkout=False)
    other = create_pr(project, "Next", "", "master", "next", "kari")
    assert "not merged" in undo_merge(project, other.id, "ola")["error"]


def test_a_review_by_a_model_is_kept_at_the_lines_it_is_about(project):
    git.git_create_branch(project, "feature")
    _commit(project, "gold.sql", "SELECT 1\n", "Add gold")
    pr = create_pr(project, "Gold", "", "master", "feature", "kari")
    kept = keep_review(project, pr.id, "Claude via kari", (
        "Good work, with two remarks.\n\n"
        "- **`gold.sql:1`**: SELECT 1 has no name.\n  Give it one.\n"
        "2. gold.sql:3: Add an assertion.\n"
        "## Elsewhere\nother.sql:9: not in the change"))
    assert [(c.file, c.line) for c in kept] == [(None, None), ("gold.sql", 1), ("gold.sql", 3)]
    assert kept[1].body == "SELECT 1 has no name.\n  Give it one." and kept[1].commit
    assert "not in the change" in kept[0].body
    assert all(c.comment_type == "ai_review" for c in get_pr(project, pr.id).comments)


def test_the_branch_suggested_is_one_that_exists(project):
    git.git_create_branch(project, "feature/hr")
    assert git.default_branch(project) == "master"
    assert [b["name"] for b in git.git_branches(project) if b["is_default"]] == ["master"]
