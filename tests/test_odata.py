"""The OData feed: what it lets through, and what it never does."""

from __future__ import annotations

import base64
import datetime as dt
import decimal
import json
import math
import time
import uuid
import xml.etree.ElementTree as ET

import duckdb
import pytest
from fastapi.testclient import TestClient

from havn.engine.governance.catalog import clear_cache
from havn.engine.governed_query import QueryIdentity
from havn.engine.masking import create_policy
from havn.engine.row_policies import create_row_policy
from havn.together import odata

# ---------------------------------------------------------------------------
# Engine: names and types
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("given, expected", [
    ("landing_invoice", "landing_invoice"),
    ("Odd name-1 (æ)", "Odd_name_1__æ_"),
    ("1st", "_1st"),
    ("", "_"),
    ("a.b;c", "a_b_c"),
])
def test_simple_identifier(given, expected):
    assert odata.simple_identifier(given) == expected


@pytest.mark.parametrize("duck, edm, precision, scale", [
    ("TINYINT", "Int16", None, None), ("SMALLINT", "Int16", None, None), ("INTEGER", "Int32", None, None),
    ("BIGINT", "Int64", None, None), ("HUGEINT", "Decimal", 39, 0), ("UBIGINT", "Decimal", 20, 0),
    ("FLOAT", "Single", None, None), ("DOUBLE", "Double", None, None), ("DECIMAL(18,3)", "Decimal", 18, 3),
    ("BOOLEAN", "Boolean", None, None), ("VARCHAR", "String", None, None), ("DATE", "Date", None, None),
    ("TIME", "TimeOfDay", 6, None), ("TIMESTAMP", "DateTimeOffset", 6, None),
    ("TIMESTAMP WITH TIME ZONE", "DateTimeOffset", 6, None), ("UUID", "Guid", None, None),
    ("BLOB", "Binary", None, None), ("INTERVAL", "Duration", None, None),
    ("INTEGER[]", "String", None, None), ("STRUCT(a INTEGER)", "String", None, None), ('"NULL"', "String", None, None),
])
def test_edm_type(duck, edm, precision, scale):
    found = odata.edm_type(duck)
    assert (found.name, found.precision, found.scale) == (edm, precision, scale)


# ---------------------------------------------------------------------------
# Engine: $filter and $orderby
# ---------------------------------------------------------------------------

@pytest.fixture
def people():
    """A small table and its entity set, as an admin sees it."""
    clear_cache()
    conn = duckdb.connect()
    conn.execute("CREATE SCHEMA silver")
    conn.execute("""CREATE TABLE silver.people AS SELECT * FROM (VALUES
        (1, 'Alice',  'north', 10.50::DECIMAL(10,2), 1.5::DOUBLE, true,  DATE '2024-01-15',
            TIMESTAMP '2024-01-15 10:30:45', '6f9619ff-8b86-d011-b42d-00c04fc964ff'::UUID),
        (2, 'bob',    'south', 20.00::DECIMAL(10,2), 2.5::DOUBLE, false, DATE '2025-06-30',
            TIMESTAMP '2025-06-30 23:59:59', '00000000-0000-0000-0000-000000000001'::UUID),
        (3, ' Carol ', NULL,   NULL,                 NULL,        NULL,  NULL, NULL, NULL),
        (4, 'O''Hara; DROP TABLE silver.people; --', 'north', -5.25::DECIMAL(10,2), 0::DOUBLE, true,
            DATE '2025-12-31', TIMESTAMP '2025-12-31 00:00:00', '00000000-0000-0000-0000-000000000002'::UUID)
    ) t(id, name, region, amount, ratio, active, born, seen, ref)""")
    model = odata.build_model(conn, QueryIdentity("root", "admin", attributes={}))
    yield conn, model.by_name["silver_people"]
    conn.close()


def _ids(conn, entity, text) -> list[int]:
    where, params = odata.translate_filter(text, entity)
    return [r[0] for r in conn.execute(
        f"SELECT id FROM silver.people WHERE {where} ORDER BY id", params or None).fetchall()]


