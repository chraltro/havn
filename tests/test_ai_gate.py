"""The AI gate: visibility, detectors, model input and error scrubbing."""

from __future__ import annotations

import json
from dataclasses import replace

import duckdb
import pytest

from havn.engine.ai import gate
from havn.engine.database import ensure_meta_table


@pytest.fixture
def conn(tmp_path):
    db = duckdb.connect(str(tmp_path / "w.duckdb"))
    ensure_meta_table(db)
    db.execute("CREATE SCHEMA landing")
    db.execute(
        "CREATE TABLE landing.people (id INTEGER, city VARCHAR, email VARCHAR, "
        "amount DECIMAL(18,2), born DATE)"
    )
    db.execute(
        "INSERT INTO landing.people VALUES "
        "(1, 'Bergen', 'kari@example.com', 10.50, DATE '1980-01-02'), "
        "(2, 'Oslo', 'ola@example.com', 20.00, DATE '1990-03-04'), "
        "(3, 'Tromsø', NULL, 30.25, DATE '2000-05-06')"
    )
    yield db
    db.close()


class _Recorder:
    """Wraps a connection and records every SQL statement run on it."""

    def __init__(self, conn):
        self._conn = conn
        self.sql: list[str] = []

    def execute(self, sql, *args, **kwargs):
        self.sql.append(sql)
        return self._conn.execute(sql, *args, **kwargs)

    def __getattr__(self, name):
        return getattr(self._conn, name)


def test_tables_exist_after_ensure(conn):
    names = {r[0] for r in conn.execute(
        "SELECT table_name FROM duckdb_tables() WHERE schema_name = '_havn'"
    ).fetchall()}
    assert {"ai_column_visibility", "ai_calls"} <= names


def test_undecided_column_is_hidden(conn):
    assert gate.get_visibility(conn, "landing", "people") == {}
    assert gate.hidden_columns(conn, "landing", "people")["city"] == "undecided"
    gate.set_visibility(conn, "landing", "people", {"city": True, "email": False}, "kari")
    assert gate.get_visibility(conn, "landing", "people") == {"city": True, "email": False}
    hidden = gate.hidden_columns(conn, "landing", "people")
    assert "city" not in hidden
    assert hidden["email"] == "chosen"
    assert hidden["id"] == "undecided"


def test_set_visibility_upserts_and_audits(conn):
    gate.set_visibility(conn, "LANDING", "People", {"City": True}, "kari")
    gate.set_visibility(conn, "landing", "people", {"city": False}, "ola")
    rows = conn.execute(
        "SELECT schema_name, table_name, column_name, visible, decided_by "
        "FROM _havn.ai_column_visibility"
    ).fetchall()
    assert rows == [("landing", "people", "city", False, "ola")]
    audits = conn.execute(
        "SELECT count(*) FROM _havn.audit_log WHERE action = 'ai_visibility_change'"
    ).fetchall()[0][0]
    assert audits == 2


def test_no_decisions_means_no_samples_and_no_sample_query(conn):
    rec = _Recorder(conn)
    ctx = gate.table_context(rec, "landing", "people", 5)
    assert ctx["sample_rows"] == []
    assert not any("LIMIT 5" in s for s in rec.sql)
    for col in ctx["columns"]:
        assert col["visible"] is False
        assert set(col) == {"name", "type", "visible", "null_fraction", "distinct"}


def test_samples_contain_only_visible_columns_named_one_by_one(conn, monkeypatch):
    gate.set_visibility(conn, "landing", "people", {"city": True, "amount": True, "email": False}, "kari")
    seen: list[str] = []
    from havn.engine import governed_query

    real = governed_query.run_governed_query

    def spy(c, sql, identity, **kw):
        seen.append(sql)
        assert identity == gate.AI_IDENTITY
        return real(c, sql, identity, **kw)

    monkeypatch.setattr(governed_query, "run_governed_query", spy)
    ctx = gate.table_context(conn, "landing", "people", 2)
    statistics, samples = seen
    assert '"email"' not in samples and 'min("email")' not in statistics and 'max("born")' not in statistics
    assert '"city", "amount"' in samples and "*" not in samples and "LIMIT 2" in samples
    assert len(ctx["sample_rows"]) == 2
    for row in ctx["sample_rows"]:
        assert set(row) == {"city", "amount"}
    by = {c["name"]: c for c in ctx["columns"]}
    assert by["amount"]["min"] == 10.5 and by["amount"]["max"] == 30.25
    assert "min" not in by["city"]  # not numeric or a date
    assert "min" not in by["born"] and "min" not in by["email"]  # hidden
    assert by["email"]["null_fraction"] == pytest.approx(1 / 3, abs=1e-3)
    assert ctx["row_count"] == 3


