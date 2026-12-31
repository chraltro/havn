"""Yesterday is yesterday: whether it is loaded, whether it was a usual day, whose sales they are, and one press that loads it all."""

from __future__ import annotations

import datetime as dt
import json

import duckdb
import pytest

import havn.server.app as server_app
from havn.engine.wizard import sessions
from havn.engine.wizard.numbers import yesterday
from havn.server.deps import clear_config_cache, reset_shared_conn

D = dt.date
TODAY = D(2026, 12, 29)
SOURCES = [("shop", {"connector": "demo_webshop", "script": "ingest/connector_shop.py", "tables": ["shop_orders"]}, yesterday.SALES["webshop.v1"]),
           ("books", {"connector": "tripletex", "script": "ingest/connector_books.py", "tables": ["invoices"]}, yesterday.SALES["accounting.v1"])]


@pytest.fixture
def loaded(monkeypatch, tmp_path):
    at = {}
    monkeypatch.setattr(yesterday, "sources_of", lambda project_dir: SOURCES)
    monkeypatch.setattr("havn.engine.wizard.warehouse.last_sync", lambda conn, script: (at.get(script), None, None))
    monkeypatch.setattr("havn.engine.ingest_sources.project_sources", lambda project_dir: {n: e for n, e, _ in SOURCES})
    (tmp_path / "project.yml").write_text("name: t\ndatabase:\n  path: w.duckdb\n")
    return tmp_path, at


def test_yesterday_is_missing_until_something_is_loaded_after_it(loaded):
    root, at = loaded
    assert yesterday.missing(None, root, TODAY) is None, "nothing was ever loaded, which is told elsewhere"
    at["ingest/connector_shop.py"] = dt.datetime(2026, 12, 28, 13, 42)
    at["ingest/connector_books.py"] = dt.datetime(2026, 12, 29, 6, 1)
    assert yesterday.missing(None, root, TODAY) == {"day": "2026-12-28", "sources": ["shop"], "at": None}
    assert yesterday.missing(None, root, TODAY, ["landing.invoices"]) is None and yesterday.missing(None, root, TODAY, ["bronze.shop_order"])
    at["ingest/connector_shop.py"] = dt.datetime(2026, 12, 29, 2, 9)
    assert yesterday.missing(None, root, TODAY) is None


def test_when_it_comes_by_itself_is_told(loaded):
    root, at = loaded
    at["ingest/connector_shop.py"] = dt.datetime(2026, 12, 28, 13, 42)
    (root / "orchestration").mkdir()
    (root / "orchestration" / "simple-shop.yml").write_text(
        "name: simple-shop\ntargets: [ingest/connector_shop.py]\nschedules: ['0 6 * * *']\ntimezone: Europe/Oslo\n")
    assert yesterday.missing(None, root, TODAY)["at"]


def test_a_number_is_as_new_as_the_oldest_load_behind_it(loaded):
    root, at = loaded
    at["ingest/connector_shop.py"], at["ingest/connector_books.py"] = dt.datetime(2026, 12, 29, 6), dt.datetime(2026, 12, 27, 6)
    assert yesterday.loaded_at(None, root, ["landing.shop_orders", "landing.invoices"]) == dt.datetime(2026, 12, 27, 6)
    assert yesterday.loaded_at(None, root, ["landing.shop_orders"]) == dt.datetime(2026, 12, 29, 6)
    assert yesterday.loaded_at(None, root, ["landing.other"]) is None


SUNDAY = D(2026, 12, 27)
POINTS = [(SUNDAY - dt.timedelta(weeks=n), v) for n, v in enumerate([13_545, 38_000, 40_000, 36_000, 39_000])]


def test_a_day_is_held_against_the_same_day_of_the_week():
    assert yesterday.usual(POINTS, SUNDAY, "kr", "nb").replace("\u00a0", " ") == "24 955 kr mindre enn en vanlig søndag. Forrige søndag: 38 000 kr."
    more = [(SUNDAY, 50_000), *POINTS[1:]]
    assert yesterday.usual(more, SUNDAY, "kr", "en").replace("\u00a0", " ").split(". ")[0].endswith("more than a usual Sunday")
    assert yesterday.usual([(SUNDAY, 38_100), *POINTS[1:]], SUNDAY, "kr", "nb").startswith("Som en vanlig søndag.")
    assert yesterday.usual(POINTS[:4], SUNDAY, "kr", "nb") is None, "three Sundays are too few"
    # A Sunday between others with nothing on it is a day nothing was sold.
    assert yesterday.usual([POINTS[0], POINTS[2], POINTS[4], (SUNDAY - dt.timedelta(weeks=5), 1)], SUNDAY, "kr", "nb") is not None


def test_a_number_says_which_system_it_is_from_where_there_are_two(loaded, monkeypatch):
    root, _ = loaded
    assert yesterday.whose(root, ["bronze.acc_invoice"], "nb") == "i regnskapet"
    assert yesterday.whose(root, ["landing.shop_orders"], "nb") == "i nettbutikken"
    assert yesterday.whose(root, ["landing.invoices", "landing.shop_orders"], "nb") is None
    monkeypatch.setattr(yesterday, "sources_of", lambda project_dir: SOURCES[1:])
    assert yesterday.whose(root, ["bronze.acc_invoice"], "nb") is None


LOADS = """db.execute("CREATE SCHEMA IF NOT EXISTS landing")
db.execute("CREATE SCHEMA IF NOT EXISTS bronze")
db.execute("CREATE OR REPLACE TABLE landing.{table} AS SELECT current_date - 1 AS day, {amount} AS amount")
db.execute("CREATE OR REPLACE VIEW bronze.{shape} AS SELECT day AS {day}, CAST(amount AS DECIMAL(18, 2)) AS amount_ex_vat FROM landing.{table}")
"""


