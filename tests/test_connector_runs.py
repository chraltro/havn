"""Every script a connector writes is run, against a source that stands in for the real one."""

from __future__ import annotations

import io
import json
import sys
import types
from contextlib import contextmanager
from urllib.error import HTTPError

import duckdb
import pytest

from havn.connectors import loading, web
from havn.engine import connector as framework
from havn.engine.connector import _ensure_connectors_loaded, get_connector

_ensure_connectors_loaded()

DATABASES = {
    "postgres": {"host": "h", "database": "d", "user": "u", "password": "${P}"},
    "redshift": {"host": "h", "database": "d", "user": "u", "password": "${P}"},
    "mysql": {"host": "h", "database": "public", "user": "u", "password": "${P}"},
    "snowflake": {"account": "a", "user": "u", "password": "${P}", "warehouse": "w", "database": "src", "schema": "public"},
    "databricks": {"host": "h", "http_path": "/p", "access_token": "${P}", "catalog": "src", "schema": "public"},
    "bigquery": {"project": "src", "dataset": "public", "credentials_json": "${P}"},
}


@pytest.fixture
def db():
    conn = duckdb.connect()
    yield conn
    conn.close()


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    waited = []
    monkeypatch.setattr("time.sleep", waited.append)
    return waited


class Source:
    """A database elsewhere: a DuckDB file that every connector's driver is pointed at."""

    def __init__(self, path):
        self.path = path
        self.asked: list[str] = []
        self("CREATE SCHEMA public")

    def __call__(self, *statements):
        with duckdb.connect(str(self.path)) as conn:
            for sql in statements:
                conn.execute(sql)

    def arrow(self, sql):
        self.asked.append(sql)
        with duckdb.connect() as conn:
            conn.execute(f"ATTACH '{self.path}' AS src (READ_ONLY)")
            # BigQuery puts the backticks around the whole name.
            return conn.sql(sql.replace("`src.public.", '`src`.`public`.`').replace("`", '"')).to_arrow_table()

    # What the three drivers call on a connection or a cursor
    def connect(self, **_):
        return self

    cursor = connect

    def execute(self, sql):
        self.found = self.arrow(sql)

    def fetch_arrow_all(self):  # Snowflake's gives None for no rows
        return self.found if self.found.num_rows else None

    def fetchall_arrow(self):
        return self.found

    def query(self, sql):
        return types.SimpleNamespace(to_arrow=lambda: self.arrow(sql))

    def close(self):
        pass


@pytest.fixture
def source(tmp_path, monkeypatch):
    src = Source(tmp_path / "source.duckdb")
    monkeypatch.setenv("P", "{}")

    @contextmanager
    def attached(db, kind, address):
        db.execute(f"ATTACH '{src.path}' AS src (READ_ONLY)")
        try:
            yield "src"
        finally:
            db.execute("DETACH src")

    monkeypatch.setattr(loading, "attached", attached)

    def module(name, **members):
        made = types.ModuleType(name)
        made.__dict__.update(members)
        monkeypatch.setitem(sys.modules, name, made)
        return made

    module("snowflake", connector=module("snowflake.connector", connect=src.connect))
    module("databricks", sql=types.SimpleNamespace(connect=src.connect))
    module("google", cloud=module("google.cloud", bigquery=types.SimpleNamespace(Client=src.connect)),
           oauth2=module("google.oauth2", service_account=types.SimpleNamespace(
               Credentials=types.SimpleNamespace(from_service_account_info=lambda info: info))))
    return src


def run(db, name, config, tables, schema="landing"):
    script = get_connector(name).generate_script(config, tables, schema)
    exec(compile(script, f"connector_{name}.py", "exec"), {"db": db})  # noqa: S102 - the script under test


def rows(db, table, columns="*"):
    return db.execute(f"SELECT {columns} FROM {table} ORDER BY 1").fetchall()


