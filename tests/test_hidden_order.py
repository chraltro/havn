"""What a hidden column holds is not told by an order, a rank or a group in a model somebody saves.

The models are built by the system on the real values, so what follows the
values comes out in every column beside them. The test for the whole class is
at the end: the same model over two companies that differ only in what is
hidden, read by the one it is hidden from, has to look the same.
"""

from __future__ import annotations

import duckdb
import pytest

from havn.engine.database import ensure_meta_table
from havn.engine.governance import GovernanceError, run_governed
from havn.engine.governance.authoring import check_models
from havn.engine.governance.catalog import clear_cache
from havn.engine.masking import create_policy
from havn.engine.transform import run_transform

#: Editors: "Cannot run Python" is ticked for the first. A mask is promised to hold for her whatever she does.
NINA = {"username": "nina", "role": "editor", "attributes": {"no_python": True}}
LISE = {"username": "lise", "role": "editor"}
ADMIN = {"username": "root", "role": "admin"}
HEAD = "@config materialized={}, schema=gold\n\n"
HR = "landing.hr"

PAY = [900000, 410000, 730000, 520000, 1210000, 640000, 480000, 990000, 560000]
OTHER_PAY = [450000, 1190000, 505000, 940000, 430000, 820000, 760000, 415000, 1005000]
DAYS = [3, 0, 7, 3, 12, 0, 7, 1, 3]
OTHER_DAYS = [0, 7, 7, 1, 3, 3, 12, 0, 1]


def _company(root, pay=PAY, days=DAYS):
    clear_cache()
    (root / "transform" / "gold").mkdir(parents=True)
    (root / "project.yml").write_text("name: p\n")
    conn = duckdb.connect(str(root / "w.duckdb"))
    conn.execute("SET threads=1")
    conn.execute("CREATE SCHEMA landing")
    conn.execute(f"CREATE TABLE {HR} (id INT, name VARCHAR, dept VARCHAR, salary INT, days INT, email VARCHAR)")
    conn.executemany(f"INSERT INTO {HR} VALUES (?, ?, ?, ?, ?, ?)", [
        (i, f"N{i}", ("it", "hr", "x")[i % 3], p, d, f"p{p % 97}@a{d % 2}.no") for i, (p, d) in enumerate(zip(pay, days))])
    conn.execute("CREATE TABLE landing.known AS SELECT (400000 + n * 1000)::INT AS n, 'k' || n AS label FROM range(900) t(n)")
    ensure_meta_table(conn)
    for column in ("salary", "days", "email"):
        create_policy(conn, schema_name="landing", table_name="hr", column_name=column, method="redact")
    return conn


@pytest.fixture(scope="module")
def company(tmp_path_factory):
    root = tmp_path_factory.mktemp("company")
    conn = _company(root)
    yield root, conn
    conn.close()


def _save(company, sql, user=NINA, name="try", kind="table"):
    root, conn = company
    text = sql if sql.startswith("@") else HEAD.format(kind) + sql
    check_models(conn, user, root, {root / "transform" / "gold" / f"{name}.sql": text})
    return text


ORDERED = {
    "row_number": f"SELECT id, row_number() OVER (ORDER BY salary DESC) AS n FROM {HR}",
    "a named window": f"SELECT id, rank() OVER w AS n FROM {HR} WINDOW w AS (ORDER BY salary)",
    "ntile": f"SELECT id, ntile(4) OVER (ORDER BY salary) AS n FROM {HR}",
    "lag": f"SELECT id, lag(name) OVER (ORDER BY salary) AS n FROM {HR}",
    "first_value": f"SELECT id, first_value(name) OVER (PARTITION BY dept ORDER BY salary) AS n FROM {HR}",
    "a partition": f"SELECT id, count(*) OVER (PARTITION BY salary // 100000) AS n FROM {HR}",
    "a frame": f"SELECT id, sum(id) OVER (ORDER BY id ROWS BETWEEN days PRECEDING AND CURRENT ROW) AS n FROM {HR}",
    "a window nobody reads": f"WITH a AS (SELECT id, rank() OVER (ORDER BY salary) AS r FROM {HR}) SELECT id FROM a",
    "in a subquery": f"SELECT id FROM (SELECT *, rank() OVER (ORDER BY salary) AS r FROM {HR})",
    "by its other name": f"SELECT id, salary AS q, rank() OVER (ORDER BY q) AS r FROM {HR}",
    "the whole row": f"SELECT id, rank() OVER (ORDER BY h) AS r FROM {HR} h",
    "order and no limit": f"SELECT * FROM (SELECT id, name FROM {HR} ORDER BY salary DESC)",
    "order by all": f"SELECT salary, name FROM {HR} ORDER BY ALL",
    "asof": f"SELECT h.id, k.label FROM {HR} h ASOF JOIN landing.known k ON h.salary >= k.n",
    "distinct on": f"SELECT DISTINCT ON (dept) name, dept FROM {HR} ORDER BY dept, salary",
    "lateral": f"SELECT d.dept, t.name FROM (SELECT DISTINCT dept FROM {HR}) d, "
               f"LATERAL (SELECT name FROM {HR} h WHERE h.dept = d.dept ORDER BY salary DESC LIMIT 1) t",
    "a join in brackets": f"SELECT h.id FROM landing.known q JOIN ({HR} h JOIN landing.known k ON h.salary = k.n) ON q.n = k.n",
}


