"""Going through the rows a model lists: who sees them, who may judge them, and what Home and the front page say."""

from __future__ import annotations

import duckdb
import pytest

from havn.engine.transform import run_transform
from tests.test_simple_api import scaffold, serve

MODEL = """@config materialized=table, schema=gold
@description Postings somebody should look at
@col flag_id: What a posting is known by
@assert judged(flag_id, amount), severity=warn

SELECT * FROM landing.src
"""
ODD = "/api/judgements/gold.odd"


@pytest.fixture
def shop(tmp_path):
    root = scaffold(tmp_path / "p")
    (root / "transform" / "gold" / "odd.sql").write_text(MODEL)
    (root / "transform" / "gold" / "plain.sql").write_text("@config materialized=table, schema=gold\n\nSELECT 1 AS x\n")
    conn = duckdb.connect(str(root / "warehouse.duckdb"))
    conn.execute("CREATE SCHEMA landing")
    conn.execute("CREATE TABLE landing.src AS SELECT * FROM (VALUES ('a', 'cost_missing', DATE '2025-06-01', 'Wages', 900.00), "
                 "('b', 'cost_missing', DATE '2026-06-01', 'Wages', 950.00), ('c', 'same_bill', DATE '2025-07-03', 'Rent', 12.50)) "
                 "t(flag_id, kind, day, about, amount)")
    run_transform(conn, root / "transform", force=True, project_dir=root)
    conn.close()
    with serve(root) as c:
        login = c.post("/api/auth/setup", json={"username": "admin", "password": "adminpass1", "role": "admin"}).json()["token"]
        c.headers["Authorization"] = f"Bearer {login}"
        c.post("/api/users", json={"username": "vi", "password": "vipass1234", "role": "viewer"})
        token = c.post("/api/auth/login", json={"username": "vi", "password": "vipass1234"}).json()["token"]
        c.viewer = {"Authorization": f"Bearer {token}"}
        c.root = root
        yield c


def by_flag(body):
    return {r["flag"]: r for r in body["rows"]}


def test_a_list_is_gone_through_row_by_row_and_by_rule(shop):
    assert shop.get("/api/judgements").json() == [{"model": "gold.odd", "about": "Postings somebody should look at", "open": 3, "rows": 3}]
    body = shop.get(ODD).json()
    assert body["key"] == "flag_id" and body["judged_on"] == ["amount"] and body["can_judge"]
    assert [c["name"] for c in body["columns"]] == ["flag_id", "kind", "day", "about", "amount"]
    assert body["columns"][-1]["type"].startswith("DECIMAL")
    assert all(r["open"] and r["judgement"] is None and r["rule"] is None for r in body["rows"])

    after = shop.post(ODD, json={"flags": ["c"], "answer": "wrong", "reason": " Paid twice. "}).json()
    said = by_flag(after)["c"]
    assert not said["open"] and {**said["judgement"], "at": None} == {"answer": "wrong", "reason": "Paid twice.", "by": "admin", "at": None}

    after = shop.post(f"{ODD}/rules", json={"flag": "a", "same": ["kind", "about"], "month_of": "day", "reason": "Holiday pay"}).json()
    rows = by_flag(after)
    assert not rows["a"]["open"] and not rows["b"]["open"] and rows["b"]["rule"]["by"] == "admin"
    assert rows["a"]["rule"]["when"] == "kind = 'cost_missing' AND about = 'Wages' AND MONTH(day) = 6"
    assert "Holiday pay" in (shop.root / "rules.yml").read_text()
    # What Home says holds at once, without a build.
    assert not [a for a in shop.get("/api/home").json()["attention"] if a["subject"] == "gold.odd"]

    after = shop.delete(f"{ODD}/rules", params={"when": rows["a"]["rule"]["when"]}).json()
    assert [f for f, r in by_flag(after).items() if r["open"]] == ["a", "b"]
    after = shop.post(ODD, json={"flags": ["c"], "answer": "open"}).json()
    assert by_flag(after)["c"]["judgement"] is None and sum(r["open"] for r in after["rows"]) == 3
    [entry] = [a for a in shop.get("/api/home").json()["attention"] if a["subject"] == "gold.odd"]
    assert entry["kind"] == "judge" and entry["detail"] == "3 of 3 rows waiting for a judgement" and entry["severity"] == "warn"


