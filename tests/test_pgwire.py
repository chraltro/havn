"""The PostgreSQL endpoint: what it answers on the wire, and that governance holds through it."""

from __future__ import annotations

import contextlib
import datetime as dt
import decimal
import json
import socket
import ssl
import struct
import threading
import time
import uuid
from pathlib import Path

import duckdb
import pytest

from havn.engine import auth
from havn.engine.database import ensure_meta_table
from havn.engine.masking import create_policy
from havn.engine.row_policies import create_row_policy
from havn.server.pgwire import catalog as cat
from havn.server.pgwire import pgtypes
from havn.server.pgwire.server import PgServer, PgSettings, SettingsError
from havn.server.pgwire.session import Backend
from havn.server.pgwire.statements import (
    PgError,
    SessionInfo,
    count_parameters,
    plan_statement,
    split_statements,
)
from tests.pgwire_client import Closed, PgClient, ServerError

VIEWER = ("ola", "viewer-password-1")
ADMIN = ("kari", "admin-password-1")
CORPUS = [json.loads(line) for line in
          (Path(__file__).parent / "fixtures" / "pgwire_corpus.jsonl").read_text(encoding="utf-8").splitlines()]


def build_warehouse(path: Path) -> None:
    conn = duckdb.connect(str(path))
    ensure_meta_table(conn)
    conn.execute("CREATE SCHEMA landing; CREATE SCHEMA gold; CREATE SCHEMA bronze")
    conn.execute(
        "CREATE TABLE landing.tripletex_customer "
        "(id BIGINT, name VARCHAR, email VARCHAR, phone_number VARCHAR, region VARCHAR)")
    conn.executemany("INSERT INTO landing.tripletex_customer VALUES (?, ?, ?, ?, ?)", [
        (1, "Sande Marine AS", "post@sande.example", "900 00 001", "north"),
        (2, "Hagen Bygg AS", "faktura@hagen.example", "900 00 002", "south"),
        (3, "Tangen Eiendom AS", None, "900 00 003", "north"),
        (4, "Kvam Transport AS", "kvam@kvam.example", None, "west"),
    ])
    conn.execute(
        "CREATE TABLE landing.tripletex_invoice (id BIGINT, invoice_number INTEGER, customer_id BIGINT, "
        "invoice_date DATE, invoice_due_date DATE, is_credit_note BOOLEAN, is_historical BOOLEAN, "
        "currency VARCHAR, amount DECIMAL(18,2), amount_currency DECIMAL(18,2), "
        "amount_excluding_vat DECIMAL(18,2), amount_currency_outstanding DECIMAL(18,2))")
    conn.execute(
        "INSERT INTO landing.tripletex_invoice "
        "SELECT i, 10000 + i, 1 + i % 4, DATE '2024-12-01' + CAST(i * 9 AS INTEGER), "
        "DATE '2024-12-15' + CAST(i * 9 AS INTEGER), i % 11 = 0, false, 'NOK', "
        "CAST(i * 1250.25 AS DECIMAL(18,2)), CAST(i * 1250.25 AS DECIMAL(18,2)), "
        "CAST(i * 1000.20 AS DECIMAL(18,2)), CAST(CASE WHEN i % 3 = 0 THEN i * 100 ELSE 0 END AS DECIMAL(18,2)) "
        "FROM range(1, 61) t(i)")
    conn.execute(
        "CREATE TABLE landing.tripletex_ledger_posting AS "
        "SELECT i AS id, 'Posting ' || i AS description, CAST(i * 10 AS DECIMAL(18,2)) AS amount "
        "FROM range(1, 501) t(i)")
    conn.execute(
        "CREATE TABLE gold.outstanding_by_customer AS "
        "SELECT c.name AS customer, sum(i.amount_currency_outstanding) AS outstanding "
        "FROM landing.tripletex_invoice i JOIN landing.tripletex_customer c ON c.id = i.customer_id GROUP BY 1")
    conn.execute("COMMENT ON TABLE gold.outstanding_by_customer IS 'What each customer owes'")
    conn.execute(
        "CREATE VIEW bronze.acc_customer AS "
        "SELECT id AS customer_id, name AS customer_name, email FROM landing.tripletex_customer")
    conn.execute(
        "CREATE TABLE landing.every_type AS SELECT "
        "CAST(1 AS TINYINT) AS tiny, CAST(-2 AS SMALLINT) AS small, CAST(3 AS INTEGER) AS medium, "
        "CAST(4000000000 AS BIGINT) AS big, CAST(170141183460469231731687303715884105727 AS HUGEINT) AS huge, "
        "CAST(1.5 AS REAL) AS single, CAST(2.25 AS DOUBLE) AS dbl, CAST(-12345.678 AS DECIMAL(18,3)) AS money, "
        "true AS flag, 'blåbær' AS words, DATE '2024-02-29' AS day, TIMESTAMP '2024-02-29 12:34:56.789' AS moment, "
        "TIMESTAMPTZ '2024-02-29 12:34:56+01' AS zoned, TIME '12:34:56' AS clock, "
        "INTERVAL '1 day 2 hours' AS span, CAST('550e8400-e29b-41d4-a716-446655440000' AS UUID) AS ident, "
        "'\\x01\\xFF'::BLOB AS raw, [1, 2, 3] AS numbers, {'a': 1, 'b': 'x'} AS pair, CAST(NULL AS INTEGER) AS nothing")
    previous = auth.PBKDF2_ITERATIONS
    auth.PBKDF2_ITERATIONS = 1_000
    try:
        auth.create_user(conn, ADMIN[0], ADMIN[1], "admin")
        auth.create_user(conn, VIEWER[0], VIEWER[1], "viewer")
        auth.create_user(conn, "per", "editor-password-1", "editor")
    finally:
        auth.PBKDF2_ITERATIONS = previous
    for column in ("email", "phone_number"):
        create_policy(conn, schema_name="landing", table_name="tripletex_customer", column_name=column,
                      method="redact")
    create_row_policy(conn, schema_name="landing", table_name="tripletex_ledger_posting",
                      filter_sql="amount <= 1000", applies_to_roles=["viewer"])
    conn.close()


class FileBackend(Backend):
    """The endpoint's backend over one DuckDB file, without the rest of the server."""

    project_dir = None

    def __init__(self, path: Path, *, auth_enabled: bool = True):
        self.auth_enabled = auth_enabled
        self.conn = duckdb.connect(str(path))
        self._catalogs = cat.CatalogCache()
        self.audited: list[tuple] = []
        self.logins: list[tuple] = []

    def login(self, username, password, client, *, shared_address=False):
        self.logins.append((username, client, shared_address))
        with self.cursor() as cur:
            return auth.verify_login(cur, username, password)

    @contextlib.contextmanager
    def cursor(self):
        cur = self.conn.cursor()
        try:
            yield cur
        finally:
            cur.close()

    def catalog(self, database, identity=None):
        def build():
            with self.cursor() as cur:
                return cat.Catalog(cat.load_relations(cur), database=database, username="havn")
        return self._catalogs.get((database,), build)

    def audit(self, user, action, resource, detail, client):
        self.audited.append((user, action, resource))


@pytest.fixture(scope="module")
def warehouse(tmp_path_factory) -> Path:
    path = tmp_path_factory.mktemp("pgwire") / "warehouse.duckdb"
    build_warehouse(path)
    return path


@pytest.fixture(scope="module")
def backend(warehouse):
    backend = FileBackend(warehouse)
    yield backend
    backend.conn.close()


@pytest.fixture(scope="module")
def server(backend):
    server = PgServer(PgSettings(port=0), backend)
    server.start()
    yield server
    server.stop()


@pytest.fixture
def viewer(server):
    with PgClient(server.port, *VIEWER) as client:
        yield client


@pytest.fixture
def admin(server):
    with PgClient(server.port, *ADMIN) as client:
        yield client


def started(backend, **settings) -> PgServer:
    server = PgServer(PgSettings(port=0, **settings), backend)
    server.start()
    return server


# ---------------------------------------------------------------------------
# Signing in
# ---------------------------------------------------------------------------

def test_startup_tells_the_client_what_a_postgresql_server_would(viewer):
    assert viewer.parameters["server_version"] == "15.0"
    assert viewer.parameters["client_encoding"] == "UTF8"
    assert viewer.parameters["integer_datetimes"] == "on"
    assert viewer.parameters["standard_conforming_strings"] == "on"
    assert viewer.status == "I"
    assert viewer.pid > 0


