"""CLI mistakes that must fail cleanly: no traceback, the right exit code.

Each test pins one behaviour found in a hands-on audit: a malformed
project.yml, a mistyped environment, a model or script that does not exist.
"""
from __future__ import annotations

import io
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import dataclass

import click
import pytest

from havn.cli import app


@dataclass
class Result:
    exit_code: int
    output: str


def run(*args: str) -> Result:
    """Run a command through ``app(...)`` as the ``havn`` entry point does.

    CliRunner skips ``Typer.__call__``, where config errors become exit 1, and
    an unexpected exception propagates here instead of being captured, so a
    traceback fails the test.
    """
    buf = io.StringIO()
    code = 0
    with redirect_stdout(buf), redirect_stderr(buf):
        try:
            code = app(args=list(args), standalone_mode=False) or 0
        except SystemExit as e:
            code = e.code or 0
        except click.exceptions.Exit as e:
            code = e.exit_code
        except click.ClickException as e:
            e.show()
            code = e.exit_code
    return Result(code, buf.getvalue())


def flat(result) -> str:
    """Output with rich's line wrapping undone."""
    return " ".join(result.output.split())


def write_project(path, yml: str = "name: errs\n") -> None:
    (path / "project.yml").write_text(yml, encoding="utf-8")


@pytest.fixture
def project(tmp_path):
    write_project(tmp_path)
    (tmp_path / "transform" / "silver").mkdir(parents=True)
    (tmp_path / "transform" / "silver" / "orders.sql").write_text(
        "@config materialized=table, schema=silver\n\n"
        "SELECT 1 AS order_id, 'north' AS region, 9.5 AS amount\n",
        encoding="utf-8",
    )
    return tmp_path


@pytest.fixture
def built(project):
    result = run("transform", "--project", str(project))
    assert result.exit_code == 0, result.output
    return project


# ---------------------------------------------------------------------------
# project.yml that cannot be read
# ---------------------------------------------------------------------------

SYNTAX_ERROR = ("name: [unclosed\n  foo: : :\n", "project.yml is not valid YAML (line 2, column 6)")
NOT_A_MAPPING = ("- a\n- b\n", "project.yml must be a mapping of settings at the top level")
BAD_SECTIONS = [
    ("database: 5\n", "'database' must be a mapping"),
    ("lint: [1]\n", "'lint' must be a mapping"),
]


@pytest.mark.parametrize("yml, expected", [SYNTAX_ERROR, NOT_A_MAPPING, *BAD_SECTIONS])
@pytest.mark.parametrize(
    "command",
    [["transform"], ["status"], ["tables"], ["query", "select 1"], ["env", "show"], ["validate"]],
)
def test_unreadable_project_yml_is_one_error_not_a_traceback(project, command, yml, expected):
    write_project(project, yml)

    result = run(*command, "--project", str(project))

    assert result.exit_code == 1
    assert expected in flat(result)
    assert "Traceback" not in result.output


@pytest.mark.parametrize("yml, expected", [SYNTAX_ERROR, NOT_A_MAPPING])
@pytest.mark.parametrize("command", [["env", "list"], ["env", "use", "dev"]])
def test_env_commands_report_an_unreadable_project_yml(project, command, yml, expected):
    write_project(project, yml)

    result = run(*command, "--project", str(project))

    assert result.exit_code == 1
    assert expected in flat(result)


@pytest.mark.parametrize("yml, expected", [SYNTAX_ERROR, NOT_A_MAPPING])
@pytest.mark.parametrize("command", [["env", "list"], ["env", "use", "dev"]])
def test_env_commands_report_an_unreadable_project_yml(project, command, yml, expected):
    write_project(project, yml)

    result = run(*command, "--project", str(project))

    assert result.exit_code == 1
    assert expected in flat(result)


def test_unknown_defer_target_is_a_normal_error(project):
    write_project(
        project,
        "name: errs\nenvironments:\n  dev:\n    database:\n      path: dev.duckdb\n"
        "  prod:\n    defer: nope\n",
    )

    for command in (["transform"], ["env", "show"], ["deploy", "prod", "--plan"]):
        result = run(*command, "--project", str(project))
        assert result.exit_code == 1, command
        assert "environments.prod.defer: unknown environment 'nope'" in flat(result)


