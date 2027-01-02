"""A page is kept until what it was read from changes, and never past a change to who may see what."""

from __future__ import annotations

from datetime import date

import duckdb
import pytest

from havn.engine import client_gone
from havn.engine.dashboards import remembered
from havn.engine.governance import catalog
from havn.engine.governed_query import GovernedQueryError, QueryIdentity
from havn.engine.query_governor import QueryTimeoutError
from havn.engine.wizard import warehouse
from havn.engine.wizard.numbers import past_balances
from havn.engine.wizard.saved import answers
from havn.server import disconnect
from havn.server.routes.simple import answers as simple
from havn.server.routes.simple import dashboards as simple_dashboards
from havn.server.routes.simple import home as home_routes
from tests.test_dashboard_tiles import (  # noqa: F401 - fixtures
    answer_file,
    c,
    made,
    ok,
    policies,
    revenue,
    seen,
    shop,
)
from tests.test_simple_api import h


@pytest.fixture(autouse=True)
def nothing_kept():
    remembered.clear()
    yield
    remembered.clear()


def counted(monkeypatch, module, name: str) -> list:
    calls: list = []
    real = getattr(module, name)

    def wrapped(*args, **kwargs):
        calls.append(args)
        return real(*args, **kwargs)

    monkeypatch.setattr(module, name, wrapped)
    return calls


def test_a_dashboard_is_worked_out_once_per_period(c, monkeypatch):
    d = made(c, "revenue", "per-customer")
    built = counted(monkeypatch, simple_dashboards, "shown_page")
    first = seen(c, d)
    assert seen(c, d) == first and len(built) == 1
    year = seen(c, d, "2025")
    assert year != first and len(built) == 2
    assert seen(c, d) == first and seen(c, d, "2025") == year and len(built) == 2
    # The period nobody asked for is the default one, and they share what is kept.
    assert seen(c, d, "last12") == first and len(built) == 2
    assert ok(c.get(f"/api/simple/dashboards/{d}?locale=nb"))["tiles"][0]["title"] == "Revenue nb" and len(built) == 3


def test_the_usual_period_picked_by_hand_is_a_page_of_its_own_where_a_number_has_a_time_of_its_own(c, shop, monkeypatch):
    # An answer that was asked about last year is of last year until somebody picks a period.
    answers._write(answers._path(shop["project"], "of-2025"), {**answer_file("of-2025", "Customers", {"metrics": ["revenue"], "dimensions": ["customer"]}), "window": "last_year"})
    d = made(c, "revenue", "of-2025")
    built = counted(monkeypatch, simple_dashboards, "shown_page")
    unpicked, picked = seen(c, d), seen(c, d, "last12")
    assert unpicked["tiles"][0] == picked["tiles"][0] and unpicked["tiles"][1]["bars"] != picked["tiles"][1]["bars"]
    assert seen(c, d) == unpicked and seen(c, d, "last12") == picked and len(built) == 2


def test_new_rows_show_on_the_next_reading(c, policies, monkeypatch):
    d = made(c, "revenue")
    built = counted(monkeypatch, simple_dashboards, "shown_page")
    before = seen(c, d)["tiles"][0]["value"]
    cur = policies().cursor()
    try:
        cur.execute("INSERT INTO gold.sales VALUES (DATE '2026-11-01', 'Al', 1000, 500)")
        assert seen(c, d)["tiles"][0]["value"] == before + 1000 and len(built) == 2
    finally:
        cur.execute("DELETE FROM gold.sales WHERE revenue = 1000")
        cur.close()
    assert seen(c, d)["tiles"][0]["value"] == before


def test_a_rule_made_after_a_reading_holds_on_the_next(c, shop, policies):
    from havn.engine.masking import create_policy, delete_policy
    from havn.engine.row_policies import create_row_policy

    d = made(c, "revenue", "per-customer")
    vi = h(shop, "vi")
    everything, some = revenue(11, 22), revenue(11, 22, [1, 2])
    names = lambda who=None: {b[0] for b in seen(c, d, **({"headers": who} if who else {}))["tiles"][1]["bars"]}  # noqa: E731
    assert names(vi) == {"Al", "Bo", "Cy"} and names() == {"Al", "Bo", "Cy"}

    cur = policies().cursor()
    mask = create_policy(cur, schema_name="gold", table_name="sales", column_name="customer", method="redact",
                         exempted_roles=["admin"])
    assert names(vi) == {"***"} and names() == {"Al", "Bo", "Cy"}
    create_row_policy(cur, schema_name="gold", table_name="sales", filter_sql="customer <> 'Cy'", exempted_roles=["admin"])
    assert seen(c, d, headers=vi)["tiles"][0]["value"] == some
    assert seen(c, d)["tiles"][0]["value"] == everything
    delete_policy(cur, mask["id"])
    cur.close()
    assert names(vi) == {"Al", "Bo"}


