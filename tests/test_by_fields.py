"""A figure from the tables of the connected sources, without anybody having asked for the number first."""

from __future__ import annotations

import json

import pytest
from test_dashboard_tiles import c, h, made, ok, seen, shop  # noqa: F401 - the fixtures

from havn.engine.wizard.saved import answers

AMOUNT = "fields:landing.post:amount"


@pytest.fixture
def books(shop, c):  # noqa: F811
    """A ledger, its accounts, and a table where the key is there twice for one account."""
    from havn.server.deps import get_shared_conn

    project = shop["project"]
    cur = get_shared_conn().cursor()
    cur.execute("CREATE SCHEMA IF NOT EXISTS landing")
    cur.execute("""CREATE OR REPLACE TABLE landing.post AS SELECT * FROM (VALUES
        (1, DATE '2026-10-03', DATE '2026-11-02', 5000, 100.50, 0.25), (2, DATE '2026-10-20', DATE '2026-12-01', 6300, 40.00, 0.25),
        (3, DATE '2026-11-03', DATE '2026-12-02', 5000, 110.00, 0.25)) t(id, posted, due, account_number, amount, vat_percent)""")
    cur.execute("CREATE OR REPLACE TABLE landing.account AS SELECT * FROM (VALUES (5000, 'Lønn'), (6300, 'Leie lokale')) t(account_number, account_name)")
    cur.execute("CREATE OR REPLACE TABLE landing.note AS SELECT * FROM (VALUES (5000, 'a'), (5000, 'b')) t(account_number, note)")
    path = project / ".havn" / "wizard" / "connections.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    was = path.read_text() if path.is_file() else None
    path.write_text(json.dumps({"books": {"connector": "postgres", "script": "ingest/x.py", "tables": ["post", "account", "note"], "label": "Bøkene"}}))
    yield project
    path.write_text(was) if was is not None else path.unlink()
    for a in answers.list_answers(project):
        if a.get("origin") == "by_hand":
            answers.delete_answer(project, a["slug"])
    for file in [*(project / "transform").rglob("*_fields*.sql"), *(project / "metrics").glob("post_*.yml"), *(project / "metrics").glob("account_*.yml")]:
        file.unlink()


def test_the_fields_of_a_source_are_offered_as_numbers(c, books, shop):  # noqa: F811
    got = {n["metric"]: n for n in ok(c.get("/api/simple/numbers/fields?locale=nb"))["numbers"]}
    n = got[AMOUNT]
    assert (n["label"], n["group"]) == ("Beløp", "Bøkene, post")
    # The name of an account comes from the table the number points to; what has the key twice is left out.
    assert [s["label"] for s in n["splits"]] == ["Kontonavn", "Kontonummer"]
    assert [d["name"] for d in n["dates"]] == ["posted", "due"] and n["steps"][-1] == "year"
    # A share and an id are not added up, and every table has its number of rows.
    assert {m for m in got if m.startswith("fields:landing.post")} == {AMOUNT, "fields:landing.post:*"}
    assert c.get("/api/simple/numbers/fields", headers=h(shop, "vi")).status_code == 403


def test_it_is_looked_at_before_anything_is_written_and_kept_as_an_answer(c, books, shop):  # noqa: F811
    choice = {"metric": AMOUNT, "split": "account_name", "step": "month"}
    before = {p for p in books.rglob("*") if p.is_file() and p.suffix in (".sql", ".yml")}
    looked = ok(c.post("/api/simple/numbers/preview?locale=nb", json=choice))
    assert sorted(looked["names"]) == ["Leie lokale", "Lønn"] and looked["table"]["columns"][-1]["label"] == "Beløp"
    assert sorted(r[2] for r in looked["table"]["rows"]) == [40.0, 100.5, 110.0]
    assert {p for p in books.rglob("*") if p.is_file() and p.suffix in (".sql", ".yml")} == before
    for wrong in ({"metric": "fields:landing.post:vat_percent"}, {"metric": "fields:landing.gone:amount"}, {**choice, "day": "id"},
                  {"metric": 'fields:landing.post:amount") FROM x --'}, {**choice, "split": "id"}):
        assert c.post("/api/simple/numbers/preview?locale=nb", json=wrong).status_code == 400, wrong

    slug = ok(c.post("/api/simple/numbers?locale=nb", json={**choice, "only": ["Lønn"], "title": "Lønn"}))["slug"]
    page = ok(c.get(f"/api/simple/answers/{slug}?locale=nb"))
    assert [r[2] for r in page["table"]["rows"]] == [110.0, 100.5]
    saved = answers.load_answer(books, slug)
    assert saved["models"] == ["silver.post_fields"] and saved["sources"] == ["landing.account", "landing.post"]
    checks = {k["id"]: k for k in ok(c.post(f"/api/simple/answers/{slug}/check?locale=nb"))["checks"]}
    assert checks["drill_sums_match"]["status"] == checks["control_loaded"]["status"] == "pass", checks
    assert seen(c, made(c, slug), "2026-10")["tiles"][0]["value"] == 100.5

    # The number of rows, split by a name: the page's own reading must be over before the view is built.
    count = ok(c.post("/api/simple/numbers?locale=nb", json={"metric": "fields:landing.account:*", "split": "account_name", "title": "Kontoer"}))["slug"]
    page = ok(c.post(f"/api/simple/answers/{count}/check?locale=nb"))
    assert [k["status"] for k in page["checks"]] == ["pass"] * 3, page["checks"]

    # By another date it is another number on the same view.
    due = ok(c.post("/api/simple/numbers?locale=nb", json={"metric": AMOUNT, "step": "month", "day": "due", "title": "Forfaller"}))["slug"]
    assert answers.load_answer(books, due)["spec"]["metrics"] == ["post_amount_2"]
    assert [r[1] for r in ok(c.get(f"/api/simple/answers/{due}?locale=nb"))["table"]["rows"]] == [150.0, 100.5]
    assert len(list((books / "transform").rglob("post_fields*.sql"))) == 1
    assert ok(c.get("/api/simple/home?locale=nb"))["by_hand"] is True
    assert ok(c.get("/api/simple/home?locale=nb", headers=h(shop, "ed")))["by_hand"] is False