# ---------------------------------------------------------------------------
# explain
# ---------------------------------------------------------------------------


def add_model(project, schema: str, name: str, sql: str, config: str = "materialized=table") -> None:
    folder = project / "transform" / schema
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{name}.sql").write_text(f"@config {config}, schema={schema}\n\n{sql}\n", encoding="utf-8")


def test_explain_a_model_reading_a_missing_table_is_a_query_error(built):
    add_model(built, "gold", "broken", "SELECT * FROM silver.not_there")

    result = run("explain", "gold.broken", "--project", str(built))

    assert result.exit_code == 1
    assert "Query error:" in result.output
    assert "not_there" in result.output


# ---------------------------------------------------------------------------
# --env on a project without environments
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "command",
    [["transform"], ["tables"], ["query", "select 1"]],
)
def test_env_flag_is_rejected_when_the_project_defines_no_environments(built, command):
    result = run(*command, "--env", "bogus", "--project", str(built))

    assert result.exit_code == 1
    assert "Unknown environment 'bogus'" in flat(result)
    assert "defines no environments" in flat(result)


def test_env_flag_still_selects_a_defined_environment(project):
    write_project(project, "name: errs\nenvironments:\n  dev: {}\n  prod:\n    database:\n      path: prod.duckdb\n")

    result = run("transform", "--env", "prod", "--project", str(project))

    assert result.exit_code == 0, result.output
    assert (project / "prod.duckdb").exists()


# ---------------------------------------------------------------------------
# diff, lineage, impact
# ---------------------------------------------------------------------------


def test_diff_of_an_unknown_model_fails_and_lists_the_models(built):
    result = run("diff", "nope.model", "--project", str(built))

    assert result.exit_code == 1
    assert "Model 'nope.model' not found" in flat(result)
    assert "silver.orders" in flat(result)


def test_diff_resolves_a_model_by_short_name(built):
    result = run("diff", "orders", "--project", str(built))

    assert result.exit_code == 0, result.output
    assert "silver.orders" in flat(result)


def test_diff_with_nothing_changed_still_exits_0(built):
    result = run("diff", "--project", str(built))

    assert result.exit_code == 0, result.output


def test_diff_of_a_model_with_a_syntax_error_prints_it_once_and_exits_1(built):
    add_model(built, "gold", "broken", "SELEC 1 FROM")

    result = run("diff", "gold.broken", "--project", str(built))

    assert result.exit_code == 1
    assert flat(result).count("syntax error") == 1


def test_lineage_of_a_model_with_a_syntax_error_says_so_and_exits_1(built):
    add_model(built, "gold", "broken", "SELEC 1 FROM")

    result = run("lineage", "gold.broken", "--project", str(built))

    assert result.exit_code == 1
    assert "Could not parse the SQL of gold.broken" in flat(result)
    assert "Unexpected token" in flat(result)
    assert "\x1b" not in result.output


def test_impact_of_a_column_the_model_does_not_have_exits_1(built):
    add_model(built, "gold", "by_region", "SELECT region, amount FROM silver.orders")

    result = run("impact", "silver.orders", "--column", "nope", "--project", str(built))

    assert result.exit_code == 1
    assert "Column 'nope' is not in silver.orders" in flat(result)
    assert "order_id" in flat(result)


def test_impact_of_a_real_column_still_works(built):
    add_model(built, "gold", "by_region", "SELECT region, amount FROM silver.orders")

    result = run("impact", "silver.orders", "--column", "amount", "--project", str(built))

    assert result.exit_code == 0, result.output
    assert "gold.by_region.amount" in flat(result)


def test_impact_column_check_is_skipped_when_the_model_was_never_built(project):
    # No warehouse: the columns cannot be determined, so nothing is rejected.
    result = run("impact", "silver.orders", "--column", "nope", "--project", str(project))

    assert result.exit_code == 0, result.output