def test_two_people_never_get_each_others_page(c, shop, policies):
    from havn.engine.row_policies import create_row_policy

    cur = policies().cursor()
    create_row_policy(cur, schema_name="gold", table_name="sales", filter_sql="customer = havn_attr('customer')",
                      exempted_roles=["admin"])
    cur.close()
    d = made(c, "revenue")
    for who, customer in (("ed", "Al"), ("vi", "Bo")):
        assert c.put(f"/api/users/{who}/attributes", json={"attributes": {"customer": customer}}).status_code == 200
    try:
        value = lambda who: seen(c, d, headers=h(shop, who))["tiles"][0]["value"]  # noqa: E731
        assert value("admin") == revenue(11, 22)
        assert value("ed") == revenue(11, 22, [1]) and value("vi") == revenue(11, 22, [2])
        assert value("ed") == revenue(11, 22, [1]) and value("admin") == revenue(11, 22)
        # What someone may see is read again each time, and not from what was kept for them.
        assert c.put("/api/users/ed/attributes", json={"attributes": {"customer": "Cy"}}).status_code == 200
        assert value("ed") == revenue(11, 22, [3])
    finally:
        for who in ("ed", "vi"):
            c.put(f"/api/users/{who}/attributes", json={"attributes": {}})


def test_a_change_to_the_dashboard_or_the_answer_shows(c, shop):
    d = made(c, "revenue")
    tile = seen(c, d)["tiles"][0]
    ok(c.patch(f"/api/simple/dashboards/{d}/tiles/{tile['id']}", json={"title": "Money in"}))
    assert seen(c, d)["tiles"][0]["title"] == "Money in"
    ok(c.patch(f"/api/simple/dashboards/{d}/tiles/{tile['id']}", json={"title": ""}))
    path = answers._path(shop["project"], "revenue")
    before = path.read_text()
    try:
        answers.rename_answer(shop["project"], "revenue", "Sales", "en")
        assert seen(c, d)["tiles"][0]["title"] == "Sales"
    finally:
        path.write_text(before)
        answers._parsed.clear()


def test_a_job_that_runs_now_is_said_without_working_the_page_out_again(c, shop, monkeypatch):
    answers._write(answers._path(shop["project"], "loaded"),
                   {**answer_file("loaded", "Loaded", {"metrics": ["revenue"], "grain": "month"}), "job": "simple-shop"})
    try:
        d = made(c, "loaded")
        built = counted(monkeypatch, simple_dashboards, "shown_page")
        still = seen(c, d)
        assert not still["refresh"]["running"] and still["refresh"]["jobs"] == 1
        monkeypatch.setattr(simple_dashboards, "running_jobs", lambda: ["simple-shop"])
        going = seen(c, d)
        assert going["refresh"]["running"] and going["tiles"][0]["trust"]["refresh"]["running"] and len(built) == 1
    finally:
        answers.delete_answer(shop["project"], "loaded")


def test_the_front_page_and_an_answer_are_kept_the_same_way(c, shop, policies, monkeypatch):
    from havn.engine.masking import create_policy

    home, page = counted(monkeypatch, home_routes, "_home"), counted(monkeypatch, simple, "answer_page")
    vi = h(shop, "vi")
    first = ok(c.get("/api/simple/home", headers=vi))
    assert ok(c.get("/api/simple/home", headers=vi)) == first and len(home) == 1
    shown = ok(c.get("/api/simple/answers/per-customer", headers=vi))
    assert ok(c.get("/api/simple/answers/per-customer", headers=vi)) == shown and len(page) == 1
    card = lambda got: str(next(a for a in got["answers"] if a["slug"] == "per-customer"))  # noqa: E731
    assert "Al" in str(shown["table"]) and "'Al'" in card(first)

    cur = policies().cursor()
    create_policy(cur, schema_name="gold", table_name="sales", column_name="customer", method="redact",
                  exempted_roles=["admin"])
    cur.close()
    masked = ok(c.get("/api/simple/answers/per-customer", headers=vi))
    assert "'Al'" not in str(masked["table"]) and len(page) == 2
    assert "'Al'" not in card(ok(c.get("/api/simple/home", headers=vi))) and len(home) == 2
    assert "Al" in str(ok(c.get("/api/simple/answers/per-customer"))["table"])


