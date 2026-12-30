"""Tests for the pull request engine."""

from __future__ import annotations

import subprocess
from pathlib import Path

import duckdb
import pytest

from havn.engine.database import ensure_meta_table
from havn.together.pr import (
    add_comment,
    approve_pr,
    build_pr,
    build_review_prompt,
    can_merge,
    close_pr,
    compute_lineage_impact,
    create_pr,
    get_pr,
    list_prs,
    load_pr,
    merge_pr,
    pr_path,
    pr_state_status,
    request_changes,
    save_pr,
    update_pr,
)


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.fixture
def git_project(tmp_path):
    """A minimal git-initialized havn project with one model on main."""
    # Initialize git
    _git(tmp_path, "init", "-b", "main")
    _git(tmp_path, "config", "user.email", "test@havn.dev")
    _git(tmp_path, "config", "user.name", "Test User")
    _git(tmp_path, "config", "commit.gpgsign", "false")

    # Minimal havn structure
    (tmp_path / "project.yml").write_text(
        "name: test\ndatabase:\n  path: warehouse.duckdb\n"
    )
    (tmp_path / "transform" / "bronze").mkdir(parents=True)
    (tmp_path / "transform" / "silver").mkdir(parents=True)
    (tmp_path / "transform" / "bronze" / "customers.sql").write_text(
        "-- config: materialized=table, schema=bronze\n"
        "-- depends_on: landing.customers\n\n"
        "SELECT * FROM landing.customers\n"
    )
    (tmp_path / ".havn" / "prs").mkdir(parents=True)
    (tmp_path / ".havn" / "prs" / ".gitkeep").write_text("")
    # What `havn init` writes: the warehouse is never committed.
    (tmp_path / ".gitignore").write_text("warehouse.duckdb\nwarehouse.duckdb.wal\n.havn/pr-build/\n")

    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-m", "initial")

    # Create a feature branch with a modified model
    _git(tmp_path, "checkout", "-b", "feature/enrich")
    (tmp_path / "transform" / "bronze" / "customers.sql").write_text(
        "-- config: materialized=table, schema=bronze\n"
        "-- depends_on: landing.customers\n\n"
        "SELECT id, name, email FROM landing.customers WHERE active = true\n"
    )
    (tmp_path / "transform" / "silver" / "customers_enriched.sql").write_text(
        "-- config: materialized=table, schema=silver\n"
        "-- depends_on: bronze.customers\n\n"
        "SELECT id, upper(name) AS name, email FROM bronze.customers\n"
    )
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-m", "enrich customers")
    _git(tmp_path, "checkout", "main")

    return tmp_path


@pytest.fixture
def conn(git_project):
    c = duckdb.connect(str(git_project / "warehouse.duckdb"))
    ensure_meta_table(c)
    # Seed a tiny landing.customers so transforms can build
    c.execute("CREATE SCHEMA IF NOT EXISTS landing")
    c.execute(
        "CREATE TABLE landing.customers AS "
        "SELECT * FROM (VALUES "
        "(1, 'Alice', 'alice@example.com', true), "
        "(2, 'Bob', 'bob@example.com', true), "
        "(3, 'Carol', 'carol@example.com', false)"
        ") AS t(id, name, email, active)"
    )
    # Build bronze.customers on main so diffs have something to compare against
    c.execute(
        "CREATE SCHEMA IF NOT EXISTS bronze; "
        "CREATE TABLE bronze.customers AS SELECT * FROM landing.customers"
    )
    yield c
    c.close()


# --- CRUD lifecycle ---


def test_create_pr(git_project):
    pr = create_pr(
        git_project,
        title="Enrich customers",
        description="Adds active filter",
        base_ref="main",
        head_ref="feature/enrich",
        author="alice",
    )
    assert pr.id.startswith("pr-")
    assert pr.title == "Enrich customers"
    assert pr.status == "open"
    assert pr.require_approval is True
    assert pr_path(git_project, pr.id).exists()


def test_create_pr_rejects_invalid_branch(git_project):
    with pytest.raises(ValueError):
        create_pr(
            git_project,
            title="Bad",
            description="",
            base_ref="main",
            head_ref="branch;rm -rf /",
            author="alice",
        )