# ---------------------------------------------------------------------------
# state:modified with nothing modified
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("selector", ["state:modified", "state:modified+", "+state:modified+"])
def test_state_modified_with_no_changes_is_not_an_error(built, selector):
    transform = run("transform", selector, "--project", str(built))
    listing = run("ls", selector, "--project", str(built))

    assert transform.exit_code == 0, transform.output
    assert "Nothing has changed; nothing to build." in flat(transform)
    assert "matched no models" not in transform.output
    assert listing.exit_code == 0, listing.output
    assert "Nothing has changed." in flat(listing)
    assert "matched no models" not in listing.output


def test_ls_names_prints_nothing_when_nothing_changed(built):
    result = run("ls", "state:modified", "--names", "--project", str(built))

    assert result.exit_code == 0
    assert result.output.strip() == ""


def test_state_modified_still_selects_a_changed_model(built):
    (built / "transform" / "silver" / "orders.sql").write_text(
        "@config materialized=table, schema=silver\n\nSELECT 2 AS order_id, 'south' AS region, 1.5 AS amount\n",
        encoding="utf-8",
    )

    result = run("ls", "state:modified", "--names", "--project", str(built))

    assert result.exit_code == 0
    assert result.output.split() == ["silver.orders"]


@pytest.mark.parametrize("selector", ["nope.*", "tag:nope", "state:unknown", "state:modified,tag:nope"])
def test_other_selectors_matching_nothing_still_exit_1(built, selector):
    assert run("transform", selector, "--project", str(built)).exit_code == 1
    assert run("ls", selector, "--project", str(built)).exit_code == 1


# ---------------------------------------------------------------------------
# sentinel, ingest, export
# ---------------------------------------------------------------------------


def test_sentinel_check_of_an_unknown_source_fails(built):
    result = run("sentinel", "check", "--source", "nope", "--project", str(built))

    assert result.exit_code == 1
    assert "Source 'nope' not found" in flat(result)
    assert "Known sources" in flat(result)
    assert "No schema changes" not in result.output


def test_sentinel_check_of_an_existing_table_still_runs(built):
    result = run("sentinel", "check", "--source", "silver.orders", "--project", str(built))

    assert result.exit_code == 0, result.output
    assert "checking 1 source" in flat(result)


@pytest.mark.parametrize("kind", ["ingest", "export"])
def test_named_script_that_does_not_exist_exits_1_and_lists_the_scripts(project, kind):
    folder = project / kind
    folder.mkdir()
    (folder / "load.py").write_text("x = 1\n", encoding="utf-8")
    (folder / "_helper.py").write_text("x = 1\n", encoding="utf-8")

    result = run(kind, "nope", "--project", str(project))

    assert result.exit_code == 1
    assert f"No {kind} script named 'nope'" in flat(result)
    assert "Available: load" in flat(result)
    assert "0 succeeded" not in result.output


@pytest.mark.parametrize("kind", ["ingest", "export"])
def test_scripts_without_a_name_or_with_a_real_one_still_run(project, kind):
    folder = project / kind
    folder.mkdir()
    (folder / "load.py").write_text("x = 1\n", encoding="utf-8")

    assert run(kind, "--project", str(project)).exit_code == 0
    named = run(kind, "load.py", "--project", str(project))
    assert named.exit_code == 0, named.output
    assert "1 succeeded" in flat(named)


@pytest.mark.parametrize("kind", ["ingest", "export"])
def test_an_empty_script_directory_is_not_an_error(project, kind):
    (project / kind).mkdir()

    result = run(kind, "--project", str(project))

    assert result.exit_code == 0, result.output


# ---------------------------------------------------------------------------
# profile, perf
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("command", ["profile", "perf"])
def test_unknown_model_is_reported_like_the_sibling_commands(built, command):
    result = run(command, "nope.x", "--project", str(built))

    assert result.exit_code == 1
    assert "Model 'nope.x' not found" in flat(result)
    assert "silver.orders" in flat(result)


def test_profile_of_a_built_model_still_works(built):
    result = run("profile", "silver.orders", "--project", str(built))

    assert result.exit_code == 0, result.output
    assert "silver.orders" in result.output


def test_a_model_with_no_data_keeps_the_no_data_message_and_exits_0(built):
    # Defined in the project, never built.
    add_model(built, "gold", "later", "SELECT * FROM silver.orders")

    profile = run("profile", "gold.later", "--project", str(built))
    perf = run("perf", "gold.later", "--project", str(built))

    assert profile.exit_code == 0, profile.output
    assert "No profile data for 'gold.later'" in flat(profile)
    assert perf.exit_code == 0, perf.output
    assert "No builds recorded for gold.later" in flat(perf)


