"""Form values never become code in the scripts and SQL that connectors write."""

from __future__ import annotations

import ast
import re

import duckdb
import pytest

from havn.engine.connector import _ensure_connectors_loaded, get_connector, validate_connector_config

_ensure_connectors_loaded()

GENERATED = (
    "shopify", "google_sheets", "postgres", "mysql", "rest_api", "csv", "s3_gcs", "stripe",
    "hubspot", "webhook", "databricks", "snowflake", "bigquery", "redshift",
)

ORDINARY = {
    "shopify": {"store": "my-store", "access_token": "${T}", "resources": "orders"},
    "google_sheets": {"spreadsheet_id": "1Bxi", "sheet_name": "Ark1", "table_name": "salg"},
    "postgres": {"host": "h", "port": 5432, "database": "d", "user": "u", "password": "${P}"},
    "mysql": {"host": "h", "port": 3306, "database": "d", "user": "u", "password": "${P}"},
    "rest_api": {"url": "https://a.b/c", "method": "GET", "headers": "{}", "auth_header": "${A}", "response_format": "json",
                 "json_path": "$", "pagination_key": "next", "since_param": "since"},
    "csv": {"path": "https://a.b/c.csv"},
    "s3_gcs": {"path": "s3://b/c.csv", "aws_region": "eu-north-1", "aws_access_key_id": "${K}", "aws_secret_access_key": "${S}"},
    "stripe": {"api_key": "${K}"},
    "hubspot": {"api_key": "${K}"},
    "webhook": {"table_name": "events"},
    "databricks": {"host": "h", "http_path": "/p", "access_token": "${T}", "catalog": "main", "schema": "default"},
    "snowflake": {"account": "a", "user": "u", "password": "${P}", "warehouse": "w", "database": "DB", "role": "r"},
    "bigquery": {"project": "my-project", "dataset": "ds", "credentials_json": "${C}", "location": "EU"},
    "redshift": {"host": "h", "port": 5439, "database": "d", "user": "u", "password": "${P}"},
}

PAYLOADS = [
    'evil.example/";INJECTED();"',
    "evil';INJECTED();'",
    'x"""\nINJECTED()\n"""',
    "x'''\nINJECTED()\n'''",
    "x\nINJECTED()\n",
    "x\r\nINJECTED()",
    'x\\";INJECTED()#',
    "x\\",
    "{INJECTED()}",
    '${A", INJECTED()) or ("}',
    "${A\nINJECTED()}",
    '__import__("os") and INJECTED()',
    "{'a': INJECTED()}",
    "INJECTED()",
]


def _names(script: str) -> set[str]:
    return {n.id for n in ast.walk(ast.parse(script)) if isinstance(n, ast.Name)}


def _script(name: str, config: dict, tables=()) -> str | None:
    """The script, or None when the connector refuses the value."""
    try:
        return get_connector(name).generate_script(config, tables, "landing")
    except ValueError:
        return None


@pytest.mark.parametrize("name", GENERATED)
def test_no_value_becomes_code(name):
    connector = get_connector(name)
    assert _names(_script(name, ORDINARY[name]))
    for spec in connector.params:
        for payload in PAYLOADS:
            for extra in ({}, {"cdc_column": "updated_at"}, {"response_format": "csv"}):
                config = {**ORDINARY[name], **extra, spec.name: payload}
                script = _script(name, config)
                if script is None:
                    continue
                assert "INJECTED" not in _names(script), (spec.name, payload)


@pytest.mark.parametrize("name", ["postgres", "mysql", "redshift", "snowflake", "bigquery", "databricks"])
def test_no_table_name_becomes_code(name):
    script = _script(name, ORDINARY[name], [f"t{p}" for p in PAYLOADS])
    assert "INJECTED" not in _names(script)


def test_the_old_shopify_attack_is_refused_everywhere():
    config = {"store": 'evil.example/";print("INJECTED");"', "access_token": "t"}
    shopify = get_connector("shopify")
    assert validate_connector_config(shopify, config)
    with pytest.raises(ValueError, match="Shopify store"):
        shopify.generate_script(config, [], "landing")