@pytest.mark.parametrize("name", DATABASES)
def test_a_table_is_replaced_by_what_the_source_has_now(name, db, source):
    source("CREATE TABLE public.orders AS SELECT 1 AS id, 'a' AS note UNION ALL SELECT 2, 'b'")
    run(db, name, DATABASES[name], ["orders"])
    assert rows(db, "landing.orders") == [(1, "a"), (2, "b")]
    source("DELETE FROM public.orders WHERE id = 1")
    run(db, name, DATABASES[name], ["orders"])
    assert rows(db, "landing.orders") == [(2, "b")]
    source("DELETE FROM public.orders")
    run(db, name, DATABASES[name], ["orders"])
    assert rows(db, "landing.orders") == []


@pytest.mark.parametrize("name", DATABASES)
def test_only_new_rows_are_fetched_and_the_old_ones_stay(name, db, source, capsys):
    config = {**DATABASES[name], "cdc_column": "CHANGED"}
    source("CREATE TABLE public.orders (id INTEGER, Changed TIMESTAMP)",
           "INSERT INTO public.orders VALUES (1, '2026-01-01'), (2, '2026-01-02 10:00:00.123456')")
    run(db, name, config, ["orders"])
    capsys.readouterr()
    run(db, name, config, ["orders"])
    assert "Loaded 0 new rows into landing.orders" in capsys.readouterr().out
    # A new column, in front of the others, and the first row gone at the source
    source("CREATE OR REPLACE TABLE public.orders AS SELECT 'web' AS channel, 3 AS id, TIMESTAMP '2026-01-03' AS Changed")
    run(db, name, config, ["orders"])
    assert "Loaded 1 new rows into landing.orders" in capsys.readouterr().out
    assert rows(db, "landing.orders", "id, channel") == [(1, None), (2, None), (3, "web")]
    if name in ("snowflake", "databricks", "bigquery"):
        assert "Changed" in source.asked[-1], "the name as the source writes it"


@pytest.mark.parametrize("name", DATABASES)
def test_a_number_can_mark_how_far_the_sync_came(name, db, source):
    config = {**DATABASES[name], "cdc_column": "id"}
    source("CREATE TABLE public.orders AS SELECT unnest([9, 10]) AS id")
    run(db, name, config, ["orders"])
    source("INSERT INTO public.orders VALUES (11), (100)")
    run(db, name, config, ["orders"])
    assert rows(db, "landing.orders") == [(9,), (10,), (11,), (100,)]
    if source.asked:
        assert source.asked[-1].endswith("> 10")


def test_a_dropped_table_is_fetched_whole_again(db, source):
    config = {**DATABASES["postgres"], "cdc_column": "id"}
    source("CREATE TABLE public.orders AS SELECT unnest([1, 2]) AS id")
    run(db, "postgres", config, ["orders"])
    db.execute("DROP TABLE landing.orders")
    source("INSERT INTO public.orders VALUES (3)")
    run(db, "postgres", config, ["orders"])
    assert rows(db, "landing.orders") == [(1,), (2,), (3,)]


def test_a_column_that_became_wider_or_another_type(db, source):
    config = {**DATABASES["postgres"], "cdc_column": "id"}
    source("CREATE TABLE public.orders AS SELECT 1 AS id, 7 AS ref, 1::TINYINT AS qty")
    run(db, "postgres", config, ["orders"])
    source("CREATE OR REPLACE TABLE public.orders AS SELECT 2 AS id, 'A-8' AS ref, 1000 AS qty")
    run(db, "postgres", config, ["orders"])
    assert rows(db, "landing.orders") == [(1, "7", 1), (2, "A-8", 1000)]


