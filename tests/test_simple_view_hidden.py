"""Hidden from everybody: a column the simple view shows to nobody, and one only the language model does not see."""

from __future__ import annotations

import json

import pytest

from havn.engine.ai import gate
from havn.engine.governance.viewer import on_page, unmasked
from havn.engine.governed_query import QueryIdentity, run_governed_query
from havn.engine.masking import load_policies, update_policy
from havn.engine.masking_rewriter import MaskedColumnAccessError
from havn.engine.wizard.numbers import hidden
from havn.engine.wizard.saved import answers
from tests.test_simple_view_masks import serve

ADMIN = {"username": "kari", "role": "admin", "attributes": {}}
PEOPLE = [("Ola Nes", "ryggplager", 7.5), ("Ola Nes", "migrene", 0.0), ("Eva Lie", "ryggplager", 7.5), (None, None, 4.0)]


@pytest.fixture
def db(tmp_path):
    import duckdb

    conn = duckdb.connect(str(tmp_path / "warehouse.duckdb"))
    for schema in ("landing", "gold"):
        conn.execute(f"CREATE SCHEMA {schema}")
    conn.execute("CREATE TABLE landing.vakter (navn VARCHAR, arsak_til_fravaer VARCHAR, timer DOUBLE, timelonn DOUBLE)")
    conn.executemany("INSERT INTO landing.vakter VALUES (?, ?, ?, 200)", PEOPLE)
    conn.execute("CREATE TABLE landing.customer (name VARCHAR, email VARCHAR, owed DOUBLE)")
    conn.execute("INSERT INTO landing.customer VALUES ('Nes Bygg', 'post@nes.no', 100), ('Lie AS', 'hei@lie.no', 50)")
    conn.execute("CREATE VIEW gold.vakter AS SELECT navn, arsak_til_fravaer, timer, length(navn) AS lengde FROM landing.vakter")
    conn.execute("CREATE VIEW gold.antall AS SELECT count(DISTINCT v.navn) AS ansatte, sum(v.timer) AS timer FROM landing.vakter v")
    gate.set_visibility(conn, "landing", "vakter", {"navn": False, "arsak_til_fravaer": False, "timer": True, "timelonn": False}, "kari",
                        reasons={"navn": "name_person", "timelonn": "name_pay"})
    gate.set_visibility(conn, "landing", "customer", {"name": False, "email": False, "owed": True}, "kari",
                        reasons={"name": "name_person", "email": "name_contact"})
    yield conn
    conn.close()


def read(db, sql, user=ADMIN, **kw):
    return run_governed_query(db, sql, QueryIdentity.from_user(user), **kw)["rows"]


def test_nobody_sees_a_hidden_column_of_people_on_a_page_and_everybody_sees_a_customers_name(db):
    for role in ("admin", "editor", "viewer"):
        user = on_page({**ADMIN, "role": role})
        for table in ("landing.vakter", "gold.vakter"):
            text = json.dumps(read(db, f"SELECT navn, arsak_til_fravaer FROM {table}", user))
            assert "Ola" not in text and "ryggplager" not in text and "*** " in text
        assert {r[0] for r in read(db, "SELECT name FROM landing.customer", user)} == {"Nes Bygg", "Lie AS"}
    assert "Ola Nes" in str(read(db, "SELECT navn FROM gold.vakter", unmasked(ADMIN)))


def test_the_numbers_stay_right_when_the_names_are_stars(db):
    page = on_page(ADMIN)
    rows = read(db, "SELECT navn, sum(timer) FROM gold.vakter GROUP BY 1 ORDER BY 2 DESC, 1", page)
    assert sorted(r[1] for r in rows) == [4.0, 7.5, 7.5] and len({r[0] for r in rows}) == 3
    assert read(db, "SELECT count(DISTINCT navn) FROM gold.vakter WHERE navn IS NOT NULL", page) == [[2]]
    assert read(db, "SELECT ansatte, timer FROM gold.antall", page) == [[2, 19.0]]
    # What a name is worked out into says something of it.
    assert {r[0] for r in read(db, "SELECT lengde FROM gold.vakter", page)} == {None}
    assert read(db, "SELECT sum(timelonn) FROM landing.vakter", page) == [[None]]


def test_the_rows_behind_a_starred_name_are_found_by_its_stars_and_never_by_the_name(db):
    page = on_page(ADMIN)
    star = next(r[0] for r in read(db, "SELECT navn, count(*) FROM gold.vakter GROUP BY 1 ORDER BY 1", page) if r[1] == 2)
    sql = "SELECT timer FROM gold.vakter WHERE $navn IS NULL OR navn = $navn"
    assert len(read(db, sql, page, params={"navn": star})) == 2
    assert read(db, sql, page, params={"navn": "Ola Nes"}) == []
    from havn.engine.governed_query import GovernedQueryError

    with pytest.raises((MaskedColumnAccessError, GovernedQueryError)):
        read(db, "SELECT count(*) FROM gold.vakter WHERE navn = 'Ola Nes'", page)


def test_a_choice_from_before_follows_what_the_column_is(db):
    for p in load_policies(db):
        update_policy(db, p["id"], method_config=None)
    found = {(p["table_name"], p["column_name"]) for p in gate.hidden_from_everybody(db, load_policies(db))}
    assert found == {("vakter", "navn"), ("vakter", "arsak_til_fravaer"), ("vakter", "timelonn")}


def test_a_person_can_say_that_people_see_it_and_take_it_back(db):
    seen = lambda: "Ola Nes" in str(read(db, "SELECT navn FROM gold.vakter", on_page(ADMIN)))  # noqa: E731
    gate.set_visibility(db, "landing", "vakter", {"navn": False}, "kari", people=["navn"])
    assert seen() and gate.hidden_columns(db, "landing", "vakter")["navn"] == "chosen"
    gate.set_visibility(db, "landing", "vakter", {"navn": False}, "kari")
    assert seen(), "saved again without a word about people"
    gate.set_visibility(db, "landing", "vakter", {"navn": False}, "kari", people=[])
    assert not seen()


