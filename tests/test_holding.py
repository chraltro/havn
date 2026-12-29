"""New columns with pay, health or birth numbers are masked until somebody decides."""

from __future__ import annotations

import duckdb
import pytest

from havn.engine.auth import create_user, ensure_auth_tables
from havn.engine.importer import import_file
from havn.engine.masking import delete_policy, load_policies
from havn.engine.runner import run_script

STAFF = "name,email,annual_salary,shop\nOla Hansen,ola@x.no,612000,Moss\nKari Lie,kari@x.no,580000,Oslo\n"


@pytest.fixture
def conn():
    with duckdb.connect() as c:
        ensure_auth_tables(c)
        create_user(c, "ola", "a-long-password-1", role="admin")
        yield c


def masked(conn) -> set[str]:
    return {f"{p['schema_name']}.{p['table_name']}.{p['column_name']}" for p in load_policies(conn)}


def script(tmp_path, select: str):
    path = tmp_path / "ingest" / "staff.py"
    path.parent.mkdir(exist_ok=True)
    path.write_text(f'db.execute("CREATE SCHEMA IF NOT EXISTS landing")\n'
                    f'db.execute("CREATE OR REPLACE TABLE landing.staff AS SELECT {select}")\n', encoding="utf-8")
    return path


def test_an_uploaded_file_with_pay_is_held_back(conn, tmp_path):
    path = tmp_path / "staff.csv"
    path.write_text(STAFF, encoding="utf-8")
    got = import_file(conn, str(path))
    assert [h["column"] for h in got["held"]] == ["annual_salary"]
    assert masked(conn) == {"landing.staff.annual_salary"}


def test_a_mask_somebody_took_away_stays_away(conn, tmp_path):
    path = script(tmp_path, "'Ola' AS name, 612000 AS annual_salary")
    first = run_script(conn, path)
    assert first["status"] == "success" and "Held back: landing.staff.annual_salary" in first["log_output"]
    delete_policy(conn, load_policies(conn)[0]["id"])
    assert "held" not in run_script(conn, path)
    assert masked(conn) == set()


def test_a_new_column_in_an_old_source_is_held_back_and_the_old_ones_are_not(conn, tmp_path):
    conn.execute("CREATE SCHEMA landing; CREATE TABLE landing.staff AS SELECT 'Ola' AS name, 612000 AS annual_salary")
    run_script(conn, script(tmp_path, "'Ola' AS name, 612000 AS annual_salary, 4000 AS bonus_salary"))
    assert masked(conn) == {"landing.staff.bonus_salary"}


def test_nothing_is_held_without_accounts(tmp_path):
    path = tmp_path / "staff.csv"
    path.write_text(STAFF, encoding="utf-8")
    with duckdb.connect() as conn:
        assert import_file(conn, str(path))["held"] == []