def test_column_added_after_review_stays_out_until_decided(conn):
    """A column that appears after column_review (a reload with a new field)
    has no decision, so it is hidden: no samples, no min or max. Only a saved
    decision lets it in."""
    gate.set_visibility(conn, "landing", "people",
                        {"id": True, "city": True, "email": False, "amount": True, "born": True}, "kari")
    conn.execute("ALTER TABLE landing.people ADD COLUMN note VARCHAR")
    conn.execute("ALTER TABLE landing.people ADD COLUMN score INTEGER")
    conn.execute("UPDATE landing.people SET note = 'LATEnote' || id, score = 900 + id")

    ctx = gate.table_context(conn, "landing", "people", 3)
    by_name = {c["name"]: c for c in ctx["columns"]}
    assert by_name["note"]["visible"] is False and by_name["score"]["visible"] is False
    assert "min" not in by_name["score"] and "max" not in by_name["score"]
    assert ctx["sample_rows"] and all(set(r) == {"id", "city", "amount", "born"} for r in ctx["sample_rows"])
    assert "LATEnote" not in repr(ctx) and "901" not in repr(ctx)

    gate.set_visibility(conn, "landing", "people", {"note": True}, "kari")
    ctx = gate.table_context(conn, "landing", "people", 3)
    assert all("note" in r and "score" not in r for r in ctx["sample_rows"])
    assert "LATEnote1" in repr(ctx)


def test_string_samples_are_cut(conn):
    conn.execute("CREATE TABLE landing.notes (body VARCHAR)")
    conn.execute("INSERT INTO landing.notes VALUES (?)", ["x" * 300])
    gate.set_visibility(conn, "landing", "notes", {"body": True}, "kari")
    ctx = gate.table_context(conn, "landing", "notes", 5)
    assert len(ctx["sample_rows"][0]["body"]) == gate.SAMPLE_STRING_CHARS


def test_a_column_a_policy_blanks_out_is_not_said_to_be_empty(conn):
    from havn.engine.masking import create_policy

    create_policy(conn, schema_name="landing", table_name="people", column_name="amount", method="null", exempted_roles=["admin"])
    by = {c["name"]: c for c in gate.table_context(conn, "landing", "people", 3)["columns"]}
    assert by["amount"]["visible"] is False
    assert "null_fraction" not in by["amount"] and "distinct" not in by["amount"]


def test_masking_applies_to_role_ai(conn):
    from havn.engine.masking import create_policy

    create_policy(
        conn, schema_name="landing", table_name="people", column_name="city",
        method="redact", exempted_roles=["admin", "editor", "viewer"],
    )
    gate.set_visibility(conn, "landing", "people", {"city": True}, "kari")
    ctx = gate.table_context(conn, "landing", "people", 5)
    assert ctx["sample_rows"] == []
    assert next(c for c in ctx["columns"] if c["name"] == "city")["visible"] is False


# --- detectors -------------------------------------------------------------


def _reasons(conn, schema, table):
    return {d["column"]: d["reason"] for d in gate.detect_columns(conn, schema, table)}


def test_name_person_detector(conn):
    conn.execute("CREATE TABLE landing.staff (first_name VARCHAR, kontakt VARCHAR, city VARCHAR)")
    conn.execute("CREATE TABLE landing.product (product_name VARCHAR)")
    r = _reasons(conn, "landing", "staff")
    assert r["first_name"] == "name_person" and r["kontakt"] == "name_person"
    assert r["city"] is None
    assert _reasons(conn, "landing", "product")["product_name"] is None