@pytest.mark.parametrize("text, expected", [
    ("id eq 2", [2]),
    ("id ne 2", [1, 3, 4]),
    ("id gt 2", [3, 4]),
    ("id ge 2", [2, 3, 4]),
    ("id lt 2", [1]),
    ("id le 2", [1, 2]),
    ("region eq 'north' and active eq true", [1, 4]),
    ("region eq 'south' or id eq 1", [1, 2]),
    ("id eq 1 or id eq 2 and region eq 'north'", [1]),
    ("(id eq 1 or id eq 2) and region eq 'south'", [2]),
    ("not (region eq 'north')", [2, 3]),
    ("not active", [2]),
    ("active", [1, 4]),
    ("id in (1, 3, 99)", [1, 3]),
    ("region in ('north')", [1, 4]),
    ("not (id in (1, 2))", [3, 4]),
    ("id in ()", []),
    ("region eq null", [3]),
    ("region ne null", [1, 2, 4]),
    ("amount eq 10.5", [1]),
    ("amount gt 10.5m", [2]),
    ("amount lt 0", [4]),
    ("ratio ge 1.5e0", [1, 2]),
    ("ratio eq 2.5d", [2]),
    ("id eq -1", []),
    ("active eq false", [2]),
    ("born eq 2024-01-15", [1]),
    ("born ge 2025-06-30", [2, 4]),
    ("seen gt 2025-06-30T00:00:00Z", [2, 4]),
    ("seen le 2024-01-15T11:30:45+01:00", [1]),
    ("seen eq 2024-01-15T10:30:45.000Z", [1]),
    ("ref eq 6f9619ff-8b86-d011-b42d-00c04fc964ff", [1]),
    ("name eq 'O''Hara; DROP TABLE silver.people; --'", [4]),
    ("contains(name, 'o')", [2, 3, 4]),
    ("contains(name, 'al')", []),
    ("contains(tolower(name), 'al')", [1]),
    ("startswith(name, 'Al')", [1]),
    ("endswith(name, 'b')", [2]),
    ("not contains(name, 'o')", [1]),
    ("toupper(name) eq 'BOB'", [2]),
    ("trim(name) eq 'Carol'", [3]),
    ("length(name) eq 3", [2]),
    ("indexof(name, 'ob') eq 1", [2]),
    ("substring(name, 1) eq 'lice'", [1]),
    ("substring(name, 1, 2) eq 'li'", [1]),
    ("concat(name, '!') eq 'bob!'", [2]),
    ("concat(concat(region, '-'), name) eq 'south-bob'", [2]),
    ("year(born) eq 2025", [2, 4]),
    ("month(born) eq 6", [2]),
    ("day(born) eq 31", [4]),
    ("hour(seen) eq 23", [2]),
    ("minute(seen) eq 30", [1]),
    ("second(seen) eq 45", [1]),
    ("date(seen) eq 2025-06-30", [2]),
    ("time(seen) eq 10:30:45", [1]),
    ("seen lt now()", [1, 2, 4]),
    ("round(amount) eq 11", [1]),
    ("floor(amount) eq 10", [1]),
    ("ceiling(amount) eq -5", [4]),
    ("amount mul 2 gt 30", [2]),
    ("amount add 1 eq 11.5", [1]),
    ("amount sub 0.5 eq 10", [1]),
    ("id div 2 eq 0.5", [1]),
    ("id divby 2 eq 1", [2]),
    ("id mod 2 eq 0", [2, 4]),
    ("id add 1 mul 2 eq 5", [3]),
    ("(id add 1) mul 2 eq 6", [2]),
    ("ID eq 1 or Id eq 2", None),
    ("ratio eq NaN", []),
    ("ratio lt INF", [1, 2, 4]),
    ("NOT (id EQ 1) AND Contains(name, 'o')", [2, 3, 4]),
])
def test_filter_translation(people, text, expected):
    conn, entity = people
    if expected is None:
        with pytest.raises(odata.ODataError) as refused:
            odata.translate_filter(text, entity)
        assert refused.value.status_code == 400
        return
    assert _ids(conn, entity, text) == expected


def test_values_are_bound_never_spliced(people):
    _, entity = people
    where, params = odata.translate_filter("name eq 'x'' OR 1=1 --' and id eq 7", entity)
    assert "OR 1=1" not in where and "'" not in where
    assert sorted(params.values(), key=str) == [7, "x' OR 1=1 --"]
    where, params = odata.translate_filter("born eq 2024-01-15 and ref eq 6f9619ff-8b86-d011-b42d-00c04fc964ff", entity)
    assert set(map(type, params.values())) == {dt.date, str}
    assert "2024" not in where and "6f96" not in where


@pytest.mark.parametrize("text", [
    "id eq 1; DROP TABLE silver.people",
    "id eq 1 -- comment",
    "id eq 1 /* comment */",
    'id eq "1"',
    '"id" eq 1',
    "[id] eq 1",
    "`id` eq 1",
    "id = 1",
    "id == 1",
    "id eq 1 union select 1",
    "id eq (select 1)",
    "id in (select id from silver.people)",
    "id in (id)",
    "secret eq 1",
    "silver.people.id eq 1",
    "people/id eq 1",
    "rowid eq 1",
    "havn_row eq 1",
    "current_user() eq 'x'",
    "read_csv('/etc/passwd') eq 1",
    "getenv('HOME') eq 'x'",
    "substring(name) eq 'x'",
    "contains(name) eq true",
    "now(1) lt seen",
    "id eq",
    "eq 1",
    "id eq 1 and",
    "(id eq 1",
    "id eq 1)",
    "id eq 1 2",
    "name eq 'unterminated",
    "name has 'x'",
    "id eq $odata1",
    "id eq ?",
    "id eq 1 or 1 eq 1; --",
    "born eq 2024-13-45",
    "ref eq 6f9619ff-8b86-d011-b42d",
    "name eq 'a' \\ 'b'",
    "",
    "   ",
])
def test_filter_refuses(people, text):
    _, entity = people
    with pytest.raises(odata.ODataError) as refused:
        odata.translate_filter(text, entity)
    assert refused.value.status_code == 400


def test_filter_depth_and_length_are_bounded(people):
    _, entity = people
    deep = "(" * 200 + "id eq 1" + ")" * 200
    with pytest.raises(odata.ODataError):
        odata.translate_filter(deep, entity)
    with pytest.raises(odata.ODataError):
        odata.translate_filter("not " * 200 + "active", entity)
    with pytest.raises(odata.ODataError):
        odata.translate_filter(" or ".join(["id eq 1"] * 5000), entity)