@pytest.mark.parametrize("name", DATABASES)
def test_tables_are_found_by_the_name_they_have_in_the_source(name, db, source):
    names = ["Order Lines", "kjøp", "order-lines", "2024", 'say "x"']
    if name in ("bigquery", "databricks"):  # not a name there
        names.pop()
    for i, table in enumerate(names):
        source(f"CREATE TABLE public.{loading.quoted(table)} AS SELECT {i} AS n")
    run(db, name, DATABASES[name], names)
    want = {"order_lines": 0, "kjop": 1, "order_lines_2": 2, "_2024": 3, "say_x": 4}
    for table, n in list(want.items())[: len(names)]:
        assert rows(db, f"landing.{table}") == [(n,)]


def test_one_bad_table_does_not_stop_the_others_and_loses_nothing(db, source, capsys):
    source("CREATE TABLE public.a AS SELECT 1 AS id", "CREATE TABLE public.c AS SELECT 3 AS id")
    with pytest.raises(RuntimeError, match="1 of 3 tables failed to load: b"):
        run(db, "postgres", DATABASES["postgres"], ["a", "b", "c"])
    assert rows(db, "landing.c") == [(3,)]
    with pytest.raises(RuntimeError, match="1 of 1"):
        run(db, "postgres", {**DATABASES["postgres"], "cdc_column": "nope"}, ["a"])
    assert "it has no column nope" in capsys.readouterr().out
    assert rows(db, "landing.a") == [(1,)]


def test_an_attached_database_is_let_go_when_the_load_fails():
    sent = []
    db = types.SimpleNamespace(execute=sent.append)
    for _ in range(2):
        with pytest.raises(ZeroDivisionError):
            with loading.attached(db, "postgres", "host='o''x'"):
                raise ZeroDivisionError
    attach = [s for s in sent if s.startswith("ATTACH")]
    assert len(set(attach)) == 2 and "'host=''o''''x'''" in attach[0]
    assert [s.split()[1] for s in sent if s.startswith("DETACH")] == [s.split(" AS ")[1].split()[0] for s in attach]


def test_a_connection_is_tried_again(no_waiting):
    left = [OSError("down"), OSError("down"), "up"]

    def work():
        got = left.pop(0)
        if isinstance(got, Exception):
            raise got
        return got

    assert loading.with_retries(work) == "up"
    assert no_waiting == [1, 2]
    with pytest.raises(OSError):
        loading.with_retries(lambda: (_ for _ in ()).throw(OSError("down")))


# --- Web services -----------------------------------------------------------


class Reply(io.BytesIO):
    status = 200

    def __init__(self, body, headers=None):
        super().__init__(body if isinstance(body, bytes) else json.dumps(body).encode())
        self.headers = headers or {}


@pytest.fixture
def web_service(monkeypatch):
    """``web_service(reply, ...)`` queues what comes back; the list holds what was asked for."""
    asked, replies = [], []

    def answer(req, timeout=None, **_):
        asked.append(req if isinstance(req, str) else req.full_url)
        got = replies.pop(0)
        if isinstance(got, Exception):
            raise got
        return got

    monkeypatch.setattr("urllib.request.urlopen", answer)
    monkeypatch.setattr(web, "open_url", answer)
    return lambda *more: replies.extend(more) or asked


REST = {"url": "https://a.b/v1/items?limit=9", "auth_header": "${T}"}


def test_rest_replaces_the_table_without_since(db, web_service):
    web_service(Reply([{"id": 1}, {"id": 2}]), Reply([{"id": 3}]))
    run(db, "rest_api", REST, ["items"])
    run(db, "rest_api", REST, ["items"])
    assert rows(db, "landing.items") == [(3,)]


def test_rest_with_since_keeps_what_it_has_and_updates_what_comes_again(db, web_service):
    asked = web_service(
        Reply([{"id": 1, "state": "open"}, {"id": 2, "state": "open"}]),
        Reply([{"id": 2, "state": "paid", "at": "2026-05-01"}, {"id": 3, "state": "open", "at": None}]),
        Reply([]),
    )
    config = {**REST, "since_param": "updated_since"}
    for _ in range(3):
        run(db, "rest_api", config, ["items"])
    assert rows(db, "landing.items", "id, state") == [(1, "open"), (2, "paid"), (3, "open")]
    assert "updated_since" not in asked[0]
    assert "limit=9&updated_since=20" in asked[1] and "%3A" in asked[1] and "+" not in asked[1]


