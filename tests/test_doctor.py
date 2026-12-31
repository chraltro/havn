"""``havn doctor`` says what is wrong before an upgrade does harm, and changes nothing."""

from __future__ import annotations

import json
from collections import namedtuple

import duckdb
import pytest
from typer.testing import CliRunner

from havn.cli import app
from havn.engine import backup, doctor, migrations
from havn.engine.doctor import ERROR, OK, WARN


@pytest.fixture
def project(tmp_path):
    (tmp_path / "project.yml").write_text("name: x\ndatabase:\n  path: w.duckdb\n", encoding="utf-8")
    with duckdb.connect(str(tmp_path / "w.duckdb")) as conn:
        migrations.apply_migrations(conn, copy_first=False)
        conn.execute("CREATE TABLE sales AS SELECT 1 AS id")
    return tmp_path


def as_an_older_havn_left_it(project):
    with duckdb.connect(str(project / "w.duckdb")) as conn:
        conn.execute("DELETE FROM _havn.schema_migrations WHERE version = ?", [migrations.CURRENT_VERSION])
        conn.execute("UPDATE _havn.schema_migrations SET havn_version = '0.8.13'")
    migrations._settled.clear()
    return (project / "w.duckdb").read_bytes()


def found(project) -> dict:
    return {f.about: f for f in doctor.examine(project)}


def with_last_migration(monkeypatch, up):
    *others, last = migrations.MIGRATIONS
    changed = migrations.Migration(last.version, last.name, up)
    monkeypatch.setattr(migrations, "MIGRATIONS", (*others, changed))


def test_an_upgrade_that_waits_is_tried_on_a_copy_and_the_warehouse_is_left_as_it_was(project):
    before = as_an_older_havn_left_it(project)
    got = found(project)
    assert got["upgrade"].level == OK and "your own tables have the same rows" in got["upgrade"].said
    assert (project / "w.duckdb").read_bytes() == before
    assert sorted(p.name for p in project.iterdir()) == ["project.yml", "w.duckdb"]


def test_an_upgrade_that_would_fail_is_told_with_the_release_to_go_back_to(project, monkeypatch):
    before = as_an_older_havn_left_it(project)
    with_last_migration(monkeypatch, lambda conn, ctx: conn.execute("SELECT * FROM _havn.not_there"))
    got = found(project)["upgrade"]
    assert got.level == ERROR and "not_there" in got.said and "havn==0.8.13" in got.do
    assert (project / "w.duckdb").read_bytes() == before


def test_an_upgrade_that_would_lose_rows_is_an_error(project, monkeypatch):
    as_an_older_havn_left_it(project)
    with_last_migration(monkeypatch, lambda conn, ctx: conn.execute("DELETE FROM main.sales"))
    got = found(project)["upgrade"]
    assert got.level == ERROR and "main.sales" in got.said


def test_without_room_for_a_copy_it_says_so(project, monkeypatch):
    as_an_older_havn_left_it(project)
    monkeypatch.setattr(doctor.shutil, "disk_usage", lambda _: namedtuple("Usage", "total used free")(10, 10, 0))
    got = found(project)
    assert got["upgrade"].level == WARN and "no room" in got["upgrade"].said
    assert got["disk"].level == WARN


def test_a_warehouse_that_is_up_to_date_and_has_a_backup(project):
    backup.create_backup(project, project / "w.duckdb")
    got = found(project)
    assert {f.level for f in got.values()} == {OK} and "upgrade" not in got


def test_a_warehouse_a_newer_havn_has_opened(project):
    with duckdb.connect(str(project / "w.duckdb")) as conn:
        conn.execute("INSERT INTO _havn.schema_migrations (version, name) VALUES (999, 'later')")
    got = found(project)["warehouse"]
    assert got.level == WARN and "999" in got.said and "Upgrade havn" in got.do


@pytest.mark.parametrize(("said", "do"), [
    ('IO Error: Could not set lock on file "w": Conflicting lock is held', "Stop that program"),
    ("Trying to read a database file with version number 99, but we can only read version 64", "Upgrade havn"),
])
def test_a_file_that_cannot_be_opened(project, monkeypatch, said, do):
    def no(*_, **__):
        raise duckdb.IOException(said)

    monkeypatch.setattr(doctor, "open_warehouse", no)
    got = found(project)["warehouse"]
    assert got.level == ERROR and do in got.do


def test_a_file_that_is_broken_points_to_the_backups(project):
    (project / "w.duckdb").write_bytes(b"hello" * 5000)
    got = found(project)["warehouse"]
    assert got.level == ERROR and "backup-restore" in got.do


def test_settings_that_do_nothing_and_variables_nobody_has_set(project, monkeypatch):
    monkeypatch.delenv("NOT_SET_HERE", raising=False)
    (project / "project.yml").write_text(
        "name: x\ndatabse:\n  path: w.duckdb\n# ${IN_A_COMMENT}\nai:\n  api_key: ${NOT_SET_HERE}\n", encoding="utf-8")
    said = " ".join(f.said for f in doctor.examine(project) if f.about == "project.yml")
    assert "databse" in said and "NOT_SET_HERE" in said and "IN_A_COMMENT" not in said


def test_the_command_ends_with_1_only_when_something_has_to_be_put_right(project):
    run = CliRunner().invoke(app, ["doctor", "--project", str(project)])
    assert run.exit_code == 0 and "There is none." in run.output
    (project / "project.yml").write_text("name: [\n", encoding="utf-8")
    run = CliRunner().invoke(app, ["doctor", "--json", "--project", str(project)])
    assert run.exit_code == 1 and json.loads(run.output)[-1]["level"] == ERROR


def test_a_command_that_cannot_upgrade_the_warehouse_points_to_the_doctor(project, monkeypatch, capsys):
    as_an_older_havn_left_it(project)
    with_last_migration(monkeypatch, lambda conn, ctx: conn.execute("SELECT * FROM _havn.not_there"))
    with pytest.raises(SystemExit) as stopped:
        app(["transform", "--project", str(project)])
    assert stopped.value.code == 1 and "havn doctor" in " ".join(capsys.readouterr().out.split())