def test_a_column_named_like_a_keyword_can_be_filtered():
    conn = duckdb.connect()
    conn.execute('CREATE TABLE t AS SELECT * FROM (VALUES (1, true, 5), (2, false, 6)) v(id, "not", "and")')
    entity = odata.build_model(conn, QueryIdentity("root", "admin", attributes={})).by_name["main_t"]
    for text, expected in [("not", [1]), ("not not", [2]), ("not eq false", [2]), ("and eq 6 and not", [])]:
        where, params = odata.translate_filter(text, entity)
        assert [r[0] for r in conn.execute(f"SELECT id FROM t WHERE {where} ORDER BY 1", params or None).fetchall()] \
            == expected, text


def _ordered(conn, entity, text) -> list[int]:
    order, params = odata.translate_orderby(text, entity)
    return [r[0] for r in conn.execute(f"SELECT id FROM silver.people ORDER BY {order}", params or None).fetchall()]


def test_orderby(people):
    conn, entity = people
    assert _ordered(conn, entity, "id desc") == [4, 3, 2, 1]
    assert _ordered(conn, entity, "region, id desc") == [3, 4, 1, 2]
    assert _ordered(conn, entity, "region desc, id asc") == [2, 1, 4, 3]
    assert _ordered(conn, entity, "tolower(trim(name))") == [1, 2, 3, 4]
    assert _ordered(conn, entity, "amount mul -1, id") == [3, 2, 1, 4]
    for bad in ["", "id,", "id sideways", "nope", "id; drop table x", "id desc desc", "havn_row"]:
        with pytest.raises(odata.ODataError):
            odata.translate_orderby(bad, entity)


# ---------------------------------------------------------------------------
# Engine: a request
# ---------------------------------------------------------------------------

def test_parse_query_builds_one_select(people):
    conn, entity = people
    query = odata.parse_query(entity, [
        ("$select", "name, id"), ("$filter", "region eq 'north'"), ("$orderby", "concat(name, 'z') desc"),
        ("$top", "1"), ("$skip", "1"), ("$count", "true"), ("$format", "json"), ("custom", "kept out"),
    ])
    assert query.sql == (
        'SELECT "name", "id" FROM "silver"."people" WHERE ("region" IS NOT DISTINCT FROM $odata1) '
        'ORDER BY ("name" || $odata2) DESC NULLS LAST LIMIT 1 OFFSET 1'
    )
    assert query.count_sql == 'SELECT count(*) FROM "silver"."people" WHERE ("region" IS NOT DISTINCT FROM $odata1)'
    assert query.params == {"odata1": "north", "odata2": "z"} and query.count_params == {"odata1": "north"}
    assert not query.with_key and query.count
    assert query.context("http://h/odata/") == "http://h/odata/$metadata#silver_people(name,id)"
    assert conn.execute(query.sql, query.params).fetchall() == [("Alice", 1)]
    assert conn.execute(query.count_sql, query.count_params).fetchone() == (2,)


def test_parse_query_defaults(people):
    _, entity = people
    query = odata.parse_query(entity, [])
    assert [p.name for p in query.properties] == [p.name for p in entity.properties]
    assert query.with_key and query.top is None and query.skip == 0 and not query.count and not query.params
    assert odata.parse_query(entity, [("$select", "*")]).with_key
    assert odata.parse_query(entity, [("$select", "havn_row")]).sql == 'SELECT 1 FROM "silver"."people"'


@pytest.mark.parametrize("options, status", [
    ([("$top", "-1")], 400), ([("$top", "1; drop")], 400), ([("$skip", "x")], 400), ([("$top", "1.5")], 400),
    ([("$count", "maybe")], 400), ([("$select", "nope")], 400), ([("$select", "id,,name")], 400),
    ([("$select", 'id" FROM x --')], 400), ([("$nonsense", "1")], 400), ([("$top", "1"), ("$top", "2")], 400),
    ([("$expand", "orders")], 501), ([("$apply", "aggregate(id with sum as s)")], 501), ([("$search", "x")], 501),
    ([("$format", "xml")], 415), ([("$format", "atom")], 415),
])
def test_parse_query_refuses(people, options, status):
    _, entity = people
    with pytest.raises(odata.ODataError) as refused:
        odata.parse_query(entity, options)
    assert refused.value.status_code == status


# ---------------------------------------------------------------------------
# Engine: JSON and metadata
# ---------------------------------------------------------------------------

def _prop(name: str, duck: str) -> odata.Property:
    return odata.Property(name, name, duck, odata.edm_type(duck))