def test_rest_reads_every_page_and_every_type(db, web_service):
    web_service(
        Reply({"data": [{"id": i, "v": 1} for i in range(30000)], "next": "/v1/items?page=2"}),
        Reply({"data": [{"id": "x", "v": 1.5}]}),
    )
    run(db, "rest_api", {**REST, "json_path": "$.data", "pagination_key": "next"}, ["items"])
    assert rows(db, "landing.items", "count(*), max(v)") == [(30001, 1.5)]


@pytest.mark.parametrize("fmt, body", [("csv", b"id,name\n1,Ola\n"), ("parquet", None)])
def test_rest_files(fmt, body, db, web_service, tmp_path):
    if body is None:
        duckdb.sql("SELECT 1 AS id, 'Ola' AS name").write_parquet(str(tmp_path / "x.parquet"))
        body = (tmp_path / "x.parquet").read_bytes()
    web_service(Reply(body))
    run(db, "rest_api", {**REST, "response_format": fmt}, ["items"])
    assert rows(db, "landing.items") == [(1, "Ola")]


def _busy(after):
    return HTTPError("https://a.b", 429, "Too Many Requests", {"Retry-After": after}, None)


def test_a_service_that_asks_to_wait(db, web_service, no_waiting):
    web_service(_busy("7"), _busy("Wed, 21 Oct 2015 07:28:00 GMT"), _busy("soon"), Reply([{"id": 1}]))
    run(db, "rest_api", REST, ["items"])
    assert no_waiting == [7, 0, 4]
    assert rows(db, "landing.items") == [(1,)]


@pytest.mark.parametrize("name, config, table, reply", [
    ("stripe", {"api_key": "${T}", "resources": "charges"}, "stripe_charges", {"data": [{"id": "c1"}], "has_more": False}),
    ("hubspot", {"api_key": "${T}", "objects": "contacts"}, "hubspot_contacts",
     {"results": [{"id": "c1", "properties": {"email": "a@b.no"}}]}),
    ("shopify", {"store": "s", "access_token": "${T}", "resources": "orders"}, "shopify_orders", {"orders": [{"id": "c1"}]}),
])
def test_the_named_services(name, config, table, reply, db, web_service):
    web_service(_busy("3"), Reply(reply))
    run(db, name, config, [r.name for r in get_connector(name).discover(config)])
    assert rows(db, f"landing.{table}", "id") == [("c1",)]


def test_google_sheets(db, web_service):
    web_service(Reply(b"navn,sum\nOla,3\n"))
    config = {"spreadsheet_id": "1B", "sheet_name": "Kjøp 2026"}
    run(db, "google_sheets", config, [r.name for r in get_connector("google_sheets").discover(config)])
    assert rows(db, "landing.kjop_2026") == [("Ola", 3)]


def test_files(db, web_service, tmp_path):
    import gzip

    csv = get_connector("csv")
    (tmp_path / "2024 kjøp.csv").write_text("a;b\n1;2\n", encoding="utf-8")
    config = {"path": str(tmp_path / "2024 kjøp.csv")}
    run(db, "csv", config, [r.name for r in csv.discover(config)])
    assert rows(db, "landing._2024_kjop") == [(1, 2)]

    duckdb.sql("SELECT 5 AS n").write_parquet(str(tmp_path / "x.parquet"))
    config = {"path": "https://a.b/Our%20sales.parquet?sig=a.csv"}
    web_service(Reply((tmp_path / "x.parquet").read_bytes()))
    run(db, "csv", config, [r.name for r in csv.discover(config)])
    assert rows(db, "landing.our_sales") == [(5,)]

    web_service(Reply(gzip.compress(b"n\n6\n")))
    run(db, "csv", {"path": "https://a.b/z.csv.gz"}, ["z"])
    assert rows(db, "landing.z") == [(6,)]
    assert "Spreadsheet" in csv.test_connection({"path": "budget.xlsx"})["error"]


