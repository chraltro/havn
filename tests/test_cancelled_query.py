"""A heavy query that somebody stops, or that others must work beside."""

from __future__ import annotations

import http.client
import json
import socket
import threading
import time

import duckdb
import pytest
import uvicorn

from havn.engine import resource_manager as rm
from havn.engine.write_queue import cursor_for

HEAVY = "SELECT count(*) FROM range(600000) a, range(4000000) b WHERE a.range * b.range % 7 = 3"


@pytest.fixture
def server(tmp_path, monkeypatch):
    import havn.server.app as server_app
    from havn.server import deps

    (tmp_path / "project.yml").write_text("name: t\n", encoding="utf-8")
    (tmp_path / "transform" / "gold").mkdir(parents=True)
    (tmp_path / "transform" / "gold" / "a.sql").write_text(
        "@config materialized=table, schema=gold\n\nSELECT range AS id FROM range(100000)\n", encoding="utf-8")
    monkeypatch.setattr(server_app, "PROJECT_DIR", tmp_path)
    monkeypatch.setattr(server_app, "AUTH_ENABLED", False)
    monkeypatch.setattr(server_app, "ACTIVE_ENV", None)
    deps.reset_shared_conn()
    deps._clear_config_cache()
    rm.reset_resource_manager()
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    running = uvicorn.Server(uvicorn.Config(server_app.app, host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=running.run, daemon=True)
    thread.start()
    until(lambda: running.started)
    yield port
    running.should_exit = True
    thread.join(timeout=20)
    deps.reset_shared_conn()
    rm.reset_resource_manager()


def until(done, seconds=15.0):
    deadline = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < deadline, "took too long"
        time.sleep(0.02)


def send(port, method, path, body=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
    conn.request(method, path, json.dumps(body) if body is not None else None, {"Content-Type": "application/json"})
    return conn


def queries():
    return [t for t in rm.get_resource_manager().active_tasks() if t.category == "query"]


def test_a_query_stops_when_whoever_asked_has_left(server):
    asked = send(server, "POST", "/api/query", {"sql": HEAVY, "remember": True})
    until(queries)
    time.sleep(0.3)
    asked.close()
    until(lambda: not queries(), seconds=5)

    def told():
        history = json.loads(send(server, "GET", "/api/query/history").getresponse().read())["history"]
        return history and history[0]["error"] == "Query was cancelled" and history[0]["status"] == "stopped"

    until(told)


def test_others_build_and_read_while_a_heavy_query_runs(server):
    from havn.server import deps
    from havn.server.routes import pipeline

    asked = send(server, "POST", "/api/query", {"sql": HEAVY})
    try:
        until(queries)
        # The end of a build tidies the file, which must not wait for the query either.
        for _ in range(3):
            started = send(server, "POST", "/api/transform/start", {"force": True}).getresponse()
            assert started.status == 200, started.read()
            until(lambda: not pipeline._pipeline_state["running"], seconds=5)
            assert send(server, "GET", "/api/tables").getresponse().status == 200
        assert deps._get_shared_conn().cursor().execute("SELECT count(*) FROM gold.a").fetchone() == (100000,)
        assert queries()
    finally:
        asked.close()
        until(lambda: not queries())


def test_a_query_asked_for_by_somebody_gone_is_not_started(tmp_path):
    from havn.engine.client_gone import Reads, current_reads
    from havn.engine.governed_query import GovernedQueryError, QueryIdentity, run_governed_query

    reads = Reads()
    reads.stop()
    token = current_reads.set(reads)
    conn = duckdb.connect()
    try:
        with pytest.raises(GovernedQueryError, match="cancelled"):
            run_governed_query(conn, HEAVY, QueryIdentity(username="kari", role="admin"))
        assert reads._conns == []
    finally:
        current_reads.reset(token)
        conn.close()


def test_a_job_goes_on_when_the_request_that_started_it_is_over():
    from havn.engine import run_origin
    from havn.engine.client_gone import Reads, current_reads, gone
    from havn.engine.wizard import jobs

    seen = []
    reads = Reads()
    token = current_reads.set(reads)
    run_origin.asked_by("kari")
    try:
        reads.stop()
        jobs.start("ws_goes_on", lambda: seen.append((gone(), run_origin.who()))).join(timeout=5)
        assert gone() and seen == [(False, "kari")]
    finally:
        run_origin.asked_by(None)
        current_reads.reset(token)


def test_the_settings_of_the_process_change_only_while_nothing_runs():
    manager = rm.ResourceManager({
        "query": rm.CategoryBudget(memory_gb=1, threads=2, max_concurrent=4),
        "transform": rm.CategoryBudget(memory_gb=2, threads=3, max_concurrent=1),
    })
    conn = duckdb.connect()

    def threads():
        return conn.execute("SELECT current_setting('threads')").fetchone()[0]

    def memory():
        return conn.execute("SELECT current_setting('memory_limit')").fetchone()[0]

    with manager.acquire_sync("query", "q", conn=conn):
        one = memory()
        assert threads() == 2
        with manager.acquire_sync("transform", "t", conn=cursor_for(conn)):
            assert threads() == 2 and memory() != one
        both = memory()
    with manager.acquire_sync("transform", "t", conn=conn):
        assert threads() == 3 and memory() == both


def test_a_task_that_stood_in_line_says_for_what(monkeypatch):
    monkeypatch.setattr(rm, "NOTED_WAIT_S", 0.05)
    manager = rm.ResourceManager({"transform": rm.CategoryBudget(memory_gb=1, threads=1, max_concurrent=1)})
    inside, leave = threading.Event(), threading.Event()

    def first():
        with manager.acquire_sync("transform", "transform:gold.orders"):
            inside.set()
            leave.wait(5)

    thread = threading.Thread(target=first)
    thread.start()
    inside.wait(5)
    threading.Timer(0.2, leave.set).start()
    with rm.noted_waits() as waits, manager.acquire_sync("transform", "transform:gold.a"):
        pass
    thread.join()
    assert [t.waited_for for t in waits] == [["transform:gold.orders"]]
    assert rm.said_wait(152.4, ["pipeline"]) == "Waited 2m 32s for pipeline"
    with rm.noted_waits() as waits, manager.acquire_sync("transform", "transform:gold.a"):
        pass
    assert waits == []