@pytest.mark.parametrize("table", [
    "employee", "employees", "ansatte", "contact", "contacts", "kontaktpersoner",
    "customer_contacts", "kunde_kontakt", "firma_ansatte", "supplier_contact",
    "account_users", "organization_members",
    # A customer, a supplier or a company can be a person or carry an owner's name.
    "customer", "kunde", "supplier", "leverandor", "vendor", "company", "firma",
    # Whose the thing is stands last, or a word that only begins as one.
    "avdeling_ansatte", "vare_leverandor", "bygutter",
])
def test_names_on_people_tables_are_hidden(conn, table):
    """The business-table exemption never covers a table that can hold people,
    even one whose name also holds a business word."""
    conn.execute(f"CREATE TABLE landing.{table} (name VARCHAR, first_name VARCHAR, last_name VARCHAR, city VARCHAR)")
    r = _reasons(conn, "landing", table)
    assert r["name"] == r["first_name"] == r["last_name"] == "name_person", (table, r)
    assert r["city"] is None


@pytest.mark.parametrize("table", ["product", "ledger_account", "konto", "organization", "organisation",
                                   "vare", "varer", "avdelinger", "ordresystem_vare", "project_categories"])
def test_bare_name_on_business_tables_is_shown(conn, table):
    conn.execute(f"CREATE TABLE landing.{table} (name VARCHAR, contact_name VARCHAR, first_name VARCHAR)")
    r = _reasons(conn, "landing", table)
    assert r["name"] is None, (table, r)
    assert r["contact_name"] == r["first_name"] == "name_person", (table, r)


def test_name_contact_detector(conn):
    conn.execute("CREATE TABLE landing.clients (postal_address VARCHAR, account_number VARCHAR, amount INTEGER)")
    conn.execute("CREATE TABLE landing.ledger_posting (account_number INTEGER)")
    r = _reasons(conn, "landing", "clients")
    assert r["postal_address"] == "name_contact" and r["account_number"] == "name_contact"
    assert r["amount"] is None
    assert _reasons(conn, "landing", "ledger_posting")["account_number"] is None


def test_value_email_detector(conn):
    conn.execute("CREATE TABLE landing.a (x VARCHAR, y VARCHAR)")
    conn.execute(
        "INSERT INTO landing.a VALUES ('a@example.com', 'abc'), ('b@example.com', 'def'), "
        "('c@example.no', 'ghi'), ('not an email', 'jkl')"
    )
    r = _reasons(conn, "landing", "a")
    assert r["x"] == "value_email" and r["y"] is None


def test_value_phone_detector(conn):
    conn.execute("CREATE TABLE landing.b (x VARCHAR, y VARCHAR)")
    conn.execute(
        "INSERT INTO landing.b VALUES ('+47 912 34 567', '1234'), ('0047 41234567', '12'), "
        "('22334455', '123456789')"
    )
    r = _reasons(conn, "landing", "b")
    assert r["x"] == "value_phone" and r["y"] is None


def test_national_id_control_digits():
    # 01010012356: a synthetic number whose control digits are computed below.
    base = "010100123"
    k1 = gate._mod11(base, (3, 7, 6, 1, 8, 9, 4, 5, 2))
    k2 = gate._mod11(base + str(k1), (5, 4, 3, 2, 7, 6, 5, 4, 3, 2))
    valid = base + str(k1) + str(k2)
    assert gate.valid_birth_number(valid)
    invalid = valid[:-1] + str((int(valid[-1]) + 1) % 10)
    assert not gate.valid_birth_number(invalid)
    assert gate.valid_bank_account("12345678903")  # standard textbook example
    assert not gate.valid_bank_account("12345678904")


def test_value_national_id_detector(conn):
    base = "010100123"
    k1 = gate._mod11(base, (3, 7, 6, 1, 8, 9, 4, 5, 2))
    k2 = gate._mod11(base + str(k1), (5, 4, 3, 2, 7, 6, 5, 4, 3, 2))
    valid = base + str(k1) + str(k2)
    conn.execute("CREATE TABLE landing.c (x VARCHAR, y VARCHAR)")
    conn.execute("INSERT INTO landing.c VALUES (?, '12345678904'), ('12345678903', '12345678905')", [valid])
    r = _reasons(conn, "landing", "c")
    assert r["x"] == "value_national_id" and r["y"] is None