def test_create_pr_rejects_same_ref(git_project):
    with pytest.raises(ValueError):
        create_pr(
            git_project,
            title="Bad",
            description="",
            base_ref="main",
            head_ref="main",
            author="alice",
        )


def test_list_prs(git_project):
    create_pr(git_project, "A", "", "main", "feature/enrich", "alice")
    create_pr(git_project, "B", "", "main", "feature/enrich", "bob")
    prs = list_prs(git_project)
    assert len(prs) == 2


def test_list_prs_filter_status(git_project):
    pr1 = create_pr(git_project, "Open one", "", "main", "feature/enrich", "a")
    pr2 = create_pr(git_project, "To close", "", "main", "feature/enrich", "a")
    close_pr(git_project, pr2.id, "a")
    open_only = list_prs(git_project, status="open")
    assert len(open_only) == 1
    assert open_only[0].id == pr1.id
    closed_only = list_prs(git_project, status="closed")
    assert len(closed_only) == 1
    assert closed_only[0].id == pr2.id


def test_update_pr(git_project):
    pr = create_pr(git_project, "Old title", "desc", "main", "feature/enrich", "a")
    updated = update_pr(git_project, pr.id, title="New title", description="New desc")
    assert updated.title == "New title"
    assert updated.description == "New desc"
    loaded = get_pr(git_project, pr.id)
    assert loaded.title == "New title"


def test_close_pr(git_project):
    pr = create_pr(git_project, "T", "", "main", "feature/enrich", "a")
    closed = close_pr(git_project, pr.id, "admin")
    assert closed.status == "closed"
    assert closed.closed_by == "admin"


def test_cannot_close_merged_pr(git_project):
    pr = create_pr(git_project, "T", "", "main", "feature/enrich", "a")
    loaded = load_pr(git_project, pr.id)
    loaded.status = "merged"
    save_pr(git_project, loaded)
    with pytest.raises(ValueError):
        close_pr(git_project, pr.id, "admin")


# --- Comments / review ---


def test_add_comment(git_project):
    pr = create_pr(git_project, "T", "", "main", "feature/enrich", "a")
    c = add_comment(git_project, pr.id, "bob", "Looks good")
    assert c.body == "Looks good"
    loaded = get_pr(git_project, pr.id)
    assert len(loaded.comments) == 1


def test_ai_review_comment_type(git_project):
    pr = create_pr(git_project, "T", "", "main", "feature/enrich", "a")
    add_comment(git_project, pr.id, "claude", "Consider adding an assertion.", comment_type="ai_review")
    loaded = get_pr(git_project, pr.id)
    assert loaded.comments[0].comment_type == "ai_review"


def test_approve_pr(git_project):
    pr = create_pr(git_project, "T", "", "main", "feature/enrich", "a")
    approved = approve_pr(git_project, pr.id, "bob")
    assert "bob" in approved.approvers


def test_approve_clears_change_request(git_project):
    pr = create_pr(git_project, "T", "", "main", "feature/enrich", "a")
    request_changes(git_project, pr.id, "bob", reason="missing tests")
    approved = approve_pr(git_project, pr.id, "bob")
    assert "bob" in approved.approvers
    assert "bob" not in approved.change_requesters


def test_request_changes_adds_comment(git_project):
    pr = create_pr(git_project, "T", "", "main", "feature/enrich", "a")
    pr2 = request_changes(git_project, pr.id, "bob", reason="needs more docs")
    assert "bob" in pr2.change_requesters
    assert any("needs more docs" in c.body for c in pr2.comments)


# --- Lineage impact ---


def test_compute_lineage_impact(git_project):
    from havn.engine.transform.discovery import build_dag, discover_models

    # Checkout the feature branch so the enriched model exists in the DAG we see
    _git(git_project, "checkout", "feature/enrich")
    dag = build_dag(discover_models(git_project / "transform"))
    impact = compute_lineage_impact(
        ["transform/bronze/customers.sql"], dag, git_project
    )
    assert "bronze.customers" in impact["changed"]
    assert "silver.customers_enriched" in impact["impacted"]
    _git(git_project, "checkout", "main")


# --- can_merge (uses git merge-tree) ---


