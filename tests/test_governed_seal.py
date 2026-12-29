"""The seal a governed Python process puts on itself (Landlock, Linux 5.13 and later).

The guards inside the process see what goes through Python. These tests go
past them, to the kernel: they seal a process and then ask the operating
system for the files directly, the way native code would.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import duckdb
import pytest

from havn.engine.governance.catalog import clear_cache
from havn.engine.governance.viewer import Viewer

CHILD = Path(__file__).resolve().parents[1] / "src" / "havn" / "engine" / "governance" / "python_child.py"

PROBE = r'''
import importlib.util, json, os, sys, tempfile, threading
spec = importlib.util.spec_from_file_location("child", sys.argv[1])
child = importlib.util.module_from_spec(spec)
spec.loader.exec_module(child)
root, server = sys.argv[2], os.getppid()
os.chdir(root)
sealed = child._seal([root + "/w.duckdb", root + "/w.duckdb.wal", root + "/w.duckdb.tmp", root + "/.havn",
                      root + "/_backups", root + "/.env"])
got = {"sealed": sealed}


def read(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        return os.read(fd, 64).decode("utf-8", "replace")
    finally:
        os.close(fd)


def attempt(name, fn):
    try:
        got[name] = "read: " + str(fn())
    except BaseException as e:
        got[name] = type(e).__name__


attempt("warehouse", lambda: read("w.duckdb"))
attempt("env", lambda: read(".env"))
attempt("snapshot", lambda: read(".havn/snapshots/s.parquet"))
attempt("backup", lambda: read("_backups/b.bin"))
attempt("another database", lambda: read("other.ddb"))
attempt("spilled rows", lambda: read("w.duckdb.tmp/duckdb_temp_storage_DEFAULT-0.tmp"))
attempt("spilled rows of another database", lambda: read("other.duckdb.tmp/duckdb_temp_storage_DEFAULT-0.tmp"))
open("w.duckdb.wal", "w").write("WAL")
attempt("wal made afterwards", lambda: read("w.duckdb.wal"))
attempt("link into output", lambda: (os.link("w.duckdb", "output/w.copy"), read("output/w.copy"))[1])
attempt("link beside it", lambda: (os.link("w.duckdb", "w2"), read("w2"))[1])
attempt("renamed", lambda: (os.rename(".env", "env.txt"), read("env.txt"))[1])
attempt("moved into output", lambda: (os.rename("w.duckdb", "output/w.moved"), read("output/w.moved"))[1])
attempt("symlink in output", lambda: (os.symlink(root + "/w.duckdb", "output/w.link"), read("output/w.link"))[1])
attempt("by way of proc", lambda: read("/proc/self/cwd/w.duckdb"))
attempt("read and write", lambda: os.close(os.open("w.duckdb", os.O_RDWR)))
attempt("server memory", lambda: read("/proc/%d/mem" % server))
attempt("server environment", lambda: read("/proc/%d/environ" % server))
attempt("server command line", lambda: read("/proc/%d/cmdline" % server))
attempt("from a thread", lambda: None)
thread = threading.Thread(target=lambda: attempt("from a thread", lambda: read("w.duckdb")))
thread.start()
thread.join()

attempt("project file", lambda: read("project.yml"))
attempt("script", lambda: read("ingest/a.py"))
attempt("old output", lambda: read("output/old.csv"))
attempt("new output", lambda: (open("output/new.csv", "w").write("x,y"), read("output/new.csv"))[1])
attempt("new folder in output", lambda: (os.makedirs("output/sub"), open("output/sub/n.csv", "w").write("q"),
                                         read("output/sub/n.csv"))[2])
attempt("temporary file", lambda: (lambda f: (f.write(b"tmp"), f.seek(0), f.read().decode())[2])(
    tempfile.NamedTemporaryFile()))
attempt("own environment", lambda: len(read("/proc/self/environ")) > 0)
attempt("a module not loaded yet", lambda: __import__("colorsys").__name__)
attempt("listing", lambda: "w.duckdb" in os.listdir("."))
attempt("write at the top", lambda: open("made.csv", "w").write("1,2"))
attempt("read that back", lambda: read("made.csv"))
got["named"] = [child._made_since("made.csv"), child._made_since("output/new.csv"), child._made_since("project.yml")]
open("state.json.tmp", "w").write("new")
os.replace("state.json.tmp", "state.json")
attempt("read what was put in the place of another", lambda: read("state.json"))
got["named"].append(child._made_since("state.json"))
print(json.dumps(got))
'''


def project(root: Path) -> Path:
    for folder in (".havn/snapshots", "_backups", "output", "ingest", "tmp", "w.duckdb.tmp", "other.duckdb.tmp"):
        (root / folder).mkdir(parents=True)
    for name, text in (("w.duckdb", "WAREHOUSE"), (".env", "SECRET"), (".havn/snapshots/s.parquet", "SNAP"),
                       ("_backups/b.bin", "BACKUP"), ("project.yml", "name: t"), ("ingest/a.py", "print(1)"),
                       ("output/old.csv", "a,b"), ("other.ddb", "DDB"), ("state.json", "old"),
                       ("w.duckdb.tmp/duckdb_temp_storage_DEFAULT-0.tmp", "SPILL"),
                       ("other.duckdb.tmp/duckdb_temp_storage_DEFAULT-0.tmp", "SPILL")):
        (root / name).write_text(text)
    return root


@pytest.fixture
def sealed(tmp_path):
    """What a sealed process got from the kernel, by name. Skipped where the kernel has no Landlock."""
    root = project(tmp_path / "p")
    env = {**os.environ, "TMPDIR": str(root / "tmp"), "HAVN_SEAL_TEST_SECRET": "in-the-server-only"}
    ran = subprocess.run([sys.executable, "-c", PROBE, str(CHILD), str(root)], capture_output=True, text=True,
                         timeout=60, env=env)
    assert ran.returncode == 0, ran.stderr
    got = json.loads(ran.stdout.strip().splitlines()[-1])
    if not got["sealed"]:
        pytest.skip("no Landlock in this kernel")
    return got, root


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Landlock is Linux")
def test_the_kernel_refuses_the_warehouse_whatever_code_asks(sealed):
    got, root = sealed
    for name in ("warehouse", "env", "snapshot", "backup", "another database", "spilled rows",
                 "spilled rows of another database", "wal made afterwards",
                 "link beside it", "renamed", "symlink in output", "by way of proc", "read and write",
                 "from a thread"):
        assert got[name] == "PermissionError", (name, got[name])
    # A protected file cannot be brought under a folder that is let in.
    assert got["link into output"] == "OSError" and got["moved into output"] == "OSError"
    assert (root / "w.duckdb").read_text() == "WAREHOUSE"


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Landlock is Linux")
def test_the_kernel_refuses_what_proc_tells_of_the_server(sealed):
    got, _ = sealed
    for name in ("server memory", "server environment", "server command line"):
        assert got[name] == "PermissionError", (name, got[name])
    assert got["own environment"] == "read: True"


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Landlock is Linux")
def test_a_sealed_process_still_does_its_work(sealed):
    got, root = sealed
    assert got["project file"] == "read: name: t" and got["script"] == "read: print(1)"
    assert got["old output"] == "read: a,b" and got["new output"] == "read: x,y"
    assert got["new folder in output"] == "read: q" and got["temporary file"] == "read: tmp"
    assert got["a module not loaded yet"] == "read: colorsys" and got["listing"] == "read: True"
    # The price: a file made at the top of the project is written and cannot be read back.
    assert got["write at the top"] == "read: 3" and (root / "made.csv").read_text() == "1,2"
    assert got["read that back"] == "PermissionError"
    # The same for a file put in the place of one that was there: the kernel goes by the file.
    assert got["read what was put in the place of another"] == "PermissionError"
    assert got["named"] == [str(root), None, None, str(root)]


GUARD = r'''
import importlib.util, json, os, sys
spec = importlib.util.spec_from_file_location("child", sys.argv[1])
child = importlib.util.module_from_spec(spec)
spec.loader.exec_module(child)
child._install_guards([])
got = {}
for name, path in (("server", "/proc/%d/environ" % os.getppid()), ("first", "/proc/1/cmdline"),
                   ("own", "/proc/self/environ"), ("own by number", "/proc/%d/status" % os.getpid()),
                   ("machine", "/proc/meminfo")):
    try:
        open(path, "rb").read(8)
        got[name] = "read"
    except PermissionError:
        got[name] = "refused"
print(json.dumps(got))
'''


@pytest.mark.skipif(not os.path.isdir("/proc/self"), reason="no /proc here")
def test_the_guard_alone_refuses_what_proc_tells_of_other_processes():
    """Where the kernel has no Landlock, the guard inside the process still keeps the server's environment."""
    ran = subprocess.run([sys.executable, "-c", GUARD, str(CHILD)], capture_output=True, text=True, timeout=60)
    assert ran.returncode == 0, ran.stderr
    assert json.loads(ran.stdout.strip().splitlines()[-1]) == {
        "server": "refused", "first": "refused", "own": "read", "own by number": "read", "machine": "read"}