@pytest.mark.parametrize("sql", ORDERED.values(), ids=ORDERED)
def test_an_order_or_a_rank_by_a_hidden_column_is_refused_and_told_why(company, sql):
    for user in (NINA, LISE):
        with pytest.raises(GovernanceError, match="(?s)is masked.*would tell what the column holds.*Ask somebody who sees it"):
            _save(company, sql, user)
    _save(company, sql, ADMIN)


GROUPED = {
    "group by": f"SELECT days, list(name) AS n FROM {HR} GROUP BY days",
    "group by a bucket": f"SELECT salary // 100000 AS b, list(name) AS n FROM {HR} GROUP BY ALL",
    "distinct": f"SELECT DISTINCT dept, days FROM {HR}",
    "union": f"SELECT count(*) AS n FROM (SELECT days FROM {HR} WHERE id = 1 UNION SELECT 3)",
    "known values mixed in": f"SELECT list(name) AS n, max(k) AS k FROM (SELECT name, salary AS s, NULL AS k FROM {HR} "
                             "UNION ALL SELECT NULL, n, n FROM landing.known) GROUP BY s",
    "the names of columns": f"SELECT * FROM (PIVOT {HR} ON days USING count(*) GROUP BY dept)",
    "a key that keeps one": f"@config materialized=incremental, schema=gold, unique_key=days\n\nSELECT id, days FROM {HR}",
    "an error with the value": f"SELECT id, CASE WHEN salary > 900000 THEN error('x' || salary) END AS r FROM {HR}",
}


@pytest.mark.parametrize("sql", GROUPED.values(), ids=GROUPED)
def test_with_sql_only_who_stands_together_is_not_told_either(company, sql):
    with pytest.raises(GovernanceError):
        _save(company, sql)


def test_a_group_is_refused_with_a_way_to_do_it(company):
    with pytest.raises(GovernanceError, match=r"Group by another column, such as an id, and take this one with any_value\(\)"):
        _save(company, GROUPED["group by"])
    _save(company, f"SELECT id, any_value(days) AS days FROM {HR} GROUP BY id")


def test_what_havn_keeps_about_the_tables_is_not_read_by_a_model_of_theirs(company):
    for table in ("_havn.profile_history", "_havn.users", '"_HAVN".Model_Profiles'):
        with pytest.raises(GovernanceError, match="_havn schema"):
            _save(company, f"SELECT p.* FROM (SELECT * FROM {table}) p")


def test_a_new_description_of_a_model_somebody_else_wrote_is_saved(tmp_path):
    conn = _company(tmp_path)
    try:
        text = HEAD.format("table") + GROUPED["group by"]
        (tmp_path / "transform" / "gold" / "try.sql").write_text(text)
        _save((tmp_path, conn), text.replace("\n\n", "\n@description Days off\n\n-- by days\n", 1))
        with pytest.raises(GovernanceError):
            _save((tmp_path, conn), text.replace("list(name)", "list(id)"))
    finally:
        conn.close()


def test_a_figure_that_is_empty_for_everybody_in_the_simple_view_may_be_worked_with(tmp_path):
    """There a number is not shown at all, and text as the same stand-in for the same value."""
    conn = _company(tmp_path)
    try:
        for column, method in (("salary", "null"), ("email", "redact")):
            conn.execute("DELETE FROM _havn.masking_policies WHERE column_name = ?", [column])
            create_policy(conn, schema_name="landing", table_name="hr", column_name=column, method=method,
                          method_config={"people": False}, exempted_roles=["admin"], origin="simple_view")
        clear_cache()
        _save((tmp_path, conn), f"SELECT id, CAST(salary / 12 AS DECIMAL(18, 2)) AS cost FROM {HR}")
        for sql in (f"SELECT id, CASE WHEN salary > 900000 THEN email ELSE 'x' END AS e FROM {HR}",
                    f"SELECT id, count(r) AS n FROM (SELECT id, CASE WHEN salary > 900000 THEN 1 END AS r FROM {HR}) GROUP BY id"):
            with pytest.raises(GovernanceError, match="hidden from everybody in the simple view"):
                _save((tmp_path, conn), sql)
    finally:
        conn.close()