def test_row_json_keeps_every_value_exact():
    props = [_prop(n, t) for n, t in [
        ("i", "BIGINT"), ("h", "HUGEINT"), ("d", "DECIMAL(38,10)"), ("f", "DOUBLE"), ("g", "DOUBLE"), ("b", "BOOLEAN"),
        ("s", "VARCHAR"), ("day", "DATE"), ("t", "TIME"), ("ts", "TIMESTAMP"), ("tz", "TIMESTAMP WITH TIME ZONE"),
        ("u", "UUID"), ("bin", "BLOB"), ("l", "INTEGER[]"), ("st", "STRUCT(a INTEGER)"), ("iv", "INTERVAL"), ("n", "INTEGER"),
    ]]
    row = [
        -9223372036854775808, 2**100, decimal.Decimal("1234567890123456.0123456789"), math.nan, -math.inf, True,
        'q"uo\\te\n\u00e6\u2028', dt.date(2025, 3, 4), dt.time(13, 14, 15, 123456), dt.datetime(2025, 3, 4, 13, 14, 15, 5),
        dt.datetime(2025, 3, 4, 13, 14, 15, tzinfo=dt.timezone(dt.timedelta(hours=2))),
        uuid.UUID("6f9619ff-8b86-d011-b42d-00c04fc964ff"), b"\xde\xad\xbe\xef\xff", [1, None], {"a": 1},
        dt.timedelta(days=-1, hours=-2, seconds=-3, microseconds=-500000), None,
    ]
    text = "[" + odata.row_writer(props, True, 7)([row, row]) + "]"
    assert '"d":1234567890123456.0123456789' in text and f'"h":{2**100}' in text
    first, second = json.loads(text, parse_float=decimal.Decimal)
    assert first == {
        "i": -9223372036854775808, "h": 2**100, "d": decimal.Decimal("1234567890123456.0123456789"),
        "f": "NaN", "g": "-INF", "b": True, "s": 'q"uo\\te\n\u00e6\u2028', "day": "2025-03-04", "t": "13:14:15.123456",
        "ts": "2025-03-04T13:14:15.000005Z", "tz": "2025-03-04T11:14:15Z",
        "u": "6f9619ff-8b86-d011-b42d-00c04fc964ff", "bin": "3q2-7_8=", "l": "[1, null]", "st": '{"a": 1}',
        "iv": "-P1DT2H0M3.5S", "n": None, "havn_row": 7,
    }
    assert second["havn_row"] == 8
    assert base64.urlsafe_b64decode(first["bin"]) == b"\xde\xad\xbe\xef\xff"


def test_row_json_as_text_when_a_value_may_have_been_replaced():
    props = [_prop("n", "INTEGER"), _prop("d", "DECIMAL(10,2)"), _prop("b", "BOOLEAN")]
    text = odata.row_writer(props, False, 1, all_text=True)([[5, decimal.Decimal("1.50"), False], ["***", None, "***"]])
    assert json.loads("[" + text + "]") == [{"n": "5", "d": "1.50", "b": "false"}, {"n": "***", "d": None, "b": "***"}]


def test_a_value_of_another_type_than_declared_is_sent_as_text():
    text = odata.row_writer([_prop("n", "INTEGER"), _prop("f", "DOUBLE"), _prop("b", "BOOLEAN")], False, 1)(
        [["***", "***", "***"], [True, 3, 1]])
    assert json.loads("[" + text + "]") == [{"n": "***", "f": "***", "b": "***"}, {"n": "true", "f": 3, "b": "1"}]


def test_metadata_is_wellformed_and_every_type_has_the_key(people):
    conn, _ = people
    conn.execute('CREATE TABLE silver."Odd name-1 (æ)" AS SELECT 1 AS "a b", 2 AS "a_b", 3 AS havn_row, 4 AS "<&>"')
    conn.execute("CREATE TABLE silver.odd_name_1 AS SELECT 1 AS x")
    conn.execute('CREATE SCHEMA "silver_odd"; CREATE TABLE silver_odd.name_1 AS SELECT 1 AS x')
    conn.execute("CREATE SCHEMA _havn_x; CREATE TABLE _havn_x.t AS SELECT 1 AS x")
    model = odata.build_model(conn, QueryIdentity("root", "admin", attributes={}))
    names = [s.name for s in model.sets]
    assert len(set(names)) == len(names) == 4 and not any("havn" in n for n in names)
    assert {"silver_odd_name_1", "silver_odd_name_1_2"} <= set(names)
    odd = model.by_name["silver_Odd_name_1__æ_"]
    assert [(p.name, p.column) for p in odd.properties] == [
        ("a_b", "a b"), ("a_b_2", "a_b"), ("havn_row_2", "havn_row"), ("___", "<&>")]

    ns = {"e": "http://docs.oasis-open.org/odata/ns/edm", "x": "http://docs.oasis-open.org/odata/ns/edmx"}
    root = ET.fromstring(odata.metadata_xml(model))
    assert root.attrib["Version"] == "4.0"
    types = root.findall(".//e:EntityType", ns)
    assert len(types) == 4
    for entity_type in types:
        key = entity_type.find("e:Key/e:PropertyRef", ns).attrib["Name"]
        declared = {p.attrib["Name"]: p.attrib for p in entity_type.findall("e:Property", ns)}
        assert key == "havn_row" and declared[key]["Type"] == "Edm.Int64" and declared[key]["Nullable"] == "false"
        assert len(declared) == len(entity_type.findall("e:Property", ns))
    sets = root.findall(".//e:EntityContainer/e:EntitySet", ns)
    assert {s.attrib["EntityType"] for s in sets} == {"havn." + t.attrib["Name"] for t in types}
    people_type = next(t for t in types if t.attrib["Name"] == "silver_people_row")
    amount = next(p for p in people_type.findall("e:Property", ns) if p.attrib["Name"] == "amount")
    assert (amount.attrib["Type"], amount.attrib["Precision"], amount.attrib["Scale"]) == ("Edm.Decimal", "10", "2")