def test_one_press_loads_every_source_that_lacks_yesterday_and_says_what_was_sold(tmp_path, monkeypatch):
    from havn.engine.wizard import jobs

    (tmp_path / "project.yml").write_text("name: t\ndatabase:\n  path: w.duckdb\nsimple_view:\n  enabled: true\n")
    (tmp_path / "ingest").mkdir()
    (tmp_path / "ingest" / "connector_shop.py").write_text(LOADS.format(table="shop_orders", amount=48665, shape="shop_order", day="order_date"))
    (tmp_path / "ingest" / "connector_books.py").write_text(LOADS.format(table="invoices", amount=58215, shape="acc_invoice", day="invoice_date"))
    record = tmp_path / ".havn" / "wizard" / "connections.json"
    record.parent.mkdir(parents=True)
    record.write_text(json.dumps({name: {k: v for k, v in entry.items()} for name, entry, _ in SOURCES}))
    duckdb.connect(str(tmp_path / "w.duckdb")).close()
    reset_shared_conn()
    clear_config_cache()
    server_app.PROJECT_DIR, server_app.AUTH_ENABLED = tmp_path, False
    from fastapi.testclient import TestClient

    c = TestClient(server_app.app)
    late = {"day": "2026-12-28", "sources": ["shop", "books"], "at": None}
    monkeypatch.setattr(yesterday, "missing", lambda *a, **k: late)
    home = c.get("/api/simple/home").json()
    assert home.get("late") == {**late, "loading": False, "starts": False}, home
    body = c.post("/api/wizard/sessions", json={"kind": "load_source", "locale": "nb"}).json()
    jobs.wait(body["session"]["id"])
    step = c.get(f"/api/wizard/sessions/{body['session']['id']}").json()["step"]
    assert step["state"] == "loaded", step
    text = step["props"]["text"].replace("\u00a0", " ")
    assert "Salget i nettbutikken" in text and "48 665 kr" in text and "58 215" not in text and "rader" not in text
    monkeypatch.setattr(yesterday, "missing", lambda *a, **k: None)
    assert c.post("/api/wizard/sessions", json={"kind": "load_source"}).status_code == 404, "nothing is late"
    reset_shared_conn()


def test_a_load_somebody_started_is_seen_until_it_is_done(tmp_path, monkeypatch):
    monkeypatch.setattr(yesterday, "sources_of", lambda project_dir: SOURCES)
    load = sessions.Session(id=sessions.new_id(), kind="load_source", user="kari", locale="nb", state="loading")
    load.data["sources"], load.job = ["shop"], {"status": "running"}
    sessions.save(tmp_path, load)
    assert yesterday.loading_by_hand(tmp_path)
    load.data["sources"] = ["payroll"]
    sessions.save(tmp_path, load)
    assert not yesterday.loading_by_hand(tmp_path), "another source has no part in the day"
    load.data["sources"], load.job = ["shop"], {"status": "done"}
    sessions.save(tmp_path, load)
    assert not yesterday.loading_by_hand(tmp_path)


def test_a_source_that_loads_by_itself_is_loaded_once_when_somebody_opens_the_page(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from havn.engine.wizard.sources import loading_times

    jobs = {"shop": SimpleNamespace(name="simple-shop", enabled=True, schedules=["0 6 * * *"], cron=None),
            "books": SimpleNamespace(name="simple-books", enabled=True, schedules=[], cron=None)}
    monkeypatch.setattr("havn.engine.ingest_sources.project_sources", lambda project_dir: {n: {"script": n} for n in jobs})
    monkeypatch.setattr(loading_times, "_jobs", lambda project_dir, script: [jobs[script]])
    assert loading_times.on_opening(tmp_path, ["shop", "books"], "2026-12-29") == ["simple-shop"], "the books are loaded when somebody asks"
    loading_times.was_opened(tmp_path, ["shop"], "2026-12-29")
    assert loading_times.on_opening(tmp_path, ["shop"], "2026-12-29") == [] and loading_times.on_opening(tmp_path, ["shop"], "2026-12-30") == ["simple-shop"]


def test_one_sale_for_the_day_and_what_the_books_differ_by_is_named(tmp_path, monkeypatch):
    import duckdb

    monkeypatch.setattr(yesterday, "sources_of", lambda project_dir: SOURCES)
    conn = duckdb.connect()
    conn.execute("""
        CREATE SCHEMA bronze;
        CREATE TABLE bronze.shop_order AS SELECT * FROM (VALUES ('1', '11', DATE '2026-12-28', 44000.0), ('2', '12', DATE '2026-12-28', 4665.0), ('3', '10', DATE '2026-12-27', 13545.0))
            t(order_id, invoice_number, order_date, amount_ex_vat);
        CREATE TABLE bronze.acc_invoice AS SELECT * FROM (VALUES ('11', DATE '2026-12-28', 44000.0), ('10', DATE '2026-12-28', 13545.0), ('99', DATE '2026-12-28', 2000.0))
            t(invoice_number, invoice_date, amount_ex_vat)""")
    said = yesterday.newest(conn, tmp_path, {"username": "a", "role": "admin"}, ["shop", "books"], TODAY, "nb").replace("\u00a0", " ").replace(" kr", "")
    assert said == ("Salget i nettbutikken 28. desember: 48 665. I regnskapet står det 59 545 den dagen: 2 000 er solgt utenom nettbutikken, "
                    "13 545 gjelder ordre fra en annen dag og 4 665 er ikke fakturert ennå.")
    # And it adds up.
    assert 48_665 + 2_000 + 13_545 - 4_665 == 59_545
