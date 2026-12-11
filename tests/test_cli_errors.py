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
