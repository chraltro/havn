"""Which branch the tables come from, and what a change is compared with when branches share a warehouse."""

from __future__ import annotations

import subprocess

import duckdb
import pytest
from typer.testing import CliRunner

from havn.cli import app
from havn.config import load_project
from havn.engine.branches import built_unlike, choose, numbers_from, shared_sentence
from havn.engine.database import ensure_meta_table
from havn.engine.transform import run_transform
from havn.together.pr import build_pr, create_pr

MODEL = "@config materialized=table, schema=gold\n\n{sql}\n"


def git(root, *args):
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True, text=True)


def model(root, name, sql):
    path = root / "transform" / "gold" / f"{name}.sql"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(MODEL.format(sql=sql))


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "p"
    root.mkdir()
    (root / "project.yml").write_text("name: p\ndatabase:\n  path: warehouse.duckdb\n")
    (root / ".gitignore").write_text("*.duckdb\n*.wal\n.havn/\n")
    model(root, "sales", "SELECT * FROM landing.sale")
    model(root, "total", "SELECT sum(amount) AS amount FROM gold.sales")
    git(root, "init", "-b", "main")
    git(root, "config", "user.email", "t@example.com")
    git(root, "config", "user.name", "t")
    git(root, "add", "-A")
    git(root, "commit", "-m", "first")
    conn = duckdb.connect(str(root / "warehouse.duckdb"))
    ensure_meta_table(conn)
    conn.execute("CREATE SCHEMA landing")
    conn.execute("CREATE TABLE landing.sale AS SELECT range AS id, 10 AS amount FROM range(5)")
    build(root, conn)
    yield root, conn
    conn.close()


def build(root, conn):
    assert set(run_transform(conn, root / "transform", project_dir=root).values()) <= {"built", "skipped"}


def branch(root, conn, *, build_it=True):
    git(root, "checkout", "-b", "feature/x")
    model(root, "sales", "SELECT * FROM landing.sale WHERE id < 2")
    model(root, "fresh", "SELECT 1 AS one")
    git(root, "add", "-A")
    git(root, "commit", "-m", "work")
    if build_it:
        build(root, conn)


def test_on_the_main_branch_the_numbers_are_its_own(project):
    root, conn = project
    info = numbers_from(load_project(root), conn)
    assert (info["main"], info["branch"], info["shared"], info["unlike"]) == ("main", "main", False, [])


def test_work_on_a_branch_is_named(project):
    root, conn = project
    branch(root, conn)
    info = numbers_from(load_project(root), conn)
    assert info["shared"] and (info["ahead"], info["behind"]) == (1, 0)
    assert info["unlike"] == ["gold.fresh", "gold.sales"]
    assert "feature/x" in shared_sentence(info, "warehouse.duckdb")


def test_tables_of_a_branch_are_named_after_going_back(project):
    root, conn = project
    branch(root, conn)
    git(root, "checkout", "main")
    info = numbers_from(load_project(root), conn)
    assert not info["shared"]
    assert info["unlike"] == ["gold.fresh", "gold.sales"]


def test_changes_that_are_not_committed_are_counted(project):
    root, conn = project
    model(root, "sales", "SELECT 1 AS id, 2 AS amount")
    assert numbers_from(load_project(root), conn)["uncommitted"] == 1


def test_a_macro_counts_as_code(project):
    root, conn = project
    (root / "macros").mkdir()
    (root / "macros" / "m.sql").write_text("CREATE OR REPLACE MACRO twice(x) AS x * 2;\n")
    model(root, "total", "SELECT twice(sum(amount)) AS amount FROM gold.sales")
    git(root, "add", "-A")
    git(root, "commit", "-m", "macro")
    conn.execute((root / "macros" / "m.sql").read_text())
    build(root, conn)
    assert not any(built_unlike(conn, root, "main").values())


