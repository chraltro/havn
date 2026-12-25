"""Tests for the Prometheus endpoint and logging setup."""

from __future__ import annotations

import duckdb
import pytest
from fastapi.testclient import TestClient

from havn.engine.observability import (
    QUERIES_TOTAL,
    STREAMING_EVENTS,
    render_prometheus,
)


def test_render_prometheus_contains_expected_metric_names():
    QUERIES_TOTAL.labels(category="query", status="succeeded").inc()
    text = render_prometheus().decode()
    assert "havn_query_duration_seconds" in text
    assert "havn_queries_total" in text
    assert "havn_active_tasks" in text
    assert 'category="query"' in text


def test_streaming_events_counter_labels():
    STREAMING_EVENTS.labels(source="demo", status="flushed").inc(3)
    text = render_prometheus().decode()
    assert 'source="demo"' in text
    assert "havn_streaming_events_total" in text


@pytest.fixture()
def client(tmp_path, monkeypatch):
    import havn.server.app as server_app

    from havn.server.deps import _clear_config_cache

    monkeypatch.setattr(server_app, "PROJECT_DIR", tmp_path)
    monkeypatch.delenv("HAVN_METRICS_TOKEN", raising=False)
    _clear_config_cache()
    (tmp_path / "project.yml").write_text(
        "name: test\ndatabase:\n  backend: duckdb\n  path: warehouse.duckdb\n"
        "telemetry:\n  prometheus:\n    enabled: true\n"
    )
    return TestClient(server_app.app)


def test_metrics_endpoint_returns_prometheus_text(client):
    r = client.get("/metrics")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/plain")
    assert "# TYPE" in r.text


def _warehouse_size(client) -> float:
    for line in client.get("/metrics").text.splitlines():
        if line.startswith("havn_warehouse_size_bytes "):
            return float(line.split()[1])
    raise AssertionError("no havn_warehouse_size_bytes")


def test_warehouse_size_is_the_size_of_the_file(client, tmp_path):
    assert _warehouse_size(client) == 0  # no warehouse yet

    path = tmp_path / "warehouse.duckdb"
    conn = duckdb.connect(str(path))
    conn.execute("CREATE TABLE t AS SELECT range AS n FROM range(100000)")
    conn.close()
    assert _warehouse_size(client) == path.stat().st_size > 0


def test_health_alias_returns_ok(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


def test_setup_logging_idempotent():
    from havn import setup_logging

    setup_logging()
    setup_logging()  # should not duplicate handlers on second call
