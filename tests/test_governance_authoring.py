"""A model somebody saves follows the masks that apply to them, as a query of theirs does."""

from __future__ import annotations

import duckdb
import pytest

from havn.engine.database import ensure_meta_table
from havn.engine.governance import GovernanceError
from havn.engine.governance.authoring import check_models
from havn.engine.governance.catalog import clear_cache
from havn.engine.masking import create_policy
from havn.engine.transform import run_transform
from havn.together import sign_in

EDITOR = {"username": "lise", "role": "editor"}
ADMIN = {"username": "root", "role": "admin"}
HEAD = "@config materialized=table, schema=gold\n\n"
MODELS = {
    "bronze/pay.sql": "@config materialized=table, schema=bronze\n\nSELECT id, name, dept, salary AS pay, code FROM landing.hr\n",
    "bronze/v_pay.sql": "@config materialized=view, schema=bronze\n\nSELECT name, salary * 2 AS twice FROM landing.hr\n",
    "gold/depts.sql": HEAD + "SELECT dept, count(*) AS n FROM bronze.pay GROUP BY dept\n",
    "gold/old.sql": HEAD + "SELECT count(*) AS n FROM bronze.pay WHERE pay > 900000\n",
}


@pytest.fixture
def project(tmp_path):
    clear_cache()
    (tmp_path / "project.yml").write_text("name: p\n")
    for rel, text in MODELS.items():
        (tmp_path / "transform" / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / "transform" / rel).write_text(text)
    with duckdb.connect(str(tmp_path / "w.duckdb")) as conn:
        conn.execute("CREATE SCHEMA landing")
        conn.execute("CREATE TABLE landing.hr AS SELECT * FROM (VALUES (1, 'Ada', 'it', 990000, 'a'), "
                     "(2, 'Bo', 'hr', 500000, 'b')) t(id, name, dept, salary, code)")
        ensure_meta_table(conn)
        create_policy(conn, schema_name="landing", table_name="hr", column_name="salary", method="redact")
        run_transform(conn, tmp_path / "transform", project_dir=tmp_path)
        yield tmp_path, conn


def _save(project, sql, rel="gold/try.sql", user=EDITOR, **kw):
    root, conn = project
    check_models(conn, user, root, {root / "transform" / rel: HEAD + sql if not sql.startswith("@") else sql}, **kw)


REFUSED = [
    "SELECT name FROM landing.hr WHERE salary > 900000",
    "SELECT name FROM bronze.pay WHERE pay > 900000",
    "SELECT name FROM bronze.v_pay WHERE twice > 1800000",
    "SELECT name FROM (SELECT name, salary AS s FROM landing.hr) WHERE s > 900000",
    "WITH a AS (SELECT name, salary > 900000 AS rich FROM landing.hr) SELECT name FROM a WHERE rich",
    "SELECT name FROM landing.hr ORDER BY salary DESC LIMIT 1",
    "SELECT name FROM landing.hr QUALIFY row_number() OVER (ORDER BY salary DESC) = 1",
    "SELECT dept FROM landing.hr GROUP BY dept HAVING max(salary) > 900000",
    "SELECT count(*) AS n FROM landing.hr GROUP BY salary > 900000",
    "SELECT DISTINCT ON (salary > 900000) name FROM landing.hr",
    "SELECT h.name FROM landing.hr h JOIN range(900000, 999999) r(n) ON h.salary = r.n",
    "SELECT h.name FROM landing.hr h JOIN (SELECT 990000 AS salary) x USING (salary)",
    "SELECT d.dept FROM bronze.pay d WHERE EXISTS (SELECT 1 FROM landing.hr h WHERE h.dept = d.dept AND h.salary > 900000)",
    "SELECT name FROM landing.hr WHERE dept IN (SELECT dept FROM bronze.pay WHERE pay > 900000)",
    "SELECT name FROM landing.hr UNION ALL SELECT name FROM bronze.pay WHERE pay > 900000",
    "SELECT name FROM landing.hr WHERE salary.greatest(1) > 900000",
    "SELECT name FROM landing.hr WHERE somebodys_own(landing.hr.salary)",
    "SELECT name FROM landing.hr h, unnest(range(h.salary)) u(x)",
    # The rows come out in the order of the window, and the number that is masked was not needed.
    "SELECT name, row_number() OVER (ORDER BY salary DESC) AS r FROM landing.hr",
    "SELECT name, count(*) OVER w AS n FROM bronze.pay WINDOW w AS (PARTITION BY pay > 900000)",
    "WITH a AS (SELECT name, rank() OVER (ORDER BY salary) AS r FROM landing.hr) SELECT name FROM a",
]


