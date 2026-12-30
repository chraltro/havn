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
#: With what this run was given, where a part of havn may be.
PATHS = os.pathsep.join(filter(None, (str(SRC), os.environ.get("PYTHONPATH"))))


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Server:
    def __init__(self, project: Path, *flags: str, **env: str):
        self.project = project
        self.port = _free_port()
        self.log = project / "serve.log"
        clean = {k: v for k, v in os.environ.items() if not k.startswith("HAVN_")}
        with open(self.log, "w") as out:
            self.proc = subprocess.Popen(
                [sys.executable, "-c", "from havn.cli import app; app()", "serve",
                 "--port", str(self.port), "-p", str(project), *flags],
                env={**clean, "PYTHONPATH": PATHS, "COLUMNS": "200", "PYTHONUNBUFFERED": "1", **env},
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
    from havn.engine.database import ensure_meta_table

    conn = duckdb.connect(str(project / "warehouse.duckdb"))
    ensure_meta_table(conn)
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


# --- one server, and what other commands say meanwhile ------------------------


def _havn(project: Path, *args: str) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if not k.startswith("HAVN_")}
    return subprocess.run(
        [sys.executable, "-c", "from havn.cli import app; app()", *args, "-p", str(project)],
        env={**env, "PYTHONPATH": PATHS, "COLUMNS": "200"}, cwd=project, capture_output=True, text=True, timeout=60,
    )


def test_a_command_that_needs_the_warehouse_says_who_has_it(serve, project):
    server = serve()
    server.request("/api/tables")
    done = _havn(project, "migrate", "--to", "ducklake")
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