def test_pay_absence_and_health_of_employees_are_suggested_hidden(conn):
    conn.execute('CREATE TABLE landing.ansatte (Ansattnr VARCHAR, "Årslønn" INTEGER, Timesats DOUBLE, Avdeling VARCHAR, "Startdato" DATE)')
    conn.execute('CREATE TABLE landing.fravaer (Ansattnr VARCHAR, "Type" VARCHAR, "Fraværsdager" INTEGER, Dager INTEGER, Uke INTEGER)')
    conn.execute("CREATE TABLE landing.timer (employee_id INTEGER, kind VARCHAR, hours DOUBLE, art VARCHAR)")
    conn.execute("INSERT INTO landing.timer VALUES (1, 'work', 7.5, 'Ordinær'), (1, 'work', 0, 'Sykt barn')")
    assert _reasons(conn, "landing", "ansatte") == {
        "Ansattnr": None, "Årslønn": "name_pay", "Timesats": "name_pay", "Avdeling": None, "Startdato": None}
    assert _reasons(conn, "landing", "fravaer") == {
        "Ansattnr": None, "Type": "name_health", "Fraværsdager": "name_health", "Dager": "name_health", "Uke": None}
    assert _reasons(conn, "landing", "timer") == {"employee_id": None, "kind": None, "hours": None, "art": "value_health"}


def test_absence_in_a_list_of_shifts_that_only_names_people(conn):
    conn.execute('CREATE TABLE landing.sheet_vaktliste_og_fravar_jul (Dato DATE, Navn VARCHAR, Avdeling VARCHAR, Timer DOUBLE, "Fravær" VARCHAR, '
                 '"Årsak til fravær" VARCHAR, merke VARCHAR)')
    conn.execute("INSERT INTO landing.sheet_vaktliste_og_fravar_jul VALUES (NULL, 'Ola', 'Lager', 8, 'Ja', 'x', 'Sykemelding')")
    conn.execute('CREATE TABLE landing.sheet_vaktliste_og_fravar_okt ("Ansatt" VARCHAR, "Ant. timer" DOUBLE, "Årsak fravær" VARCHAR)')
    july = _reasons(conn, "landing", "sheet_vaktliste_og_fravar_jul")
    assert july == {"Dato": None, "Navn": "name_person", "Avdeling": None, "Timer": None, "Fravær": "name_health",
                    "Årsak til fravær": "name_health", "merke": "value_health"}
    # The hours of a shift are not absence, though the list has absence in its name.
    assert _reasons(conn, "landing", "sheet_vaktliste_og_fravar_okt")["Ant. timer"] is None
    # Customers are persons too. What they are called and sell is not illness.
    conn.execute("CREATE TABLE landing.kunder (Navn VARCHAR, Bransje VARCHAR, Sted VARCHAR)")
    conn.execute("INSERT INTO landing.kunder VALUES ('A', 'Helse', 'Sykehuset Vest')")
    assert _reasons(conn, "landing", "kunder") == {"Navn": "name_person", "Bransje": None, "Sted": None}


def test_columns_of_nearly_the_same_name_are_treated_alike():
    def column(name, reason=None):
        return {"column": name, "type": "VARCHAR", "suggested": "hide" if reason else "show", "reason": reason}

    found = {"jul": [column("Årsak til fravær"), column("Navn"), column("Timer")],
             "okt": [column("Årsak fravær", "name_health"), column("Navn", "name_person"), column("Ant. timer")]}
    gate.treated_alike(found)
    assert [c["reason"] for c in found["jul"]] == ["name_health", None, None], "a name is told by its table, as with products and customers"
    # Next month's file calls it something else. What somebody hid stays hidden, and a column still there keeps its choice.
    found = {"okt": [column("Merknader til vakten"), column("Skift")]}
    gate.treated_alike(found, {"okt": {"merknader vakten": False, "skift": False}})
    assert [(c["suggested"], c["reason"]) for c in found["okt"]] == [("hide", "alike"), ("show", None)]