@pytest.mark.parametrize("sql", REFUSED)
def test_a_filter_on_a_masked_column_is_refused(project, sql):
    with pytest.raises(GovernanceError):
        _save(project, sql)
    _save(project, sql, user=ADMIN)


@pytest.mark.parametrize("sql", [
    "SELECT dept, avg(salary) AS pay FROM landing.hr WHERE dept <> 'x' GROUP BY dept ORDER BY dept",
    "SELECT name, salary FROM landing.hr",
    "SELECT name, sum(salary) OVER (PARTITION BY dept ORDER BY id) AS so_far FROM landing.hr",
    "SELECT salary, count(*) AS n FROM landing.hr GROUP BY salary",
    "SELECT name, CASE WHEN salary > 900000 THEN 1 END AS rich FROM landing.hr",
    "SELECT h.name, p.pay FROM landing.hr h JOIN bronze.pay p ON p.id = h.id ORDER BY 1",
    "SELECT * FROM bronze.pay WHERE dept = 'it'",
    "SELECT * FROM (PIVOT landing.hr ON dept IN ('it', 'hr') USING sum(salary) GROUP BY name)",
])
def test_what_follows_the_mask_is_saved(project, sql):
    _save(project, sql)


def test_two_files_cannot_do_it_one_after_the_other(project):
    root, _ = project
    # The filter first, on a column that means nothing yet.
    (root / "transform/gold/codes.sql").write_text(HEAD + "SELECT name FROM bronze.pay WHERE code = '990000'\n")
    _save(project, "SELECT name FROM bronze.pay WHERE code = '990000'", rel="gold/codes.sql")
    with pytest.raises(GovernanceError, match="gold.codes"):
        _save(project, MODELS["bronze/pay.sql"].replace(", code FROM", ", salary::VARCHAR AS code FROM"), rel="bronze/pay.sql")
    # Or the column first, in a model that is not built.
    (root / "transform/gold/new.sql").write_text(HEAD + "SELECT name, salary AS s FROM landing.hr\n")
    with pytest.raises(GovernanceError, match="'s' is masked"):
        _save(project, "SELECT name FROM gold.new WHERE s > 900000")


def test_a_model_that_filtered_already_stops_nobody_from_working_above_it(project):
    _save(project, MODELS["bronze/pay.sql"].replace("dept,", "upper(dept) AS dept,"), rel="bronze/pay.sql")


def test_a_view_follows_the_same_rule(project):
    from havn.engine.governance.statements import GovernedSession
    from havn.engine.governance.viewer import viewer_from_user

    root, conn = project
    session = GovernedSession(conn.cursor(), viewer_from_user(EDITOR), project_dir=root, warehouse=root / "w.duckdb")
    session.execute("CREATE VIEW gold.fine AS SELECT name, salary FROM landing.hr WHERE dept = 'it'")
    with pytest.raises(GovernanceError, match="this view"):
        session.execute("CREATE VIEW gold.rich AS SELECT name FROM landing.hr WHERE salary > 900000")


@pytest.mark.parametrize("line, ok", [
    ("@assert no_nulls(salary)", True), ("@assert row_count > 0", True), ("@assert dept <> 'x'", True),
    ("@assert salary < 900000", False), ("@assert (SELECT max(salary) FROM landing.hr) < 900000", False),
])
def test_a_check_and_a_setting_filter_too(project, line, ok):
    sql = f"@config materialized=table, schema=gold\n{line}\n\nSELECT dept, salary FROM landing.hr\n"
    if ok:
        _save(project, sql)
        return
    with pytest.raises(GovernanceError, match="'salary'"):
        _save(project, sql)


