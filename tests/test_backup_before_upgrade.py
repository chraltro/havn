"""The warehouse is copied before a newer havn changes its tables."""

from __future__ import annotations

import logging
from collections import namedtuple

import duckdb
import pytest

from havn.engine import backup, migrations


@pytest.fixture
def project(tmp_path):
    """A project whose warehouse was last opened by an older havn."""
    (tmp_path / "project.yml").write_text("name: x\ndatabase:\n  path: w.duckdb\n", encoding="utf-8")
    path = tmp_path / "w.duckdb"
    with duckdb.connect(str(path)) as conn:
        migrations.apply_migrations(conn)
        conn.execute("CREATE TABLE sales AS SELECT 1 AS id")
        older(conn)
    return tmp_path


def older(conn):
    """As if the newest migration had not been applied yet. It must stand being applied twice."""
    conn.execute("DELETE FROM _havn.schema_migrations WHERE version = ?", [migrations.CURRENT_VERSION])
    migrations._settled.clear()


def upgrade(project):
    with duckdb.connect(str(project / "w.duckdb")) as conn:
        return migrations.apply_migrations(conn)


def test_the_copy_is_of_the_warehouse_as_it_was(project):
    assert [m.version for m in upgrade(project)] == [migrations.CURRENT_VERSION]
    [entry] = backup.list_backups(project)
    assert entry["verified"] and entry["note"].startswith("before the upgrade to")
    with duckdb.connect(entry["path"], read_only=True) as copy:
        assert copy.execute("SELECT id FROM sales").fetchall() == [(1,)]
        assert copy.execute("SELECT max(version) FROM _havn.schema_migrations").fetchone()[0] < migrations.CURRENT_VERSION


def test_nothing_is_copied_when_there_is_nothing_to_upgrade(project):
    upgrade(project)
    migrations._settled.clear()
    assert upgrade(project) == [] and len(backup.list_backups(project)) == 1


def test_a_new_warehouse_is_not_copied(tmp_path):
    (tmp_path / "project.yml").write_text("name: x\n", encoding="utf-8")
    assert upgrade(tmp_path)
    assert backup.list_backups(tmp_path) == []


def test_two_are_kept_and_one_made_by_hand_is_left_alone(project):
    backup.create_backup(project, project / "w.duckdb", note="before the upgrade to 0.9, by hand")
    for _ in range(4):
        upgrade(project)
        with duckdb.connect(str(project / "w.duckdb")) as conn:
            older(conn)
    kept = backup.list_backups(project)
    assert len([e for e in kept if e.get("before_upgrade")]) == 2
    assert [e["note"] for e in kept if not e.get("before_upgrade")] == ["before the upgrade to 0.9, by hand"]


def test_a_full_disk_does_not_keep_havn_from_starting(project, monkeypatch, caplog):
    monkeypatch.setattr(migrations.shutil, "disk_usage", lambda _: namedtuple("Usage", "total used free")(10, 10, 0))
    with caplog.at_level(logging.WARNING, logger="havn.migrations"):
        assert upgrade(project)
    assert backup.list_backups(project) == [] and "without a backup" in caplog.text