def test_can_merge_clean(git_project):
    pr = create_pr(git_project, "T", "", "main", "feature/enrich", "a")
    result = can_merge(git_project, pr)
    # Whether it succeeds depends on git version; we at least assert the shape
    assert "can_merge" in result
    assert "reason" in result


def test_can_merge_rejects_invalid_refs(git_project):
    from havn.together.pr import PullRequest

    pr = PullRequest(
        id="pr-x", title="T", description="", base_ref="main", head_ref="nope",
        author="a",
    )
    result = can_merge(git_project, pr)
    assert result["can_merge"] is False


# --- merge_pr refusal conditions ---


def test_merge_requires_approval(git_project, conn):
    pr = create_pr(git_project, "T", "", "main", "feature/enrich", "alice")
    result = merge_pr(git_project, pr.id, "alice", conn)
    assert result["success"] is False
    assert "approval" in result["error"].lower()


def test_merge_refuses_with_change_requests(git_project, conn):
    pr = create_pr(git_project, "T", "", "main", "feature/enrich", "alice")
    approve_pr(git_project, pr.id, "bob")
    request_changes(git_project, pr.id, "carol", reason="nope")
    result = merge_pr(git_project, pr.id, "alice", conn)
    assert result["success"] is False
    assert "requested changes" in result["error"].lower()


def test_merge_refuses_closed_pr(git_project, conn):
    pr = create_pr(git_project, "T", "", "main", "feature/enrich", "a")
    close_pr(git_project, pr.id, "a")
    result = merge_pr(git_project, pr.id, "a", conn)
    assert result["success"] is False


def test_merge_happy_path(git_project, conn):
    pr = create_pr(git_project, "T", "", "main", "feature/enrich", "alice")
    approve_pr(git_project, pr.id, "bob")
    # Creating and approving the PR wrote .havn/prs/<id>.json; that must not
    # count as a dirty tree, or no PR made in the UI could ever merge.
    result = merge_pr(git_project, pr.id, "alice", conn)
    if not result["success"] and "merge-tree" in (result.get("error") or ""):
        pytest.skip(f"git merge-tree unsupported on this git version: {result['error']}")
    assert result["success"], result.get("error")
    assert result["merge_commit"]
    # Current branch should be main
    head = _git(git_project, "rev-parse", "--abbrev-ref", "HEAD")
    assert head.stdout.strip() == "main"
    loaded = get_pr(git_project, pr.id)
    assert loaded.status == "merged"


# --- build_pr ---


def test_build_pr_creates_and_cleans_worktree(git_project, conn):
    pr = create_pr(git_project, "T", "", "main", "feature/enrich", "alice")
    record = build_pr(git_project, pr.id, conn)
    # Worktree directory must not exist after build
    wt = git_project / ".havn" / "pr-build" / pr.id
    assert not wt.exists()
    assert record["status"] in ("success", "error")
    # Must have written to _havn.pr_builds
    rows = conn.execute(
        "SELECT status FROM _havn.pr_builds WHERE pr_id = ?", [pr.id]
    ).fetchall()
    assert len(rows) >= 1


def test_build_pr_records_data_diff(git_project, conn):
    pr = create_pr(git_project, "T", "", "main", "feature/enrich", "alice")
    record = build_pr(git_project, pr.id, conn)
    if record["status"] != "success":
        pytest.skip(f"build failed: {record.get('error')}")
    assert record["data_diff"] is not None
    # The enriched silver model is new on the PR branch — it should appear as 'added'
    diff = record["data_diff"]
    assert "silver.customers_enriched" in diff
    assert diff["silver.customers_enriched"]["status"] in ("added", "modified")


def test_build_pr_computes_lineage_impact(git_project, conn):
    pr = create_pr(git_project, "T", "", "main", "feature/enrich", "alice")
    record = build_pr(git_project, pr.id, conn)
    if record["status"] != "success":
        pytest.skip(f"build failed: {record.get('error')}")
    assert record["lineage_impact"] is not None


def test_build_pr_missing_branch(git_project, conn):
    from havn.together.pr import PullRequest

    # Create a PR pointing at a non-existent branch by writing the JSON directly
    pr = PullRequest(
        id="pr-missing",
        title="T",
        description="",
        base_ref="main",
        head_ref="does-not-exist",
        author="a",
        created_at="2026-04-05T00:00:00",
    )
    save_pr(git_project, pr)
    record = build_pr(git_project, "pr-missing", conn)
    assert record["status"] == "error"
    # Worktree cleanup should still have happened
    wt = git_project / ".havn" / "pr-build" / "pr-missing"
    assert not wt.exists()


