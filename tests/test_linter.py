"""Tests for the SQLFluff integration.

The point of interest is line numbers: a violation has to be reported at the
line of the file it is actually on, so editor markers and CI output land in
the right place.
"""

from __future__ import annotations

import textwrap

import pytest

from havn.lint.linter import LintRefused, lint, lint_file

# Line 5 defines a CTE that is never used (ST03). The rule is one SQLFluff has
# reported the same way across versions; RF01 (unknown table reference), which
# this used to rely on, stopped firing for DuckDB in SQLFluff 4.5. Lines 1-2
# are a modern `@config` header, and the `@assert` below the SQL is a
# directive in the middle of the file rather than in the header block.
MODEL_SQL = textwrap.dedent("""\
    @config materialized=table, schema=gold

    WITH
    used AS (SELECT t.id FROM bronze.t AS t),
    unused AS (SELECT t.id FROM bronze.t AS t)
    SELECT used.id FROM used
    @assert row_count > 0
""")


@pytest.fixture
def project(tmp_path):
    transform_dir = tmp_path / "transform"
    (transform_dir / "gold").mkdir(parents=True)
    sql_file = transform_dir / "gold" / "model.sql"
    sql_file.write_text(MODEL_SQL)
    return tmp_path, transform_dir, sql_file


def test_lint_file_reports_file_line_numbers(project):
    project_dir, _, sql_file = project
    count, violations, fixed, content = lint_file(sql_file, project_dir)

    assert count >= 1
    assert [v["line"] for v in violations] == [5] * count
    assert content == MODEL_SQL
    assert fixed == 0


def test_lint_file_ignores_directives_below_the_sql(project):
    """A trailing `@assert` is not SQL and must not be reported as one."""
    _, _, sql_file = project
    _, violations, _, _ = lint_file(sql_file, sql_file.parents[2])
    assert not [v for v in violations if v["code"] == "PRS"]


def test_lint_reports_file_line_numbers(project):
    _, transform_dir, _ = project
    count, violations, fixed = lint(transform_dir)

    assert count >= 1
    assert [v["line"] for v in violations] == [5] * count
    assert not [v for v in violations if v["code"] == "PRS"]


def test_lint_file_legacy_header_line_numbers(tmp_path):
    """The legacy comment header must keep working."""
    transform_dir = tmp_path / "transform"
    (transform_dir / "gold").mkdir(parents=True)
    sql_file = transform_dir / "gold" / "legacy.sql"
    sql_file.write_text(textwrap.dedent("""\
        -- config: materialized=table, schema=gold
        -- depends_on: bronze.t

        WITH
        used AS (SELECT t.id FROM bronze.t AS t),
        unused AS (SELECT t.id FROM bronze.t AS t)
        SELECT used.id FROM used
    """))
    _, violations, _, _ = lint_file(sql_file, tmp_path)
    assert [v["line"] for v in violations] == [6] * len(violations)
    assert violations


def test_lint_fix_keeps_the_directive_header(tmp_path):
    """`--fix` rewrites the SQL but must not eat the header."""
    transform_dir = tmp_path / "transform"
    (transform_dir / "gold").mkdir(parents=True)
    sql_file = transform_dir / "gold" / "fixme.sql"
    sql_file.write_text(textwrap.dedent("""\
        @config materialized=table, schema=gold
        @description A model to fix

        SELECT DISTINCT(t.id) AS id
        FROM bronze.t AS t
    """))
    lint_file(sql_file, tmp_path, fix=True)
    written = sql_file.read_text()
    assert "@config materialized=table, schema=gold" in written
    assert "@description A model to fix" in written
    assert "bronze.t" in written


HEADERLESS_SQL = textwrap.dedent("""\
    SELECT DISTINCT(t.id) AS id
    FROM bronze.t AS t
""")


def test_lint_file_fix_does_not_prepend_a_blank_line(tmp_path):
    """A file with no directive header gained a leading newline on every fix."""
    transform_dir = tmp_path / "transform"
    (transform_dir / "gold").mkdir(parents=True)
    sql_file = transform_dir / "gold" / "bare.sql"
    sql_file.write_text(HEADERLESS_SQL)

    _, _, _, content = lint_file(sql_file, tmp_path, fix=True)

    assert not content.startswith("\n")
    assert not sql_file.read_text().startswith("\n")
    assert sql_file.read_text().startswith("SELECT")