@pytest.mark.parametrize("path, read, table", [
    ("s3://b/data/", "s3://b/data/*.csv*", "data"),
    ("s3://b", "s3://b/*.csv*", "b"),
    ("s3://b/2024-sales.csv", "s3://b/2024-sales.csv", "_2024_sales"),
    ("gs://b/data/*.parquet", "gs://b/data/*.parquet", "data"),
])
def test_a_bucket_is_read_file_by_file_or_whole(path, read, table):
    s3 = get_connector("s3_gcs")
    config = {"path": path, "aws_access_key_id": "${K}", "aws_secret_access_key": "${S}"}
    script = s3.generate_script(config, [table], "landing")
    assert f'bucket_path = "{read}"' in script and "SET s3_access_key_id" in script
    assert [r.name for r in s3.discover(config)] == [table]


# --- Set-up and writing the script again ------------------------------------


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "project.yml").write_text("name: p\ndatabase:\n  path: w.duckdb\n", encoding="utf-8")
    return root


@pytest.fixture
def shop(monkeypatch):
    postgres = get_connector("postgres")
    found = {"tables": ["Orders", "Order Lines"]}

    def discover(config):
        found["config"] = config
        if isinstance(found["tables"], Exception):
            raise found["tables"]
        return [framework.DiscoveredResource(name=t) for t in found["tables"]]

    monkeypatch.setattr(type(postgres), "test_connection", lambda self, config: {"success": True})
    monkeypatch.setattr(type(postgres), "discover", lambda self, config: discover(config))
    return found


FORM = {"host": "h", "port": "", "database": "d", "user": "u", "password": "hush-hush", "schema": "", "cdc_column": None}


def test_a_field_left_blank_has_its_default(project, shop):
    assert framework.setup_connector(project, "postgres", "shop", dict(FORM))["status"] == "success"
    script = (project / "ingest" / "connector_shop.py").read_text(encoding="utf-8")
    assert 'port=5432' in script and '."public".' in script and '"Order Lines"' in script
    assert "schema:" not in (project / "project.yml").read_text(encoding="utf-8")


def test_regenerate_keeps_the_choices_and_the_name_of_the_secret(project, shop):
    done = framework.setup_connector(project, "postgres", "shop", dict(FORM), tables=["Order Lines"], target_schema="raw")
    assert done["status"] == "success"
    path = project / "ingest" / "connector_shop.py"
    before = path.read_text(encoding="utf-8")
    assert framework.regenerate_connector(project, "shop")["status"] == "success"
    assert path.read_text(encoding="utf-8") == before
    assert '"SHOP_PASSWORD"' in before and '"raw"' in before

    path.unlink()
    shop["tables"] = RuntimeError("password=hush-hush refused")
    failed = framework.regenerate_connector(project, "shop")
    assert failed["status"] == "error" and "hush" not in failed["error"] and not path.exists()
    assert shop["config"]["password"] == "hush-hush"


def test_a_script_from_an_older_version_keeps_its_tables(project, shop):
    framework.setup_connector(project, "postgres", "shop", dict(FORM))
    path = project / "ingest" / "connector_shop.py"
    path.write_text('tables = ["orders", "kunder"]\ndb.execute("CREATE SCHEMA IF NOT EXISTS raw")\n', encoding="utf-8")
    assert framework.regenerate_connector(project, "shop")["tables"] == ["orders", "kunder"]
    assert '"raw"' in path.read_text(encoding="utf-8")