@pytest.mark.parametrize("store", [
    "evil.example/", "evil.example#", "a@evil.example", "evil.example/x?", "my-store.evil.com", "", "-a",
    "my store", "${STORE}", "my-store.myshopify.com.evil.com", "https://evil.com/my-store.myshopify.com",
])
def test_a_token_is_sent_to_shopify_only(store, monkeypatch):
    import urllib.request

    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **kw: pytest.fail("a request was sent"))
    got = get_connector("shopify").test_connection({"store": store, "access_token": "t"})
    assert got["success"] is False


@pytest.mark.parametrize("store", ["my-store", "My-Store.myshopify.com", "https://my-store.myshopify.com/", " my-store "])
def test_a_store_can_be_written_as_people_write_it(store):
    shopify = get_connector("shopify")
    assert not validate_connector_config(shopify, {"store": store, "access_token": "t"})
    assert 'STORE = "my-store"' in shopify.generate_script({"store": store, "access_token": "t"}, [], "landing")


class RecordingDb:
    """Runs nothing; keeps the SQL a script sends."""

    def __init__(self):
        self.sql: list[str] = []

    def execute(self, sql, *_):
        self.sql.append(sql)
        return self

    def fetchone(self):
        return (0,)


@pytest.mark.parametrize("name, attach", [("postgres", "ATTACH"), ("mysql", "ATTACH"), ("redshift", "ATTACH"), ("s3_gcs", "SET s3")])
def test_a_quote_in_a_password_stays_inside_the_sql_string(name, attach, monkeypatch):
    secret = "pa'ss; DROP TABLE x --"
    for var in ("P", "K", "S"):
        monkeypatch.setenv(var, secret)
    config = {**ORDINARY[name], "database": "d", "aws_region": "eu'x"}
    db = RecordingDb()
    monkeypatch.setattr("havn.connectors.loading.write_csv", lambda *_, **__: 1)
    exec(compile(_script(name, config), name, "exec"), {"db": db})  # noqa: S102 - the script under test
    statements = [s for s in db.sql if s.startswith(attach)]
    assert statements
    for sql in statements:
        (one,) = duckdb.extract_statements(sql)
        assert "''" in sql, one


def test_a_database_that_needs_quoting_is_quoted():
    """It was pasted bare into the query, so `my-db` failed and `x; DROP` ran."""
    script = _script("mysql", {**ORDINARY["mysql"], "database": 'my-db"x'})
    exec(compile(script.split("with attached")[0], "s", "exec"), made := {"src": "s"})  # noqa: S102
    source = next(n for n in ast.walk(ast.parse(script)) if isinstance(n, ast.Lambda))
    sql = eval(ast.unparse(source), {**made})("t", "")  # noqa: S307
    assert sql == 'SELECT * FROM s."my-db""x"."t"'


def test_a_sheet_name_is_encoded_in_the_address(monkeypatch):
    import io
    import urllib.request

    asked = []

    def fake(url, **_):
        asked.append(url)
        return io.BytesIO(b"a\n1\n")

    monkeypatch.setattr(urllib.request, "urlopen", fake)
    monkeypatch.setattr("havn.connectors.loading.write_csv", lambda *_, **__: 1)
    config = {"spreadsheet_id": "1Bxi", "sheet_name": "Salg & kjøp 2026", "table_name": "salg"}
    exec(compile(_script("google_sheets", config), "s", "exec"), {"db": RecordingDb()})  # noqa: S102
    get_connector("google_sheets").test_connection(config)
    assert asked == ["https://docs.google.com/spreadsheets/d/1Bxi/gviz/tq?tqx=out:csv&sheet=Salg%20%26%20kj%C3%B8p%202026"] * 2


def test_headers_are_data(tmp_path):
    rest = {**ORDINARY["rest_api"], "headers": '{"X-A": "1", "X-B": "a\\"b"}'}
    assert re.search(r'extra_headers = \{"X-A": "1", "X-B": "a\\"b"\}', _script("rest_api", rest))
    assert _script("rest_api", {**rest, "headers": "{'X-A': '1'}"}) is not None  # worked before: written as Python
    with pytest.raises(ValueError, match="headers"):
        get_connector("rest_api").generate_script({**rest, "headers": "[1]"}, [], "landing")