def test_a_change_built_into_the_shared_warehouse_is_still_compared_with_the_base_branch(project):
    root, conn = project
    branch(root, conn)
    pr = create_pr(root, title="x", head_ref="feature/x", base_ref="main", author="a", description="")
    record = build_pr(root, pr.id, conn, root / "warehouse.duckdb")
    assert record["status"] == "success", record["error"]
    diff = record["data_diff"]
    assert diff["gold.fresh"]["status"] == "added"
    assert (diff["gold.sales"]["main_rows"], diff["gold.sales"]["pr_rows"]) == (5, 2)
    assert diff["gold.total"]["status"] == "modified"
    assert record["lineage_impact"]["compared_with"]["rebuilt"] is True
    assert not list((root / ".havn" / "pr-build").iterdir())


def test_a_warehouse_the_base_branch_built_is_compared_as_it_is(project):
    root, conn = project
    branch(root, conn, build_it=False)
    pr = create_pr(root, title="x", head_ref="feature/x", base_ref="main", author="a", description="")
    record = build_pr(root, pr.id, conn, root / "warehouse.duckdb")
    assert record["lineage_impact"]["compared_with"]["rebuilt"] is False
    assert record["data_diff"]["gold.fresh"]["status"] == "added"


def test_a_base_branch_that_cannot_be_built_is_said_so(project):
    root, conn = project
    model(root, "total", "SELECT nothing FROM gold.sales")
    git(root, "add", "-A")
    git(root, "commit", "-m", "broken")
    git(root, "checkout", "-b", "feature/x")
    model(root, "total", "SELECT 7 AS amount")
    git(root, "add", "-A")
    git(root, "commit", "-m", "mended")
    build(root, conn)
    pr = create_pr(root, title="x", head_ref="feature/x", base_ref="main", author="a", description="")
    record = build_pr(root, pr.id, conn, root / "warehouse.duckdb")
    assert record["status"] == "success"
    assert record["data_diff"] is None
    assert "gold.total" in record["lineage_impact"]["compared_with"]["error"]


def test_a_removed_model_is_shown_as_removed(project):
    root, conn = project
    git(root, "checkout", "-b", "feature/x")
    (root / "transform" / "gold" / "total.sql").unlink()
    git(root, "add", "-A")
    git(root, "commit", "-m", "gone")
    pr = create_pr(root, title="x", head_ref="feature/x", base_ref="main", author="a", description="")
    record = build_pr(root, pr.id, conn, root / "warehouse.duckdb")
    assert record["data_diff"]["gold.total"]["status"] == "removed"


@pytest.mark.parametrize("block", ["", "branches:\n  main: main\n"])
def test_an_older_project_is_asked_and_not_changed(project, block):
    root, conn = project
    path = root / "project.yml"
    path.write_text(path.read_text() + block)
    config = load_project(root)
    assert not config.branches.enabled
    assert numbers_from(config)["undecided"]
    for answer in (True, False):
        choose(root, answer)
        config = load_project(root)
        assert config.branches.enabled is answer
        assert not numbers_from(config)["undecided"]


def test_a_new_project_gives_each_branch_a_warehouse(tmp_path):
    for name, extra in (("a", []), ("b", ["--empty"])):
        assert CliRunner().invoke(app, ["init", str(tmp_path / name), *extra]).exit_code == 0
        assert load_project(tmp_path / name).branches.enabled
    made = tmp_path / "a"
    git(made, "init", "-b", "main")
    git(made, "checkout", "-b", "work")
    assert load_project(made).database.path == ".havn/branches/work.duckdb"


def test_the_command_line_says_that_the_warehouse_is_shared(project):
    root, conn = project
    branch(root, conn)
    conn.close()
    out = CliRunner().invoke(app, ["branch", "status", "-p", str(root)]).output
    assert "every other branch" in out.replace("\n", " ") and "havn branch enable" in out
    assert CliRunner().invoke(app, ["branch", "enable", "-p", str(root)]).exit_code == 0
    assert load_project(root).branch.active


def test_who_built_what_main_does_not_have_is_told(project):
    from havn.engine import run_origin

    root, conn = project
    with run_origin.started(by="henrik"):
        branch(root, conn)
    git(root, "checkout", "main")
    told = {t["name"]: t for t in numbers_from(load_project(root), conn)["unlike_built"]}
    assert (told["gold.fresh"]["known"], told["gold.sales"]["known"]) == (False, True)
    assert told["gold.fresh"]["by"] == "henrik" and told["gold.fresh"]["at"]