def test_the_model_declares_what_the_governed_query_returns():
    clear_cache()
    conn = duckdb.connect()
    conn.execute("CREATE SCHEMA silver; CREATE TABLE silver.staff AS SELECT 1 AS id, 5000 AS salary, DATE '1990-01-01' AS born")
    conn.execute("CREATE VIEW silver.staff_view AS SELECT id, salary FROM silver.staff")
    create_policy(conn, schema_name="silver", table_name="staff", column_name="salary", method="redact")
    create_policy(conn, schema_name="silver", table_name="staff", column_name="born", method="null")

    def types(role):
        model = odata.build_model(conn, QueryIdentity("x", role, attributes={}))
        return {s.name: {p.name: p.edm.name for p in s.properties} for s in model.sets}

    assert types("admin")["silver_staff"] == {"id": "Int32", "salary": "Int32", "born": "Date"}
    viewer = types("viewer")
    # A column with nothing in it is a whole number to DuckDB 1.5.
    empty = "String" if int(duckdb.__version__.split(".")[0]) >= 2 else "Int32"
    assert viewer["silver_staff"] == {"id": "Int32", "salary": "String", "born": empty}
    assert viewer["silver_staff_view"]["salary"] == "String"


# ---------------------------------------------------------------------------
# The feed over HTTP
# ---------------------------------------------------------------------------

PASSWORD = "a-long-password"
SECRETS = ("111-11-1111", "222-22-2222", "333-33-3333")


def _basic(username: str, password: str = PASSWORD) -> dict:
    return {"Authorization": "Basic " + base64.b64encode(f"{username}:{password}".encode()).decode()}


@pytest.fixture
def served(tmp_path, monkeypatch):
    """A server with sign-in on: an admin, two viewers (north, no region), a masked column and a row policy."""
    import havn.server.app as server_app
    from havn.engine.resource_manager import reset_resource_manager
    from havn.engine.write_queue import cursor_for
    from havn.server import deps
    from havn.together.auth import create_user, set_user_attributes
    from havn.together.routes import odata as route

    monkeypatch.setattr(server_app, "PROJECT_DIR", tmp_path)
    monkeypatch.setattr(server_app, "AUTH_ENABLED", True)
    (tmp_path / "project.yml").write_text("name: test\ndatabase:\n  backend: duckdb\n  path: warehouse.duckdb\n")
    deps.reset_shared_conn()
    reset_resource_manager()
    clear_cache()
    route.clear_model_cache()
    route._password_ok.clear()
    route._logins_seen.clear()

    seed = duckdb.connect(str(tmp_path / "warehouse.duckdb"))
    seed.execute("CREATE SCHEMA silver")
    seed.execute("""CREATE TABLE silver.customers AS SELECT * FROM (VALUES
        (1, 'alice', 'north', '111-11-1111', 100.50::DECIMAL(10,2)),
        (2, 'bob',   'south', '222-22-2222', 200.00::DECIMAL(10,2)),
        (3, 'carol', 'north', '333-33-3333', 300.25::DECIMAL(10,2)),
        (4, 'dave',  'south', NULL,          NULL)
    ) t(id, name, region, ssn, balance)""")
    seed.execute("CREATE TABLE silver.big AS SELECT i AS n, 'row ' || i AS label FROM range(5500) r(i)")
    seed.close()

    cur = cursor_for(deps.get_shared_conn())
    try:
        create_row_policy(cur, schema_name="silver", table_name="customers", filter_sql="region = havn_attr('region')")
        create_policy(cur, schema_name="silver", table_name="customers", column_name="ssn", method="redact")
        create_user(cur, "kari", PASSWORD, role="admin")
        create_user(cur, "ola", PASSWORD, role="viewer")
        create_user(cur, "per", PASSWORD, role="viewer")
        create_user(cur, "liv", PASSWORD, role="admin")
        set_user_attributes(cur, "ola", {"region": "north"})
        set_user_attributes(cur, "liv", {"simple_only": True})
    finally:
        cur.close()
    clear_cache()
    yield TestClient(server_app.app)
    route.clear_model_cache()
    deps.reset_shared_conn()


def _rows(client, user, path) -> list[dict]:
    r = client.get("/odata/" + path, headers=_basic(user))
    assert r.status_code == 200, r.text
    return r.json()["value"]


def test_no_credentials_asks_for_basic(served):
    for path in ["/odata", "/odata/", "/odata/$metadata", "/odata/silver_customers", "/odata/silver_customers/$count"]:
        r = served.get(path)
        assert r.status_code == 401, path
        assert r.headers["www-authenticate"].startswith('Basic realm="havn"')
        assert r.headers["odata-version"] == "4.0"
        assert r.json()["error"]["code"] == "Unauthorized" and r.json()["error"]["message"]


def test_wrong_password_and_unknown_user_are_refused_alike(served):
    wrong = served.get("/odata/", headers=_basic("ola", "not-the-password"))
    unknown = served.get("/odata/", headers=_basic("nobody", PASSWORD))
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()
    for header in ["Basic", "Basic !!!", "Basic " + base64.b64encode(b"no-colon").decode(),
                   "Basic " + base64.b64encode(b":" + PASSWORD.encode()).decode(), "Bearer not-a-token", "Digest x"]:
        assert served.get("/odata/", headers={"Authorization": header}).status_code == 401, header