def test_what_a_row_was_judged_on_is_told_when_it_has_changed(shop):
    shop.post(ODD, json={"flags": ["a"], "answer": "fine", "reason": "Agreed"})
    from havn.server.deps import get_shared_conn

    get_shared_conn().cursor().execute("UPDATE gold.odd SET amount = 901 WHERE flag_id = 'a'")
    row = by_flag(shop.get(ODD).json())["a"]
    assert row["open"] and row["was"] == "900.00" and row["judgement"]["reason"] == "Agreed"


def test_one_who_only_reads_sees_the_list_and_changes_nothing(shop):
    body = shop.get(ODD, headers=shop.viewer).json()
    assert len(body["rows"]) == 3 and not body["can_judge"]
    assert shop.post(ODD, headers=shop.viewer, json={"flags": ["a"], "answer": "fine"}).status_code == 403
    assert shop.post(f"{ODD}/rules", headers=shop.viewer, json={"flag": "a", "same": ["kind"], "reason": "x"}).status_code == 403
    assert shop.delete(f"{ODD}/rules", headers=shop.viewer, params={"when": "x"}).status_code == 403


def test_the_front_page_says_it_to_those_who_can_judge(shop):
    said = [{"model": "gold.odd", "about": "Postings somebody should look at", "open": 3}]
    assert shop.get("/api/simple/home?quick=true").json()["judge"] == said
    assert shop.get("/api/simple/home?quick=true", headers=shop.viewer).json()["judge"] == []
    shop.post(ODD, json={"flags": ["a", "b", "c"], "answer": "fine", "reason": "x"})
    assert shop.get("/api/simple/home?quick=true").json()["judge"] == []


def mask(shop, column):
    r = shop.post("/api/masking/policies", json={"schema_name": "gold", "table_name": "odd", "column_name": column, "method": "redact"})
    assert r.status_code == 200, r.text


def test_a_masked_column_stays_masked_in_what_is_said_about_a_row(shop):
    shop.post(f"{ODD}/rules", json={"flag": "c", "same": ["about"], "reason": "Known"})
    shop.post(ODD, json={"flags": ["a"], "answer": "fine", "reason": "Agreed"})
    from havn.server.deps import get_shared_conn

    get_shared_conn().cursor().execute("UPDATE gold.odd SET amount = 901 WHERE flag_id = 'a'")
    mask(shop, "amount")
    text = shop.get(ODD, headers=shop.viewer)
    rows = by_flag(text.json())
    assert "900" not in text.text and rows["a"]["was"] is None and rows["c"]["rule"] == {"reason": "Known", "by": "admin", "since": rows["c"]["rule"]["since"], "when": None}
    mask(shop, "flag_id")
    assert shop.get(ODD, headers=shop.viewer).status_code == 403
    assert shop.get("/api/judgements", headers=shop.viewer).json() == []


def test_what_cannot_be_done_says_why(shop):
    assert shop.get("/api/judgements/gold.plain").status_code == 404
    assert shop.post(ODD, json={"flags": ["gone"], "answer": "fine"}).status_code == 404
    assert shop.post(ODD, json={"flags": ["a"], "answer": "perhaps"}).status_code == 422
    assert shop.post(f"{ODD}/rules", json={"flag": "a", "same": ["nope"], "reason": "x"}).status_code == 400
    assert shop.delete(f"{ODD}/rules", params={"when": "1 = 1"}).status_code == 404
    (shop.root / "rules.yml").write_text("- model: gold.odd\n  when: nowhere = 1\n  reason: x\n")
    r = shop.get(ODD)
    assert r.status_code == 409 and "nowhere" in r.json()["detail"]
    [entry] = shop.get("/api/judgements").json()
    assert entry["open"] is None and "nowhere" in entry["problem"]
    (shop.root / "rules.yml").write_text("- model: gold.odd\n  reason: x\n")
    assert "Rule 1 in rules.yml has no `when`" in shop.get(ODD).json()["detail"]
    assert shop.post(f"{ODD}/rules", json={"flag": "a", "same": ["kind"], "reason": "x"}).status_code == 409