@pytest.mark.parametrize("name, config, tables", [
    ("stripe", {"api_key": "${T}"}, ["stripe_charges", "stripe_customers"]),
    ("hubspot", {"api_key": "${T}"}, ["hubspot_deals"]),
    ("shopify", {"store": "s", "access_token": "${T}"}, ["shopify_orders"]),
    ("rest_api", {"url": "https://a.b/c"}, ["items"]),
    ("rest_api", {"url": "https://a.b/c", "response_format": "csv"}, ["items"]),
    ("google_sheets", {"spreadsheet_id": "1B"}, ["ark"]),
    ("csv", {"path": "/d/a.csv"}, ["a"]),
    ("s3_gcs", {"path": "s3://b/a.csv"}, ["a"]),
    ("webhook", {"table_name": "events"}, ["events"]),
    *((name, config, ["orders", "kunder"]) for name, config in DATABASES.items()),
])
def test_what_a_script_loads_can_be_read_from_it(name, config, tables, tmp_path):
    path = tmp_path / "connector_x.py"
    path.write_text(get_connector(name).generate_script(config, tables, "raw"), encoding="utf-8")
    assert framework._loaded_by(path) == (tables, "raw")


def test_a_sync_says_how_much_came(tmp_path):
    from havn.engine.connector import setup_connector, sync_connector

    (tmp_path / "project.yml").write_text("name: x\ndatabase:\n  path: warehouse.duckdb\n", encoding="utf-8")
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "staff.csv").write_text("name,hours\nOla,7\nKari,8\n", encoding="utf-8")
    made = setup_connector(project_dir=tmp_path, connector_type="csv", connection_name="staff",
                           config={"path": str(tmp_path / "data" / "staff.csv"), "table_name": "staff"}, tables=None)
    assert made["status"] == "success", made
    assert sync_connector(tmp_path, "staff")["tables"] == [{"table": "landing.staff", "rows": 2, "columns": 2, "rejected": 0}]


def _yml(project):
    from havn.config import read_raw_project

    return read_raw_project(project / "project.yml")


def test_a_connection_is_edited_in_place(project, shop, monkeypatch):
    framework.setup_connector(project, "postgres", "shop", dict(FORM), tables=["orders"], target_schema="raw", schedule="0 6 * * *")
    path = project / "ingest" / "connector_shop.py"
    before = path.read_text(encoding="utf-8")
    assert framework.regenerate_connector(project, "shop", dry_run=True)["change"] is None

    def answers(self, config):
        shop["config"] = config
        return {"success": True}

    monkeypatch.setattr(type(framework.get_connector("postgres")), "test_connection", answers)
    # The time alone touches neither the script nor the source.
    shop.pop("config", None)
    assert framework.edit_connector(project, "shop", schedule="0 7 * * *")["status"] == "success"
    assert _yml(project)["streams"]["sync-shop"]["schedule"] == "0 7 * * *"
    assert path.read_text(encoding="utf-8") == before and "config" not in shop
    assert "valid cron" in framework.edit_connector(project, "shop", schedule="at noon")["error"]
    listed = framework.list_configured_connectors(project)[0]
    assert (listed["stream"], listed["schedule"]) == ("sync-shop", "0 7 * * *")
    assert framework.edit_connector(project, "shop", schedule="")["status"] == "success"
    assert _yml(project)["streams"]["sync-shop"]["schedule"] is None

    # A setting is tried with the password that is kept, and the tables and the schema stay.
    assert framework.edit_connector(project, "shop", {"host": "other.example.com"})["status"] == "success"
    assert shop["config"]["host"] == "other.example.com" and shop["config"]["password"] == FORM["password"]
    after = path.read_text(encoding="utf-8")
    assert "other.example.com" in after and '"raw"' in after and '"orders"' in after
    assert _yml(project)["connections"]["shop"]["password"] == "${SHOP_PASSWORD}"
    assert FORM["password"] not in after

    # A new password goes to .env and nowhere else.
    assert framework.edit_connector(project, "shop", {"password": "brand-new-one"})["status"] == "success"
    assert "brand-new-one" in (project / ".env").read_text()
    assert "brand-new-one" not in path.read_text(encoding="utf-8") + (project / "project.yml").read_text()
    assert "no setting named" in framework.edit_connector(project, "shop", {"typo": 1})["error"]