def test_it_can_be_turned_off(c, monkeypatch):
    monkeypatch.setenv("HAVN_PAGE_CACHE", "0")
    d = made(c, "revenue")
    built = counted(monkeypatch, simple_dashboards, "shown_page")
    assert seen(c, d) == seen(c, d) and len(built) == 2


def test_nothing_is_kept_for_a_warehouse_that_is_not_a_file(tmp_path):
    who = QueryIdentity(username="kari", role="admin", attributes={})
    assert remembered.key_for(duckdb.connect(), tmp_path, who, "x") is None
    calls = []
    assert remembered.remembered(None, lambda: calls.append(1) or {"a": 1}) == {"a": 1}
    assert remembered.remembered(None, lambda: calls.append(1) or {"a": 1}) == {"a": 1} and len(calls) == 2


def test_the_key_follows_the_rows_the_rules_the_project_and_the_person(tmp_path):
    from havn.engine.database import ensure_meta_table
    from havn.engine.masking import create_policy

    conn = duckdb.connect(str(tmp_path / "w.duckdb"))
    conn.execute("CREATE TABLE t AS SELECT 1 AS a")
    ensure_meta_table(conn)
    kari = QueryIdentity(username="kari", role="viewer", attributes={})
    key = lambda who=kari, *parts: remembered.key_for(conn, tmp_path, who, *parts)  # noqa: E731
    first = key()
    assert first and key() == first and key(kari, "other") != first
    assert key(QueryIdentity(username="ola", role="viewer", attributes={})) != first
    assert key(QueryIdentity(username="kari", role="viewer", attributes={"team": "a"})) != first
    assert key(QueryIdentity(username="kari", role="viewer", attributes={}, simple_view=True)) != first

    conn.execute("INSERT INTO t VALUES (2)")
    second = key()
    assert second != first
    create_policy(conn, schema_name="main", table_name="t", column_name="a", method="redact")
    third = key()
    assert third not in (first, second)
    (tmp_path / "metrics").mkdir()
    (tmp_path / "metrics" / "m.yml").write_text("metrics: []\n")
    fourth = key()
    assert fourth != third
    # The file is written anew and holds what it held.
    before = remembered._warehouse_state(conn)
    conn.execute("CHECKPOINT")
    assert remembered._warehouse_state(conn) != before and key() == fourth
    conn.close()


def test_what_is_kept_is_a_copy_and_old_or_many_pages_go(monkeypatch):
    page = {"tiles": [{"value": 1}]}
    remembered.put("k", page)
    page["tiles"][0]["value"] = 2
    got = remembered.get("k")
    assert got == {"tiles": [{"value": 1}]}
    got["tiles"].clear()
    assert remembered.get("k") == {"tiles": [{"value": 1}]}

    now = [1000.0]
    monkeypatch.setattr(remembered.time, "monotonic", lambda: now[0])
    remembered.put("old", {"a": 1})
    now[0] += remembered.MAX_AGE_S + 1
    assert remembered.get("old") is None

    monkeypatch.setattr(remembered, "MAX_ENTRIES", 3)
    for i in range(5):
        remembered.put(f"n{i}", {"i": i})
    assert remembered.get("n0") is None and remembered.get("n1") is None and remembered.get("n4") == {"i": 4}


def test_inside_a_pin_the_rules_are_fingerprinted_once(tmp_path, monkeypatch):
    from havn.engine.database import ensure_meta_table
    from havn.engine.masking import create_policy

    conn = duckdb.connect(str(tmp_path / "w.duckdb"))
    conn.execute("CREATE TABLE t AS SELECT 1 AS a")
    ensure_meta_table(conn)
    catalog.clear_cache()
    prints = counted(monkeypatch, catalog, "fingerprint")
    for _ in range(3):
        catalog.get_snapshot(conn, tmp_path)
    assert len(prints) == 3
    with catalog.pinned():
        for _ in range(4):
            before = catalog.get_snapshot(conn, tmp_path)
        with catalog.pinned():
            catalog.get_snapshot(conn, tmp_path)
        assert len(prints) == 4
    assert not before.masks

    # Outside a pin every reading sees a rule made the moment before.
    create_policy(conn, schema_name="main", table_name="t", column_name="a", method="redact")
    assert catalog.get_snapshot(conn, tmp_path).masks and len(prints) == 5
    conn.close()


