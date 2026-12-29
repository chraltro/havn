"""`havn serve` as a process of its own: who a request came from, what it warns about, how it stops."""

from __future__ import annotations

import json
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import duckdb
import pytest

SRC = Path(__file__).resolve().parents[1] / "src"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Server:
    def __init__(self, project: Path, *flags: str, host: str = "127.0.0.1", **env: str):
        self.project = project
        self.port = _free_port()
        self.log = project / "serve.log"
        clean = {k: v for k, v in os.environ.items() if not k.startswith("HAVN_")}
        with open(self.log, "w") as out:
            self.proc = subprocess.Popen(
                [sys.executable, "-c", "from havn.cli import app; app()", "serve",
                 "--host", host, "--port", str(self.port), "-p", str(project), *flags],
                env={**clean, "PYTHONPATH": str(SRC), "COLUMNS": "200", "PYTHONUNBUFFERED": "1", **env},
                stdout=out, stderr=subprocess.STDOUT, cwd=project,
            )

    def wait_up(self) -> Server:
        for _ in range(300):
            try:
                self.request("/api/health")
                return self
            except OSError:
                assert self.proc.poll() is None, self.output()
                time.sleep(0.1)
        raise AssertionError(self.output())

    def request(self, path: str, body: dict | None = None, **headers: str) -> tuple[int, dict]:
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}", headers={"Content-Type": "application/json", **headers},
            data=json.dumps(body).encode() if body is not None else None,
        )
        try:
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=30) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def output(self) -> str:
        return self.log.read_text(encoding="utf-8", errors="replace")

    def stop(self) -> None:
        if self.proc.poll() is None:
            self.proc.terminate()
        self.proc.wait(timeout=60)


@pytest.fixture
def project(tmp_path):
    (tmp_path / "project.yml").write_text("name: t\ndatabase:\n  path: warehouse.duckdb\n")
    (tmp_path / "transform").mkdir()
    duckdb.connect(str(tmp_path / "warehouse.duckdb")).close()
    return tmp_path


@pytest.fixture
def serve(project):
    started: list[Server] = []

    def start(*flags: str, up: bool = True, **kw: str) -> Server:
        server = Server(project, *flags, **kw)
        started.append(server)
        return server.wait_up() if up else server

    yield start
    for server in started:
        server.stop()


# --- behind a reverse proxy ---------------------------------------------------


def _logins(server: Server) -> list[int]:
    """Six failed sign-ins, each saying it comes from another address (the limit is five from one)."""
    return [
        server.request("/api/auth/login", {"username": f"u{i}", "password": "wrong"},
                       **{"X-Forwarded-For": f"203.0.113.{i}"})[0]
        for i in range(6)
    ]


ONE_ADDRESS = [401] * 5 + [429]
OWN_ADDRESSES = [401] * 6


@pytest.mark.parametrize("flags, yml, expected", [
    ([], "", OWN_ADDRESSES),  # uvicorn believes a proxy on this machine
    (["--trusted-proxy", "127.0.0.0/8"], "", OWN_ADDRESSES),
    (["--trusted-proxy", "10.1.2.3"], "", ONE_ADDRESS),   # this caller is not that proxy
    (["--trusted-proxy", "none"], "", ONE_ADDRESS),
    ([], "server:\n  trusted_proxies: [10.1.2.3]\n", ONE_ADDRESS),
    (["--trusted-proxy", "127.0.0.1"], "server:\n  trusted_proxies: [10.1.2.3]\n", OWN_ADDRESSES),
], ids=["default", "network", "another address", "none", "config", "flag wins"])
def test_only_a_trusted_proxy_says_who_a_request_is_from(serve, project, flags, yml, expected):
    with open(project / "project.yml", "a") as f:
        f.write(yml)
    server = serve("--auth", *flags)
    assert _logins(server) == expected
    server.stop()
    conn = duckdb.connect(str(project / "warehouse.duckdb"))
    seen = {r[0] for r in conn.execute("SELECT DISTINCT ip_address FROM _havn.audit_log").fetchall()}
    conn.close()
    assert seen == ({"127.0.0.1"} if expected is ONE_ADDRESS else {f"203.0.113.{i}" for i in range(6)})


def test_a_proxy_that_is_not_the_callers_cannot_be_smuggled_in(serve):
    """The caller writes a first entry of its own; the address the proxy saw is the last one."""
    server = serve("--auth", "--trusted-proxy", "127.0.0.1")
    codes = [
        server.request("/api/auth/login", {"username": f"u{i}", "password": "wrong"},
                       **{"X-Forwarded-For": f"198.51.100.{i}, 203.0.113.7"})[0]
        for i in range(6)
    ]
    assert codes == ONE_ADDRESS


