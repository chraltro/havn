"""Stop reaches a script that waits for something: a sleep, a program it started, an address."""

from __future__ import annotations

import os
import socket
import threading
import time

import pytest

from havn.engine import script_waits
from havn.engine.database import connect
from havn.engine.run_origin import Origin, started
from havn.engine.runner import run_script

posix = pytest.mark.skipif(os.name == "nt", reason="signals and /proc")


def stop_after(tmp_path, body, *, when="ready", first=""):
    """Run ``body`` as a script, stop it once the file ``when`` is there, and give its result and the seconds it took."""
    script = tmp_path / "ingest" / "s.py"
    script.parent.mkdir(exist_ok=True)
    script.write_text(f"{first}from pathlib import Path\nready = Path({str(tmp_path / when)!r})\n{body}\n", encoding="utf-8")
    conn = connect(tmp_path / "w.duckdb")
    origin = Origin(by="eli")
    box = {}

    def run():
        with started(origin):
            box["result"] = run_script(conn, script, "ingest")

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    until = time.monotonic() + 20
    while not (tmp_path / when).exists():
        assert time.monotonic() < until and thread.is_alive(), box
        time.sleep(0.02)
    origin.stopped_by = "marte"
    asked = time.monotonic()
    origin.cancel.set()
    thread.join(timeout=30)
    assert not thread.is_alive()
    return box["result"], time.monotonic() - asked, conn


def test_a_sleep_ends_and_what_was_written_is_told(tmp_path):
    result, took, conn = stop_after(tmp_path, (
        "import time\ndb.execute('CREATE SCHEMA landing')\n"
        "db.execute('CREATE TABLE landing.t AS SELECT * FROM range(7)')\n"
        "db.execute('BEGIN')\ndb.execute('DELETE FROM landing.t')\n"
        "ready.touch()\ntime.sleep(120)\ndb.execute('CREATE TABLE landing.never AS SELECT 1')"
    ))
    assert took < 5
    assert result["status"] == "cancelled"
    assert "Stopped by marte after " in result["error"]
    assert "What it had written is kept: landing.t (7 rows now)." in result["error"]
    assert conn.execute("SELECT count(*) FROM landing.t").fetchone() == (7,), "half a transaction is not kept"
    assert conn.execute("SELECT count(*) FROM duckdb_tables() WHERE table_name = 'never'").fetchone() == (0,)
    assert conn.execute("SELECT status, error FROM _havn.run_log").fetchall() == [("cancelled", result["error"])]


@posix
@pytest.mark.parametrize("start", [
    "import subprocess\nsubprocess.run(command, shell=True)",
    "import subprocess\nsubprocess.check_output(command, shell=True)",
    "import os\nos.system(command)",
])
def test_the_programs_a_script_started_end_too(tmp_path, start):
    pid = tmp_path / "pid"
    result, took, conn = stop_after(tmp_path, (
        f"command = 'sleep 120 & echo $! > {pid}; mv {pid} {pid}.done; wait'\n{start}\n"
        "db.execute('CREATE TABLE never AS SELECT 1')"
    ), when="pid.done")
    assert took < 8
    assert result["status"] == "cancelled"
    assert conn.execute("SELECT count(*) FROM duckdb_tables() WHERE table_name = 'never'").fetchone() == (0,)
    assert not script_waits._alive(int((tmp_path / "pid.done").read_text()))


@posix
def test_a_program_that_does_not_listen_is_ended(tmp_path):
    result, took, _conn = stop_after(tmp_path, (
        "import subprocess, sys\n"
        "subprocess.run([sys.executable, '-c', 'import signal, sys, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); "
        "open(sys.argv[1], \"w\").close(); time.sleep(120)', str(ready)])"
    ))
    assert took < 10 and result["status"] == "cancelled"


@posix
def test_an_address_that_never_answers_is_let_go(tmp_path):
    with socket.create_server(("127.0.0.1", 0)) as silent:
        result, took, _conn = stop_after(tmp_path, (
            "import socket\n"
            f"s = socket.create_connection(('127.0.0.1', {silent.getsockname()[1]}))\n"
            "ready.touch()\ntry:\n    s.recv(10)\nexcept Exception:\n    pass\n"
            "db.execute('CREATE TABLE never AS SELECT 1')"
        ))
    assert took < 5 and result["status"] == "cancelled"
    assert "No table had got more or fewer rows." in result["error"]


def test_everybody_else_sleeps_on(tmp_path):
    slept = []

    def other():
        began = time.monotonic()
        time.sleep(1.2)
        slept.append(time.monotonic() - began)

    thread = threading.Thread(target=other)
    thread.start()
    stop_after(tmp_path, "import time\nready.touch()\ntime.sleep(120)")
    thread.join()
    assert slept[0] >= 1.2


@posix
def test_a_script_in_a_process_of_its_own_ends_too(tmp_path):
    result, took, conn = stop_after(tmp_path, (
        "import time\ndb.execute('CREATE TABLE kept AS SELECT 1')\nready.touch()\ntime.sleep(120)"
    ), first="# @havn: isolate=true\n")
    assert took < 8
    assert (result["status"], result["governed"]) == ("cancelled", True)
    assert "What it had written is kept: main.kept (1 row now)." in result["error"]
