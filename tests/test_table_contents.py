"""How much is in each table, when it was loaded and what makes it."""

from __future__ import annotations

import duckdb
import pytest
from fastapi.testclient import TestClient

from havn.engine.database import ensure_meta_table

SCRIPT = 'db.execute("CREATE OR REPLACE TABLE landing.staff AS SELECT 1 AS id")\n'


@pytest.fixture
def client(tmp_path, monkeypatch):
    import havn.server.app as server_app
    from havn.server import deps

    (tmp_path / "project.yml").write_text("name: t\ndatabase:\n  path: w.duckdb\n")
    (tmp_path / "ingest").mkdir()
    (tmp_path / "ingest/staff.py").write_text(SCRIPT)
    (tmp_path / "transform/gold").mkdir(parents=True)
    (tmp_path / "transform/gold/big.sql").write_text("SELECT * FROM range(200000)\n")
    conn = duckdb.connect(str(tmp_path / "w.duckdb"))
    ensure_meta_table(conn)
    conn.execute("CREATE SCHEMA landing; CREATE SCHEMA gold")
    conn.execute("CREATE TABLE landing.staff AS SELECT 1 AS id")
    conn.execute("CREATE TABLE landing.by_hand AS SELECT 1 AS id")
    conn.execute("CREATE TABLE gold.big AS SELECT range AS id, md5(range::VARCHAR) AS text FROM range(200000)")
    conn.execute("CREATE VIEW gold.seen AS SELECT 1 AS x")
    conn.execute("INSERT INTO _havn.run_log (run_id, run_type, target, status, started_at, finished_at) "
                 "VALUES ('r', 'ingest', 'ingest/staff.py', 'success', now(), now())")
    conn.close()
    monkeypatch.setattr(server_app, "PROJECT_DIR", tmp_path)
    monkeypatch.setattr(server_app, "AUTH_ENABLED", False)
    deps.reset_shared_conn()
    deps._clear_config_cache()
    yield TestClient(server_app.app)
    deps.reset_shared_conn()
    deps._clear_config_cache()


def test_size_and_who_made_it(client):
    got = {f"{t['schema']}.{t['name']}": t for t in client.get("/api/tables/contents").json()}
    assert got["landing.staff"]["made_by"] == "ingest/staff.py" and got["landing.staff"]["built_at"], "a script of one's own counts"
    assert got["landing.by_hand"]["made_by"] is None and got["landing.by_hand"]["built_at"] is None
    assert got["gold.big"]["made_by"] == "transform/gold/big.sql"
    assert got["gold.big"]["bytes"] > 1024 ** 2 and got["gold.seen"]["bytes"] is None