@pytest.mark.parametrize("user, password", [("ola", "wrong"), ("nobody", "viewer-password-1"), ("ola", "")])
def test_a_wrong_password_and_an_unknown_user_get_the_same_refusal(server, user, password):
    with pytest.raises(ServerError) as refused:
        PgClient(server.port, user, password)
    assert refused.value.sqlstate == "28P01"
    assert refused.value.severity == "FATAL"
    assert refused.value.message == f'password authentication failed for user "{user}"'


def test_no_user_name_is_refused(server):
    with pytest.raises(ServerError) as refused:
        PgClient(server.port, "", "x")
    assert refused.value.sqlstate == "28000"


def test_an_old_protocol_version_is_refused(server):
    with pytest.raises(ServerError) as refused:
        PgClient(server.port, *VIEWER, protocol=2 << 16)
    assert refused.value.sqlstate == "0A000"


def test_a_newer_minor_protocol_version_is_negotiated_down(server):
    with PgClient(server.port, *VIEWER, protocol=196610, options={"_pq_.test": "1"}) as client:
        assert client.negotiated == 196608
        assert client.rows("select 1") == [["1"]]


def test_a_startup_packet_that_is_too_long_ends_the_connection(server):
    with socket.create_connection(("127.0.0.1", server.port), timeout=5) as raw:
        raw.sendall(struct.pack(">i", 50_000_000))
        assert raw.recv(10) == b""


def test_sign_in_is_off_means_the_local_admin_and_only_on_this_machine(warehouse):
    backend = FileBackend(warehouse, auth_enabled=False)
    try:
        with pytest.raises(SettingsError):
            PgServer(PgSettings(port=0, host="0.0.0.0"), backend)
        server = started(backend)
        try:
            with PgClient(server.port, "anyone", None) as client:
                assert client.rows("select email from landing.tripletex_customer where id = 1") == [
                    ["post@sande.example"]]
            assert backend.logins == []
        finally:
            server.stop()
    finally:
        backend.conn.close()


def test_the_connections_of_one_user_are_capped(backend):
    server = started(backend, max_per_user=2)
    try:
        with PgClient(server.port, *VIEWER), PgClient(server.port, *VIEWER):
            with pytest.raises(ServerError) as refused:
                PgClient(server.port, *VIEWER)
            assert refused.value.sqlstate == "53300"
            with PgClient(server.port, *ADMIN) as other:
                assert other.rows("select 1") == [["1"]]
    finally:
        server.stop()


def test_connections_that_never_sign_in_are_capped_per_address(backend):
    server = started(backend, max_unsigned_per_address=2)
    idle = [socket.create_connection(("127.0.0.1", server.port), timeout=5) for _ in range(2)]
    try:
        time.sleep(0.2)
        with pytest.raises((Closed, ConnectionError)):
            PgClient(server.port, *VIEWER)
        for sock in idle:
            sock.close()
        deadline = time.time() + 5
        while True:
            try:
                with PgClient(server.port, *VIEWER) as client:
                    assert client.rows("select 1") == [["1"]]
                break
            except (Closed, ConnectionError):
                assert time.time() < deadline
                time.sleep(0.1)
    finally:
        for sock in idle:
            sock.close()
        server.stop()