def test_lint_fix_does_not_prepend_a_blank_line(tmp_path):
    """The same through the directory-walking entry point."""
    transform_dir = tmp_path / "transform"
    (transform_dir / "gold").mkdir(parents=True)
    sql_file = transform_dir / "gold" / "bare.sql"
    sql_file.write_text(HEADERLESS_SQL)

    lint(transform_dir, fix=True)

    assert sql_file.read_text().startswith("SELECT")


def test_repeated_fixes_do_not_accumulate_blank_lines(tmp_path):
    transform_dir = tmp_path / "transform"
    (transform_dir / "gold").mkdir(parents=True)
    sql_file = transform_dir / "gold" / "bare.sql"
    sql_file.write_text(HEADERLESS_SQL)

    lint_file(sql_file, tmp_path, fix=True)
    once = sql_file.read_text()
    lint_file(sql_file, tmp_path, fix=True)
    assert sql_file.read_text() == once


# ---------------------------------------------------------------------------
# Installed packages
# ---------------------------------------------------------------------------


@pytest.fixture
def package_project(tmp_path):
    """A project whose transform dir sits inside an installed package."""
    pkg = tmp_path / "havn_packages" / "crm"
    transform_dir = pkg / "transform" / "gold"
    transform_dir.mkdir(parents=True)
    sql_file = transform_dir / "model.sql"
    sql_file.write_text(MODEL_SQL)
    return pkg, sql_file


def test_fix_refuses_a_path_inside_havn_packages(package_project):
    """`havn packages install` rebuilds the checkout, so a fix there is lost."""
    pkg, sql_file = package_project
    before = sql_file.read_text()

    with pytest.raises(LintRefused, match="havn_packages"):
        lint(pkg / "transform", fix=True)
    with pytest.raises(LintRefused, match="havn_packages"):
        lint_file(sql_file, pkg, fix=True)

    assert sql_file.read_text() == before


def test_checking_a_path_inside_havn_packages_is_allowed(package_project):
    """Only the rewrite is refused; reading the file is harmless."""
    pkg, sql_file = package_project
    count, violations, fixed = lint(pkg / "transform", fix=False)
    assert fixed == 0
    assert count == len(violations)


def test_cli_lint_fix_refuses_inside_havn_packages(tmp_path):
    from typer.testing import CliRunner

    from havn.cli import app

    pkg = tmp_path / "havn_packages" / "crm"
    (pkg / "transform" / "gold").mkdir(parents=True)
    (pkg / "transform" / "gold" / "model.sql").write_text(MODEL_SQL)
    (pkg / "project.yml").write_text("name: crm\ndatabase:\n  path: warehouse.duckdb\n")

    result = CliRunner().invoke(app, ["lint", "--fix", "-p", str(pkg)])
    assert result.exit_code == 1
    said = " ".join(result.output.split())
    assert "havn_packages" in said.replace(" ", "")
    assert "packagesinstall" in said.replace(" ", "")


def test_what_a_fix_would_change_is_shown_and_not_written(project):
    from havn.lint.linter import lint_fixes

    _, transform_dir, sql_file = project
    sql_file.write_text("@config materialized=table, schema=gold\n\nSELECT DISTINCT(a) FROM bronze.t WHERE a = NULL\n")
    before = sql_file.read_text()
    changes = lint_fixes(transform_dir)
    assert sql_file.read_text() == before
    assert [c["path"] for c in changes] == ["transform/gold/model.sql"] and changes[0]["before"] == before
    lint(transform_dir, fix=True)
    assert sql_file.read_text() == changes[0]["after"] != before
    assert lint_fixes(transform_dir) == []


HAVN_WROTE = """\
@config materialized=table, schema=gold
@assert row_count > 0
WITH a AS (
  SELECT month, "Dato" FROM silver.b
)
SELECT
  a.month,
  CAST(a.dato AS DATE) AS dato
FROM a
LEFT JOIN silver.c c ON c.month = a.month
 AND c.dato = a.dato"""