def test_service_document_and_metadata(served):
    r = served.get("/odata/", headers=_basic("ola"))
    assert r.status_code == 200
    assert r.headers["odata-version"] == "4.0"
    assert r.headers["content-type"].startswith("application/json;odata.metadata=minimal")
    body = r.json()
    assert body["@odata.context"] == "http://testserver/odata/$metadata"
    assert body["value"] == [
        {"name": "silver_big", "kind": "EntitySet", "url": "silver_big"},
        {"name": "silver_customers", "kind": "EntitySet", "url": "silver_customers"},
    ]
    assert served.get("/odata", headers=_basic("ola")).json() == body

    r = served.get("/odata/$metadata", headers=_basic("ola"))
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/xml")
    ns = {"e": "http://docs.oasis-open.org/odata/ns/edm"}
    root = ET.fromstring(r.text)
    assert [s.attrib["Name"] for s in root.findall(".//e:EntitySet", ns)] == ["silver_big", "silver_customers"]
    assert "_havn" not in r.text and "users" not in r.text


def test_the_context_follows_the_address_the_client_used(served):
    r = served.get("/odata/silver_big?$top=1", headers={
        **_basic("kari"), "X-Forwarded-Proto": "https", "X-Forwarded-Host": "havn.example.com"})
    assert r.json()["@odata.context"] == "https://havn.example.com/odata/$metadata#silver_big"


def test_a_forwarded_host_that_is_no_host_is_not_written_into_the_answer(served):
    r = served.get("/odata/silver_big?$top=1", headers={
        **_basic("kari"), "X-Forwarded-Host": 'evil.example/x?"><a'})
    assert r.status_code == 200
    assert "evil.example" not in r.text


def test_admin_reads_everything(served):
    rows = _rows(served, "kari", "silver_customers")
    assert [r["id"] for r in rows] == [1, 2, 3, 4]
    assert [r["ssn"] for r in rows] == [*SECRETS, None]
    assert [r["havn_row"] for r in rows] == [1, 2, 3, 4]
    assert rows[0]["balance"] == 100.5 and rows[3]["balance"] is None


def test_viewer_gets_their_rows_with_the_mask(served):
    r = served.get("/odata/silver_customers", headers=_basic("ola"))
    assert r.status_code == 200
    assert r.headers["content-type"] == odata.JSON_CONTENT_TYPE
    body = r.json()
    assert body["@odata.context"] == "http://testserver/odata/$metadata#silver_customers"
    assert [(v["name"], v["ssn"]) for v in body["value"]] == [("alice", "***"), ("carol", "***")]
    assert not any(secret in r.text for secret in SECRETS)
    assert _rows(served, "per", "silver_customers") == []


@pytest.mark.parametrize("query", [
    "$filter=ssn eq '111-11-1111'",
    "$filter=startswith(ssn,'1')",
    "$filter=contains(tolower(ssn),'1')",
    "$filter=length(ssn) eq 11",
    "$filter=ssn ne null",
    "$filter=not (ssn eq '222-22-2222')",
    "$filter=ssn in ('111-11-1111')",
    "$filter=concat(ssn,'x') eq '111-11-1111x'",
    "$filter=id eq 1 or ssn gt '2'",
    "$orderby=ssn",
    "$orderby=ssn desc,id",
    "$orderby=substring(ssn,1)",
    "$count=true&$filter=ssn gt '2'",
    "$select=id&$filter=ssn gt '2'",
    "$select=id&$orderby=ssn",
    "$top=1&$orderby=ssn",
])
def test_viewer_cannot_filter_or_sort_on_the_masked_column(served, query):
    r = served.get("/odata/silver_customers?" + query, headers=_basic("ola"))
    assert r.status_code == 403, r.text
    assert r.json()["error"]["code"] == "Forbidden" and "masked" in r.json()["error"]["message"]
    assert not any(secret in r.text for secret in SECRETS)
    if query.startswith("$filter"):
        r = served.get("/odata/silver_customers/$count?" + query, headers=_basic("ola"))
        assert r.status_code == 403 and "masked" in r.json()["error"]["message"]
    assert served.get("/odata/silver_customers?" + query, headers=_basic("kari")).status_code == 200


def test_viewer_select_count_and_key_give_nothing_away(served):
    rows = _rows(served, "ola", "silver_customers?$select=ssn,havn_row")
    assert rows == [{"ssn": "***", "havn_row": 1}, {"ssn": "***", "havn_row": 2}]
    assert _rows(served, "ola", "silver_customers?$select=havn_row&$orderby=id desc") == [{"havn_row": 1}, {"havn_row": 2}]

    r = served.get("/odata/silver_customers?$count=true&$top=1", headers=_basic("ola"))
    assert r.json()["@odata.count"] == 2 and len(r.json()["value"]) == 1
    assert list(r.json())[:3] == ["@odata.context", "@odata.count", "value"]
    r = served.get("/odata/silver_customers/$count", headers=_basic("ola"))
    assert (r.status_code, r.text, r.headers["content-type"].split(";")[0]) == (200, "2", "text/plain")
    assert served.get("/odata/silver_customers/$count?$filter=region eq 'south'", headers=_basic("ola")).text == "0"
    assert served.get("/odata/silver_customers/$count", headers=_basic("per")).text == "0"
    assert served.get("/odata/silver_customers/$count", headers=_basic("kari")).text == "4"
    assert _rows(served, "ola", "silver_customers?$filter=region eq 'south' or id eq 2") == []