# ---------------------------------------------------------------------------
# Encryption and proxies
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def certificate(tmp_path_factory):
    x509 = pytest.importorskip("cryptography.x509")
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    folder = tmp_path_factory.mktemp("tls")
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
    now = dt.datetime.now(dt.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - dt.timedelta(days=1))
            .not_valid_after(now + dt.timedelta(days=2))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost")]), critical=False)
            .sign(key, hashes.SHA256()))
    (folder / "tls.crt").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    (folder / "tls.key").write_bytes(key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    return folder / "tls.crt", folder / "tls.key"


def test_a_connection_is_encrypted_when_the_client_asks(backend, certificate):
    cert, key = certificate
    server = started(backend, cert=cert, key=key)
    try:
        context = ssl.create_default_context(cafile=str(cert))
        with PgClient(server.port, *VIEWER, ssl_context=context) as client:
            assert client.sock.version() in ("TLSv1.2", "TLSv1.3")
            assert client.rows("select email from landing.tripletex_customer where id = 1") == [["***"]]
        assert server.encrypted
    finally:
        server.stop()


def test_another_machine_must_encrypt(backend, certificate):
    cert, key = certificate
    server = started(backend, cert=cert, key=key)
    server._plain_allowed = lambda client: False   # as if the client were not on this machine
    try:
        with pytest.raises(ServerError) as refused:
            PgClient(server.port, *VIEWER)
        assert refused.value.sqlstate == "28000"
        assert "encrypted" in refused.value.message
        context = ssl.create_default_context(cafile=str(cert))
        with PgClient(server.port, *VIEWER, ssl_context=context) as client:
            assert client.rows("select 1") == [["1"]]
    finally:
        server.stop()


def test_without_a_certificate_only_this_machine_gets_in(backend):
    server = started(backend)
    assert not server.encrypted
    assert server._plain_allowed("127.0.0.1") and server._plain_allowed("::1")
    assert not server._plain_allowed("10.1.2.3")
    server.stop()
    open_server = started(backend, tls="off")
    assert open_server._plain_allowed("10.1.2.3")
    open_server.stop()


def test_a_certificate_and_its_key_come_together(backend, tmp_path):
    with pytest.raises(SettingsError):
        PgServer(PgSettings(port=0, cert=tmp_path / "only.crt"), backend)
    with pytest.raises(SettingsError):
        PgServer(PgSettings(port=0, tls="sometimes"), backend)


def test_behind_a_proxy_only_the_proxy_may_skip_encryption(backend):
    server = PgServer(PgSettings(port=0, tls="proxy", trusted_proxies=["172.18.0.0/16"]), backend)
    assert server._plain_allowed("172.18.0.4")
    assert server._plain_allowed("127.0.0.1")
    assert not server._plain_allowed("203.0.113.9")


@pytest.mark.parametrize("header, named", [
    (b"PROXY TCP4 203.0.113.9 10.0.0.1 5555 5432\r\n", "203.0.113.9"),
    (b"\r\n\r\n\x00\r\nQUIT\n" + bytes([0x21, 0x11]) + struct.pack(">H", 12)
     + socket.inet_aton("203.0.113.9") + socket.inet_aton("10.0.0.1") + struct.pack(">HH", 5555, 5432),
     "203.0.113.9"),
    (b"", None),
])
def test_a_proxy_can_say_who_is_behind_it(backend, header, named):
    server = started(backend, tls="proxy", proxy_protocol=True)
    try:
        backend.logins.clear()
        with PgClient(server.port, *VIEWER, prelude=header) as client:
            assert client.rows("select 1") == [["1"]]
        user, address, shared = backend.logins[-1]
        assert user == "ola"
        assert (address, shared) == ((named, False) if named else ("127.0.0.1", True))
    finally:
        server.stop()


def test_a_proxy_header_counts_only_behind_a_proxy(server):
    with pytest.raises((Closed, ConnectionError, ServerError, OSError)):
        PgClient(server.port, *VIEWER, prelude=b"PROXY TCP4 203.0.113.9 10.0.0.1 5555 5432\r\n")


def test_a_client_cannot_name_its_own_address_where_the_proxy_sends_no_header(backend):
    """A proxy that sends no PROXY header passes the client's first bytes on as they are."""
    server = started(backend, tls="proxy")
    try:
        backend.logins.clear()
        with pytest.raises((Closed, ConnectionError, ServerError, OSError)):
            PgClient(server.port, *VIEWER, prelude=b"PROXY TCP4 203.0.113.9 10.0.0.1 5555 5432\r\n")
        assert backend.logins == []
        with PgClient(server.port, *VIEWER) as client:
            assert client.rows("select 1") == [["1"]]
        assert backend.logins[-1][1:] == ("127.0.0.1", True)
    finally:
        server.stop()


# ---------------------------------------------------------------------------
# Governance
# ---------------------------------------------------------------------------

def test_a_viewer_gets_masked_values_and_an_admin_the_real_ones(viewer, admin):
    sql = "select id, name, email, phone_number from landing.tripletex_customer order by id"
    assert viewer.rows(sql)[:3] == [
        ["1", "Sande Marine AS", "***", "***"],
        ["2", "Hagen Bygg AS", "***", "***"],
        ["3", "Tangen Eiendom AS", None, "***"],
    ]
    assert admin.rows(sql)[0] == ["1", "Sande Marine AS", "post@sande.example", "900 00 001"]


@pytest.mark.parametrize("sql", [
    "select * from landing.tripletex_customer",
    'select "$Table"."email" as "email" from "landing"."tripletex_customer" "$Table" limit 4096',
    'select "_"."email" from (select "email", "id" from "landing"."tripletex_customer") "_" limit 1000001',
    "select max(email), min(email) from landing.tripletex_customer",
    "select email from bronze.acc_customer",
    "with c as (select * from landing.tripletex_customer) select email from c",
    "select c.email from landing.tripletex_invoice i join landing.tripletex_customer c on c.id = i.customer_id",
])
def test_no_shape_of_query_gets_a_masked_value_out(viewer, sql):
    for row in viewer.rows(sql):
        assert not any(cell and "example" in cell for cell in row), row


@pytest.mark.parametrize("sql", [
    "select count(*) from landing.tripletex_customer where email like '%sande%'",
    "select id from landing.tripletex_customer order by email",
    "select id, row_number() over (order by email) from landing.tripletex_customer",
    "select id from landing.tripletex_customer where id in "
    "(select id from landing.tripletex_customer where email like 'post%')",
    "select a.id from landing.tripletex_customer a join (select 'post@sande.example' as e) b on a.email = b.e",
    "select max(id) filter (where email like 'post%') from landing.tripletex_customer",
    "select id from landing.tripletex_customer group by id, email having email like 'post%'",
    "select id from landing.tripletex_customer where phone_number = '900 00 001'",
])
def test_working_out_a_masked_value_is_refused(viewer, sql):
    with pytest.raises(ServerError) as refused:
        viewer.query(sql)
    assert refused.value.sqlstate == "42501"
    assert viewer.rows("select 1") == [["1"]]


def test_an_expression_over_a_masked_column_sees_the_mask(viewer):
    assert viewer.rows(
        "select email = 'post@sande.example', length(email), upper(email), "
        "case when email like 'post%' then 1 else 0 end from landing.tripletex_customer where id = 1") == [
        ["f", "3", "***", "0"]]
    assert viewer.rows("select string_agg(email, ',') from landing.tripletex_customer") == [["***,***,***"]]
    for guess in ("join (select 'post@sande.example' as email) b using (email)",
                  "natural join (select 'post@sande.example' as email) b",
                  "semi join (select 'post@sande.example' as email) b using (email)"):
        assert viewer.rows(f"select a.id from landing.tripletex_customer a {guess}") == []
    assert viewer.rows("select count(*) from landing.tripletex_customer group by email like 'post%' order by 1") == [
        ["1"], ["3"]]


def test_a_masked_value_cannot_be_worked_out_through_a_bound_parameter(viewer):
    with pytest.raises(ServerError) as refused:
        viewer.prepared("select id from landing.tripletex_customer where email = $1", [b"post@sande.example"])
    assert refused.value.sqlstate == "42501"


def test_a_row_policy_hides_rows(viewer, admin):
    sql = "select count(*), max(amount) from landing.tripletex_ledger_posting"
    assert viewer.rows(sql) == [["100", "1000.00"]]
    assert admin.rows(sql) == [["500", "5000.00"]]


def test_the_metadata_tables_are_not_for_a_viewer(viewer):
    with pytest.raises(ServerError) as refused:
        viewer.query("select * from _havn.users")
    assert refused.value.sqlstate == "42501"
    listed = viewer.rows("select nspname from pg_catalog.pg_namespace") + viewer.rows(
        "select distinct table_schema from information_schema.tables")
    assert not any(row[0].startswith("_havn") for row in listed)


@pytest.mark.parametrize("sql, state", [
    ("insert into landing.tripletex_customer values (9, 'x', 'y', 'z', 'n')", "25006"),
    ("update landing.tripletex_customer set name = 'x'", "25006"),
    ("delete from landing.tripletex_customer", "25006"),
    ("drop table landing.tripletex_customer", "25006"),
    ("create table landing.mine (a int)", "25006"),
    ("create temporary table mine (a int)", "25006"),
    ('CREATE LOCAL TEMPORARY TABLE "#Tableau_2_Connect" ("COL" INTEGER) ON COMMIT PRESERVE ROWS', "25006"),
    ('SELECT * INTO TEMPORARY TABLE "#Tableau_1_Connect" FROM (SELECT 1 AS COL) AS CHECKTEMP LIMIT 1', "25006"),
    ("with gone as (delete from landing.tripletex_customer returning *) select * from gone", "25006"),
    ("copy landing.tripletex_customer to '/tmp/out.csv'", "25006"),
    ("attach '/tmp/other.duckdb' as other", "25006"),
    ("install httpfs", "25006"),
    ("pragma database_list", "25006"),
    ("call pragma_version()", "25006"),
    ("declare c cursor for select 1", "0A000"),
    ("select * from pg_catalog.pg_class c join landing.tripletex_customer t on true", "0A000"),
])
def test_nothing_can_be_changed(admin, sql, state):
    with pytest.raises(ServerError) as refused:
        admin.query(sql)
    assert refused.value.sqlstate == state
    assert admin.rows("select count(*) from landing.tripletex_customer") == [["4"]]


@pytest.mark.parametrize("sql", [
    "select * from read_csv('/etc/passwd')",
    "select * from read_text('/etc/hostname')",
    "select * from glob('/etc/*')",
    "select * from landing.tripletex_customer, read_csv('/etc/passwd')",
])
def test_files_on_the_server_cannot_be_read(admin, viewer, sql):
    for client in (admin, viewer):
        with pytest.raises(ServerError):
            client.query(sql)


def test_data_queries_are_audited_and_catalog_questions_are_not(backend, viewer):
    backend.audited.clear()
    viewer.query("select count(*) from landing.tripletex_invoice")
    viewer.query("select count(*) from pg_catalog.pg_class")
    viewer.query("set application_name = 'x'")
    assert backend.audited == [("ola", "query", "select count(*) from landing.tripletex_invoice")]


# ---------------------------------------------------------------------------
# The simple query flow
# ---------------------------------------------------------------------------

def test_several_statements_in_one_message_each_get_their_answer(viewer):
    first, second = viewer.query("select 1 as a; select 'x' as b, 2 as c")
    assert (first.columns, first.text, first.tag) == (["a"], [["1"]], "SELECT 1")
    assert (second.columns, second.text) == (["b", "c"], [["x", "2"]])


def test_an_error_stops_the_statements_after_it(viewer):
    viewer.send(b"Q", b"select 1; select * from landing.nope; select 3\x00")
    results, errors, _ = viewer.collect()
    assert [r.text for r in results] == [[["1"]]]
    assert errors[0].sqlstate == "42P01"


def test_an_empty_query_gets_the_empty_answer(viewer):
    assert viewer.query("")[0].empty
    assert viewer.query("  -- nothing here\n ; ")[0].empty


def test_a_semicolon_inside_a_string_or_a_comment_does_not_split(viewer):
    assert viewer.rows("select ';' as a -- ; select 2\n") == [[";"]]
    assert viewer.rows("select $$a;b$$ /* ; */") == [["a;b"]]


def test_set_and_show(viewer):
    assert viewer.query("SET extra_float_digits = 3")[0].tag == "SET"
    viewer.query("set application_name to 'Tableau'")
    assert viewer.parameters["application_name"] == "Tableau"
    assert viewer.rows('show "lc_collate"') == [["en_US.UTF-8"]]
    assert viewer.rows("show transaction isolation level") == [["read committed"]]
    assert viewer.rows("show server_version") == [["15.0"]]
    assert viewer.rows("select current_setting('application_name')") == [["Tableau"]]
    with pytest.raises(ServerError) as unknown:
        viewer.query("show no_such_setting")
    assert unknown.value.sqlstate == "42704"
    with pytest.raises(ServerError) as encoding:
        viewer.query("set client_encoding to 'LATIN1'")
    assert encoding.value.sqlstate == "22023"


def test_what_a_driver_sends_to_reset_a_connection_is_accepted(viewer):
    for sql, tag in [("DISCARD ALL", "DISCARD ALL"), ("RESET ALL", "RESET"), ("CLOSE ALL", "CLOSE CURSOR"),
                     ("UNLISTEN *", "UNLISTEN"), ("SET SESSION AUTHORIZATION DEFAULT", "SET"),
                     ("DISCARD TEMP", "DISCARD TEMP"), ("SET TRANSACTION ISOLATION LEVEL READ COMMITTED", "SET"),
                     ("SET NAMES 'UTF8'", "SET"), ("SET TIME ZONE 'UTC'", "SET")]:
        assert viewer.query(sql)[0].tag == tag
    assert viewer.rows("select pg_advisory_unlock_all()") == [[None]]


def test_a_transaction_block_is_kept_track_of(viewer):
    assert viewer.query("BEGIN")[0].tag == "BEGIN"
    assert viewer.status == "T"
    assert viewer.rows("select 1") == [["1"]]
    with pytest.raises(ServerError):
        viewer.query("select * from landing.nope")
    assert viewer.status == "E"
    with pytest.raises(ServerError) as aborted:
        viewer.query("select 1")
    assert aborted.value.sqlstate == "25P02"
    assert viewer.query("COMMIT")[0].tag == "ROLLBACK"
    assert viewer.status == "I"
    assert viewer.rows("select 1") == [["1"]]
    viewer.query("START TRANSACTION")
    viewer.query("SAVEPOINT a")
    with pytest.raises(ServerError):
        viewer.query("select * from landing.nope")
    viewer.query("ROLLBACK TO SAVEPOINT a")
    assert viewer.status == "T"
    assert viewer.query("END")[0].tag == "COMMIT"


def test_session_functions_answer_for_the_person_signed_in(viewer, admin):
    assert viewer.rows("select current_user, session_user, current_database(), current_schema()") == [
        ["ola", "ola", "havn", "public"]]
    assert admin.rows("select user") == [["kari"]]
    assert viewer.rows("select version()")[0][0].startswith("PostgreSQL 15.0")
    result = viewer.query("select version(), current_user")[0]
    assert result.columns == ["version", "current_user"]
    assert viewer.rows("select pg_backend_pid()") == [[str(viewer.pid)]]


# ---------------------------------------------------------------------------
# Types
# ---------------------------------------------------------------------------

EVERY_TYPE_TEXT = {
    "tiny": ("1", pgtypes.INT2), "small": ("-2", pgtypes.INT2), "medium": ("3", pgtypes.INT4),
    "big": ("4000000000", pgtypes.INT8),
    "huge": ("170141183460469231731687303715884105727", pgtypes.NUMERIC),
    "single": ("1.5", pgtypes.FLOAT4), "dbl": ("2.25", pgtypes.FLOAT8), "money": ("-12345.678", pgtypes.NUMERIC),
    "flag": ("t", pgtypes.BOOL), "words": ("blåbær", pgtypes.TEXT), "day": ("2024-02-29", pgtypes.DATE),
    "moment": ("2024-02-29 12:34:56.789", pgtypes.TIMESTAMP),
    "zoned": ("2024-02-29 11:34:56+00", pgtypes.TIMESTAMPTZ), "clock": ("12:34:56", pgtypes.TIME),
    "span": ("1 day 02:00:00", pgtypes.INTERVAL), "ident": ("550e8400-e29b-41d4-a716-446655440000", pgtypes.UUID),
    "raw": ("\\x01ff", pgtypes.BYTEA), "numbers": ("[1, 2, 3]", pgtypes.TEXT),
    "pair": ('{"a": 1, "b": "x"}', pgtypes.TEXT), "nothing": (None, pgtypes.INT4),
}


def test_every_type_as_text(admin):
    result = admin.query("select * from landing.every_type")[0]
    got = dict(zip(result.columns, zip(result.text[0], result.oids)))
    assert got == EVERY_TYPE_TEXT
    money = result.typmods[result.columns.index("money")]
    assert ((money - 4) >> 16, (money - 4) & 0xFFFF) == (18, 3)


def test_every_type_as_binary(admin):
    result = admin.prepared("select * from landing.every_type", result_formats=[1])
    row = dict(zip(result.columns, result.rows[0]))
    assert set(result.formats) == {1}
    assert struct.unpack(">h", row["small"])[0] == -2
    assert struct.unpack(">i", row["medium"])[0] == 3
    assert struct.unpack(">q", row["big"])[0] == 4_000_000_000
    assert struct.unpack(">f", row["single"])[0] == 1.5
    assert struct.unpack(">d", row["dbl"])[0] == 2.25
    assert pgtypes.numeric_from_binary(row["money"]) == decimal.Decimal("-12345.678")
    assert pgtypes.numeric_from_binary(row["huge"]) == decimal.Decimal(2**127 - 1)
    assert row["flag"] == b"\x01"
    assert row["words"].decode() == "blåbær"
    assert struct.unpack(">i", row["day"])[0] == (dt.date(2024, 2, 29) - dt.date(2000, 1, 1)).days
    micros = struct.unpack(">q", row["moment"])[0]
    assert dt.datetime(2000, 1, 1) + dt.timedelta(microseconds=micros) == dt.datetime(2024, 2, 29, 12, 34, 56, 789000)
    zoned = struct.unpack(">q", row["zoned"])[0]
    assert dt.datetime(2000, 1, 1) + dt.timedelta(microseconds=zoned) == dt.datetime(2024, 2, 29, 11, 34, 56)
    assert struct.unpack(">q", row["clock"])[0] == (12 * 3600 + 34 * 60 + 56) * 1_000_000
    assert struct.unpack(">qii", row["span"]) == (2 * 3600 * 1_000_000, 1, 0)
    assert uuid.UUID(bytes=row["ident"]) == uuid.UUID("550e8400-e29b-41d4-a716-446655440000")
    assert row["raw"] == b"\x01\xff"
    assert row["nothing"] is None


@pytest.mark.parametrize("value", [
    "0", "1", "-1", "0.5", "-0.05", "12345.678", "1000000", "0.000001", "99999999.99999999",
    "123456789012345678901234567890.123456789", "10000", "0.0001", "-10000.0001", "1E+3",
])
def test_numeric_survives_the_binary_form(value):
    number = decimal.Decimal(value)
    assert pgtypes.numeric_from_binary(pgtypes.numeric_binary(number)) == number


def test_special_numbers_as_text(admin):
    assert admin.rows("select 'nan'::double, 'inf'::double, '-inf'::double, 1e20::double, 0.1::real") == [
        ["NaN", "Infinity", "-Infinity", "1e+20", "0.1"]]
    assert admin.rows("select interval '-1 hour', interval '-25 hours', interval '36 hours 0.5 seconds'") == [
        ["-01:00:00", "-1 day -01:00:00", "1 day 12:00:00.5"]]
    binary = admin.prepared("select interval '-25 hours'", result_formats=[1]).rows[0][0]
    assert struct.unpack(">qii", binary) == (-3_600_000_000, -1, 0)


@pytest.mark.parametrize("duck, expected", [
    ("BIGINT", (pgtypes.INT8, -1)), ("INTEGER", (pgtypes.INT4, -1)), ("VARCHAR", (pgtypes.TEXT, -1)),
    ("DECIMAL(18,2)", (pgtypes.NUMERIC, ((18 << 16) | 2) + 4)), ("HUGEINT", (pgtypes.NUMERIC, -1)),
    ("TIMESTAMP WITH TIME ZONE", (pgtypes.TIMESTAMPTZ, -1)), ("DOUBLE", (pgtypes.FLOAT8, -1)),
    ("INTEGER[]", (pgtypes.TEXT, -1)), ("STRUCT(a INTEGER)", (pgtypes.TEXT, -1)), ("UUID", (pgtypes.UUID, -1)),
])
def test_duckdb_types_map_to_postgresql_ones(duck, expected):
    assert pgtypes.pg_type_of(duck) == expected


def test_a_number_without_a_size_keeps_big_values_and_decimals(admin):
    assert admin.rows("select cast(123456789012345678.5 as numeric), cast(amount as decimal) "
                      "from landing.tripletex_invoice where id = 1") == [
        ["123456789012345678.50000000", "1250.25000000"]]


# ---------------------------------------------------------------------------
# The extended query flow
# ---------------------------------------------------------------------------

def test_a_prepared_statement_with_text_parameters(viewer):
    result = viewer.prepared(
        "select id, name from landing.tripletex_customer where id >= $1 and name like $2 order by id",
        [b"2", b"%AS"], oids=[pgtypes.INT8, pgtypes.TEXT])
    assert result.text == [["2", "Hagen Bygg AS"], ["3", "Tangen Eiendom AS"], ["4", "Kvam Transport AS"]]
    assert result.tag == "SELECT 3"


def test_binary_parameters(viewer):
    days = (dt.date(2025, 1, 1) - dt.date(2000, 1, 1)).days
    result = viewer.prepared(
        "select count(*) from landing.tripletex_invoice where id > $1 and invoice_date >= $2 and amount > $3 "
        "and is_credit_note = $4",
        [struct.pack(">q", 5), struct.pack(">i", days), pgtypes.numeric_binary(decimal.Decimal("100.5")), b"\x00"],
        oids=[pgtypes.INT8, pgtypes.DATE, pgtypes.NUMERIC, pgtypes.BOOL], param_formats=[1])
    expected = viewer.rows(
        "select count(*) from landing.tripletex_invoice where id > 5 and invoice_date >= date '2025-01-01' "
        "and amount > 100.5 and not is_credit_note")
    assert result.text == expected


def test_a_date_the_way_pgjdbc_sends_it(viewer):
    result = viewer.prepared("select count(*) from landing.tripletex_invoice where invoice_date >= $1",
                             [b"2025-01-01 +01"], oids=[0])
    assert result.text == viewer.rows(
        "select count(*) from landing.tripletex_invoice where invoice_date >= date '2025-01-01'")


def test_a_null_parameter(viewer):
    assert viewer.prepared("select $1::int is null", [None]).text == [["t"]]


def test_describing_a_statement_does_not_run_it(viewer, backend):
    backend.audited.clear()
    viewer.parse("select id, amount, invoice_date from landing.tripletex_invoice where id = $1", name="q1")
    viewer.describe("S", "q1")
    results, errors, seen = viewer.sync()
    assert not errors
    assert seen[:3] == [b"1", b"t", b"T"]
    assert viewer.parameter_oids == [pgtypes.TEXT]
    assert results[0].columns == ["id", "amount", "invoice_date"]
    assert results[0].oids == [pgtypes.INT8, pgtypes.NUMERIC, pgtypes.DATE]
    assert results[0].rows == []
    assert backend.audited == []
    viewer.bind([b"7"], statement="q1")
    viewer.execute()
    results, errors, _ = viewer.sync()
    assert results[0].text == [["7", "8751.75", "2025-02-02"]]


def test_describing_a_masked_statement_shows_the_masked_type(viewer):
    viewer.parse("select email from landing.tripletex_customer")
    viewer.describe("S")
    results, errors, _ = viewer.sync()
    assert not errors and results[0].oids == [pgtypes.TEXT]


def test_a_statement_without_a_result_is_described_as_having_none(viewer):
    viewer.parse("SET extra_float_digits = 3")
    viewer.describe("S")
    viewer.bind()
    viewer.execute()
    results, errors, seen = viewer.sync()
    assert not errors
    assert b"n" in seen and results[-1].tag == "SET"


def test_rows_can_be_fetched_a_few_at_a_time(viewer):
    viewer.parse("select id from landing.tripletex_invoice order by id limit 5")
    viewer.bind()
    viewer.execute(limit=2)
    viewer.execute(limit=2)
    viewer.execute(limit=0)
    results, errors, _ = viewer.sync()
    assert not errors
    assert [(r.text, r.suspended, r.tag) for r in results] == [
        ([["1"], ["2"]], True, None),
        ([["3"], ["4"]], True, None),
        ([["5"]], False, "SELECT 5"),
    ]


def test_an_error_skips_to_the_next_sync(viewer):
    viewer.parse("delete from landing.tripletex_customer")
    viewer.bind()
    viewer.execute()
    results, errors, seen = viewer.sync()
    assert [e.sqlstate for e in errors] == ["25006"]
    assert seen == [b"E", b"Z"]
    assert viewer.prepared("select 1").text == [["1"]]


def test_a_named_statement_lives_until_it_is_closed_or_discarded(viewer):
    viewer.parse("select $1::int + 1", name="plus")
    assert viewer.sync()[1] == []
    for value in (b"1", b"41"):
        viewer.bind([value], statement="plus")
        viewer.execute()
        results, _, _ = viewer.sync()
        assert results[0].text == [[str(int(value) + 1)]]
    viewer.parse("select 2", name="plus")
    assert viewer.sync()[1][0].sqlstate == "42P05"
    viewer.query("DISCARD ALL")
    viewer.bind([b"1"], statement="plus")
    assert viewer.sync()[1][0].sqlstate == "26000"


def test_one_statement_per_prepared_statement(viewer):
    viewer.parse("select 1; select 2")
    assert viewer.sync()[1][0].sqlstate == "42601"


def test_an_unknown_message_type_is_an_error_not_a_crash(viewer):
    viewer.send(b"?", b"junk")
    _, errors, _ = viewer.sync()
    assert errors[0].sqlstate == "08P01"
    assert viewer.rows("select 1") == [["1"]]


def test_a_message_that_is_too_long_ends_the_connection(viewer):
    viewer.sock.sendall(b"Q" + struct.pack(">i", 600_000_000))
    with pytest.raises((Closed, ConnectionError)):
        viewer.read_message()


def test_a_half_read_result_is_let_go_when_the_client_goes_quiet(backend):
    server = started(backend)
    try:
        with PgClient(server.port, *VIEWER) as client:
            session = server._registry.sessions()[0]
            session._open_result_timeout = 0.3
            client.query("BEGIN")
            client.parse("select id from landing.tripletex_invoice order by id")
            client.bind()
            client.execute(limit=2)
            results, errors, _ = client.sync()
            assert results[0].suspended and not errors
            assert server._registry._running == {"ola": 1}
            deadline = time.time() + 5
            while server._registry._running and time.time() < deadline:
                time.sleep(0.05)
            assert server._registry._running == {}
            client.execute(limit=2)
            _, errors, _ = client.sync()
            assert errors[0].sqlstate == "34000"
            client.query("ROLLBACK")
            assert client.rows("select count(*) from landing.tripletex_invoice") == [["60"]]
    finally:
        server.stop()


def test_open_queries_over_the_endpoint_are_capped_for_one_person(backend):
    server = started(backend, max_running_per_user=1)
    server._registry._running_wait_s = 0.3
    try:
        with PgClient(server.port, *VIEWER) as first, PgClient(server.port, *VIEWER) as second, \
                PgClient(server.port, *ADMIN) as other:
            first.query("BEGIN")
            first.parse("select id from landing.tripletex_invoice")
            first.bind()
            first.execute(limit=1)
            assert first.sync()[0][0].suspended
            with pytest.raises(ServerError) as busy:
                second.query("select count(*) from landing.tripletex_invoice")
            assert busy.value.sqlstate == "53300"
            assert second.rows("select count(*) from pg_catalog.pg_class")[0][0] != "0"
            assert other.rows("select count(*) from landing.tripletex_invoice") == [["60"]]
            first.query("ROLLBACK")
            assert second.rows("select count(*) from landing.tripletex_invoice") == [["60"]]
    finally:
        server.stop()


# ---------------------------------------------------------------------------
# Cancel
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("sql", [
    "select count(*) from range(100000000000) t(i) where i % 7 = 3",
    "select count(*) from landing.tripletex_invoice a, landing.tripletex_invoice b, "
    "landing.tripletex_invoice c, landing.tripletex_invoice d, landing.tripletex_invoice e, "
    "landing.tripletex_invoice f where hash(a.id, b.id, c.id, d.id, e.id, f.id) % 1000003 = 5",
])
def test_a_running_query_can_be_cancelled(viewer, sql):
    timer = threading.Timer(0.5, viewer.cancel)
    timer.start()
    started_at = time.time()
    try:
        with pytest.raises(ServerError) as stopped:
            viewer.query(sql)
    finally:
        timer.cancel()
    assert stopped.value.sqlstate == "57014"
    assert time.time() - started_at < 30
    assert viewer.rows("select 1") == [["1"]]


def test_a_cancel_request_with_the_wrong_secret_does_nothing(viewer, server):
    with socket.create_connection(("127.0.0.1", server.port), timeout=5) as other:
        other.sendall(struct.pack(">iiii", 16, 80877102, viewer.pid, viewer.secret ^ 1))
    assert viewer.rows("select count(*) from landing.tripletex_invoice") == [["60"]]


# ---------------------------------------------------------------------------
# The catalog
# ---------------------------------------------------------------------------

def test_the_catalog_lists_the_warehouse(viewer):
    tables = viewer.rows(
        "select table_schema, table_name, table_type from information_schema.tables "
        "where table_schema not in ('information_schema', 'pg_catalog') order by 1, 2")
    assert ["bronze", "acc_customer", "VIEW"] in tables
    assert ["gold", "outstanding_by_customer", "BASE TABLE"] in tables
    columns = viewer.rows(
        "select column_name, data_type, ordinal_position from information_schema.columns "
        "where table_schema = 'landing' and table_name = 'tripletex_invoice' order by ordinal_position")
    assert columns[0] == ["id", "bigint", "1"]
    assert ["amount", "numeric", "9"] in columns
    kinds = dict(map(tuple, viewer.rows(
        "select c.relname, c.relkind from pg_catalog.pg_class c join pg_catalog.pg_namespace n "
        "on n.oid = c.relnamespace where n.nspname in ('bronze', 'gold')")))
    assert kinds == {"acc_customer": "v", "outstanding_by_customer": "r"}
    assert viewer.rows(
        "select obj_description('gold.outstanding_by_customer'::regclass, 'pg_class')") == [
        ["What each customer owes"]]


def test_names_and_types_resolve_the_way_drivers_ask(viewer):
    oid = viewer.rows("select c.oid from pg_class c join pg_namespace n on n.oid = c.relnamespace "
                      "where n.nspname = 'landing' and c.relname = 'tripletex_customer'")[0][0]
    assert viewer.rows("select 'landing.tripletex_customer'::regclass::oid") == [[oid]]
    assert viewer.rows(f"select {oid}::regclass") == [["tripletex_customer"]]
    assert viewer.rows("select pg_catalog.format_type(1700, 1179654), format_type(23, NULL)") == [
        ["numeric(18,2)", "integer"]]
    assert viewer.rows("select typname from pg_type where oid = 'numeric'::regtype") == [["numeric"]]
    assert viewer.rows("select a.attname, pg_catalog.format_type(a.atttypid, a.atttypmod) from pg_attribute a "
                       f"where a.attrelid = {oid} and a.attnum > 0 order by a.attnum")[0] == ["id", "bigint"]
    assert viewer.rows(
        "select t.typname from pg_type t join pg_proc p on p.oid = t.typreceive where t.oid = 20") == [["int8"]]
    assert viewer.rows("SELECT setting FROM pg_catalog.pg_settings WHERE name='max_index_keys'") == [["32"]]


def test_a_catalog_table_that_does_not_exist_is_an_error(viewer):
    with pytest.raises(ServerError) as missing:
        viewer.query("select * from pg_catalog.pg_no_such_table")
    assert missing.value.sqlstate == "42P01"


def test_the_catalog_cannot_be_changed_or_used_to_reach_out():
    catalog = cat.Catalog([], database="havn", username="havn")
    cursor = catalog.cursor()
    for sql in ("SET threads = 8", "SET enable_external_access = true", "SET memory_limit = '64GB'",
                "ATTACH 'other.duckdb' AS other", "SELECT * FROM read_csv('/etc/passwd')", "INSTALL httpfs",
                "LOAD httpfs", "COPY (SELECT 1) TO 'havn-test-out.csv'"):
        with pytest.raises(duckdb.Error):
            cursor.execute(sql)
    cursor.execute("BEGIN TRANSACTION READ ONLY")
    for sql in (f"DROP TABLE {cat.PG_SCHEMA}.pg_class", f"CREATE TABLE {cat.PG_SCHEMA}.mine (a INTEGER)",
                f"DELETE FROM {cat.PG_SCHEMA}.pg_namespace"):
        with pytest.raises(duckdb.Error):
            cursor.execute(sql)
        cursor.execute("ROLLBACK")
        cursor.execute("BEGIN TRANSACTION READ ONLY")
    catalog.close()


def test_the_catalog_leaves_out_what_is_not_warehouse(backend):
    with backend.cursor() as cur:
        relations = cat.load_relations(cur)
    schemas = {r.schema for r in relations}
    assert schemas == {"landing", "gold", "bronze"}
    customer = next(r for r in relations if r.name == "tripletex_customer")
    assert [c.name for c in customer.columns][:3] == ["id", "name", "email"]


def test_the_catalog_is_rebuilt_after_a_while():
    cache = cat.CatalogCache(ttl=30)
    built = []

    def build():
        built.append(1)
        return cat.Catalog([], database="havn", username="havn")

    first = cache.get(("havn",), build)
    assert cache.get(("havn",), build) is first
    first.built_at -= 60
    assert cache.get(("havn",), build) is not first
    assert len(built) == 2
    cache.clear()


# ---------------------------------------------------------------------------
# Statements, without a connection
# ---------------------------------------------------------------------------

INFO = SessionInfo("ola", "havn", 42, cat.settings("havn", "ola"))


def test_splitting_statements():
    assert split_statements("select 1; select ';' as a -- c;x\n; /* ; */ select $$a;b$$ ;;  ") == [
        "select 1", "select ';' as a -- c;x", "/* ; */ select $$a;b$$"]
    assert split_statements("select $tag$ ; $tag$; select E'it\\'s; fine'") == [
        "select $tag$ ; $tag$", "select E'it\\'s; fine'"]
    assert split_statements('select ";" from t') == ['select ";" from t']
    assert split_statements(" ; ;") == []


def test_counting_parameters_ignores_strings_and_comments():
    assert count_parameters("select $1, '$5', \"$7\" -- $9\n from t where a = $3") == 3
    assert count_parameters("select 1") == 0


@pytest.mark.parametrize("sql, kind", [
    ("select 1", "catalog"),
    ("select * from pg_catalog.pg_class", "catalog"),
    ("select * from pg_class", "catalog"),
    ("select * from information_schema.tables", "catalog"),
    ("select * from gold.orders", "data"),
    ("with pg_class as (select 1 as a) select * from pg_class", "catalog"),
    ("with orders as (select * from gold.orders) select * from orders", "data"),
    ("explain select * from gold.orders", "data"),
    ("SET x = 1", "local"),
    ("  ", "empty"),
    ("-- only a comment", "empty"),
    ("values (1), (2)", "catalog"),
])
def test_where_a_statement_goes(sql, kind):
    assert plan_statement(sql, INFO).kind == kind


def test_a_table_named_like_a_catalog_table_in_another_schema_is_data():
    assert plan_statement("select * from gold.pg_class", INFO).kind == "data"


def test_what_only_postgresql_spells_is_translated():
    plan = plan_statement(
        "select c.relname from pg_class c where c.relname OPERATOR(pg_catalog.~) '^(a)$' COLLATE pg_catalog.default "
        "and c.relkind = ANY('{r,v}'::\"char\"[])", INFO)
    assert "REGEXP_MATCHES" in plan.sql and "COLLATE" not in plan.sql and "['r', 'v']" in plan.sql
    data = plan_statement('select t."a"::numeric, to_char(t.d, \'YYYY-MM\') from gold.t t', INFO)
    assert "DECIMAL(38, 8)" in data.sql and "STRFTIME" in data.sql
    assert data.fallback == 'select t."a"::numeric, to_char(t.d, \'YYYY-MM\') from gold.t t'


def test_text_inside_a_string_is_left_alone():
    plan = plan_statement("select 'x COLLATE \"default\" y OPERATOR(pg_catalog.~) ::pg_catalog.text' as s", INFO)
    assert "x COLLATE \"default\" y OPERATOR(pg_catalog.~) ::pg_catalog.text" in plan.sql


def test_statements_that_are_refused_say_why():
    with pytest.raises(PgError) as write:
        plan_statement("/* note */ INSERT INTO t VALUES (1)", INFO)
    assert write.value.sqlstate == "25006"
    with pytest.raises(PgError) as cursor:
        plan_statement("FETCH 10 FROM c", INFO)
    assert cursor.value.sqlstate == "0A000"


# ---------------------------------------------------------------------------
# What real drivers send
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("entry", CORPUS, ids=[f"{i}-{e['client']}" for i, e in enumerate(CORPUS)])
def test_statements_recorded_from_real_drivers_still_work(admin, entry):
    """Each statement psql, pgjdbc (Tableau) and Npgsql (Power BI) sent in a recorded session."""
    assert plan_statement(entry["sql"], SessionInfo("kari", "havn", 1, cat.settings("havn", "kari"))).kind \
        == entry["kind"]
    admin.parse(entry["sql"])
    admin.describe("S")
    parameters = count_parameters(entry["sql"])
    if not parameters:
        admin.bind()
        admin.execute()
    results, errors, _ = admin.sync()
    assert not errors, errors[0]
    if not parameters and entry["kind"] != "local":
        assert results[-1].tag is not None


# ---------------------------------------------------------------------------
# Limits a client cannot talk its way past
# ---------------------------------------------------------------------------

def _closed_within(sock: socket.socket, seconds: float, send: bytes) -> bool:
    """Whether the server ends ``sock`` within ``seconds`` while ``send`` keeps trickling in."""
    sock.settimeout(0.1)
    deadline = time.time() + seconds
    while time.time() < deadline:
        try:
            sock.sendall(send)
            if sock.recv(1024) == b"":
                return True
        except TimeoutError:
            pass
        except OSError:
            return True
        time.sleep(0.1)
    return False


@pytest.mark.parametrize("trickle", [b"\x00", struct.pack(">ii", 8, 80877103)])
def test_a_sign_in_has_one_deadline_however_slowly_its_bytes_come(backend, trickle):
    server = started(backend, login_timeout=0.6)
    try:
        with socket.create_connection(("127.0.0.1", server.port)) as sock:
            assert _closed_within(sock, 5, trickle)
        with PgClient(server.port, *VIEWER) as client:
            assert client.rows("select 1") == [["1"]]
    finally:
        server.stop()


def test_lists_count_towards_what_a_catalog_query_may_return(viewer):
    """A list of numbers holds no text, and still takes its place in the server's memory."""
    sql = "select range(i, i + 1000) as l from range(12000) t(i)"
    with pytest.raises(ServerError) as refused:
        viewer.query(sql)
    assert refused.value.sqlstate == "54000"
    assert viewer.rows("select range(3) as l") == [["[0, 1, 2]"]]


def test_results_left_open_count_towards_what_the_next_may_return(viewer, monkeypatch):
    from havn.server.pgwire import session as pg_session

    monkeypatch.setattr(pg_session, "CATALOG_MAX_BYTES", 400_000)
    sql = "select repeat('x', 1000) from range(150)"
    for portal in ("a", "b"):
        viewer.parse(sql, name=f"s{portal}")
        viewer.bind(portal=portal, statement=f"s{portal}")
        viewer.execute(portal, limit=1)
    viewer.parse(sql, name="sc")
    viewer.bind(portal="c", statement="sc")
    viewer.execute("c", limit=1)
    viewer.send(b"H")
    results, errors, _ = viewer.sync()
    assert len(results) == 2 and [e.sqlstate for e in errors] == ["54000"]
    # Sync closed the portals, and what they kept with them.
    assert len(viewer.rows(sql)) == 150


def test_a_connection_keeps_only_so_many_portals_and_prepared_statements(viewer, monkeypatch):
    from havn.server.pgwire import session as pg_session

    monkeypatch.setattr(pg_session, "MAX_PORTALS", 3)
    monkeypatch.setattr(pg_session, "MAX_PREPARED", 4)
    viewer.parse("select $1::text", name="s")
    for i in range(4):
        viewer.bind([b"x"], portal=f"p{i}", statement="s")
    _, errors, _ = viewer.sync()
    assert [e.sqlstate for e in errors] == ["53400"]
    for i in range(4):
        viewer.parse("select 1", name=f"more{i}")
    _, errors, _ = viewer.sync()
    assert [e.sqlstate for e in errors] == ["53400"]
    viewer.close_object("S", "more0")
    viewer.parse("select 2", name="again")
    _, errors, _ = viewer.sync()
    assert errors == []

    monkeypatch.setattr(pg_session, "MAX_BOUND_BYTES", 5000)
    viewer.bind([b"x" * 3000], portal="big1", statement="s")
    viewer.bind([b"x" * 3000], portal="big2", statement="s")
    _, errors, _ = viewer.sync()
    assert [e.sqlstate for e in errors] == ["53400"]
    assert viewer.rows("select 1") == [["1"]]


def test_a_long_select_list_is_planned_in_seconds(viewer):
    """Translating it took time that grew with the square of its length: 42 seconds for this one."""
    sql = "select " + ",".join(["1::oid"] * 28000)
    assert len(sql) < 200_000
    started_at = time.time()
    viewer.parse(sql)
    _, errors, _ = viewer.sync()
    assert errors == []
    assert time.time() - started_at < 30


def test_an_encrypted_connection_that_says_nothing_makes_room_too(backend, certificate):
    """After the handshake the session reads from another socket than the one that was accepted."""
    cert, key = certificate
    server = started(backend, cert=cert, key=key, max_unsigned=2, max_unsigned_per_address=50, max_connections=20)
    context = ssl.create_default_context(cafile=str(cert))
    idle = []
    try:
        for _ in range(6):
            raw = socket.create_connection(("127.0.0.1", server.port), timeout=5)
            raw.sendall(struct.pack(">ii", 8, 80877103))
            assert raw.recv(1) == b"S"
            idle.append(context.wrap_socket(raw, server_hostname="localhost"))
        deadline = time.time() + 5
        closed = 0
        while time.time() < deadline and closed < 4:
            closed = 0
            for sock in idle:
                sock.settimeout(0.05)
                try:
                    closed += sock.recv(1) == b""
                except (TimeoutError, ssl.SSLWantReadError):
                    pass
                except (ssl.SSLError, OSError):
                    closed += 1
        assert closed == 4  # the four that had waited longest
        assert len(server._waiting) == 2 and len(server._open) == 2
        server.stop()
        for sock in idle[4:]:
            sock.settimeout(2)
            try:
                assert sock.recv(1) == b""
            except (ssl.SSLError, OSError):
                pass
    finally:
        for sock in idle:
            with contextlib.suppress(OSError):
                sock.close()
        server.stop()


def test_a_name_at_sign_in_has_a_length(server):
    with pytest.raises((ServerError, Closed, ConnectionError)) as refused:
        PgClient(server.port, "o" * 200, VIEWER[1])
    assert getattr(refused.value, "sqlstate", "28000") == "28000"


def test_silent_connections_do_not_keep_those_who_sign_in_out(backend):
    server = started(backend, tls="proxy", max_unsigned=5, max_connections=20)
    idle = [socket.create_connection(("127.0.0.1", server.port), timeout=5) for _ in range(30)]
    try:
        time.sleep(0.3)
        assert len(server._waiting) <= 5
        with PgClient(server.port, *VIEWER) as client:
            assert client.rows("select 1") == [["1"]]
            # Signed in, it is no longer one of those that make room for the next.
            more = [socket.create_connection(("127.0.0.1", server.port), timeout=5) for _ in range(10)]
            idle += more
            time.sleep(0.3)
            assert client.rows("select 2") == [["2"]]
    finally:
        for sock in idle:
            sock.close()
        server.stop()


def test_wrong_cancel_keys_from_one_address_are_no_longer_listened_to(backend):
    from havn.server.pgwire.server import Registry

    class Running:
        secret, cancelled = 7, 0

        def cancel(self):
            self.cancelled += 1

    registry, running = Registry(10, 10), Running()
    registry._sessions[1001] = running
    registry.cancel(1001, 7, "10.0.0.1")
    assert running.cancelled == 1
    for guess in range(Registry.WRONG_CANCELS_PER_MINUTE):
        registry.cancel(1001, 1000 + guess, "10.0.0.9")
    registry.cancel(1001, 7, "10.0.0.9")
    assert running.cancelled == 1
    registry.cancel(1001, 7, "10.0.0.1")
    assert running.cancelled == 2


@pytest.mark.parametrize("sql", ["select $30000000", "select $65536::int", "select 1 where $2000000000 = 1"])
def test_a_statement_cannot_name_more_parameters_than_a_message_carries(viewer, sql):
    viewer.parse(sql)
    _, errors, _ = viewer.sync()
    assert errors[0].sqlstate == "54023"
    with pytest.raises(ServerError) as refused:
        viewer.query(sql)
    assert refused.value.sqlstate == "54023"
    assert viewer.rows("select 1") == [["1"]]


def test_a_statement_too_long_to_plan_is_refused_before_it_is_read(viewer):
    long = "select 1 " + "union all select 1 " * 12000
    assert len(long) > 200_000
    with pytest.raises(ServerError) as refused:
        viewer.query(long)
    assert refused.value.sqlstate == "54000"
    viewer.parse(long)
    _, errors, _ = viewer.sync()
    assert errors[0].sqlstate == "54000"
    with pytest.raises(ServerError) as refused:
        viewer.query("select 1;" * 101)
    assert refused.value.sqlstate == "54000"
    assert len(viewer.query("select 1;" * 100)) == 100


def test_a_catalog_query_cannot_fill_the_servers_memory(viewer):
    started_at = time.time()
    with pytest.raises(ServerError) as refused:
        viewer.query("select i, repeat('x', 200) from range(1500000) t(i)")
    assert refused.value.sqlstate == "54000"
    viewer.parse("select i, repeat('x', 200) from range(1500000) t(i)")
    viewer.bind()
    viewer.describe("P")
    _, errors, _ = viewer.sync()
    assert errors[0].sqlstate == "54000"
    assert time.time() - started_at < 20
    assert viewer.rows("select count(*) from range(1000)") == [["1000"]]


def test_one_person_cannot_take_every_place_for_a_catalog_query():
    catalog = cat.Catalog([], database="havn", username="havn")
    with catalog.slot(username="ola"), catalog.slot(username="ola"):
        with pytest.raises(TimeoutError):
            with catalog.slot(wait_s=0.1, username="ola"):
                pass
        with catalog.slot(wait_s=0.1, username="kari"):
            pass
    with catalog.slot(wait_s=0.1, username="ola"):
        pass
    catalog.close()


def test_the_catalog_database_has_no_directory_to_read_or_fill():
    catalog = cat.Catalog([], database="havn", username="havn")
    cursor = catalog.cursor()
    assert cursor.execute("select current_setting('allowed_directories')").fetchone()[0] == []
    with pytest.raises(duckdb.Error):
        cursor.execute("select content from read_text('.tmp/note.txt')")
    with pytest.raises(duckdb.Error):
        cursor.execute("select count(*) from (select distinct i, repeat('x', 100) from range(6000000) t(i))")
    catalog.close()


def test_finding_a_statements_columns_has_a_time_limit(backend, monkeypatch):
    import havn.server.pgwire.session as session_module

    monkeypatch.setattr(session_module, "CATALOG_TIMEOUT_S", 0.4)
    monkeypatch.setattr(session_module, "DESCRIBE_TIMEOUT_S", 0.4)
    server = started(backend)
    try:
        with PgClient(server.port, *VIEWER) as client:
            for sql in (
                "select * from range(coalesce(sleep_ms(30000)::bigint, 3))",
                "select * from landing.tripletex_invoice, "
                "range(len(list_filter(range(60000000), lambda x: x % 7 = 0)) % 5 + 1)",
            ):
                started_at = time.time()
                client.parse(sql)
                client.describe("S")
                _, errors, _ = client.sync()
                assert errors[0].sqlstate == "57014", sql
                assert time.time() - started_at < 10
            assert server._registry._running == {}
            assert client.rows("select count(*) from landing.tripletex_invoice") == [["60"]]
    finally:
        server.stop()


def test_saying_it_is_still_there_does_not_keep_a_half_read_result(backend):
    server = started(backend, open_result_timeout=0.4)
    try:
        with PgClient(server.port, *VIEWER) as client:
            client.parse("select id from landing.tripletex_invoice order by id")
            client.bind()
            client.execute(limit=1)
            client.flush()
            deadline = time.time() + 5
            while not server._registry._running and time.time() < deadline:
                time.sleep(0.02)
            assert server._registry._running == {"ola": 1}
            deadline = time.time() + 5
            while server._registry._running and time.time() < deadline:
                client.flush()
                time.sleep(0.05)
            assert server._registry._running == {}
    finally:
        server.stop()


def test_a_result_is_closed_after_its_time_however_steadily_it_is_read(backend):
    server = started(backend, result_max_seconds=0.5)
    try:
        with PgClient(server.port, *VIEWER) as client:
            client.query("BEGIN")
            client.parse("select id from landing.tripletex_invoice order by id")
            client.bind()
            deadline = time.time() + 5
            errors = []
            while not errors and time.time() < deadline:
                client.execute(limit=1)
                _, errors, _ = client.sync()
                time.sleep(0.05)
            assert errors and errors[0].sqlstate in ("34000", "57014")
            assert server._registry._running == {}
    finally:
        server.stop()


@pytest.mark.parametrize("header", [
    b"PROXY TCP4 admin@console;DROP 10.0.0.1 1234 5432\r\n",
    b"PROXY TCP4 999.1.1.1 10.0.0.1 1234 5432\r\n",
])
def test_a_proxy_header_must_name_an_address(backend, header):
    server = started(backend, tls="proxy", proxy_protocol=True)
    try:
        backend.logins.clear()
        with pytest.raises((Closed, ConnectionError, ServerError, OSError)):
            PgClient(server.port, *VIEWER, prelude=header)
        assert backend.logins == []
    finally:
        server.stop()


class ChangingBackend(FileBackend):
    """A backend whose users can be changed or removed while they are connected."""

    def __init__(self, path):
        super().__init__(path)
        self.now: dict[str, dict | None] = {}

    def current_user(self, user):
        return self.now.get(user["username"], user)


def test_a_connection_follows_what_becomes_of_its_account(warehouse):
    backend = ChangingBackend(warehouse)
    server = started(backend, user_check_interval=0)
    try:
        with PgClient(server.port, *ADMIN) as client:
            assert client.rows("select count(*) from _havn.users")[0][0] == "3"
            assert client.rows("select email from landing.tripletex_customer where id = 1") != [["***"]]
            client.query("BEGIN")
            client.parse("select id from landing.tripletex_invoice order by id")
            client.bind()
            client.execute(limit=1)
            assert client.sync()[0][0].suspended

            backend.now["kari"] = {"username": "kari", "role": "viewer", "display_name": "Kari", "attributes": {}}
            client.execute(limit=1)
            _, errors, _ = client.sync()
            assert errors[0].sqlstate == "34000"
            client.query("ROLLBACK")
            with pytest.raises(ServerError) as refused:
                client.query("select count(*) from _havn.users")
            assert refused.value.sqlstate == "42501"
            assert client.rows("select email from landing.tripletex_customer where id = 1") == [["***"]]
            assert client.rows("select 1") == [["1"]]

            backend.now["kari"] = None
            client.send(b"Q", b"select count(*) from landing.tripletex_invoice\x00")
            kind, body = client.read_message()
            assert kind == b"E"
            assert b"C57P01" in body and b"SFATAL" in body
            with pytest.raises((Closed, ConnectionError, OSError)):
                client.read_message()
        assert server._registry.count() == 0
    finally:
        server.stop()
        backend.conn.close()


def test_a_query_stops_when_its_client_has_gone(backend):
    server = started(backend)
    try:
        client = PgClient(server.port, *VIEWER)
        client.send(b"Q", (
            "select count(*) from landing.tripletex_invoice a, landing.tripletex_invoice b, "
            "landing.tripletex_invoice c, landing.tripletex_invoice d, landing.tripletex_invoice e, "
            "landing.tripletex_invoice f where hash(a.id, b.id, c.id, d.id, e.id, f.id) % 1000003 = 5"
        ).encode() + b"\x00")
        deadline = time.time() + 5
        while not server._registry._running and time.time() < deadline:
            time.sleep(0.02)
        assert server._registry._running == {"ola": 1}
        client.sock.close()
        # Long before the role's time limit of a minute.
        deadline = time.time() + 10
        while server._registry._running and time.time() < deadline:
            time.sleep(0.05)
        assert server._registry._running == {}
    finally:
        server.stop()


def test_a_cancel_that_comes_before_the_warehouse_has_started_still_stops_the_query(viewer, monkeypatch):
    from havn.engine import governed_query

    prepare = governed_query.prepare_governed_sql

    def slow(*args, **kwargs):
        time.sleep(0.8)
        return prepare(*args, **kwargs)

    monkeypatch.setattr(governed_query, "prepare_governed_sql", slow)
    timer = threading.Timer(0.3, viewer.cancel)
    timer.start()
    started_at = time.time()
    try:
        with pytest.raises(ServerError) as stopped:
            viewer.query("select count(*) from range(100000000000) t(i) where i % 7 = 3")
    finally:
        timer.cancel()
    assert stopped.value.sqlstate == "57014"
    assert time.time() - started_at < 10
    assert viewer.rows("select 1") == [["1"]]


@pytest.mark.parametrize("ask", ["query", "prepared"])
def test_a_cancel_while_the_statement_is_planned_is_not_lost(viewer, monkeypatch, ask):
    """Nothing ran on DuckDB yet, so there was nothing to interrupt and the request was dropped.

    A driver that prepares sends more messages after the one that is planned: the cancel holds for those.
    """
    from havn.server.pgwire import session

    plan = session.plan_statement

    def slow(*args, **kwargs):
        time.sleep(0.8)
        return plan(*args, **kwargs)

    monkeypatch.setattr(session, "plan_statement", slow)
    timer = threading.Timer(0.3, viewer.cancel)
    timer.start()
    started_at = time.time()
    try:
        with pytest.raises(ServerError) as stopped:
            getattr(viewer, ask)("select count(*) from range(100000000000) t(i) where i % 7 = 3")
    finally:
        timer.cancel()
    assert stopped.value.sqlstate == "57014" and "user request" in str(stopped.value)
    assert time.time() - started_at < 5
    monkeypatch.undo()
    assert viewer.rows("select 1") == [["1"]]


def test_a_cancel_for_nothing_does_not_stop_the_next_statement(viewer):
    assert viewer.rows("select 1") == [["1"]]
    viewer.cancel()
    time.sleep(0.3)
    assert viewer.rows("select 2") == [["2"]]