# ---------------------------------------------------------------------------
# run
# ---------------------------------------------------------------------------


def test_run_refuses_a_sql_model_and_points_to_transform(built):
    result = run("run", "transform/silver/orders.sql", "--project", str(built))

    assert result.exit_code == 1
    assert "havn run takes a .py script or a .dpnb notebook" in flat(result)
    assert "havn transform silver.orders" in flat(result)
    assert "invalid syntax" not in result.output


def test_run_refuses_any_other_file_type(project):
    (project / "notes.txt").write_text("hello\n", encoding="utf-8")

    result = run("run", "notes.txt", "--project", str(project))

    assert result.exit_code == 1
    assert "havn run takes a .py script or a .dpnb notebook" in flat(result)
    assert "havn transform" not in result.output


def test_run_still_runs_a_python_script(project):
    (project / "ingest").mkdir()
    (project / "ingest" / "load.py").write_text("x = 1\n", encoding="utf-8")

    result = run("run", "ingest/load.py", "--project", str(project))

    assert result.exit_code == 0, result.output


# ---------------------------------------------------------------------------
# backup-restore
# ---------------------------------------------------------------------------


def test_backup_restore_of_a_missing_file_does_not_announce_an_overwrite(built):
    result = run("backup-restore", str(built / "nope.bak"), "--project", str(built))

    assert result.exit_code == 1
    assert "Backup file not found" in flat(result)
    assert "Overwriting" not in result.output


# ---------------------------------------------------------------------------
# review follow-ups
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "yml",
    [
        "name: errs@environments: []@",
        "name: errs@policies: false@",
        "name: errs@snapshots: ''@validation: 0@performance: []@telemetry: false@",
        "name: errs@environments:@  dev: []@",
    ],
)
def test_falsy_values_still_mean_an_empty_section(project, yml):
    from havn.config import load_project

    write_project(project, yml.replace("@", chr(10)))

    assert load_project(project).name == "errs"


@pytest.mark.parametrize("command", [["env", "list"], ["env", "show"], ["env", "use", "dev"]])
def test_env_commands_report_environments_that_are_not_a_mapping(project, command):
    write_project(project, "name: errs" + chr(10) + "environments:" + chr(10) + "  - dev" + chr(10))

    result = run(*command, "--project", str(project))

    assert result.exit_code == 1
    assert "'environments' must be a mapping" in flat(result)


def test_diff_short_name_is_case_insensitive(built):
    result = run("diff", "ORDERS", "--project", str(built))

    assert result.exit_code == 0, result.output


def test_names_with_brackets_are_printed_as_typed(built):
    (built / "no[bold]pe.txt").write_text("x", encoding="utf-8")
    cases = [
        (["diff", "x[red]y"], "x[red]y"),
        (["impact", "silver.orders", "--column", "no[bold]pe"], "no[bold]pe"),
        (["sentinel", "check", "--source", "no[bold]pe"], "no[bold]pe"),
        (["run", "no[bold]pe.txt"], "no[bold]pe.txt"),
        (["ingest", "no[bold]pe"], "no[bold]pe"),
    ]
    (built / "ingest").mkdir()
    for command, shown in cases:
        result = run(*command, "--project", str(built))
        assert result.exit_code == 1, command
        assert shown in flat(result), command


def test_diff_error_text_with_brackets_is_not_read_as_markup(built):
    add_model(built, "gold", "broken", "SELECT [1, 2 FROM")

    result = run("diff", "gold.broken", "--project", str(built))

    assert result.exit_code == 1
    assert "Error diffing gold.broken" in flat(result)


def test_backup_restore_of_a_corrupt_backup_does_not_announce_an_overwrite(built):
    bad = built / "bad.bak"
    bad.write_bytes(b"not a database")

    result = run("backup-restore", str(bad), "--project", str(built))

    assert result.exit_code == 1
    assert "Restore failed" in flat(result)
    assert "Overwriting" not in result.output