def test_what_only_sounds_like_pay_or_health_stays_visible(conn):
    conn.execute('CREATE TABLE landing.nokkeltall ("Lønnsomhet" DOUBLE, Timesats DOUBLE, health_score DOUBLE, "type" VARCHAR, '
                 'payment DOUBLE, "Sykkeltype" VARCHAR)')
    conn.execute("INSERT INTO landing.nokkeltall VALUES (1, 2, 3, 'Helsekost', 4, 'Terreng')")
    assert set(_reasons(conn, "landing", "nokkeltall").values()) == {None}
    # Pay is pay wherever it stands.
    conn.execute("CREATE TABLE landing.budsjett (salary DOUBLE, timelonn DOUBLE)")
    assert set(_reasons(conn, "landing", "budsjett").values()) == {"name_pay"}


def test_free_text_detector(conn):
    conn.execute("CREATE TABLE landing.d (x VARCHAR, y VARCHAR)")
    long = "Ring Kari Nordmann om denne fakturaen før fredag, takk"
    conn.execute("INSERT INTO landing.d VALUES (?, 'Fjordheim Rørlegger AS'), (?, 'Nordlys Bakeri AS')", [long, long])
    r = _reasons(conn, "landing", "d")
    assert r["x"] == "free_text" and r["y"] is None


def test_nested_columns_are_suggested_hidden(conn):
    conn.execute("CREATE TABLE landing.nested (email VARCHAR, "
                 "plain STRUCT(a INTEGER, b INTEGER), who STRUCT(id INTEGER, info STRUCT(\"Full name\" VARCHAR)[]), "
                 "reach STRUCT(mobil VARCHAR), tags VARCHAR[], fixed INTEGER[2], "
                 "doc JSON, counts MAP(VARCHAR, INTEGER), contacts MAP(VARCHAR, VARCHAR), "
                 "pick UNION(epost VARCHAR, n INTEGER), as_text VARCHAR, amount INTEGER)")
    conn.execute("INSERT INTO landing.nested SELECT 'a@example.com', {'a': 1, 'b': 2}, "
                 "{'id': 1, 'info': [{'Full name': 'Kari Nordmann'}]}, {'mobil': '91234567'}, ['x'], [1, 2], "
                 "'{\"items\": [{\"contact\": {\"phone\": \"1\"}}]}', MAP {'red': 1}, MAP {'email': 'k@example.com'}, "
                 "union_value(epost := 'k@example.com'), '{\"rows\": [{\"n\": 1}]}', 5")
    found = {d["column"]: (d["suggested"], d["reason"]) for d in gate.detect_columns(conn, "landing", "nested")}
    assert found.pop("amount") == ("show", None)
    assert {s for s, _ in found.values()} == {"hide"}, found
    reasons = {c: r for c, (_, r) in found.items()}
    assert reasons == {
        "email": "name_contact", "plain": "nested", "who": "nested_person", "reach": "nested_contact",
        "tags": "nested", "fixed": "nested", "doc": "nested_person", "counts": "nested",
        "contacts": "nested_contact", "pick": "nested_contact", "as_text": "nested",
    }


def test_an_empty_nested_column_is_still_hidden(conn):
    conn.execute("CREATE TABLE landing.nested_empty (doc JSON, m MAP(VARCHAR, INTEGER), s STRUCT(x INTEGER))")
    assert set(_reasons(conn, "landing", "nested_empty").values()) == {"nested"}


def test_values_that_are_not_text(conn):
    conn.execute("CREATE TABLE landing.numbers (a BIGINT, b BIGINT, e ENUM('k@example.com', 'o@example.com'), empty BIGINT)")
    conn.execute("INSERT INTO landing.numbers VALUES (12345678903, 12345678904, 'k@example.com', NULL)")
    assert _reasons(conn, "landing", "numbers") == {
        "a": "value_national_id", "b": None, "e": "value_email", "empty": None}


@pytest.mark.parametrize("column,reason", [
    ("Kundenavn", "name_person"), ("kundenavn", "name_person"), ("contactPerson", "name_person"),
    ("Contact Person", "name_person"), ("fullname", "name_person"), ("Tlf nr", "name_contact"),
    ("E-post", "name_contact"), ("Fødselsdato", "name_contact"),
    ("Produktnavn", None), ("filename", None), ("Beløp eks. mva", None), ("Kampanjenavn", None),
])
def test_names_as_a_spreadsheet_writes_them(conn, column, reason):
    conn.execute(f'CREATE TABLE landing.sheet_orders ("{column}" VARCHAR)')
    assert _reasons(conn, "landing", "sheet_orders") == {column: reason}


