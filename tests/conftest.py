"""Shared pytest configuration.

We mark long-running tests (stress benchmarks, hot-reload watchers,
maintenance workers, in-process Flight SQL servers) with ``@pytest.mark.slow``
so the default `pytest tests/` run stays under a couple of minutes. The full
suite runs on the nightly workflow (.github/workflows/nightly.yml) and on
demand via ``pytest tests/ --runslow``.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import duckdb
import pytest
from fastapi.testclient import TestClient

from havn import parts
from havn.engine.database import ensure_meta_table

# What a CI runner says about itself: a service, and a terminal that knows colours and has a width.
for told in ("INVOCATION_ID", "TTY_COMPATIBLE", "FORCE_COLOR", "COLUMNS"):
    os.environ.pop(told, None)

if not parts.every():
    # Somebody else than the one person havn is for: see tests/people.py.
    sys.path.append(str(Path(__file__).parent / "stand_in"))
    parts.every.cache_clear()
    parts.the.cache_clear()


@pytest.fixture
def shared_project(tmp_path):
    """Minimal havn project on disk: project.yml, transform dirs, warehouse."""
    (tmp_path / "project.yml").write_text(
        "name: test\n"
        "database:\n"
        "  path: warehouse.duckdb\n"
        "connections: {}\n"
        "streams:\n"
        "  full-refresh:\n"
        "    description: test\n"
        "    steps:\n"
        "      - ingest: [all]\n"
    )
    (tmp_path / "transform" / "bronze").mkdir(parents=True)
    (tmp_path / "ingest").mkdir()
    (tmp_path / ".env").write_text("")

    conn = duckdb.connect(str(tmp_path / "warehouse.duckdb"))
    conn.execute("CREATE SCHEMA IF NOT EXISTS landing")
    conn.close()

    return tmp_path


@pytest.fixture
def db(tmp_path):
    """Create a DuckDB connection with metadata tables."""
    db_path = tmp_path / "test.duckdb"
    conn = duckdb.connect(str(db_path))
    ensure_meta_table(conn)
    conn.execute("CREATE SCHEMA IF NOT EXISTS landing")
    return conn


@pytest.fixture
def transform_dir(tmp_path):
    """Create a basic transform directory."""
    t = tmp_path / "transform"
    t.mkdir()
    for sub in ("bronze", "silver", "gold"):
        (t / sub).mkdir()
    return t


@pytest.fixture
def project_with_contracts(tmp_path):
    """Create a test project with contracts and a warehouse."""
    (tmp_path / "project.yml").write_text("name: test\ndatabase:\n  path: warehouse.duckdb\nstreams:\n  test:\n    steps:\n      - transform: [all]\n")
    (tmp_path / "transform" / "bronze").mkdir(parents=True)
    (tmp_path / "transform" / "bronze" / "test.sql").write_text(
        "-- config: materialized=table, schema=bronze\nSELECT 1 AS id, 'Alice' AS name"
    )
    (tmp_path / "ingest").mkdir()
    (tmp_path / "export").mkdir()

    # Create contracts
    contracts_dir = tmp_path / "contracts"
    contracts_dir.mkdir()
    (contracts_dir / "test.yml").write_text(
        "contracts:\n"
        "  - name: test_contract\n"
        "    model: bronze.test\n"
        "    assertions:\n"
        "      - row_count > 0\n"
    )

    # Create warehouse
    conn = duckdb.connect(str(tmp_path / "warehouse.duckdb"))
    ensure_meta_table(conn)
    conn.execute("CREATE SCHEMA IF NOT EXISTS bronze")
    conn.execute("CREATE TABLE bronze.test AS SELECT 1 AS id, 'Alice' AS name")
    conn.close()

    return tmp_path


@pytest.fixture(autouse=True)
def _reset_server_singletons():
    """Reset the server deps singletons after any test that initialized them.

    The backend, write queue, and read pool in ``havn.server.deps`` are
    module-level singletons keyed to whichever project first touched them.
    Without this, a test that sets ``server_app.PROJECT_DIR`` but forgets to
    call ``reset_shared_conn()`` silently runs against the previous test's
    warehouse (see the test_version_detail nightly flake). Teardown-only is
    enough: every test then starts with clean singletons, and they re-create
    lazily from the current PROJECT_DIR on the next request.
    """
    yield
    import havn.server.deps as deps
    from tests.people import forget

    forget()
    if (
        deps._backend is not None
        or deps._write_queue is not None
        or deps._read_pool is not None
    ):
        deps.reset_shared_conn()


@pytest.fixture
def shared_client(shared_project):
    """TestClient against the shared minimal project."""
    import havn.server.app as server_app
    from havn.server.deps import reset_shared_conn

    reset_shared_conn()
    server_app.PROJECT_DIR = shared_project
    server_app.AUTH_ENABLED = False
    yield TestClient(server_app.app)
    reset_shared_conn()


def pytest_addoption(parser):
    parser.addoption(
        "--runslow",
        action="store_true",
        default=False,
        help="Run tests marked @pytest.mark.slow (otherwise skipped).",
    )


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "slow: long-running test (stress / soak / cron). Skipped by default; "
        "pass --runslow or run the nightly workflow to include them.",
    )


def pytest_collection_modifyitems(config, items):
    if config.getoption("--runslow"):
        return
    skip_slow = pytest.mark.skip(reason="slow test (use --runslow to enable)")
    for item in items:
        if "slow" in item.keywords:
            item.add_marker(skip_slow)


@pytest.fixture(autouse=True, scope="session")
def _no_real_language_model():
    """The wizard has no language model unless a test gives it one.

    A machine with a coding agent installed would otherwise send the sample
    company to it: an answer is written about as soon as it is calculated.
    """
    from havn.engine.ai.config import AIConfigError

    def none(tier, config, wizard=None):
        raise AIConfigError("tests call no language model")

    with pytest.MonkeyPatch.context() as m:
        m.setattr("havn.engine.wizard.config.provider_for", none)
        # Nor is a Claude Code on the machine asked what it has.
        m.setattr("havn.engine.ai.claude_models._ask", tuple)
        yield


@pytest.fixture(autouse=True)
def _reset_server_auth():
    """Leave the server's auth switch off after every test.

    Several API tests turn auth on; one that fails (or forgets) before
    switching it back would make every later API test in the process get 401s,
    depending on test order.
    """
    yield
    import sys

    app = sys.modules.get("havn.server.app")
    if app is not None:
        app.AUTH_ENABLED = False