def test_the_model_is_told_what_nobody_will_see(db):
    told = {c["name"]: c.get("never_shown") for c in gate.table_context(db, "landing", "vakter", 3)["columns"]}
    assert told == {"navn": True, "arsak_til_fravaer": True, "timer": None, "timelonn": True}
    assert not any(c.get("never_shown") for c in gate.table_context(db, "landing", "customer", 3)["columns"])


def test_an_answer_names_the_hidden_columns_it_uses(db, tmp_path):
    of = lambda sql: hidden.labels(None, hidden.of_answer(db, tmp_path, {"spec": {"metrics": ["m"]}, "drill": {"sql": sql}}, {}))  # noqa: E731
    assert of("SELECT navn, arsak_til_fravaer FROM gold.vakter") == ["Arsak til fravaer", "Navn"]
    assert of("SELECT * FROM gold.vakter") == ["Arsak til fravaer", "Navn"]
    assert of("SELECT timer FROM gold.vakter") == [] == of("SELECT name FROM landing.customer")


def test_checks_keep_the_names_out_and_a_starred_name_takes_nothing_else_away(db, tmp_path):
    # Enough persons that the number itself may be shown to anybody.
    db.executemany("INSERT INTO landing.vakter VALUES (?, 'x', 7.5, 200)", [[f"Vakt {n}"] for n in range(20)])
    (tmp_path / "metrics").mkdir()
    (tmp_path / "metrics" / "m.yml").write_text("metrics:\n  - name: m\n    model: gold.antall\n    measure: SUM(timer)\n")
    page, checks = on_page(ADMIN), [{"id": "drill", "label": "Rader", "status": "pass", "detail": "Ola Nes: 7,5"}]
    shown = lambda sql: answers.shown_checks(  # noqa: E731
        db, tmp_path, checks, {"spec": {"metrics": ["m"]}, "models": ["gold.antall"], "drill": {"sql": sql}}, page, "nb")
    assert "detail" not in shown("SELECT navn FROM gold.vakter")[0]
    assert shown("SELECT timer FROM gold.antall") == checks


def test_a_link_never_shows_them_whoever_it_is_read_as(db):
    for p in load_policies(db):
        update_policy(db, p["id"], exempted_roles=["admin"])
    link = {"username": "share:1", "role": "admin", "attributes": {}, "on_page": True}
    assert "Ola" not in str(read(db, "SELECT navn FROM gold.vakter", link))
    assert "Nes Bygg" in str(read(db, "SELECT name FROM landing.customer", link)), "only what nobody sees is new here"
    assert "Nes Bygg" not in str(read(db, "SELECT name FROM landing.customer", {**link, "role": "viewer"}))


def test_an_export_that_is_kept_apart_sees_what_a_page_shows(db, tmp_path):
    from havn.engine.runner import apart_viewer, governed_viewer

    for run_as in (None, ADMIN, {**ADMIN, "role": "editor"}):
        assert apart_viewer(run_as).on_page and not apart_viewer(run_as, "ingest").on_page
    # A build or a load a person starts from a page reads everything.
    assert governed_viewer(db, on_page({**ADMIN, "role": "editor"}), tmp_path) is None


def test_the_choice_goes_through_the_page(tmp_path):
    from tests.test_simple_view_masks import PASSWORD

    (tmp_path / "project.yml").write_text("name: t\ndatabase:\n  path: warehouse.duckdb\nsimple_view:\n  enabled: true\n")
    import duckdb

    with duckdb.connect(str(tmp_path / "warehouse.duckdb")) as conn:
        conn.execute("CREATE SCHEMA landing")
        conn.execute("CREATE TABLE landing.customer AS SELECT 'Nes Bygg' AS name, 5 AS owed")
    at = "/api/simple/sources/landing.customer/visibility"
    with serve(tmp_path) as c:
        c.headers["Authorization"] = "Bearer " + c.post(
            "/api/auth/setup", json={"username": "admin", "password": PASSWORD, "role": "admin"}).json()["token"]
        (table,) = c.get(at).json()["tables"]
        assert {col["name"]: col.get("people") for col in table["columns"]} == {"name": True, "owed": None}
        choice = {"decisions": {"landing.customer": {"name": False, "owed": True}}}
        for people in ([], ["name"]):
            r = c.put(at, json={**choice, "people": {"landing.customer": people}})
            assert r.status_code == 200, r.text
            (table,) = c.get(at).json()["tables"]
            assert {col["name"] for col in table["columns"] if col.get("people")} == set(people)


def test_a_name_that_only_follows_along_into_a_model_is_read_by_nobody():
    from havn.engine.wizard.numbers.hidden import without_unread

    lines = "SELECT t.no AS who, t.name AS employee, t.hours * t.rate AS cost FROM landing.t AS t"
    total = "SELECT who, SUM(cost) AS cost, COUNT(*) AS n FROM silver.lines GROUP BY who"
    assert "name" not in without_unread([lines, total], "")[0]
    assert "name" in without_unread([lines, total], '{"drill": {"sql": "SELECT employee FROM silver.lines"}}')[0]
    assert "name" in without_unread([lines, "SELECT * FROM silver.lines"], "")[0]
    assert "name" in without_unread([lines, "SELECT l.* FROM silver.lines AS l"], "")[0]
    chosen = lines + " WHERE t.name <> 'x'"
    assert "name" in without_unread([chosen, total], "")[0], "it decides which rows there are"