def test_the_filter_of_an_incremental_model_counts(project):
    sql = ("@config materialized=incremental, schema=gold, unique_key=name, "
           "incremental_filter=\"WHERE {} > 900000\"\n\nSELECT name, id FROM landing.hr\n")
    _save(project, sql.format("id"))
    with pytest.raises(GovernanceError, match="'salary'"):
        _save(project, sql.format("salary"))


SQL_ONLY = {**EDITOR, "attributes": {"no_python": True}}


@pytest.mark.parametrize("sql", [
    "@config materialized=table, schema=gold\n@declassify salary: because\n\nSELECT name, salary FROM landing.hr\n",
    "@config materialized=table, schema=gold\n@declassify *: because\n\nSELECT name, salary FROM landing.hr\n",
    "SELECT * FROM read_csv('data/people.txt')",
    "SELECT * FROM 'data/people.csv'",
    "SELECT * FROM read_text('.env')",
    "SELECT name, getvariable('x') AS x FROM landing.hr",
])
def test_with_sql_only_there_is_no_way_round_the_mask(project, sql):
    _save(project, sql)
    with pytest.raises(GovernanceError):
        _save(project, sql, user=SQL_ONLY)


def test_a_macro_file_of_theirs_makes_macros_only(project):
    root, conn = project
    for text, ok in (("CREATE OR REPLACE MACRO twice(x) AS x * 2;", True),
                     ("CREATE MACRO a(x) AS x; CREATE TABLE gold.out AS SELECT * FROM landing.hr;", False)):
        change = {root / "macros/m.sql": text}
        if ok:
            check_models(conn, SQL_ONLY, root, change)
        else:
            with pytest.raises(GovernanceError):
                check_models(conn, SQL_ONLY, root, change)


def _forget():
    from havn.server import deps

    deps.reset_shared_conn()
    deps.clear_config_cache()
    sign_in.invalidate_token_cache()
    with sign_in._login_attempts_lock:
        sign_in._login_attempts.clear()


@pytest.fixture
def api(project):
    """The server on the project, with one editor whom the mask applies to and an administrator."""
    from fastapi.testclient import TestClient

    import havn.server.app as server_app
    from havn.together.auth import create_user

    root, conn = project
    (root / "project.yml").write_text("name: p\ndatabase:\n  path: w.duckdb\n")
    (root / "ingest").mkdir()
    (root / "data").mkdir()
    (root / "ingest/hr.py").write_text(
        "from pathlib import Path\nSRC = Path('data') / 'people.txt'\n"
        "db.execute(f\"CREATE OR REPLACE TABLE landing.hr AS SELECT * FROM read_csv('{SRC}')\")\n")
    (root / "data/people.txt").write_text("id,name,dept,salary,code\n1,Ada,it,990000,a\n")
    (root / "data/other.csv").write_text("a\n1\n")
    for name, role in (("lise", "editor"), ("root", "admin")):
        create_user(conn, name, "longenough-password-1", role)
    conn.close()
    _forget()
    before = server_app.PROJECT_DIR, server_app.AUTH_ENABLED
    server_app.PROJECT_DIR, server_app.AUTH_ENABLED = root, True
    client = TestClient(server_app.app)
    tokens = {n: client.post("/api/auth/login", json={"username": n, "password": "longenough-password-1"}).json()["token"]
              for n in ("lise", "root")}

    def call(who, method, path, **kw):
        return client.request(method, f"/api{path}", headers={"Authorization": f"Bearer {tokens[who]}"}, **kw)

    yield root, call
    _forget()
    server_app.PROJECT_DIR, server_app.AUTH_ENABLED = before


RICH = HEAD + "SELECT name FROM landing.hr WHERE salary > 900000\n"