@pytest.mark.parametrize("own_file", [True, False])
def test_the_editor_and_the_terminal_give_a_file_the_same_marks(project, own_file):
    """Capitals and layout were marked in the editor and called clean in the terminal."""
    from havn.templates import SQLFLUFF_TEMPLATE

    project_dir, transform_dir, sql_file = project
    if own_file:
        (project_dir / ".sqlfluff").write_text(SQLFLUFF_TEMPLATE)
    sql_file.write_text(HAVN_WROTE + "\nWHERE a.dato = NULL AND a.dato > (select max(dato) from silver.c)\n")
    _, in_terminal, _ = lint(transform_dir)
    _, in_editor, _, _ = lint_file(sql_file, project_dir)
    assert in_editor == in_terminal
    assert "CV05" in {v["code"] for v in in_editor}
    assert not {v["code"][:2] for v in in_editor} & {"LT", "CP"}


def test_a_rule_the_project_asks_for_is_marked_in_both(project):
    project_dir, transform_dir, sql_file = project
    (project_dir / ".sqlfluff").write_text("[sqlfluff]\ndialect = duckdb\nrules = CP01\n")
    sql_file.write_text("SELECT t.id from bronze.t AS t\n")
    assert [v["code"] for v in lint(transform_dir)[1]] == ["CP01"]
    assert [v["code"] for v in lint_file(sql_file, project_dir)[1]] == ["CP01"]


def test_a_date_column_may_be_called_month(project):
    project_dir, transform_dir, sql_file = project
    sql_file.write_text("SELECT t.sold_at AS month, t.kind AS select_ FROM bronze.t AS t\n")
    assert lint(transform_dir)[1] == []
    (project_dir / ".sqlfluff").write_text(
        "[sqlfluff]\ndialect = duckdb\n[sqlfluff:rules:references.keywords]\nignore_words = year\n")
    assert [v["code"] for v in lint(transform_dir)[1]] == ["RF04"]


def test_what_havn_writes_is_in_the_style_of_the_project(project):
    from havn.lint.linter import _same_query, fixed_text, tidied
    from havn.templates import SQLFLUFF_TEMPLATE

    project_dir = project[0]
    assert tidied(HAVN_WROTE, project_dir) == HAVN_WROTE
    (project_dir / ".sqlfluff").write_text(SQLFLUFF_TEMPLATE)
    after = tidied(HAVN_WROTE, project_dir)
    assert after.startswith("@config materialized=table, schema=gold\n@assert row_count > 0\n")
    assert "\n    a.month,\n" in after and "LEFT JOIN silver.c AS c" in after and after.endswith("\n")
    assert tidied(after, project_dir) == after
    assert not _same_query("SELECT 1 AS a", "SELECT 2 AS a")
    assert tidied("SELECT (", project_dir) == "SELECT ("
    # One rule at a time leaves the rest of the file alone.
    assert fixed_text("SELECT  1 as a\n", project_dir, rules=["CP01"]) == "SELECT  1 AS a\n"


def test_format_answers_with_text_and_writes_nothing(project, monkeypatch):
    from fastapi.testclient import TestClient

    import havn.server.app as server_app

    project_dir, _, sql_file = project
    (project_dir / "project.yml").write_text("name: t\ndatabase:\n  path: w.duckdb\n")
    monkeypatch.setattr(server_app, "PROJECT_DIR", project_dir)
    monkeypatch.setattr(server_app, "AUTH_ENABLED", False)
    before = sorted(p.name for p in project_dir.rglob("*.sql"))
    sent = "@config materialized=table\n\nSELECT  1 as a\n"
    client = TestClient(server_app.app)
    one = client.post("/api/format-sql", json={"sql": sent, "rules": ["CP01"]}).json()["formatted"]
    assert one == "@config materialized=table\n\nSELECT  1 AS a\n"
    assert "SELECT 1 AS a" in client.post("/api/format-sql", json={"sql": sent}).json()["formatted"]
    assert sorted(p.name for p in project_dir.rglob("*.sql")) == before and sql_file.read_text() == MODEL_SQL