def test_a_new_name_for_the_table_is_followed_by_the_stream(project):
    (project / "data").mkdir()
    (project / "data" / "people.csv").write_text("id,name\n1,Kari\n", encoding="utf-8")
    assert framework.setup_connector(project, "csv", "people", {"path": "data/people.csv", "table_name": "people"})["status"] == "success"
    assert framework.setup_connector(project, "csv", "other", {"path": "data/people.csv", "table_name": "other"})["status"] == "success"
    assert "already" in framework.edit_connector(project, "people", {"table_name": "other"})["error"]
    assert framework.edit_connector(project, "people", {"table_name": "staff"})["status"] == "success"
    assert '"staff"' in (project / "ingest" / "connector_people.py").read_text(encoding="utf-8")
    assert _yml(project)["streams"]["sync-people"]["steps"][1] == {"transform": ["source:landing.staff+"]}
    assert framework.edit_connector(project, "people", {"path": "data/gone.csv"})["status"] == "error"


def test_an_edit_that_does_not_work_saves_nothing(project, shop, monkeypatch):
    framework.setup_connector(project, "postgres", "shop", dict(FORM), tables=["orders"])
    files = [project / "ingest" / "connector_shop.py", project / "project.yml", project / ".env"]
    before = [f.read_text(encoding="utf-8") for f in files]
    monkeypatch.setattr(type(framework.get_connector("postgres")), "test_connection",
                        lambda self, config: {"success": False, "error": f"no answer, password={config['password']}"})
    failed = framework.edit_connector(project, "shop", {"host": "gone", "password": "hush-hush-2"}, "0 5 * * *")
    assert failed["status"] == "error" and "hush" not in failed["error"]
    assert [f.read_text(encoding="utf-8") for f in files] == before


def test_a_script_with_edits_is_not_written_over_without_a_yes(project, shop):
    framework.setup_connector(project, "postgres", "shop", dict(FORM), tables=["orders"], schedule="0 6 * * *")
    path = project / "ingest" / "connector_shop.py"
    path.write_text(path.read_text(encoding="utf-8") + "\n# mine\n", encoding="utf-8")
    mine, config = path.read_text(encoding="utf-8"), (project / "project.yml").read_text()

    asked = framework.edit_connector(project, "shop", {"host": "other"}, "0 7 * * *")
    assert asked["status"] == "edited" and "-# mine" in asked["change"]["patch"]
    assert path.read_text(encoding="utf-8") == mine and (project / "project.yml").read_text() == config
    again = framework.regenerate_connector(project, "shop", dry_run=True)
    assert "-# mine" in again["change"]["patch"] and path.read_text(encoding="utf-8") == mine

    # The time can always be changed, the script is not part of it.
    assert framework.edit_connector(project, "shop", schedule="0 7 * * *")["status"] == "success"
    assert path.read_text(encoding="utf-8") == mine
    assert framework.edit_connector(project, "shop", {"host": "other"}, overwrite=True)["status"] == "success"
    assert "# mine" not in path.read_text(encoding="utf-8")


def test_the_command_line_shows_what_is_lost(project, shop):
    from typer.testing import CliRunner

    from havn.cli import app

    framework.setup_connector(project, "postgres", "shop", dict(FORM), tables=["orders"])
    path = project / "ingest" / "connector_shop.py"
    path.write_text(path.read_text(encoding="utf-8") + "\n# [mine]\n", encoding="utf-8")
    done = CliRunner().invoke(app, ["connectors", "regenerate", "shop", "--project", str(project)])
    assert done.exit_code == 0, done.output
    assert "-# [mine]" in done.output and "# [mine]" not in path.read_text(encoding="utf-8")
