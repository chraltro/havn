"""Every time that leaves the server says its offset, so a browser in another time zone reads it right."""

from __future__ import annotations

import datetime as dt
import re
import time

import pytest
from fastapi.testclient import TestClient

import havn.server.app as server_app
from havn.config import load_project
from havn.clock import said, stamp, to_store
from havn.engine.database import open_warehouse
from havn.engine.transform import run_transform
from havn.server.deps import _clear_config_cache, reset_shared_conn

#: Where a page takes a time from.
ROUTES = ("/api/home", "/api/history", "/api/dag", "/api/freshness", "/api/profiles", "/api/assertions", "/api/alerts",
          "/api/models/gold.a/state", "/api/dashboards", "/api/masking/policies", "/api/versions", "/api/rewind/runs",
          "/api/perf/runs", "/api/contracts/history", "/api/metrics", "/api/users", "/api/sentinel/diffs")
_NAIVE = re.compile(r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d(:\d\d(\.\d+)?)?")


@pytest.fixture
def oslo(monkeypatch):
    """A server an hour or two from UTC, as DuckDB and Python both see it."""
    monkeypatch.setenv("TZ", "Asia/Tokyo")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def test_a_time_without_an_offset_is_the_servers(oslo):
    at = dt.datetime(2026, 12, 28, 9, 30)
    assert stamp(at) == "2026-12-28T09:30:00.000+09:00"
    assert stamp("2026-12-28 09:30:00") == "2026-12-28T09:30:00.000+09:00"
    assert stamp("2026-12-28T00:30:00Z") == "2026-12-28T00:30:00.000+00:00"
    assert (stamp(None), stamp(""), stamp("soon")) == (None, None, "soon")
    assert to_store("2026-12-28T00:30:00Z") == at
    assert said("2026-12-28T00:30:00Z") == "2026-12-28 09:30:00"


def _naive(value, path=""):
    if isinstance(value, dict):
        for k, v in value.items():
            yield from _naive(v, f"{path}.{k}")
    elif isinstance(value, list):
        for v in value[:5]:
            yield from _naive(v, f"{path}[]")
    elif isinstance(value, str) and _NAIVE.fullmatch(value):
        yield path


def test_no_route_gives_a_time_without_an_offset(tmp_path, oslo):
    (tmp_path / "project.yml").write_text("name: t\ndatabase:\n  path: w.duckdb\n")
    (tmp_path / "transform/gold").mkdir(parents=True)
    (tmp_path / "transform/gold/a.sql").write_text("@config materialized=table, schema=gold\n@assert row_count > 0\nSELECT 1 AS id\n")
    reset_shared_conn()
    _clear_config_cache()
    conn = open_warehouse(load_project(tmp_path), tmp_path)
    conn.execute("SET TimeZone = 'Asia/Tokyo'")
    run_transform(conn, tmp_path / "transform")
    conn.close()
    server_app.PROJECT_DIR, server_app.AUTH_ENABLED = tmp_path, False
    api = TestClient(server_app.app)
    assert api.post("/api/dashboards", json={"name": "d"}).status_code == 200
    seen, answered = [], 0
    for route in ROUTES:
        r = api.get(route)
        if r.status_code == 200:
            answered += 1
            seen += [route + where for where in _naive(r.json())]
    assert seen == [] and answered >= 12
    runs = api.get("/api/history").json()
    runs = runs["runs"] if isinstance(runs, dict) else runs
    built = dt.datetime.fromisoformat(next(r["started_at"] for r in runs if r["target"] == "gold.a"))
    assert abs((dt.datetime.now(dt.timezone.utc) - built).total_seconds()) < 60
