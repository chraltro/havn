"""A server that has just started reads the rules and the models before anyone asks."""

from __future__ import annotations

import duckdb
import pytest

from havn.engine.governance import catalog
from havn.server import warm


@pytest.fixture
def project(tmp_path, monkeypatch):
    import havn.server.app as server_app

    (tmp_path / "transform" / "gold").mkdir(parents=True)
    (tmp_path / "transform" / "gold" / "sales.sql").write_text("SELECT 1 AS amount\n")
    (tmp_path / "project.yml").write_text("name: test\ndatabase:\n  path: warehouse.duckdb\n")
    monkeypatch.setattr(server_app, "PROJECT_DIR", tmp_path)
    return tmp_path


def test_the_rules_are_there_when_the_first_visitor_comes(project, monkeypatch):
    duckdb.connect(str(project / "warehouse.duckdb")).close()
    # Room for all three in the memory, and nothing a server of another test asks for at the same time.
    catalog.clear_cache()
    asked = []
    real = catalog.compute_snapshot
    monkeypatch.setattr(catalog, "compute_snapshot", lambda *a, **k: (asked.append(a) if a[1] == project else None) or real(*a, **k))
    warm.warm_up()
    warm.warm_up()
    # Once each: the simple view, a link into it, and the engineer view.
    assert len(asked) == 3


def test_a_project_without_a_warehouse_is_left_without_one(project):
    warm.warm_up()
    assert not (project / "warehouse.duckdb").exists()


def test_a_broken_model_does_not_stop_it(project):
    (project / "transform" / "gold" / "bad name.sql").write_text("SELECT 1\n")
    warm.warm_up()