NORTH = Viewer("nora", "editor", {"region": "north"})

SCRIPT = r'''
import os, tempfile
print("token:", os.environ.get("CLAUDE_CODE_OAUTH_TOKEN"), "setup:", os.environ.get("HAVN_SETUP_CODE"),
      "own key:", os.environ.get("MAILER_KEY"))
print("server environment:", end=" ")
try:
    print(len(open("/proc/%d/environ" % os.getppid(), "rb").read()))
except PermissionError as e:
    print("refused")
open("output/kept.csv", "w").write("a,b\n1,2\n")
print("output:", open("output/kept.csv").read().splitlines()[1])
with tempfile.NamedTemporaryFile("w+") as f:
    f.write("t")
    f.seek(0)
    print("temporary:", f.read())
open("made.csv", "w").write("1,2")
for name, how in (("made.csv", "r"), ("both.csv", "w+"), ("state.json", "r")):
    if name == "state.json":
        open("state.json.tmp", "w").write("new")
        os.replace("state.json.tmp", "state.json")
    try:
        open(name, how).read()
        print("read back", name)
    except PermissionError as e:
        print(name + ":", e)
print("spilled:", end=" ")
try:
    print(open("w.duckdb.tmp/duckdb_temp_storage_DEFAULT-0.tmp").read())
except PermissionError:
    print("refused")
print("rows:", db.execute("SELECT count(*) FROM silver.customers").fetchone()[0])
'''


