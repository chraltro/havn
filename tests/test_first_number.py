"""The number on the front page before anybody has asked."""

from __future__ import annotations

from datetime import date

import duckdb
import pytest

from havn.engine.governance.viewer import on_page
from havn.engine.wizard.numbers import first_number

USER = on_page({"username": "kari", "role": "admin", "attributes": {}})


@pytest.mark.parametrize("today", [date(2027, 1, 1), date(2027, 1, 9)])
def test_a_month_from_the_books_is_not_yesterday_in_the_web_shop(tmp_path, today):
    conn = duckdb.connect()
    conn.execute("CREATE SCHEMA bronze")
    conn.execute(f"CREATE TABLE {first_number._BOOKS[0]} ({first_number._BOOKS[1]} DATE, amount_ex_vat DOUBLE)")
    conn.execute(f"INSERT INTO {first_number._BOOKS[0]} VALUES ('2026-12-04', 1000), ('2026-12-28', 250)")
    got = first_number.shown(conn, tmp_path, USER, today)
    assert (got["from"], got["value"], got["start"], got["yesterday"]) == ("books", 1250.0, "2026-12-01", False)