@pytest.mark.parametrize("value", ["proxy.internal", "*", "0.0.0.0/0", "::/0", "none,10.0.0.1", "10.0.0.300"])
def test_a_trusted_proxy_that_is_no_address_is_refused(project, value):
    from typer.testing import CliRunner

    from havn.cli import app

    ran = CliRunner().invoke(app, ["serve", "-p", str(project), "--trusted-proxy", value])
    assert ran.exit_code == 1
    assert "trusted proxy" in ran.output


# --- stopping -----------------------------------------------------------------


SLOW = """
import time
from pathlib import Path
here = Path({!r})
(here / "started").write_text("")
time.sleep(4)
(here / "finished").write_text("")
"""


@pytest.fixture
def slow_job(project):
    """A scheduled job of four seconds that runs as soon as a server starts."""
    import datetime

    (project / "ingest").mkdir()
    (project / "ingest" / "slow.py").write_text(SLOW.format(str(project)))
    (project / "orchestration").mkdir()
    (project / "orchestration" / "slow.yml").write_text(
        "name: slow\ntargets: [ingest/slow.py]\ncatchup: true\nschedules: ['* * * * *']\n"
    )
    from havn.engine.schedule_history import ensure_schedule_tables

    conn = duckdb.connect(str(project / "warehouse.duckdb"))
    ensure_schedule_tables(conn)
    conn.execute(
        "INSERT INTO _havn.scheduler_state (name, last_seen, scheduler_id) VALUES ('scheduler', ?, 'x')",
        [datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None) - datetime.timedelta(minutes=5)],
    )
    conn.close()
    return project


def _wait_for(path: Path, server: Server) -> None:
    for _ in range(300):
        if path.exists():
            return
        time.sleep(0.1)
    raise AssertionError(server.output())


@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGINT], ids=["SIGTERM", "Ctrl+C"])
def test_a_stopped_server_finishes_its_run_and_takes_its_sidecar_file_away(serve, slow_job, sig):
    server = serve("--schedule")
    sidecar = slow_job / ".havn" / "serve.json"
    assert sidecar.exists()
    _wait_for(slow_job / "started", server)
    server.proc.send_signal(sig)
    code = server.proc.wait(timeout=60)
    assert (slow_job / "finished").exists(), server.output()
    assert not sidecar.exists()
    # Whoever started it still sees that the signal ended it.
    assert code == (-signal.SIGTERM if sig == signal.SIGTERM else 0)


def test_a_second_sigterm_ends_the_wait(serve, slow_job):
    server = serve("--schedule")
    _wait_for(slow_job / "started", server)
    server.proc.terminate()
    for _ in range(100):
        if not (slow_job / ".havn" / "serve.json").exists():
            break
        time.sleep(0.05)
    server.proc.terminate()
    assert server.proc.wait(timeout=3) == -signal.SIGTERM
    assert not (slow_job / "finished").exists()


# --- who can reach it ---------------------------------------------------------


OPEN = "can run scripts on this machine"


@pytest.mark.parametrize("host, flags, env, warned", [
    ("0.0.0.0", [], {}, True),
    ("127.0.0.1", [], {}, False),
    ("0.0.0.0", ["--auth"], {}, False),
    ("0.0.0.0", [], {"HAVN_AUTH": "1", "HAVN_SCHEDULE": "1"}, False),
    ("0.0.0.0", [], {"HAVN_AUTH": "0"}, True),
], ids=["open", "this machine", "--auth", "HAVN_AUTH=1", "HAVN_AUTH=0"])
def test_an_open_server_says_so(serve, host, flags, env, warned):
    server = serve(*flags, host=host, **env)
    assert (OPEN in server.output()) is warned
    signed_out = server.request("/api/files")[0]
    assert signed_out == (200 if warned or host == "127.0.0.1" else 401)
    assert ("Scheduler enabled" in server.output()) is ("HAVN_SCHEDULE" in env)


def test_a_misspelt_setting_does_not_start_an_open_server(serve):
    server = serve(host="0.0.0.0", up=False, HAVN_AUTH="ture")
    assert server.proc.wait(timeout=30) != 0
    assert "HAVN_AUTH" in server.output()


@pytest.mark.parametrize("host, loopback", [
    ("127.0.0.1", True), ("127.1.2.3", True), ("localhost", True), ("::1", True),
    ("0.0.0.0", False), ("::", False), ("192.168.1.4", False), ("havn.internal", False), ("", False),
])
def test_loopback(host, loopback):
    from havn.cli.admin import _is_loopback

    assert _is_loopback(host) is loopback