# --- scrub_text --------------------------------------------------------------


def test_scrub_text_on_a_real_conversion_error(conn):
    conn.execute("CREATE TABLE landing.e (contact_person VARCHAR, ref VARCHAR)")
    conn.execute("INSERT INTO landing.e VALUES ('Kari Nordmann', '12345678901')")
    with pytest.raises(duckdb.Error) as err:
        conn.execute('SELECT CAST("contact_person" AS INTEGER) FROM landing.e').fetchall()
    message = str(err.value)
    assert "Kari Nordmann" in message
    with pytest.raises(duckdb.Error) as err2:
        conn.execute('SELECT CAST("ref" AS DATE) FROM landing.e').fetchall()
    text = gate.scrub_text(
        message + ' column "contact_person" ' + str(err2.value),
        ["landing.e", "contact_person"],
    )
    assert "Kari Nordmann" not in text
    assert "12345678901" not in text
    assert text == "Conversion Error"
    assert gate.error_class("silver.x: " + message) == "Conversion Error"
    assert gate.error_class("assert accepted_values(x): unexpected values: Kari") is None


def test_scrub_text_drops_unquoted_and_oddly_quoted_values(conn):
    conn.execute("CREATE TABLE landing.f (who VARCHAR, amount DECIMAL(18,2))")
    conn.execute("INSERT INTO landing.f VALUES ('Kari O''Brien Nordmann', 66512.25)")
    for sql in ('SELECT CAST(who AS INTEGER) FROM landing.f', 'SELECT error(who) FROM landing.f',
                'SELECT CAST(amount AS DECIMAL(4,2)) FROM landing.f', 'SELECT CAST(amount AS TINYINT) FROM landing.f'):
        with pytest.raises(duckdb.Error) as err:
            conn.execute(sql).fetchall()
        text = gate.scrub_text(f"silver.x: {type(err.value).__name__}: {err.value}", ["who", "amount"])
        assert text.startswith("silver.x: ") and "Error" in text, text
        for value in ("Kari", "Brien", "Nordmann", "665", "512"):
            assert value not in text, (sql, text)


def test_scrub_text_keeps_what_a_compile_error_says(conn):
    conn.execute("CREATE TABLE landing.g (who ENUM('Kari O''Brien', 'Ola'), amount INTEGER)")
    with pytest.raises(duckdb.Error) as err:
        conn.execute("SELECT amuont FROM landing.g").fetchall()
    text = gate.scrub_text(str(err.value), ["amount", "amuont", "who"])
    assert '"amuont"' in text and '"amount"' in text and "Binder Error" in text
    text = gate.scrub_text("Binder Error: no function f(ENUM('Kari O''Brien', 'Ola'), INTEGER)", [])
    assert text == "Binder Error: no function f(ENUM, INTEGER)"
    text = gate.scrub_text("Binder Error: cannot compare 'Kari O'Brien' with \"who\"", ["who"])
    assert "Kari" not in text and "Brien" not in text and '"who"' in text


def test_statistics_follow_the_policies_and_an_enum_keeps_its_members(conn):
    from havn.engine.masking import create_policy
    from havn.engine.row_policies import create_row_policy

    ensure_meta_table(conn)
    conn.execute("CREATE TABLE landing.emp AS SELECT i AS id, (['Kari Nordmann', 'Ola Hansen'][1 + i % 2])"
                 "::ENUM('Kari Nordmann', 'Ola Hansen') AS who, 500000 + i * 1000 AS salary FROM range(10) t(i)")
    gate.set_visibility(conn, "landing", "emp", {"id": True, "salary": True, "who": False}, "kari")
    create_policy(conn, schema_name="landing", table_name="emp", column_name="salary", method="redact")
    create_row_policy(conn, schema_name="landing", table_name="emp", filter_sql="id < 2")
    out = json.dumps(gate.table_context(conn, "landing", "emp", 3), default=str)
    assert "Kari" not in out and "Ola" not in out
    assert "50" not in out, out  # neither a salary nor the largest one
    assert json.loads(out)["row_count"] == 2
    assert next(c for c in json.loads(out)["columns"] if c["name"] == "who")["type"] == "ENUM"


