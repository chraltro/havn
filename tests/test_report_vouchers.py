"""Which vouchers made a figure in a report another, and that a failed load stands in the way of a new version."""

from __future__ import annotations

import datetime as dt

import pytest

from havn.engine.wizard.meetings import behind_then
from tests.test_simple_api import h, serve, world  # noqa: F401 - fixture
from tests.test_simple_reports import make, prepare, read

TWO = ("SELECT invoice_number, amount_excl_vat FROM landing.demo_invoice "
       "WHERE invoice_date BETWEEN '2026-11-02' AND '2026-11-28' "
       "AND NOT is_credit_note AND amount_excl_vat > 100 ORDER BY id LIMIT 2")


@pytest.fixture
def c(world):  # noqa: F811
    with serve(world["project"]) as client:
        yield client


def cursor():
    from havn.server.deps import get_shared_conn

    return get_shared_conn().cursor()


def change(c, who: dict, *statements: str) -> None:
    """Change what the source gave, and build on it."""
    cur = cursor()
    for sql in statements:
        cur.execute(sql)
    r = c.post("/api/transform", json={"targets": None, "force": True}, headers=who)
    assert r.status_code == 200, r.text


def more(invoice: int, by: int) -> str:
    return f"UPDATE landing.demo_invoice SET amount_excl_vat = amount_excl_vat + {by} WHERE invoice_number = {invoice}"


def moved(c, who: dict, rid: str, **between) -> dict:
    r = c.get(f"/api/simple/reports/{rid}/vouchers", params={"locale": "en", **between}, headers=who)
    assert r.status_code == 200, r.text
    return r.json()["sections"]


def amounts(section: dict) -> dict:
    """``{invoice: (before, now, change)}``."""
    names = [col["name"] for col in section["columns"]]
    at = [names.index(n) for n in ("amount_before", "amount_now", "amount_change")]
    return {row[0]: tuple(None if row[i] is None else round(float(row[i]), 2) for i in at) for row in section["rows"]}


def test_the_invoices_that_moved_a_figure_are_named_with_before_and_now(c, world):  # noqa: F811
    admin, ed = h(world, "admin"), h(world, "ed")
    rid = make(c, ed)
    first = prepare(c, ed, rid)
    assert moved(c, ed, rid, since=1) == {}
    (one, was), (two, gone) = cursor().execute(TWO).fetchall()
    was, gone = float(was), float(gone)
    change(c, admin, more(one, 250),
           f"DELETE FROM landing.demo_invoice WHERE invoice_number = {two}")
    [found] = moved(c, ed, rid, since=1).values()
    assert amounts(found) == {str(one): (was, was + 250, 250.0), str(two): (gone, None, -gone)}
    assert found["rest"] == 0 and found["split"] == ["customer_name"]
    # The change of the vouchers is the change of the figure.
    c.post(f"/api/simple/reports/{rid}/reopen", headers=ed)
    second = prepare(c, ed, rid)
    by = second["sections"][0]["value"] - first["sections"][0]["value"]
    assert by == pytest.approx(250 - gone, abs=0.01)
    [between] = moved(c, ed, rid, since=1, until=2).values()
    assert amounts(between) == amounts(found)
    # What comes later is no part of the change between two versions.
    change(c, admin, more(one, 9))
    assert amounts(next(iter(moved(c, ed, rid, since=1, until=2).values()))) == amounts(found)
    assert amounts(next(iter(moved(c, ed, rid, since=2).values()))) == {str(one): (was + 250, was + 259, 9.0)}


