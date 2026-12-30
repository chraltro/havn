"""New columns with pay, health or birth numbers are masked until somebody decides."""

from __future__ import annotations

import duckdb
import pytest

from havn.engine.database import ensure_meta_table
from havn.engine.importer import import_file
from havn.engine.masking import delete_policy, load_policies
from havn.engine.runner import run_script
from havn.together.auth import create_user

STAFF = "name,email,annual_salary,shop\nOla Hansen,ola@x.no,612000,Moss\nKari Lie,kari@x.no,580000,Oslo\n"


@pytest.fixture
def conn():
    with duckdb.connect() as c:
        ensure_meta_table(c)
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


def test_what_gives_the_pay_away_is_held_too_and_a_month_is_not(conn, tmp_path, capsys):
    path = script(tmp_path, "i AS employee_id, DATE '2025-01-01' AS pay_month, '2025-01' AS pay_period, 40000 + i * 777 AS gross_pay, "
                            "(40000 + i * 777) * 0.141 AS employer_tax, 100 AS kommunenr, (40000 + i * 777) * 0.02 AS otp, 37.5 AS hours "
                            "FROM range(1, 9) r(i)")
    got = run_script(conn, path)
    assert masked(conn) == {f"landing.staff.{c}" for c in ("gross_pay", "employer_tax", "otp")}
    said = "Not held back in landing.staff: employee_id, pay_month, pay_period, kommunenr, hours"
    assert said in got["log_output"]
    # The terminal says the same as the page.
    assert "Held back: landing.staff.employer_tax" in " ".join(capsys.readouterr().out.split())


def test_the_same_names_mean_nothing_where_nobody_is_paid(conn, tmp_path):
    run_script(conn, script(tmp_path, "i AS order_id, i * 100.0 AS net, i * 25.0 AS tax FROM range(1, 9) r(i)"))
    assert masked(conn) == set()


def test_git_marks_the_file_a_masked_table_came_from(conn, tmp_path):
    from havn.engine.masking import create_policy
    from havn.server.routes import files, git

    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "staff.csv").write_text(STAFF)
    (tmp_path / "data" / "shops.csv").write_text("a,b\n1,2\n")
    script(tmp_path, "* FROM 'data/staff.csv'")
    conn.execute("CREATE SCHEMA landing; CREATE TABLE landing.staff (annual_salary INT)")
    create_policy(conn, schema_name="landing", table_name="staff", column_name="annual_salary", method="null")
    from contextlib import nullcontext

    listed = [{"path": f"data/{n}.csv", "status": "U", "staged": False} for n in ("staff", "shops")]
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(files, "reading_file", lambda: nullcontext(conn))
        git._mark_masked(tmp_path, listed)
    assert [f.get("masked", False) for f in listed] == [True, False]