def test_an_answer_that_only_reads_goes_by_one_reading_of_the_rules(tmp_path, monkeypatch):
    from havn.engine.database import ensure_meta_table
    from havn.engine.masking import create_policy

    conn = duckdb.connect(str(tmp_path / "w.duckdb"))
    conn.execute("CREATE TABLE t AS SELECT 1 AS a")
    ensure_meta_table(conn)
    catalog.clear_cache()
    prints = counted(monkeypatch, catalog, "fingerprint")
    with catalog.pinned_for_request():
        for _ in range(4):
            assert not catalog.get_snapshot(conn, tmp_path).masks
        assert len(prints) == 1
        create_policy(conn, schema_name="main", table_name="t", column_name="a", method="redact")
        # A response that goes on for long does not go by rules from when it began.
        monkeypatch.setattr(catalog, "REQUEST_PIN_S", -1.0)
        assert catalog.get_snapshot(conn, tmp_path).masks
    monkeypatch.undo()
    with catalog.pinned_for_request():
        assert catalog.get_snapshot(conn, tmp_path).masks
    conn.close()

    # In memory two warehouses can go by the same name, so nothing is held.
    one, other = duckdb.connect(":memory:"), duckdb.connect(":memory:")
    for con in (one, other):
        con.execute("CREATE TABLE t AS SELECT 1 AS a")
        ensure_meta_table(con)
    create_policy(other, schema_name="main", table_name="t", column_name="a", method="redact")
    with catalog.pinned_for_request():
        assert not catalog.get_snapshot(one, None).masks
        assert catalog.get_snapshot(other, None).masks


def test_a_widget_is_run_once_until_something_it_was_read_from_changes(c, shop, policies, monkeypatch):
    from havn.server.routes import dashboards

    d = made(c, "revenue", "by-customer")
    first, second = [w["id"] for w in ok(c.get(f"/api/dashboards/{d}"))["widgets"]]
    ran = counted(monkeypatch, dashboards, "_widget_result")

    def read(who: str = "admin", **body) -> dict:
        return ok(c.post(f"/api/dashboards/{d}/query-batch", json=body, headers=h(shop, who)))["results"]

    was = read()
    assert set(was) == {first, second} and len(ran) == 2
    assert read() == was and len(ran) == 2
    assert set(read(widgets=[second])) == {second} and len(ran) == 2
    assert ok(c.post(f"/api/dashboards/{d}/widgets/{first}/query", json={})) == was[first] and len(ran) == 2
    # Somebody who asks for it gets the warehouse, and what was read stands for the next.
    read(widgets=[first], fresh=True)
    assert len(ran) == 3 and read(widgets=[first]) and len(ran) == 3

    # Each person's own, and a rule holds from the reading after it was made.
    assert read("vi")[second]["rows"] == was[second]["rows"] and len(ran) == 5
    from havn.engine.masking import create_policy

    cur = policies().cursor()
    create_policy(cur, schema_name="gold", table_name="sales", column_name="customer", method="redact", exempted_roles=["admin"])
    cur.close()
    assert read("vi")[second]["rows"] != was[second]["rows"] and len(ran) == 7


def test_what_havn_writes_on_its_own_leaves_the_pages_kept(c, policies, monkeypatch):
    import datetime

    from havn.engine.database import ensure_meta_table

    d = made(c, "revenue")
    cur = policies().cursor()
    ensure_meta_table(cur)
    built = counted(monkeypatch, simple_dashboards, "shown_page")
    before = seen(c, d)["tiles"][0]["value"]

    def state():
        return remembered._warehouse_state(cur)

    start = state()
    assert c.post("/api/auth/login", json={"username": "vi", "password": "vipass1234"}).json()["token"]
    assert state() != start and seen(c, d)["tiles"][0]["value"] == before and len(built) == 1

    start = state()
    cur.execute("DELETE FROM _havn.scheduler_state WHERE name = 'scheduler'")
    cur.execute("INSERT INTO _havn.scheduler_state (name, last_seen, scheduler_id) VALUES ('scheduler', ?, 's')",
                [datetime.datetime(2026, 11, 1, 8, 1)])
    assert state() != start and seen(c, d)["tiles"][0]["value"] == before and len(built) == 1

    # What each person saw last is written at every visit to the front page.
    from havn.engine.wizard.warehouse import keep_seen_numbers

    start = state()
    keep_seen_numbers(cur, "vi", "revenue", ("{}", datetime.datetime(2026, 11, 1, 8, 1), None, None, None))
    assert state() != start and seen(c, d)["tiles"][0]["value"] == before and len(built) == 1

    start = state()
    cur.execute("FORCE CHECKPOINT")
    assert state() != start and seen(c, d)["tiles"][0]["value"] == before and len(built) == 1

    # Rows are still seen at once, also a second one that is the same as the first.
    try:
        for n in (1, 2):
            cur.execute("INSERT INTO gold.sales VALUES (DATE '2026-11-01', 'Al', 1000, 500)")
            assert seen(c, d)["tiles"][0]["value"] == before + n * 1000 and len(built) == 1 + n
    finally:
        cur.execute("DELETE FROM gold.sales WHERE revenue = 1000")
        cur.close()
    assert seen(c, d)["tiles"][0]["value"] == before and len(built) == 3