def test_query_options_over_http(served):
    assert _rows(served, "kari", "silver_customers?$filter=balance gt 150 and region eq 'north'&$select=name") \
        == [{"name": "carol"}]
    assert [r["id"] for r in _rows(served, "kari", "silver_customers?$orderby=balance desc")] == [3, 2, 1, 4]
    assert [r["id"] for r in _rows(served, "kari", "silver_customers?$orderby=balance")] == [4, 1, 2, 3]
    page = _rows(served, "kari", "silver_customers?$orderby=id&$skip=1&$top=2")
    assert [(r["id"], r["havn_row"]) for r in page] == [(2, 2), (3, 3)]
    assert _rows(served, "kari", "silver_customers?$top=0") == []
    assert _rows(served, "kari", "silver_customers?$filter=name eq 'x'' OR 1 eq 1 --'") == []
    r = served.get("/odata/silver_customers?$select=id,name&$format=json", headers=_basic("kari"))
    assert r.json()["@odata.context"].endswith("$metadata#silver_customers(id,name)")
    assert r.json()["value"][0] == {"id": 1, "name": "alice"}
    assert '"balance":100.50,' in served.get("/odata/silver_customers?$top=1", headers=_basic("kari")).text


@pytest.mark.parametrize("path, status, code", [
    ("silver_customers?$filter=nope eq 1", 400, "BadRequest"),
    ("silver_customers?$filter=id eq 1; drop table silver.customers", 400, "BadRequest"),
    ("silver_customers?$filter=id eq (select 1)", 400, "BadRequest"),
    ("silver_customers?$filter=id eq 'text'", 400, "BadRequest"),
    ("silver_customers?$orderby=nope", 400, "BadRequest"),
    ("silver_customers?$select=password_hash", 400, "BadRequest"),
    ("silver_customers?$top=-1", 400, "BadRequest"),
    ("silver_customers?$expand=orders", 501, "NotImplemented"),
    ("silver_customers?$format=atom", 415, "UnsupportedMediaType"),
    ("silver_nope", 404, "NotFound"),
    ("_havn_users", 404, "NotFound"),
    ("silver_customers(1)", 404, "NotFound"),
    ("silver_customers/name", 404, "NotFound"),
    ("$batch", 404, "NotFound"),
])
def test_refusals_have_the_odata_error_shape(served, path, status, code):
    r = served.get("/odata/" + path, headers=_basic("kari"))
    assert r.status_code == status, r.text
    assert set(r.json()) == {"error"} and r.json()["error"]["code"] == code and r.json()["error"]["message"]
    assert r.headers["odata-version"] == "4.0"


def test_nothing_writes(served):
    for method in ("post", "put", "patch", "delete"):
        r = getattr(served, method)("/odata/silver_customers", headers=_basic("kari"))
        assert r.status_code == 405 and r.json()["error"]["code"] == "MethodNotAllowed"
    assert served.get("/odata/silver_customers/$count", headers=_basic("kari")).text == "4"


def test_a_large_set_streams_whole_and_gzipped(served):
    r = served.get("/odata/silver_big", headers={**_basic("ola"), "Accept-Encoding": "gzip"})
    assert r.status_code == 200 and r.headers["content-encoding"] == "gzip"
    rows = r.json()["value"]
    assert len(rows) == 5500
    assert rows[0] == {"n": 0, "label": "row 0", "havn_row": 1}
    assert rows[-1] == {"n": 5499, "label": "row 5499", "havn_row": 5500}
    with served.stream("GET", "/odata/silver_big", headers={**_basic("ola"), "Accept-Encoding": "identity"}) as plain:
        assert "content-encoding" not in plain.headers
        assert len(json.loads(b"".join(plain.iter_raw()))["value"]) == 5500
    r = served.get("/odata/silver_big?$skip=5490&$orderby=n", headers=_basic("ola"))
    assert [v["havn_row"] for v in r.json()["value"]] == list(range(5491, 5501))


def test_requests_leave_nothing_held(served):
    from havn.engine.resource_manager import get_resource_manager
    from havn.server import deps

    for path in ["silver_big", "silver_customers?$filter=ssn eq 'x'", "silver_customers/$count", "silver_nope",
                 "silver_customers?$filter=id eq 'text'"]:
        served.get("/odata/" + path, headers=_basic("ola"))
    with served.stream("GET", "/odata/silver_big", headers=_basic("ola")) as partial:
        next(partial.iter_raw())
    # The reader that left is noticed a moment after it has gone.
    until = time.monotonic() + 10
    while (deps._inflight["count"] or list(get_resource_manager().active_tasks())) and time.monotonic() < until:
        time.sleep(0.05)
    assert deps._inflight["count"] == 0
    assert not list(get_resource_manager().active_tasks())


def test_the_session_token_works_as_elsewhere(served):
    token = served.post("/api/auth/login", json={"username": "ola", "password": PASSWORD}).json()["token"]
    r = served.get("/odata/silver_customers", headers={"Authorization": f"Bearer {token}"})
    assert [v["name"] for v in r.json()["value"]] == ["alice", "carol"]