def test_a_short_description_is_hidden_by_its_name(conn):
    conn.execute("CREATE TABLE landing.posting (description VARCHAR, voucher_text_id INTEGER)")
    conn.execute("INSERT INTO landing.posting VALUES ('Faktura 10023 Kari Nordmann', 1)")
    r = _reasons(conn, "landing", "posting")
    assert r == {"description": "free_text", "voucher_text_id": None}


def test_scrub_text_cuts_and_replaces_numbers():
    assert gate.scrub_text("x" * 5000, []) == "x" * 2000
    assert gate.scrub_text("value 1234567 and 12345", []) == "value <number> and 12345"


def _ducklake_available() -> bool:
    try:
        c = duckdb.connect()
        try:
            c.execute("LOAD ducklake")
        except duckdb.Error:
            c.execute("INSTALL ducklake")
            c.execute("LOAD ducklake")
        c.close()
        return True
    except Exception:
        return False


@pytest.mark.skipif(not _ducklake_available(), reason="ducklake extension not available")
def test_tables_on_ducklake(tmp_path):
    from havn.config import DatabaseConfig
    from havn.engine.backends import create_backend

    cfg = DatabaseConfig(
        backend="ducklake", catalog=str(tmp_path / "c.ducklake"), data_path=str(tmp_path / "data")
    )
    conn = create_backend(cfg, project_dir=tmp_path).connect()
    try:
        ensure_meta_table(conn)
        conn.execute("CREATE SCHEMA IF NOT EXISTS landing")
        conn.execute("CREATE TABLE landing.t (a INTEGER)")
        gate.set_visibility(conn, "landing", "t", {"a": True}, "kari")
        gate.set_visibility(conn, "landing", "t", {"a": False}, "kari")
        assert gate.get_visibility(conn, "landing", "t") == {"a": False}
    finally:
        conn.close()


def test_a_column_named_for_a_role_holds_names(conn):
    """A spreadsheet has ``Selger`` where a system has ``employee_name``."""
    conn.execute("CREATE TABLE landing.budget AS SELECT 'Kari N' AS \"Selger\", 'Ola' AS kundeansvarlig, "
                 "'Kari N' AS \"Sjåfør\", 'Fjord AS' AS kunde, 'K-100' AS kunde_kode, '4711' AS customer, "
                 "'Oslo' AS avdeling, 'Verktøy' AS produktgruppe, 7 AS antall_ansatt")
    got = {c["column"]: c["reason"] for c in gate.detect_columns(conn, "landing", "budget")}
    assert got == {"Selger": "name_person", "kundeansvarlig": "name_person", "Sjåfør": "name_person",
                   "kunde": "name_person", "kunde_kode": None, "customer": None, "avdeling": None,
                   "produktgruppe": None, "antall_ansatt": None}


def test_what_a_model_is_given_follows_the_row_limits_of_whoever_asks(conn):
    from havn.engine.row_policies import create_row_policy

    gate.set_visibility(conn, "landing", "people", {"city": True, "amount": True}, "kari")
    everything = gate.table_context(conn, "landing", "people", 5, values=True)
    city = everything["sample_rows"][0]["city"]
    create_row_policy(conn, schema_name="landing", table_name="people", filter_sql="city = havn_attr('city')", applies_to_users=["per"])
    per = {"username": "per", "role": "editor", "attributes": {"city": city}}

    got = gate.table_context(conn, "landing", "people", 5, values=True, user=per)
    assert got["only_own_rows"] and {r["city"] for r in got["sample_rows"]} == {city}
    assert got["row_count"] == len(got["sample_rows"]) < everything["row_count"]

    for user in (None, {"username": "lise", "role": "editor", "attributes": {}}, {"username": "per", "role": "admin", "attributes": {}}):
        assert gate.table_context(conn, "landing", "people", 5, values=True, user=user) == everything


def test_two_people_never_share_what_was_read_for_one_of_them():
    from havn.engine.governed_query import QueryIdentity

    per, lise = (replace(gate.AI_IDENTITY, behalf=QueryIdentity(username=n, role="editor", attributes={})) for n in ("per", "lise"))
    assert len({per.cache_key(), lise.cache_key(), gate.AI_IDENTITY.cache_key()}) == 3