def test_every_way_to_save_a_model_asks(api):
    root, call = api
    ways = [
        ("PUT", "/files/transform/gold/a.sql", {"content": RICH}),
        ("PUT", "/files", {"files": [{"path": "transform/gold/b.sql", "content": RICH}]}),
        ("POST", "/models/create", {"name": "c", "schema_name": "gold", "sql": RICH}),
    ]
    for method, path, body in ways:
        answer = call("lise", method, path, json=body)
        assert (answer.status_code, "masked for you" in answer.json()["detail"]) == (403, True), path
    assert not list((root / "transform/gold").glob("[abc].sql"))
    # A text that is no model until it is moved among them.
    assert call("lise", "PUT", "/files/notes/d.sql", json={"content": RICH}).status_code == 200
    assert call("lise", "POST", "/files/notes/d.sql/move", json={"destination": "transform/gold/d.sql"}).status_code == 403
    for method, path, body in ways:
        assert call("root", method, path, json=body).status_code == 200, path


def test_nor_are_its_lines_shown_by_git(api):
    from havn.engine.git import git_commit, git_init, git_stage

    root, call = api
    values = [line for line in (root / "data/people.txt").read_text().splitlines() if line][-1]
    git_init(root)

    def seen(who, sha=None):
        paths = ["/git/diff?file=data/people.txt", "/git/diff?file=data/people.txt&staged=true", "/git/diff?staged=true"]
        return [values in call(who, "GET", p).text for p in ([f"/git/commits/{sha}"] if sha else paths)]

    assert (seen("lise"), seen("root")) == ([False] * 3, [True, False, False])
    git_stage(root, ["data/people.txt"])
    assert (seen("lise"), seen("root")) == ([False] * 3, [False, True, True])
    sha = git_commit(root, "people")["hash"]
    assert (seen("lise", sha), seen("root", sha)) == ([False], [True])


def test_the_file_a_masked_table_came_from_is_closed(api):
    _, call = api
    assert "masked for you" in call("lise", "GET", "/files/data/people.txt").json()["detail"]
    assert call("root", "GET", "/files/data/people.txt").status_code == 200
    # Nor under another name.
    assert call("lise", "POST", "/files/data/people.txt/move", json={"destination": "data/x.csv"}).status_code == 403
    assert call("lise", "POST", "/files/data/other.csv/move", json={"destination": "data/other.md"}).status_code == 403


@pytest.mark.parametrize("read, ok", [
    ("print(open('data/people.txt').read())", False),
    ("import shutil; shutil.copy('data/people.txt', 'data/y.txt'); print(open('data/y.txt').read())", False),
    ("print(db.execute(\"SELECT * FROM read_csv('data/people.txt')\").fetchall())", False),
    ("print(db.execute(\"SELECT * FROM read_csv('data/*.txt')\").fetchall())", False),
    ("print(open('data/other.csv').read())", True),
])
def test_a_governed_script_cannot_read_it(api, read, ok):
    from havn.engine.runner import run_script

    root, _ = api
    (root / "ingest/mine.py").write_text(read + "\n")
    with duckdb.connect(str(root / "w.duckdb")) as conn:
        result = run_script(conn, root / "ingest/mine.py", "ingest", run_as=EDITOR, use_circuit_breaker=False)
    assert (result["status"] == "success") is ok, result
    assert ("990000" in str(result)) is False
    if not ok:
        assert "masked for you" in str(result) or "Permission" in str(result)


def test_a_proposed_change_is_held_to_the_same_rule(project):
    from havn.engine.changesets import create_change_set
    from havn.engine.changesets.service import verify_and_store

    root, conn = project
    for role, ok in (("editor", False), ("admin", True)):
        cs = create_change_set(root, [{"path": f"transform/gold/{role}.sql", "content": RICH}], source="test")
        report = verify_and_store(root, cs.id, conn=conn, role=role).report
        assert report["ok"] is ok, report
        assert any(c["name"] == "masking" for c in report["checks"]) is not ok
