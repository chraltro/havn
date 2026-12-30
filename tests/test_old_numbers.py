"""A number that is older than the data says so, wherever somebody reads it, and stops when it is right again."""

from __future__ import annotations

import pytest

from havn.engine.wizard.meetings.meeting import same_figures
from tests.test_simple_api import SLUG, h, serve, world  # noqa: F401 - fixture


@pytest.fixture
def c(world):  # noqa: F811
    with serve(world["project"]) as client:
        yield client


def query(sql: str, *params):
    from havn.server.deps import get_shared_conn

    cur = get_shared_conn().cursor()
    try:
        return cur.execute(sql, list(params)).fetchall()
    finally:
        cur.close()


def test_a_number_from_before_the_last_load_says_so(c, world):  # noqa: F811
    admin = h(world, "admin")
    at = f"/api/simple/answers/{SLUG}?locale=en"
    d = c.post("/api/simple/dashboards", json={"title": "Sales"}, headers=admin).json()["id"]
    c.post(f"/api/simple/dashboards/{d}/tiles", json={"answer": SLUG}, headers=admin)

    def told() -> list[bool]:
        return [c.get(at, headers=admin).json()["freshness"]["waits"], c.get(f"/api/simple/dashboards/{d}?locale=en", headers=admin).json()["waits"]]

    assert told() == [False, False]
    query("UPDATE _havn.model_state SET last_run_at = last_run_at - INTERVAL 1 DAY")
    try:
        assert told() == [True, True]
        # A view reads what is there now.
        query("UPDATE _havn.model_state SET materialized_as = 'view_' WHERE materialized_as = 'table'")
        assert told() == [False, False]
        query("UPDATE _havn.model_state SET materialized_as = 'table' WHERE materialized_as = 'view_'")
    finally:
        query("UPDATE _havn.model_state SET last_run_at = last_run_at + INTERVAL 1 DAY")
    assert told() == [False, False]
    c.delete(f"/api/dashboards/{d}", headers=admin)


def test_two_readings_of_the_same_numbers():
    assert same_figures({"value": 0.1 + 0.2, "rows": [["a", 1], ["b", 2]]}, {"value": 0.3, "rows": [["b", 2.0], ["a", 1.0]]})
    # Names that have been hidden since are no other numbers.
    assert same_figures({"value": 3, "rows": [["a", 1], ["b", 2]]}, {"value": 3, "rows": [["***", 3]]})
    assert not same_figures({"value": 97139}, {"value": 47139})
    assert not same_figures({"value": 1, "rows": [["a", 1]]}, {"value": 1, "rows": [["a", 2]]})
