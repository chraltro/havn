"""End-to-end tests for the staged webhook ingest route and status endpoints."""

from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(tmp_path, monkeypatch):
    import havn.server.app as server_app
    from havn.engine.resource_manager import reset_resource_manager
    from havn.server.deps import reset_shared_conn
    from havn.server.routes import streaming as streaming_route

    monkeypatch.setattr(server_app, "PROJECT_DIR", tmp_path)
    monkeypatch.setattr(server_app, "AUTH_ENABLED", False)
    (tmp_path / "project.yml").write_text(
        "name: test\ndatabase:\n  backend: duckdb\n  path: wh.duckdb\n"
    )
    reset_shared_conn()
    reset_resource_manager()
    streaming_route._worker = None
    yield TestClient(server_app.app)
    reset_shared_conn()
    streaming_route.shutdown_flush_worker()


def test_ingest_webhook_stages_event(client):
    r = client.post("/api/ingest/webhook/orders", json={"id": 1, "total": 9.99})
    assert r.status_code == 202
    body = r.json()
    assert body["status"] == "staged"
    assert body["source"] == "orders"


def test_ingest_webhook_rejects_invalid_source(client):
    r = client.post("/api/ingest/webhook/bad--source", json={"x": 1})
    assert r.status_code == 400


def test_ingest_webhook_rejects_invalid_json(client):
    r = client.post(
        "/api/ingest/webhook/orders",
        content=b"{not valid",
        headers={"content-type": "application/json"},
    )
    assert r.status_code == 400


def test_status_reports_backlog(client):
    client.post("/api/ingest/webhook/events", json={"hello": "world"})
    r = client.get("/api/streaming/webhook/status")
    assert r.status_code == 200
    body = r.json()
    assert body["backlog"] >= 1


def test_manual_flush_empties_backlog(client):
    for i in range(3):
        client.post("/api/ingest/webhook/events", json={"i": i})
    # Manual flush — the background worker may have already drained some rows.
    # What matters is that the backlog is zero afterwards and all 3 events
    # landed in landing.events.
    client.post("/api/streaming/webhook/flush")

    status = client.get("/api/streaming/webhook/status").json()
    assert status["backlog"] == 0

    from havn.server.deps import _get_write_queue
    rows = _get_write_queue().conn.execute(
        "SELECT COUNT(*) FROM landing.events"
    ).fetchone()[0]
    assert rows == 3


@pytest.mark.parametrize("staged", [True, False])
def test_events_staged_before_a_restart_are_moved(client, tmp_path, staged):
    """The worker starts with the server when there is something to move, and only then."""
    from havn.engine.streaming.webhook import append_event
    from havn.server.deps import _clear_config_cache, _get_write_queue
    from havn.server.routes import streaming as streaming_route

    with open(tmp_path / "project.yml", "a") as f:
        f.write("streaming:\n  flush_interval: 0.05\n")
    _clear_config_cache()
    conn = _get_write_queue().conn
    if staged:
        append_event(conn, "orders", {"id": 1})
    with client:  # runs the server's start-up; no webhook arrives
        assert (streaming_route._worker is not None) is staged
        deadline = time.monotonic() + 20
        while client.get("/api/streaming/webhook/status").json()["backlog"]:
            assert time.monotonic() < deadline, "the staged event was never moved"
            time.sleep(0.05)
        if staged:
            assert _get_write_queue().conn.cursor().execute(
                "SELECT payload->>'id' FROM landing.orders").fetchall() == [("1",)]
    assert streaming_route._worker is None


def test_streaming_section_sets_the_flush_worker(client, tmp_path):
    """Two events with batch_size 1 take two rounds; both land without a manual flush."""
    from havn.server.deps import _clear_config_cache, _get_write_queue
    from havn.server.routes import streaming as streaming_route

    (tmp_path / "project.yml").write_text(
        "name: test\ndatabase:\n  backend: duckdb\n  path: wh.duckdb\n"
        "streaming:\n  flush_interval: 0.2\n  batch_size: 1\n"
    )
    _clear_config_cache()
    for i in range(2):
        assert client.post("/api/ingest/webhook/events", json={"i": i}).status_code == 202
    deadline = time.monotonic() + 10  # the default interval is 15 seconds
    while client.get("/api/streaming/webhook/status").json()["backlog"] and time.monotonic() < deadline:
        time.sleep(0.05)
    assert client.get("/api/streaming/webhook/status").json()["backlog"] == 0
    assert _get_write_queue().conn.execute("SELECT count(*) FROM landing.events").fetchone()[0] == 2
    # The round is counted just after its rows have landed.
    while streaming_route._worker.stats.flushes < 2 and time.monotonic() < deadline:
        time.sleep(0.05)
    assert streaming_route._worker.stats.flushes == 2


def test_streaming_section_sets_ducklake_maintenance(client, tmp_path, monkeypatch):
    """The server hands the configured intervals and retention to its housekeeping thread."""
    from havn.engine.streaming import maintenance
    from havn.server.deps import _clear_config_cache

    (tmp_path / "project.yml").write_text(
        "name: test\ndatabase:\n  backend: duckdb\n  path: wh.duckdb\n"
        "streaming:\n  maintenance:\n    merge_interval: 60\n    snapshot_retention_days: 30\n"
    )
    _clear_config_cache()
    statements: list[str] = []
    started: list = []
    monkeypatch.setattr(maintenance.MaintenanceScheduler, "start", lambda self: started.append(self))
    monkeypatch.setattr(maintenance.MaintenanceScheduler, "_exec",
                        lambda self, sql, *, op: statements.append(sql))
    with client:
        started[0].checkpoint_and_expire()
    assert started[0]._config.merge_interval_s == 60
    assert started[0]._config.flush_interval_s == 600
    assert any("INTERVAL '30 days'" in s for s in statements)


def test_invalid_streaming_section_keeps_the_defaults(tmp_path):
    from havn.config import load_project

    (tmp_path / "project.yml").write_text("name: test\nstreaming:\n  flush_interval: 0\n")
    assert load_project(tmp_path).streaming.flush_interval == 15


def test_no_route_is_defined_twice():
    """Of two routes with one path, only the first ever answers."""
    from collections import Counter

    import havn.server.app as server_app

    def walk(routes):
        for route in routes:
            inner = getattr(route, "original_router", None)  # an included router, in newer FastAPI
            if inner is not None:
                yield from walk(inner.routes)
            else:
                yield from ((m, route.path) for m in getattr(route, "methods", None) or ())

    counts = Counter(walk(server_app.app.routes))
    assert counts["GET", "/api/streaming/pollers"] == 1
    assert [route for route, n in counts.items() if n > 1] == []


def test_pollers_are_listed_with_their_state(client):
    from havn.engine.cdc import update_watermark
    from havn.server.deps import _get_write_queue

    with client:
        update_watermark(_get_write_queue().conn, "orders_api", "orders", "high_watermark", watermark_value="42")
        [poller] = client.get("/api/streaming/pollers").json()
    assert (poller["connector"], poller["watermark"], poller["status"]) == ("orders_api", "42", "idle")
