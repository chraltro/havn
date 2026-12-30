"""After an update somebody can see which numbers moved, and by how much."""

from __future__ import annotations

from datetime import timedelta

import duckdb
import pytest

from havn.engine.database import ensure_meta_table
from havn.engine.wizard.saved import moved_since


def _now(rows, total, period=None, metric="overdue"):
    table = {"columns": [{"name": "customer"}, {"name": metric}], "rows": rows, "row_count": len(rows)}
    return moved_since.numbers({"spec": {"metrics": [metric]}}, table, {"value": total, "period": period})


@pytest.fixture
def conn():
    with duckdb.connect() as c:
        ensure_meta_table(c)
        yield c


def test_the_difference_is_told_for_a_day_and_the_same_numbers_say_nothing(conn, monkeypatch):
    first = _now([["Kari", 926552], ["Ola", 10]], 926562)
    assert moved_since.look(conn, "ingrid", "overdue", first) is None, "the first time there is nothing to compare with"
    assert moved_since.look(conn, "ingrid", "overdue", first, only_new=True) is None

    then = _now([["Kari", 897527], ["Ola", 10.001], ["Per", 5]], 897542.001)
    found = moved_since.look(conn, "ingrid", "overdue", then, only_new=True)
    assert found["total"] == [926562, 897542.001]
    assert found["rows"] == [["Kari", 926552, 897527], ["Per", None, 5]], "largest first, and a rounding is no change"
    assert moved_since.look(conn, "ingrid", "overdue", then, only_new=True) is None
    assert moved_since.look(conn, "ingrid", "overdue", then)["total"] == [926562, 897542.001], "still there on the way back"
    assert moved_since.look(conn, "roar", "overdue", then) is None, "somebody else has their own"

    later = moved_since._utc() + timedelta(hours=25)
    monkeypatch.setattr(moved_since, "_utc", lambda: later)
    assert moved_since.look(conn, "ingrid", "overdue", then) is None


def test_a_new_month_is_not_a_change_of_the_old_one(conn):
    moved_since.look(conn, "ingrid", "sales", _now([["2026-11-01", 100]], 100, "2026-11-01"))
    found = moved_since.look(conn, "ingrid", "sales", _now([["2026-12-01", 7], ["2026-11-01", 100]], 7, "2026-12-01"))
    assert found["total"] is None and found["rows"] == [["2026-12-01", None, 7]]


def test_other_columns_and_long_answers_compare_the_total_alone(conn):
    long = [[str(i), 1] for i in range(moved_since.MOST_ROWS + 1)]
    moved_since.look(conn, "ingrid", "long", _now(long, 5))
    assert moved_since.look(conn, "ingrid", "long", _now(long, 6)) | {"since": None} == {"since": None, "total": [5, 6], "rows": [], "more": 0}
    moved_since.look(conn, "ingrid", "other", _now([["Kari", 1]], 1))
    assert moved_since.look(conn, "ingrid", "other", _now([["Kari", 9]], 9, metric="turnover")) is None, "another measure is another number"
    moved_since.look(conn, "ingrid", "masked", _now([["***", 1], ["***", 2]], 3))
    assert moved_since.look(conn, "ingrid", "masked", _now([["***", 1], ["***", 9]], 10))["rows"] == [], "nobody knows which is which"
    hidden = {"columns": [{"name": "customer"}, {"name": "overdue", "hidden": True}], "rows": []}
    assert moved_since.numbers({"spec": {"metrics": ["overdue"]}}, hidden, None) is None


def test_deleting_somebody_deletes_what_they_saw(conn):
    from havn.together.auth import create_user, delete_user

    create_user(conn, "kari", "long-enough", "admin")
    create_user(conn, "ola", "long-enough", "viewer")
    moved_since.look(conn, "ola", "overdue", _now([["Kari", 1]], 1))
    delete_user(conn, "ola")
    assert conn.execute("SELECT count(*) FROM _havn.numbers_seen").fetchone() == (0,)