# --- the PostgreSQL endpoint --------------------------------------------------


def test_the_postgresql_endpoint_starts_and_stops_with_the_server(serve, project):
    from tests.pgwire_client import PgClient

    conn = duckdb.connect(str(project / "warehouse.duckdb"))
    conn.execute("CREATE SCHEMA gold; CREATE TABLE gold.orders AS SELECT 1 AS id, 12.5 AS amount")
    conn.close()
    port = _free_port()
    server = serve(HAVN_PG_PORT=str(port))
    assert f"PostgreSQL endpoint at 127.0.0.1:{port}" in server.output()
    with PgClient(port, "anyone", None) as client:
        assert client.rows("select id, amount from gold.orders") == [["1", "12.5"]]
        assert client.rows("select table_name from information_schema.tables where table_schema = 'gold'") == [
            ["orders"]]
    assert server.request("/api/bi/connection")[1]["postgres"]["port"] == port
    server.stop()
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", port), timeout=2).close()


def test_the_postgresql_endpoint_is_off_by_default(serve):
    server = serve()
    assert "PostgreSQL endpoint" not in server.output()
    assert server.request("/api/bi/connection")[1]["postgres"] == {"enabled": False}


def test_an_open_server_does_not_offer_the_endpoint_to_other_machines(serve):
    server = serve("--pg-port", str(_free_port()), "--pg-host", "0.0.0.0", up=False)
    assert server.proc.wait(timeout=30) != 0
    assert "sign-in" in server.output()


def test_an_endpoint_without_encryption_says_so(serve):
    server = serve("--auth", "--pg-port", str(_free_port()), "--pg-tls", "off", host="0.0.0.0")
    assert "not encrypted" in server.output()


# --- one server, and what other commands say meanwhile ------------------------


def _havn(project: Path, *args: str) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if not k.startswith("HAVN_")}
    return subprocess.run(
        [sys.executable, "-c", "from havn.cli import app; app()", *args, "-p", str(project)],
        env={**env, "PYTHONPATH": str(SRC), "COLUMNS": "200"}, cwd=project, capture_output=True, text=True, timeout=60,
    )


def test_a_command_that_needs_the_warehouse_says_who_has_it(serve, project):
    server = serve()
    server.request("/api/tables")
    done = _havn(project, "users", "delete", "kari")
    out = done.stdout + done.stderr
    assert done.returncode == 1 and "Traceback" not in out, out
    assert f"havn serve (PID {server.proc.pid}) has the warehouse" in out
    assert "does not go through a running server" in out


def test_a_second_server_is_refused_and_leaves_the_first_alone(serve, project):
    serve()
    sidecar = project / ".havn" / "serve.json"
    before = sidecar.read_text()
    done = _havn(project, "serve", "--port", str(_free_port()))
    assert done.returncode == 1 and "already runs for this project" in done.stdout
    assert sidecar.read_text() == before


def test_a_copy_of_a_served_project_is_not_answered_by_its_server(serve, project, tmp_path_factory):
    import shutil

    server = serve()
    server.request("/api/tables")
    copy = tmp_path_factory.mktemp("other") / "copy"
    shutil.copytree(project, copy)
    done = _havn(copy, "query", "SELECT current_setting('access_mode') AS here", "--json")
    assert done.returncode == 0, done.stdout + done.stderr
    from havn.engine import server_client

    assert server_client.address(project) and server_client.address(copy) is None


def test_a_left_over_sidecar_file_does_not_stop_a_server(serve, project):
    (project / ".havn").mkdir(exist_ok=True)
    # The process id is alive, as it can be after a crash in a container, but no server answers.
    (project / ".havn" / "serve.json").write_text(json.dumps({"host": "127.0.0.1", "port": _free_port(), "pid": os.getppid()}))
    server = serve()
    assert json.loads((project / ".havn" / "serve.json").read_text())["pid"] == server.proc.pid


def test_query_with_an_environment_is_not_answered_by_the_server_of_another(serve, project):
    (project / "project.yml").write_text(
        (project / "project.yml").read_text() + "\nenvironments:\n  prod:\n    database:\n      path: prod.duckdb\n"
    )
    conn = duckdb.connect(str(project / "prod.duckdb"))
    conn.execute("CREATE TABLE only_in_prod AS SELECT 42 AS n")
    conn.close()
    serve()
    done = _havn(project, "query", "SELECT n FROM only_in_prod", "--csv", "--env", "prod")
    assert done.stdout.strip() == "n\n42", done.stderr
