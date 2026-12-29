"""What nothing refreshes by itself: models made by hand, and loads no schedule runs."""

import textwrap

import pytest

from havn.config import load_project
from havn.engine.orchestration import save_job
from havn.engine.schedule_cover import standing_still

MODELS = {
    "bronze.orders": "@config materialized=view\n\nSELECT * FROM landing.orders",
    "gold.sales": "@config materialized=table\n\nSELECT count(*) AS n FROM bronze.orders",
    "gold.by_hand": "@config materialized=table\n\nSELECT n FROM gold.sales",
    "gold.shown": "@config materialized=view\n\nSELECT n FROM gold.by_hand",
    "gold.calendar": "@config materialized=table\n\nSELECT range AS day FROM range(10)",
    "gold.now": "@config materialized=table, live=true\n\nSELECT n FROM gold.sales",
    "gold.budget": "@config materialized=table\n\nSELECT * FROM landing.budget",
}


@pytest.fixture
def project(tmp_path):
    (tmp_path / "project.yml").write_text("name: t\ndatabase: {path: warehouse.duckdb}\n")
    (tmp_path / "ingest").mkdir()
    (tmp_path / "ingest" / "orders.py").write_text("db.execute('CREATE OR REPLACE TABLE landing.orders AS SELECT 1 AS id')\n")
    for name, sql in MODELS.items():
        schema, table = name.split(".")
        (tmp_path / "transform" / schema).mkdir(parents=True, exist_ok=True)
        (tmp_path / "transform" / schema / f"{table}.sql").write_text(sql + "\n")
    return tmp_path


def _still(project, *tables):
    return [(t["name"], t["script"]) for t in standing_still(project, load_project(project), None, tables or None)]


def test_a_model_made_by_hand_is_named_through_the_view_that_shows_it(project):
    save_job(project, {"name": "Night", "targets": ["ingest/orders.py", "gold.sales"], "resolve": "upstream", "schedules": ["0 6 * * *"]})
    assert _still(project, "gold.sales") == []
    assert _still(project, "gold.shown") == [("gold.by_hand", None)]
    assert _still(project, "GOLD.now", "gold.calendar") == []
    assert _still(project, "gold.budget") == [("gold.budget", None)], "the uploaded file itself is not named"
    assert _still(project) == [("gold.budget", None), ("gold.by_hand", None)]


def test_a_paused_job_and_one_without_a_schedule_refresh_nothing(project):
    job = {"name": "Night", "targets": ["ingest/orders.py", "gold.sales"], "schedules": ["0 6 * * *"]}
    save_job(project, {**job, "enabled": False})
    save_job(project, {**job, "name": "By hand", "schedules": []})
    assert _still(project, "gold.sales") == [("gold.sales", None), ("landing.orders", "ingest/orders.py")]


def test_streams_count_as_well(project):
    for steps, still in (
        ("[{ingest: [all]}, {transform: [all]}]", []),
        ("[{ingest: [orders]}, {transform: ['+gold.sales']}]", ["gold.by_hand"]),
        ("[{transform: [gold.by_hand]}]", ["gold.sales", "landing.orders"]),
    ):
        (project / "project.yml").write_text(textwrap.dedent(f"""\
            name: t
            database: {{path: warehouse.duckdb}}
            streams:
              early: {{schedule: "30 5 * * *", steps: {steps}}}
        """))
        assert [name for name, _ in _still(project, "gold.by_hand")] == still
