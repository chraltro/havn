"""What starts by itself runs the main branch, whatever is checked out (engine/main_code.py)."""

from __future__ import annotations

import datetime
import os
import subprocess

import duckdb
import pytest

from havn.config import load_project
from havn.engine.main_code import NoMainCode, code_for, home_of
from havn.engine.scheduler import SchedulerThread

UTC = datetime.timezone.utc


def git(project, *args):
    subprocess.run(["git", "-c", "user.name=T", "-c", "user.email=t@example.com", *args],
                   cwd=project, check=True, capture_output=True)


@pytest.fixture
def project(tmp_path):
    """A repository on ``try``, where a table and the job say something else than on main."""
    p = tmp_path / "p"
    for folder in ("transform/gold", "orchestration", "export", "data"):
        (p / folder).mkdir(parents=True)
    (p / ".gitignore").write_text("*.duckdb\n*.duckdb.wal\n.env\n.havn/\noutput/\ndata/\n")
    (p / "project.yml").write_text("name: t\ndatabase:\n  path: warehouse.duckdb\n")
    (p / "transform/gold/kept.sql").write_text("-- @config: materialized=table\nSELECT 'main' AS built_from")
    (p / "export/note.py").write_text(
        "(out / 'note.txt').write_text(db.execute('select built_from from gold.kept').fetchone()[0])\n")
    (p / "orchestration/nightly.yml").write_text(
        "name: nightly\nschedules: ['0 6 * * *']\ntargets: [gold.kept, export/note.py]\n")
    git(p, "init", "-b", "main")
    git(p, "add", "-A")
    git(p, "commit", "-m", "one")
    git(p, "checkout", "-b", "try")
    (p / "transform/gold/kept.sql").write_text("-- @config: materialized=table\nSELECT 'branch' AS built_from")
    git(p, "commit", "-am", "two")
    (p / ".env").write_text("WORD=x\n")
    (p / "data/rows.csv").write_text("a\n1\n")
    return p


def on_time(project, **how):
    """Run the scheduler over 06:00 and give what the table and the run say."""
    now = [datetime.datetime(2026, 5, 4, 3, 59, 50, tzinfo=UTC)]
    s = SchedulerThread(project, clock=lambda: now[0], **how)
    s._config_loader = lambda: load_project(project)
    os.environ["TZ"] = "UTC"
    s._startup(now[0])
    s._tick(now[0])
    now[0] = datetime.datetime(2026, 5, 4, 6, 0, 10, tzinfo=UTC)
    s._tick(now[0])
    assert s.wait_idle(60)
    s.stop()
    conn = duckdb.connect(str(project / "warehouse.duckdb"))
    try:
        built = conn.execute("SELECT built_from FROM gold.kept").fetchall()
        code = conn.execute("SELECT code FROM _havn.runs").fetchall()
        return (built[0][0] if built else None), (code[0][0] if code else None)
    finally:
        conn.close()


def test_a_job_that_starts_by_itself_builds_main(project):
    built, code = on_time(project, sign_in=True)
    assert built == "main"
    assert code.startswith("main as committed (") and code.endswith("the project's folder is on try")
    # What the script wrote is in the project, not in the checkout.
    assert (project / "output/note/note.txt").read_text() == "main"
    assert (project / "transform/gold/kept.sql").read_text().endswith("'branch' AS built_from")
    status = subprocess.run(["git", "status", "--porcelain"], cwd=project, capture_output=True, text=True).stdout
    assert status == ""


def test_the_folder_is_used_where_nobody_signs_in_or_when_the_setting_says_so(project):
    assert on_time(project, sign_in=False)[0] == "branch"
    (project / "project.yml").write_text(
        "name: t\ndatabase:\n  path: warehouse.duckdb\nscheduler:\n  branch: folder\n")
    built, code = on_time_again(project)
    assert built == "branch"
    assert code == "the project's folder, with 1 file that is not committed"


def on_time_again(project):
    (project / "warehouse.duckdb").unlink()
    return on_time(project, sign_in=True)


def test_on_main_the_folder_is_run_as_it_is_and_says_what_is_not_committed(project):
    git(project, "checkout", "main")
    (project / "transform/gold/kept.sql").write_text("-- @config: materialized=table\nSELECT 'draft' AS built_from")
    assert on_time(project, sign_in=True) == ("draft", "the project's folder, with 1 file that is not committed")


def test_a_job_that_is_only_on_the_branch_does_not_start(project):
    (project / "orchestration/extra.yml").write_text("name: extra\nschedules: ['0 6 * * *']\ntargets: [gold.kept]\n")
    git(project, "add", "-A")
    git(project, "commit", "-m", "three")
    s = SchedulerThread(project, sign_in=True)
    assert [spec.name for spec in s._specs()[0]] == ["nightly"]


def test_the_checkout_has_what_git_lacks_and_not_unfinished_work(project):
    (project / "transform/gold/draft.sql").write_text("SELECT 1 AS a")
    code = code_for(project, load_project(project), sign_in=True)
    assert (code.path / ".env").read_text() == "WORD=x\n"
    assert (code.path / "data/rows.csv").exists()
    assert not (code.path / "transform/gold/draft.sql").exists()
    assert home_of(code.path) == project
    assert home_of(project) == project


def test_another_branch_can_be_the_one_that_runs(project):
    config = load_project(project)
    config.scheduler.branch = "main"
    assert code_for(project, config, sign_in=False).from_main
    config.scheduler.branch = "try"
    assert not code_for(project, config, sign_in=True).from_main
    config.scheduler.branch = "gone"
    with pytest.raises(NoMainCode, match="no such branch"):
        code_for(project, config, sign_in=True)


def test_old_checkouts_go_and_the_project_stays(project):
    old = code_for(project, load_project(project), sign_in=True).path
    ready = old.with_name(old.name + ".ready")
    os.utime(ready, (1, 1))
    git(project, "checkout", "main")
    (project / "transform/gold/kept.sql").write_text("SELECT 'newer' AS built_from")
    git(project, "commit", "-am", "four")
    git(project, "checkout", "try")
    new = code_for(project, load_project(project), sign_in=True).path
    assert new != old and not old.exists() and not ready.exists()
    assert (project / ".env").exists() and (project / "data/rows.csv").exists()


def test_a_job_saved_after_its_time_waits_for_the_next(project):
    git(project, "checkout", "main")
    runs = []
    start = datetime.datetime(2026, 5, 4, 5, 0, tzinfo=UTC)
    now = [start]
    s = SchedulerThread(project, clock=lambda: now[0], runner=lambda t: runs.append((t.spec.name, t.scheduled_for)) or ("success", None))
    s._config_loader = lambda: load_project(project)
    s._startup(start)
    s._tick(start)
    new = project / "orchestration/new.yml"
    new.write_text("name: new\nschedules: ['*/3 * * * *']\ntimezone: UTC\ntargets: [gold.kept]\n")
    saved = datetime.datetime(2026, 5, 4, 5, 6, 25, tzinfo=UTC).timestamp()
    os.utime(new, (saved, saved))
    for second in (42, 72, 102, 132, 162):
        now[0] = datetime.datetime(2026, 5, 4, 5, 6, tzinfo=UTC) + datetime.timedelta(seconds=second)
        s._tick(now[0])
        assert s.wait_idle(20)
        assert runs == []
    now[0] = datetime.datetime(2026, 5, 4, 5, 9, 12, tzinfo=UTC)
    s._tick(now[0])
    assert s.wait_idle(20)
    s.stop()
    assert [n for n, _ in runs] == ["new"]
