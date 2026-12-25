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