def test_whoever_a_policy_limits_sees_no_vouchers(c, world):  # noqa: F811
    from havn.engine.row_policies import create_row_policy, delete_row_policy

    admin, ed = h(world, "admin"), h(world, "ed")
    rid = make(c, ed)
    prepare(c, ed, rid)
    [(one, _), _] = cursor().execute(TWO).fetchall()
    change(c, admin, more(one, 50))
    assert moved(c, h(world, "vi"), rid, since=1)
    cur = cursor()
    policy = create_row_policy(cur, schema_name="gold", table_name="revenue_by_customer_month",
                               filter_sql="revenue < 50000", exempted_roles=["admin", "editor"])
    try:
        assert moved(c, h(world, "vi"), rid, since=1) == {}
        assert moved(c, ed, rid, since=1)
    finally:
        delete_row_policy(cur, policy["id"])


def test_only_those_logged_in_read_the_vouchers_and_a_deleted_report_keeps_none(c, world):  # noqa: F811
    ed = h(world, "ed")
    rid = make(c, ed)
    prepare(c, ed, rid)
    assert c.get(f"/api/simple/reports/{rid}/vouchers", params={"since": 1}).status_code == 401
    assert "made_of" not in c.get(f"/api/simple/reports/{rid}", headers=ed).text
    assert c.get(f"/api/simple/reports/{rid}/vouchers", params={"since": 7}, headers=ed).status_code == 404
    kept = "SELECT count(*) FROM _havn.meeting_report_vouchers WHERE report_id = ?"
    assert cursor().execute(kept, [rid]).fetchall() == [(1,)]
    assert c.delete(f"/api/simple/reports/{rid}", headers=ed).status_code == 200
    assert cursor().execute(kept, [rid]).fetchall() == [(0,)]


def test_a_report_is_not_prepared_on_a_load_that_failed(c, world):  # noqa: F811
    from havn.engine.database import log_run

    ed = h(world, "ed")
    rid = make(c, ed)
    assert read(c, ed, rid)["not_loaded"] == []
    cur = cursor()
    [(script,)] = cur.execute(
        "SELECT target FROM _havn.run_log WHERE run_type = 'ingest' AND status = 'success' LIMIT 1").fetchall()
    log_run(cur, "ingest", script, "error", error="The server did not answer")
    draft = read(c, ed, rid)
    [failed] = draft["not_loaded"]
    assert failed["label"] and failed["at"] and failed["loaded_at"]
    r = c.post(f"/api/simple/reports/{rid}/prepare", json={"digest": draft["digest"]}, headers=ed)
    assert r.status_code == 409 and failed["label"] in r.json()["detail"]
    assert read(c, ed, rid)["state"] == "draft"
    log_run(cur, "ingest", script, "success")
    assert read(c, ed, rid)["not_loaded"] == []
    prepare(c, ed, rid)


def kept(*rows, by="voucher_number", split=("account",)) -> dict:
    return {"by": by, "split": list(split), "rows": [list(r) for r in rows]}


def test_what_was_moved_between_accounts_shows_on_both():
    found = behind_then.apart(kept(("7", "6300", "2026-11-01", 100.0), ("8", "6300", "2026-11-02", 5.0)),
                              kept(("7", "7790", "2026-11-01", 100.0), ("8", "6300", "2026-11-02", 5.0)))
    day = dt.date(2026, 11, 1)
    assert [(*r[:3], float(r[5])) for r in found["rows"]] == [("7", "6300", day, -100.0), ("7", "7790", day, 100.0)]


def test_what_has_no_number_is_one_sum_and_figures_split_otherwise_are_not_compared():
    found = behind_then.apart(kept((None, "1920", None, 1000.0)), kept((None, "1920", None, 1250.0)))
    assert found["rows"] == [] and float(found["rest"]) == 250
    assert behind_then.apart(kept(), kept(split=("customer",))) is None


def test_only_the_largest_are_shown_and_all_are_counted():
    many = behind_then.MOST_SHOWN + 5
    found = behind_then.apart(kept(), kept(*[(str(i), "6300", "2026-11-01", float(i + 1)) for i in range(many)]))
    assert found["count"] == many and len(found["rows"]) == behind_then.MOST_SHOWN
    assert float(found["rows"][0][5]) == many