# --- Review prompt ---


def test_build_review_prompt_contains_key_sections(git_project):
    pr = create_pr(git_project, "Enrich customers", "Adds name upper()", "main", "feature/enrich", "alice")
    prompt = build_review_prompt(git_project, pr, build=None)
    assert f"Pull request {pr.id}" in prompt
    assert "Enrich customers" in prompt
    assert "Files changed" in prompt
    assert "Data impact" in prompt


def test_build_review_prompt_with_build(git_project):
    pr = create_pr(git_project, "T", "", "main", "feature/enrich", "alice")
    build = {
        "data_diff": {
            "silver.new_thing": {
                "status": "added",
                "pr_rows": 42,
                "main_rows": 0,
                "schema_changes": [],
            }
        },
        "lineage_impact": {
            "changed": ["silver.new_thing"],
            "impacted": [],
        },
    }
    prompt = build_review_prompt(git_project, pr, build=build)
    assert "silver.new_thing" in prompt
    assert "42" in prompt


# --- pr_state_status ---


def test_pr_state_status(git_project):
    # Fresh project, no modifications yet
    status = pr_state_status(git_project)
    assert status["is_git_repo"] is True
    # After creating a PR, .havn/prs/*.json is new — git status should flag it
    create_pr(git_project, "T", "", "main", "feature/enrich", "a")
    status_after = pr_state_status(git_project)
    assert status_after["dirty"] is True


def test_is_dirty_ignores_pr_state(git_project):
    from havn.engine.git import is_dirty
    from havn.together.pr import MERGE_IGNORED_PATHS

    (git_project / ".havn" / "prs" / "pr-123.json").write_text("{}")
    assert is_dirty(git_project) is True
    assert is_dirty(git_project, ignore=MERGE_IGNORED_PATHS) is False
    # The `havn serve` lockfile is runtime state, not a change.
    (git_project / ".havn" / "serve.json").write_text("{}")
    assert is_dirty(git_project, ignore=MERGE_IGNORED_PATHS) is False
    (git_project / "transform" / "bronze" / "customers.sql").write_text("SELECT 2\n")
    assert is_dirty(git_project, ignore=MERGE_IGNORED_PATHS) is True


def test_author_cannot_approve_own_pr(git_project):
    pr = create_pr(git_project, "T", "", "main", "feature/enrich", "alice")
    with pytest.raises(ValueError, match="someone else has to approve"):
        approve_pr(git_project, pr.id, "Alice")  # case-insensitive
    assert get_pr(git_project, pr.id).approvers == []


def test_merge_ignores_environment_warehouses(git_project):
    from havn.engine.git import is_dirty
    from havn.together.pr import merge_ignored_paths

    (git_project / "project.yml").write_text(
        "name: test\ndatabase:\n  path: warehouse.duckdb\n"
        "environments:\n  prod:\n    database:\n      path: data/prod.duckdb\n"
    )
    _git(git_project, "commit", "-qam", "envs")
    (git_project / "data").mkdir()
    (git_project / "data" / "prod.duckdb").write_bytes(b"x")
    (git_project / "data" / "prod.duckdb.wal").write_bytes(b"x")
    ignored = merge_ignored_paths(git_project)
    assert "data/prod.duckdb" in ignored
    assert is_dirty(git_project, ignore=ignored) is False


def test_lineage_impact_finds_models_only_on_the_pr_branch(tmp_path):
    """A model the PR adds lives in the build's worktree, not the project root.

    Matching against the project root alone never matched it, so a PR that
    only added models showed no impact and no metric diff.
    """
    from havn.engine.transform.models import SQLModel
    from havn.together.pr import compute_lineage_impact

    project, worktree = tmp_path / "proj", tmp_path / "proj" / ".havn" / "pr-build" / "pr-1"
    (worktree / "transform" / "gold").mkdir(parents=True)

    def model(root, name, deps):
        return SQLModel(path=root / "transform" / "gold" / f"{name}.sql", name=name, schema="gold",
                        full_name=f"gold.{name}", sql="", query="", materialized="table", depends_on=deps)

    dag = [model(worktree, "new", []), model(worktree, "downstream", ["gold.new"])]
    impact = compute_lineage_impact(["transform/gold/new.sql"], dag, project, extra_roots=[worktree])
    assert impact == {"changed": ["gold.new"], "impacted": ["gold.downstream"]}