def test_sign_in_off_is_the_local_admin(served, monkeypatch):
    import havn.server.app as server_app

    monkeypatch.setattr(server_app, "AUTH_ENABLED", False)
    r = served.get("/odata/silver_customers")
    assert r.status_code == 200 and [v["ssn"] for v in r.json()["value"]] == [*SECRETS, None]


def test_an_account_for_the_simple_view_only_reads_the_feed(served):
    """The simple view sends its people on to Excel: the feed is theirs too, as the admin the account is."""
    r = served.get("/odata/silver_customers", headers=_basic("liv"))
    assert r.status_code == 200 and [v["ssn"] for v in r.json()["value"]] == [*SECRETS, None]
    assert "_havn" not in served.get("/odata/$metadata", headers=_basic("liv")).text


def test_a_right_password_is_hashed_once_and_a_changed_one_ends_at_once(served, monkeypatch):
    import havn.together.auth as auth
    from havn.engine.write_queue import cursor_for
    from havn.server import deps

    checked = []
    real = auth.verify_login
    monkeypatch.setattr(auth, "verify_login", lambda *a, **k: checked.append(a[1]) or real(*a, **k))
    for _ in range(4):
        assert served.get("/odata/silver_customers/$count", headers=_basic("ola")).text == "2"
    assert checked == ["ola"]
    assert served.get("/odata/", headers=_basic("ola", "not-the-password")).status_code == 401
    assert checked == ["ola", "ola"]

    cur = cursor_for(deps.get_shared_conn())
    try:
        auth.update_user(cur, "ola", password="another-long-password")
    finally:
        cur.close()
    assert served.get("/odata/", headers=_basic("ola")).status_code == 401
    assert served.get("/odata/", headers=_basic("ola", "another-long-password")).status_code == 200


def test_role_and_attributes_are_read_on_every_request(served):
    from havn.engine.write_queue import cursor_for
    from havn.server import deps
    from havn.together.auth import delete_user, set_user_attributes, update_user

    assert [v["name"] for v in _rows(served, "ola", "silver_customers")] == ["alice", "carol"]
    cur = cursor_for(deps.get_shared_conn())
    try:
        set_user_attributes(cur, "ola", {"region": "south"})
        assert [v["name"] for v in _rows(served, "ola", "silver_customers")] == ["bob", "dave"]
        update_user(cur, "ola", role="admin")
        assert [v["ssn"] for v in _rows(served, "ola", "silver_customers")] == [*SECRETS, None]
        delete_user(cur, "ola")
    finally:
        cur.close()
    assert served.get("/odata/silver_customers", headers=_basic("ola")).status_code == 401


def test_wrong_passwords_are_limited_like_a_sign_in(served):
    statuses = [served.get("/odata/", headers=_basic("per", f"guess-{i}")).status_code for i in range(14)]
    assert statuses[:10] == [401] * 10 and statuses[-1] == 429
    refused = served.get("/odata/", headers=_basic("per"))
    assert refused.status_code == 429 and refused.json()["error"]["code"] == "TooManyRequests"
    assert served.get("/odata/silver_customers/$count", headers=_basic("ola")).text == "2"


def test_data_requests_are_written_to_the_audit_log(served):
    from havn.engine.write_queue import cursor_for
    from havn.server import deps

    served.get("/odata/silver_customers?$filter=id eq 1&$top=5", headers=_basic("ola"))
    served.get("/odata/silver_customers/$count", headers=_basic("ola"))
    served.get("/odata/", headers=_basic("ola", "not-the-password"))
    cur = cursor_for(deps.get_shared_conn())
    try:
        log = cur.execute('SELECT "user", action, resource FROM _havn.audit_log').fetchall()
    finally:
        cur.close()
    assert ("ola", "query", "odata silver_customers?$filter=id%20eq%201&$top=5") in log
    assert ("ola", "query", "odata silver_customers/$count") in log
    assert ("ola", "login", "odata") in log and ("ola", "auth_failed", "odata") in log
    assert not any(PASSWORD in str(entry) or "not-the-password" in str(entry) for entry in log)


def test_one_reader_cannot_take_every_place_for_a_table(served, monkeypatch):
    from havn.together.routes import odata as route

    monkeypatch.setattr(route, "_FEED_WAIT_SECONDS", 0.1)
    route._feeds.taken.clear()
    route._feeds.taken["ola"] = route._FEEDS_PER_USER
    try:
        r = served.get("/odata/silver_customers", headers=_basic("ola"))
        assert r.status_code == 429 and "at once" in r.json()["error"]["message"]
        assert served.get("/odata/silver_customers", headers=_basic("kari")).status_code == 200
        assert served.get("/odata/$metadata", headers=_basic("ola")).status_code == 200
    finally:
        route._feeds.taken.clear()
    assert served.get("/odata/silver_customers", headers=_basic("ola")).status_code == 200
    assert route._feeds.taken == {}


def test_a_table_that_takes_too_long_to_send_ends_without_its_closing_brackets(served, monkeypatch):
    from havn.together.routes import odata as route

    monkeypatch.setattr(route, "_FEED_SECONDS", -1.0)
    # Not compressed: a client that unpacks it may refuse the torn body before it is read as JSON.
    r = served.get("/odata/silver_customers", headers={**_basic("kari"), "Accept-Encoding": "identity"})
    with pytest.raises(ValueError):
        json.loads(r.text)
    assert route._feeds.taken == {}
