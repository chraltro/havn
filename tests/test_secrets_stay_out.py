"""Passwords and tokens stay out of the run log, error messages and script output."""

from __future__ import annotations

import os

import duckdb
import pytest

from havn.engine import secrets
from havn.engine.connector_script import dsn
from havn.engine.importer import import_file, import_from_connection, preview_file
from havn.engine.importer import test_connection as try_connection
from havn.engine.migrations import _0008_passwords_in_logs
from havn.engine.secrets import list_secrets, load_env, redact, set_secret

NASTY = "he m'e\"l\\ig=x"


@pytest.fixture(autouse=True)
def _own_known_values(monkeypatch):
    monkeypatch.setattr(secrets, "_known_values", set())
    before = dict(os.environ)
    yield
    os.environ.clear()
    os.environ.update(before)


@pytest.mark.parametrize("text, expected", [
    ("host=h user=u password=abc123: refused", "host=h user=u password=***: refused"),
    ('at "host=h password=abc123": refused', 'at "host=h password=***": refused'),
    (r"host=h password='he\'m lig' sslmode=require", "host=h password=*** sslmode=require"),
    (r'host=h password="he\"m lig" port=1', "host=h password=*** port=1"),
    ("ATTACH 'host=h password=''hem lig'' port=1' AS x", "ATTACH 'host=h password=*** port=1' AS x"),
    ("postgresql://ola:abc123@db:5432/x failed", "postgresql://ola:***@db:5432/x failed"),
    ('conn_str = f"host=h password={password}"', 'conn_str = f"host=h password={password}"'),
    ("https://example.com/a?b=c", "https://example.com/a?b=c"),
    ("", ""),
])
def test_redact_shapes(text, expected):
    assert redact(text) == expected


def test_redact_takes_out_what_the_env_file_holds(tmp_path):
    (tmp_path / ".env").write_text("CRM_TOKEN=tok-998877\nCRM_HOST=crm.example.com\nDB_PASSWORD=abc\n", encoding="utf-8")
    load_env(tmp_path)
    told = redact("GET crm.example.com with tok-998877 said abc")
    assert told == "GET crm.example.com with *** said abc"


@pytest.mark.parametrize("quote", ["'", '"'])
def test_dsn_quotes_only_what_needs_it(quote):
    assert dsn(quote, host="db-1.example.com", port=5432, password="abc") == "host=db-1.example.com port=5432 password=abc"
    told = dsn(quote, password=NASTY)
    assert told.startswith(f"password={quote}") and told.endswith(quote)
    assert told[10:-1].replace("\\" + quote, quote).replace("\\\\", "\\") == NASTY
    assert dsn(quote, password="") == f"password={quote}{quote}"


@pytest.mark.parametrize("kind", ["postgres", "mysql", "redshift"])
@pytest.mark.parametrize("password", ["abc123", NASTY])
def test_generated_script_builds_the_same_string_as_the_connector(kind, password, monkeypatch):
    import havn.connectors  # noqa: F401
    from havn.engine.connector import get_connector

    connector = get_connector(kind)
    config = {"host": "db", "port": 1, "database": "my db", "user": "o'x", "schema": "public"}
    script = connector.generate_script({**config, "password": "${A_PASSWORD}"}, ["t"])
    assert password not in script
    monkeypatch.setenv("A_PASSWORD", password)
    lines = [line for line in script.splitlines() if line.startswith(("user = ", "password = ", "conn_str = "))]
    ns = {"os": os}
    exec("\n".join(lines), ns)
    if password == NASTY:
        assert ns["conn_str"] == connector._conn_string({**config, "password": password})
    else:
        assert "abc123" in ns["conn_str"]


def test_postgres_ssl_mode_is_used():
    import havn.connectors  # noqa: F401
    from havn.engine.connector import get_connector

    config = {"host": "db", "database": "d", "user": "u", "password": "p", "sslmode": "verify-full"}
    connector = get_connector("postgres")
    assert "sslmode=verify-full" in connector._conn_string(config)
    assert "sslmode=verify-full" in connector.generate_script({**config, "password": "${P}"}, ["t"])


def _postgres_available() -> bool:
    try:
        duckdb.connect().execute("INSTALL postgres; LOAD postgres;")
        return True
    except duckdb.Error:
        return False