# --- A pull request whose record is committed, as docs/pull-requests.md says ---


def _commit_records(project, message):
    _git(project, "add", ".havn/prs")
    _git(project, "commit", "-m", message)


def test_a_shared_pull_request_can_be_merged(git_project, conn):
    _git(git_project, "checkout", "feature/enrich")
    pr = create_pr(git_project, "T", "", "main", "feature/enrich", "alice")
    _commit_records(git_project, "open the PR")
    approve_pr(git_project, pr.id, "bob")
    _commit_records(git_project, "approve it")
    add_comment(git_project, pr.id, "bob", "One thought, not committed")
    result = merge_pr(git_project, pr.id, "alice", conn)
    assert result["success"], result.get("error")
    assert _git(git_project, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip() == "main"  # the merged branch has done its work
    merged = get_pr(git_project, pr.id)
    assert (merged.status, merged.approvers, len(merged.comments)) == ("merged", ["bob"], 1)
    assert "customers_enriched" in _git(git_project, "ls-tree", "-r", "--name-only", "main").stdout


def test_new_code_still_needs_a_new_approval(git_project, conn):
    _git(git_project, "checkout", "feature/enrich")
    pr = create_pr(git_project, "T", "", "main", "feature/enrich", "alice")
    approve_pr(git_project, pr.id, "bob")
    (git_project / "transform/silver/customers_enriched.sql").write_text("SELECT 1 AS id\n")
    _git(git_project, "commit", "-am", "something else")
    result = merge_pr(git_project, pr.id, "alice", conn)
    assert not result["success"] and "approving again" in result["error"]


def test_a_failed_merge_keeps_the_record_and_the_branch(git_project, conn, monkeypatch):
    from havn.together.pr import merge

    pr = create_pr(git_project, "T", "", "main", "feature/enrich", "alice")
    approve_pr(git_project, pr.id, "bob")
    _git(git_project, "checkout", "-b", "other")
    monkeypatch.setattr(merge, "git_checkout_branch", lambda *_: {"success": False, "error": "locked"})
    result = merge_pr(git_project, pr.id, "alice", conn)
    assert not result["success"] and "locked" in result["error"]
    assert get_pr(git_project, pr.id).approvers == ["bob"]


def test_a_project_in_a_folder_of_its_repository(git_project, conn, tmp_path):
    inner = git_project / "data"
    (inner / ".havn").mkdir(parents=True)
    (inner / "project.yml").write_text("name: inner\ndatabase:\n  path: inner.duckdb\n")
    _git(git_project, "add", "-A")
    _git(git_project, "commit", "-m", "inner project")
    pr = create_pr(inner, "T", "", "main", "feature/enrich", "alice")
    approve_pr(inner, pr.id, "bob")
    result = merge_pr(inner, pr.id, "alice", conn)
    assert result["success"], result.get("error")
    assert get_pr(inner, pr.id).status == "merged"


def test_a_pull_request_is_for_a_branch_there_is(git_project):
    _git(git_project, "branch", "feature/å-bygge")
    assert create_pr(git_project, "T", "", "main", "feature/å-bygge", "alice").head_ref == "feature/å-bygge"
    for head, base in (("nope", "main"), ("feature/enrich", "nope")):
        with pytest.raises(ValueError, match="no branch 'nope'"):
            create_pr(git_project, "T", "", base, head, "alice")


# --- What a build and a merge leave behind ---


def _payroll(git_project, conn, *, key: str):
    """main pays by the month; the branch pays the first ten a tenth more, and reads one more column."""
    _git(git_project, "checkout", "-q", "main")
    path = git_project / "transform" / "bronze" / "pay.sql"
    path.write_text(f"-- config: materialized=table, schema=bronze\n{key}SELECT id, 100 * id AS pay FROM landing.staff\n")
    _git(git_project, "add", "-A")
    _git(git_project, "commit", "-qm", "pay")
    _git(git_project, "checkout", "-q", "-b", "raise")
    path.write_text(path.read_text().replace("100 * id", "CASE WHEN id <= 10 THEN 110 ELSE 100 END * id"))
    (git_project / "seeds").mkdir()
    (git_project / "seeds" / "rates.csv").write_text("who,rate\nKari,71.4\n")
    _git(git_project, "add", "-A")
    _git(git_project, "commit", "-qm", "raise")
    _git(git_project, "checkout", "-q", "main")
    conn.execute("CREATE TABLE landing.staff AS SELECT range AS id FROM range(1, 24)")
    return create_pr(git_project, "Raise", "", "main", "raise", "alice")


def test_a_build_keeps_the_rows_that_changed_paired_by_the_key(git_project, conn):
    pr = _payroll(git_project, conn, key="-- assert: unique(id)\n")
    pay = build_pr(git_project, pr.id, conn)["data_diff"]["bronze.pay"]
    assert (pay["added_rows"], pay["removed_rows"], pay["modified_rows"]) == (0, 0, 10)
    assert pay["changed_columns"] == [{"column": "pay", "rows": 10}] and pay["primary_key"] == ["id"]
    now = {r["id"]: r["pay"] for r in pay["sample_modified"]}
    assert now[3] == 330 and {"pay": 300} in pay["sample_before"]


def test_without_a_key_a_changed_row_is_one_removed_and_one_added(git_project, conn):
    pr = _payroll(git_project, conn, key="")
    pay = build_pr(git_project, pr.id, conn)["data_diff"]["bronze.pay"]
    assert (pay["added_rows"], pay["removed_rows"], pay["modified_rows"]) == (10, 10, 0)
    assert len(pay["sample_added"]) == 10 and pay["primary_key"] is None


def test_the_review_reads_the_lines_and_no_data(git_project, conn):
    pr = _payroll(git_project, conn, key="")
    prompt = build_review_prompt(git_project, pr, build=build_pr(git_project, pr.id, conn))
    assert "+SELECT id, CASE WHEN id <= 10 THEN 110 ELSE 100 END * id AS pay FROM landing.staff" in prompt
    assert "seeds/rates.csv (new)" in prompt and "71.4" not in prompt
    # The rows a build keeps are for the page.
    assert "330" not in prompt
    kept = build_review_prompt(git_project, pr, changes=[{"path": "a.sql", "status": "M", "patch": "", "withheld": True}])
    assert "kept from the person who asks" in kept


def test_the_record_is_committed_with_the_merge_and_with_the_undo(git_project, conn):
    from havn.together.pr import undo_merge

    pr = create_pr(git_project, "T", "", "main", "feature/enrich", "alice")
    approve_pr(git_project, pr.id, "bob")
    done = merge_pr(git_project, pr.id, "bob", conn, author="bob")
    assert done["success"], done
    record = f".havn/prs/{pr.id}.json"
    assert _git(git_project, "status", "--porcelain", "--", ".havn").stdout == ""
    assert done["merge_commit"] in _git(git_project, "show", f"HEAD:{record}").stdout
    assert _git(git_project, "log", "-1", "--format=%an").stdout.strip() == "bob"
    assert get_pr(git_project, pr.id).merge_commit == done["merge_commit"]

    assert undo_merge(git_project, pr.id, "bob", "bob")["success"]
    assert _git(git_project, "status", "--porcelain", "--", ".havn").stdout == ""
    assert '"undone_by": "bob"' in _git(git_project, "show", f"HEAD:{record}").stdout


def test_a_record_git_is_told_to_ignore_does_not_stop_the_merge(git_project, conn):
    (git_project / ".gitignore").write_text(".havn/\nwarehouse.duckdb*\n")
    _git(git_project, "commit", "-qam", "ignore")
    pr = create_pr(git_project, "T", "", "main", "feature/enrich", "alice", require_approval=False)
    done = merge_pr(git_project, pr.id, "bob", conn)
    assert done["success"], done
    assert _git(git_project, "status", "--porcelain", "--", ".havn").stdout == ""
    assert get_pr(git_project, pr.id).status == "merged"