def test_a_warehouse_too_large_to_hash_is_kept_by_the_state_of_its_file(tmp_path, monkeypatch):
    conn = duckdb.connect(str(tmp_path / "w.duckdb"))
    conn.execute("CREATE SCHEMA _havn; CREATE TABLE _havn.audit_log (a INTEGER); CREATE TABLE t (a INTEGER, b VARCHAR)")
    conn.execute("INSERT INTO t VALUES (1, 'x'), (2, NULL)")
    hashed = remembered._pages_state(conn)
    conn.execute("INSERT INTO _havn.audit_log VALUES (1)")
    conn.execute("CHECKPOINT")
    assert remembered._pages_state(conn) == hashed
    conn.execute("UPDATE t SET b = 'y' WHERE a = 2")
    changed = remembered._pages_state(conn)
    assert changed != hashed
    conn.execute("UPDATE t SET b = NULL WHERE a = 2")
    assert remembered._pages_state(conn) == hashed

    monkeypatch.setattr(remembered, "MAX_ROWS", 1)
    remembered.clear()
    by_file = remembered._pages_state(conn)
    assert by_file == remembered._warehouse_state(conn)
    conn.execute("INSERT INTO _havn.audit_log VALUES (2)")
    assert remembered._pages_state(conn) != by_file
    conn.close()


def test_a_page_somebody_left_halfway_is_not_kept_and_is_no_error(c, monkeypatch, caplog):
    d = made(c, "revenue", "per-customer")
    whole = seen(c, d)
    remembered.clear()
    left = client_gone.Reads()
    real = simple_dashboards.shown_page

    def leaves(*args):
        token = client_gone.current_reads.set(left)
        left.stop()
        try:
            return real(*args)
        finally:
            client_gone.current_reads.reset(token)

    monkeypatch.setattr(simple_dashboards, "shown_page", leaves)
    with pytest.raises((QueryTimeoutError, GovernedQueryError)):
        c.get(f"/api/simple/dashboards/{d}")
    assert "does not run" not in caplog.text
    monkeypatch.setattr(simple_dashboards, "shown_page", real)
    assert seen(c, d) == whole

    token = client_gone.current_reads.set(left)
    try:
        remembered.put("a key", {"tiles": "with holes"})
    finally:
        client_gone.current_reads.reset(token)
    assert remembered.get("a key") is None
    # The reader is gone: nobody gets an error. A query that was stopped for another reason is one.
    stopped = QueryTimeoutError("Query was cancelled")
    with pytest.raises(QueryTimeoutError):
        disconnect.nobody_waits(None, stopped)
    token = client_gone.current_reads.set(left)
    try:
        assert disconnect.nobody_waits(None, stopped).status_code == disconnect.CLIENT_LEFT
    finally:
        client_gone.current_reads.reset(token)


def test_two_who_open_the_front_page_at_once_clear_away_the_same_rows(tmp_path):
    with duckdb.connect(str(tmp_path / "w.duckdb")) as conn:
        conn.execute("CREATE SCHEMA _havn")
        conn.execute("CREATE TABLE _havn.numbers_seen AS SELECT 'kari' AS username, 'old' AS slug")
        other = conn.cursor()
        other.execute("BEGIN")
        warehouse.forget_seen_numbers(other, ["new"], but_keep=True)
        warehouse.forget_seen_numbers(conn, ["new"], but_keep=True)
        other.execute("COMMIT")
        assert conn.execute("SELECT count(*) FROM _havn.numbers_seen").fetchone() == (0,)


def test_the_books_of_a_day_are_read_once_for_a_page(tmp_path):
    day = date(2026, 3, 31)
    with past_balances.on(tmp_path, day):
        past_balances._at.get()[2]["holds"] = True
    with past_balances.one_page():
        with past_balances.on(tmp_path, day):
            past_balances._at.get()[2]["holds"] = True
        with past_balances.on(tmp_path, day):
            assert past_balances._at.get()[2] == {"holds": True}
        with past_balances.on(tmp_path, date(2026, 2, 28)):
            assert past_balances._at.get()[2] == {}
    with past_balances.on(tmp_path, day):
        assert past_balances._at.get()[2] == {}