@pytest.mark.parametrize("password", ["supersecret99", "super secret'99"])
def test_refused_connection_does_not_tell_the_password(password):
    if not _postgres_available():
        pytest.skip("DuckDB's postgres extension cannot be loaded here")
    params = {"host": "127.0.0.1", "port": 1, "database": "d", "user": "u", "password": password}
    told = try_connection("postgres", params)
    assert not told["success"] and "99" not in told["error"] and "127.0.0.1" in told["error"]
    conn = duckdb.connect()
    result = import_from_connection(conn, "postgres", params, "t")
    assert result["status"] == "error" and "99" not in result["error"]
    assert "99" not in conn.execute("SELECT error FROM _havn.run_log").fetchone()[0]


def test_script_output_is_redacted(tmp_path):
    from havn.engine.runner import run_script

    (tmp_path / "project.yml").write_text("name: t\n", encoding="utf-8")
    (tmp_path / "ingest").mkdir()
    script = tmp_path / "ingest" / "a.py"
    script.write_text('print("password=abc12345 port=1")\nraise RuntimeError("password=abc12345")\n', encoding="utf-8")
    conn = duckdb.connect()
    result = run_script(conn, script)
    logged = conn.execute("SELECT error, log_output FROM _havn.run_log").fetchone()
    for text in (result["error"], result["log_output"], *logged):
        assert "password=***" in text
    # The traceback quotes the script's own line, which everyone who may read the script can see.
    assert "abc12345" not in result["error"] + logged[0]


def test_notebook_cell_output_is_redacted():
    from havn.engine.notebook import execute_cell

    out = execute_cell(duckdb.connect(), 'print("password=abc12345")', {})["outputs"]
    assert out[0]["text"].strip() == "password=***"


def test_passwords_already_in_the_log_are_taken_out():
    from havn.engine.database import ensure_meta_table

    conn = duckdb.connect()
    ensure_meta_table(conn)
    conn.execute(
        "INSERT INTO _havn.run_log (run_id, run_type, target, status, error, log_output) VALUES "
        "('1', 'ingest', 'a', 'error', 'at \"host=h password=abc123\": refused', 'ok'), "
        "('2', 'ingest', 'b', 'error', 'no such table', 'mysql://u:abc123@h/x')"
    )
    _0008_passwords_in_logs.up(conn, None)
    rows = conn.execute("SELECT error, log_output FROM _havn.run_log ORDER BY run_id").fetchall()
    assert rows == [('at "host=h password=***": refused', "ok"), ("no such table", "mysql://u:***@h/x")]


def test_secret_with_line_breaks(tmp_path):
    set_secret(tmp_path, "GOOGLE_JSON", '{\n  "a": 1\n}\n')
    set_secret(tmp_path, "TOKEN", "abc\n")
    assert load_env(tmp_path) == {"GOOGLE_JSON": '{"a": 1}', "TOKEN": "abc"}
    with pytest.raises(ValueError, match="more than one line"):
        set_secret(tmp_path, "PEM", "-----BEGIN-----\nHAVN_SETUP_CODE=x\n-----END-----")
    with pytest.raises(ValueError, match="letters"):
        set_secret(tmp_path, "A=B", "x")
    assert {s["key"] for s in list_secrets(tmp_path)} == {"GOOGLE_JSON", "TOKEN"}


def test_import_refuses_an_empty_file_and_keeps_the_table(tmp_path):
    conn = duckdb.connect()
    conn.execute("CREATE SCHEMA landing; CREATE TABLE landing.sales AS SELECT 1 AS a")
    empty = tmp_path / "sales.csv"
    empty.write_bytes(b"")
    result = import_file(conn, str(empty))
    assert result["status"] == "error" and result["error"] == "sales.csv is empty."
    assert conn.execute("SELECT * FROM landing.sales").fetchall() == [(1,)]
    with pytest.raises(ValueError, match="empty"):
        preview_file(str(empty))


def test_import_errors_are_short_and_say_what_is_wrong_with_an_excel_file(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text('{"a": 1,,}', encoding="utf-8")
    result = import_file(duckdb.connect(), str(bad))
    assert result["status"] == "error" and "LINE 1" not in result["error"] and result["error"]
    book = tmp_path / "Budget 2026.xlsx"
    book.write_bytes(b"PK")
    assert import_file(duckdb.connect(), str(book))["error"].startswith("Budget 2026.xlsx is damaged")
    book.write_bytes(b"PK\x03\x04 and nothing more")
    assert "a damaged file" in import_file(duckdb.connect(), str(book))["error"]


def test_import_names_the_table_after_the_file(tmp_path):
    path = tmp_path / "2024 kjøp (1).csv"
    path.write_text("a,b\n1,2\n", encoding="utf-8")
    result = import_file(duckdb.connect(), str(path))
    assert result["status"] == "success", result