@pytest.fixture
def conn(tmp_path):
    from havn.engine.database import ensure_meta_table
    from havn.engine.masking import create_policy

    clear_cache()
    c = duckdb.connect(str(tmp_path / "w.duckdb"))
    c.execute("CREATE SCHEMA silver")
    c.execute("CREATE TABLE silver.customers AS SELECT 1 AS id, 'alice' AS name, '111-11-1111' AS ssn")
    ensure_meta_table(c)
    create_policy(c, schema_name="silver", table_name="customers", column_name="ssn", method="redact")
    yield c
    c.close()
    clear_cache()


def run(conn, tmp_path, governance: str, monkeypatch) -> dict:
    from havn.engine.runner import run_script

    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "the-servers-own-token")
    monkeypatch.setenv("HAVN_SETUP_CODE", "the-setup-code")
    monkeypatch.setenv("MAILER_KEY", "the-projects-own")

    (tmp_path / "project.yml").write_text(f"name: t\ndatabase:\n  path: w.duckdb\n{governance}")
    (tmp_path / "output").mkdir(exist_ok=True)
    (tmp_path / "state.json").write_text("old")
    (tmp_path / "w.duckdb.tmp").mkdir(exist_ok=True)
    (tmp_path / "w.duckdb.tmp" / "duckdb_temp_storage_DEFAULT-0.tmp").write_text("SPILLED-ROWS")
    (tmp_path / ".env").write_text("HAVN_SETUP_CODE=the-setup-code\n")
    script = tmp_path / "s.py"
    script.write_text(SCRIPT)
    return run_script(conn, script, "ingest", run_as=NORTH)


def test_a_governed_script_has_nothing_the_server_signs_in_with(conn, tmp_path, monkeypatch):
    """Not in its own environment, and not by reading the server's: the project's own keys stay."""
    result = run(conn, tmp_path, "", monkeypatch)
    assert result["status"] == "success", result["log_output"]
    assert "token: None setup: None own key: the-projects-own" in result["log_output"]
    assert "server environment: refused" in result["log_output"]
    assert "spilled: refused" in result["log_output"] and "SPILLED-ROWS" not in result["log_output"]
    assert "the-servers-own-token" not in result["log_output"] and "the-setup-code" not in result["log_output"]
    assert "output: 1,2" in result["log_output"] and "temporary: t" in result["log_output"]
    assert "rows: 1" in result["log_output"]


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Landlock is Linux")
def test_a_governed_script_runs_sealed_and_strict_isolation_lets_it(conn, tmp_path, monkeypatch):
    result = run(conn, tmp_path, "governance:\n  isolation: strict\n", monkeypatch)
    out = (result.get("error") or "") + (result.get("log_output") or "")
    if "isolation is strict" in out:
        pytest.skip("no Landlock in this kernel")
    assert result["status"] == "success", out
    assert "could open the warehouse file" not in out
    # In plain words, and with what to do about it.
    for name in ("made.csv", "both.csv", "state.json"):
        assert f"{name}: {name!r} was made or replaced after this session started" in out, (name, out)
    assert "output/" in out and "read back" not in out