def test_a_second_model_that_reads_the_first_is_held_to_it(tmp_path):
    conn = _company(tmp_path)
    try:
        for kind in ("table", "view", "ephemeral"):
            text = _save((tmp_path, conn), f"SELECT id, salary * 2 AS s FROM {HR}", name=f"first_{kind}", kind=kind)
            (tmp_path / "transform" / "gold" / f"first_{kind}.sql").write_text(text)
            for user in (NINA, LISE):
                with pytest.raises(GovernanceError, match="'s' is masked"):
                    _save((tmp_path, conn), f"SELECT id, rank() OVER (ORDER BY s) AS r FROM gold.first_{kind}", user)
    finally:
        conn.close()


def test_a_macro_that_reads_what_is_hidden_does_not_get_round_it(tmp_path):
    conn = _company(tmp_path)
    file = tmp_path / "macros" / "m.sql"
    try:
        conn.execute(f"CREATE MACRO richest() AS TABLE SELECT id FROM {HR} ORDER BY salary DESC")
        with pytest.raises(GovernanceError):
            _save((tmp_path, conn), "SELECT * FROM richest()")
        with pytest.raises(GovernanceError):
            check_models(conn, NINA, tmp_path, {file: f"CREATE MACRO r2() AS TABLE SELECT id FROM {HR} ORDER BY salary DESC;\n"})
        check_models(conn, NINA, tmp_path, {file: "CREATE MACRO vat(x) AS x * 1.25;\n"})
    finally:
        conn.close()


#: What may be saved. Whoever may not see the column sees the same for any values in it.
SAVED = {
    "figures per group": f"SELECT dept, avg(salary) AS a, sum(salary) AS s, count(*) AS n FROM {HR} GROUP BY dept ORDER BY dept",
    "middle and spread": f"SELECT dept, quantile_cont(salary, 0.5) AS q, max(salary) AS m FROM {HR} GROUP BY dept ORDER BY dept",
    "as it is": f"SELECT * FROM {HR}",
    "a running sum": f"SELECT id, sum(salary) OVER (PARTITION BY dept ORDER BY id) AS s FROM {HR} ORDER BY id",
    "beside its group": f"SELECT h.name, d.a FROM {HR} h JOIN (SELECT dept, avg(salary) AS a FROM {HR} GROUP BY dept) d ON d.dept = h.dept ORDER BY h.id",
    "arg_max": f"SELECT dept, arg_max(name, salary) AS top, max_by(name, salary) AS t2 FROM {HR} GROUP BY dept ORDER BY dept",
    "a list in order": f"SELECT dept, list(name ORDER BY salary) AS l, string_agg(name, ',' ORDER BY salary) AS t FROM {HR} GROUP BY dept ORDER BY dept",
    "over a limit or empty": f"SELECT id, CASE WHEN salary > 900000 THEN 1 END AS rich, nullif(days, 3) AS d FROM {HR} ORDER BY id",
    "a length": f"SELECT id, length(email) AS l, try_cast(salary::BIGINT * 2000 AS INT) AS big FROM {HR} ORDER BY id",
    "counted where": f"SELECT dept, count(*) FILTER (WHERE salary > 900000) AS n FROM {HR} GROUP BY dept ORDER BY dept",
}


@pytest.mark.parametrize("sql", SAVED.values(), ids=SAVED)
def test_what_may_be_saved_looks_the_same_whatever_is_hidden(tmp_path, sql):
    seen = []
    for name, pay, days in (("one", PAY, DAYS), ("other", OTHER_PAY, OTHER_DAYS)):
        root = tmp_path / name
        root.mkdir()
        conn = _company(root, pay, days)
        try:
            (root / "transform" / "gold" / "try.sql").write_text(_save((root, conn), sql))
            assert run_transform(conn, root / "transform", project_dir=root) == {"gold.try": "built"}
            got = run_governed(conn, "SELECT * FROM gold.try", NINA, project_dir=root)
            seen.append((got["columns"], got["rows"]))
            assert run_governed(conn, "SELECT * FROM gold.try", ADMIN, project_dir=root)["rows"] != got["rows"]
        finally:
            conn.close()
    assert seen[0] == seen[1]


def test_what_is_worked_out_reads_as_hidden_also_where_it_is_empty(tmp_path):
    conn = _company(tmp_path)
    try:
        sql = f"SELECT id, salary, CASE WHEN salary > 900000 THEN 1 END AS rich FROM {HR} ORDER BY id"
        (tmp_path / "transform" / "gold" / "try.sql").write_text(_save((tmp_path, conn), sql))
        run_transform(conn, tmp_path / "transform", project_dir=tmp_path)
        rows = run_governed(conn, "SELECT salary, rich FROM gold.try", NINA, project_dir=tmp_path)["rows"]
        assert {tuple(r) for r in rows} == {("***", "***")}
    finally:
        conn.close()