def test_a_path_is_looked_for_from_where_the_server_runs_too(tmp_path, monkeypatch):
    """The database reads a name that is not whole from the server's folder, whatever the project's is."""
    from havn.engine.governance.rewrite import GovernanceError
    from havn.engine.governance.statements import check_paths, protected_paths

    project = tmp_path / "proj"
    (project / "w.duckdb.tmp").mkdir(parents=True)
    (project / ".env").write_text("X=1")
    (project / "w.duckdb").write_text("")
    protected = protected_paths(project, project / "w.duckdb")
    monkeypatch.chdir(tmp_path)
    for sql in ("SELECT * FROM read_text('proj/.env')", "SELECT * FROM read_text('.env')",
                "SELECT * FROM read_blob('proj/w.duckdb.tmp/duckdb_temp_storage_DEFAULT-0.tmp')",
                "COPY (SELECT 1) TO 'proj/.env'"):
        with pytest.raises(GovernanceError):
            check_paths(sql, protected, cwd=project)
    check_paths("SELECT * FROM read_csv('proj/data.csv')", protected, cwd=project)


def test_a_connector_script_runs_for_somebody_masks_apply_to(conn, tmp_path):
    """What the scripts import must not need DuckDB, which that process refuses."""
    from havn.engine.connector import get_connector
    from havn.engine.runner import run_script

    (tmp_path / "project.yml").write_text("name: t\ndatabase:\n  path: w.duckdb\n")
    (tmp_path / "good.csv").write_text("id;navn;belop\n1;a;1 250,50\n2;b;3\n")
    (tmp_path / "bad.csv").write_text("id;navn\n1;a\n2;b;c\n3;d\n")
    results = {}
    for name in ("good", "bad"):
        script = tmp_path / f"{name}.py"
        script.write_text(get_connector("csv").generate_script({"path": str(tmp_path / f"{name}.csv")}, [name], "landing"))
        results[name] = run_script(conn, script, "ingest", run_as=NORTH)
    assert results["good"]["status"] == "success", results["good"]
    assert conn.execute("SELECT count(*), sum(belop) FROM landing.good").fetchall() == [(2, 1253.5)]
    assert results["bad"]["status"] == "error" and "Line 3 has 3 values" in results["bad"]["error"]


def test_nothing_a_connector_script_imports_loads_duckdb():
    code = (
        "import sys, havn.connectors.loading, havn.connectors.web, havn.connectors.tripletex_client, "
        "havn.connectors.spreadsheet_reader, havn.connectors.demo_webshop, havn.connectors.tripletex; sys.exit('duckdb' in sys.modules)"
    )
    assert subprocess.run([sys.executable, "-c", code], check=False).returncode == 0


def test_a_generated_script_loads_for_somebody_with_rules(conn, tmp_path, monkeypatch):
    from havn.connectors.tripletex import SERVER_VARIABLE
    from havn.engine.connector import get_connector
    from havn.engine.runner import run_script
    from tests.tripletex_fake import API_TOKEN, FakeTripletex

    (tmp_path / "project.yml").write_text("name: t\ndatabase:\n  path: w.duckdb\n")
    script = tmp_path / "sample.py"
    script.write_text(get_connector("demo_webshop").generate_script({}, []))
    result = run_script(conn, script, "ingest", run_as=NORTH)
    assert result["status"] == "success", result
    fake = FakeTripletex()
    try:
        monkeypatch.setenv(SERVER_VARIABLE, fake.base)
        monkeypatch.setenv("TRIPLETEX_API_TOKEN", API_TOKEN)
        script.write_text(get_connector("tripletex").generate_script({"start_date": "2025-01-01"}, []))
        for _ in range(2):
            result = run_script(conn, script, "ingest", run_as=NORTH, force=True)
            assert result["status"] == "success", result
    finally:
        fake.close()
    assert conn.execute("SELECT count(*) FROM landing.tripletex_customer").fetchone() == (12,)


def test_only_new_rows_is_refused_with_a_reason(conn, tmp_path):
    from havn.engine.runner import run_script

    (tmp_path / "project.yml").write_text("name: t\ndatabase:\n  path: w.duckdb\n")
    script = tmp_path / "s.py"
    script.write_text("from havn.connectors.loading import last_sync\nlast_sync(db, 'rest_api', 'landing', 't')\n")
    result = run_script(conn, script, "ingest", run_as=NORTH)
    assert result["status"] == "error" and "fetches only new rows" in result["error"]
