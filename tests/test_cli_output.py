"""CLI output, help text and small missing pieces found in a hands-on audit.

Each test pins one behaviour. Commands run through ``app(...)`` as in
test_cli_errors.py, so a traceback fails the test.
"""
from __future__ import annotations

import io
import os
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import dataclass
from pathlib import Path

import pytest

from havn.cli import app


@dataclass
class Result:
    exit_code: int
    output: str


def run(*args: str, columns: int | None = None) -> Result:
    """Run a command through ``app(...)`` and capture what it prints.

    ``columns`` sets the width rich lays tables out for; unset, nothing is
    wrapped, as for a piped command.
    """
    from havn.cli import console

    buf = io.StringIO()
    code = 0
    saved, asked = console._width, os.environ.get("COLUMNS")
    console.width = columns or 80
    if columns:
        os.environ["COLUMNS"] = str(columns)
    try:
        with redirect_stdout(buf), redirect_stderr(buf):
            try:
                code = app(args=list(args), standalone_mode=False) or 0
            except SystemExit as e:
                code = e.code or 0
            except Exception as e:
                # typer raises click's exceptions, or its own copies of them
                # in releases that bundle click; both carry exit_code.
                if not hasattr(e, "exit_code"):
                    raise
                if hasattr(e, "show"):
                    e.show()
                code = e.exit_code
    finally:
        console._width = saved
        if columns:
            os.environ.pop("COLUMNS") if asked is None else os.environ.update(COLUMNS=asked)
    return Result(code, buf.getvalue())


def flat(result: Result) -> str:
    """Output with rich's line wrapping undone."""
    return " ".join(result.output.split())


MODEL = (
    "@config materialized=table, schema=silver\n\n"
    "SELECT 1 AS order_id, 'north' AS region\n"
)


@pytest.fixture
def project(tmp_path):
    (tmp_path / "project.yml").write_text("name: out\n", encoding="utf-8")
    (tmp_path / "transform" / "silver").mkdir(parents=True)
    (tmp_path / "transform" / "silver" / "orders.sql").write_text(MODEL, encoding="utf-8")
    return tmp_path


@pytest.fixture
def noop_runs(project):
    """A project built once, then transformed three times with nothing to do."""
    for _ in range(4):
        assert run("transform", "--project", str(project)).exit_code == 0
    return project


# ---------------------------------------------------------------------------
# 1. No-op runs do not bury the runs that did something
# ---------------------------------------------------------------------------


def test_history_hides_skipped_rows_and_says_how_many(noop_runs):
    out = flat(run("history", "--project", str(noop_runs)))

    assert "success" in out
    assert "skipped" not in out.replace("skipped rows hidden", "")
    assert "3 skipped rows hidden; --all shows them" in out


def test_history_all_includes_skipped_rows(noop_runs):
    out = flat(run("history", "--all", "--project", str(noop_runs)))

    assert "skipped" in out
    assert "hidden" not in out


def test_history_limit_counts_only_the_rows_shown(noop_runs):
    out = flat(run("history", "-n", "1", "--project", str(noop_runs)))

    assert "silver.orders" in out and "success" in out


def test_history_with_only_skipped_rows_still_says_so(noop_runs):
    from havn.config import load_project
    from havn.engine.database import open_warehouse

    config = load_project(noop_runs)
    conn = open_warehouse(config, noop_runs)
    try:
        conn.execute("DELETE FROM _havn.run_log WHERE status <> 'skipped'")
    finally:
        conn.close()

    out = flat(run("history", "--project", str(noop_runs)))

    assert "No runs besides skipped ones" in out
    assert "3 skipped rows hidden" in out


def test_status_reports_the_last_run_that_was_not_skipped(noop_runs):
    out = flat(run("status", "--project", str(noop_runs)))

    assert "last run: transform silver.orders (success" in out


def test_context_run_history_leaves_out_skipped_rows(noop_runs):
    out = flat(run("context", "--project", str(noop_runs)))

    assert "## Recent Run History" in out
    assert "[success] transform: silver.orders" in out
    assert "[skipped]" not in out


# ---------------------------------------------------------------------------
# 2. Rewind prints run ids that can be pasted back
# ---------------------------------------------------------------------------


def test_rewind_runs_prints_an_id_prefix_that_snapshot_accepts(project):
    (project / "project.yml").write_text(
        "name: out\nrewind:\n  enabled: true\n", encoding="utf-8"
    )
    assert run("transform", "--project", str(project)).exit_code == 0

    listing = run("rewind", "runs", "--project", str(project)).output
    assert "..." not in listing.split("Use havn")[0]
    shown = next(
        cells[1]
        for cells in (line.split("\u2502") for line in listing.splitlines())
        if len(cells) > 2 and cells[2].strip().startswith("20")
    ).strip()
    assert len(shown) == 8

    result = run("rewind", "snapshot", "--run", shown, "--project", str(project))
    assert result.exit_code == 0
    assert "silver.orders" in result.output


# ---------------------------------------------------------------------------
# 3. Help text names the actions and methods that exist
# ---------------------------------------------------------------------------

ACTION_COMMANDS = {
    "env": "havn.cli.env",
    "rls": "havn.together.cli.rls",
    "mask": "havn.cli.masking",
    "cdc": "havn.cli.pipeline",
    "rewind": "havn.cli.rewind",
    "sentinel": "havn.cli.sentinel",
    "version": "havn.cli.version",
}


def _handled_actions(module_name: str, command: str) -> set[str]:
    """The action words a command's body compares ``action`` against."""
    import importlib
    import inspect
    import re

    module = importlib.import_module(module_name)
    # The command function carries the command's name; a module may hold several.
    source = inspect.getsource(getattr(module, command))
    return set(re.findall(r'action == "([\w-]+)"', source))


@pytest.mark.parametrize("command, module", sorted(ACTION_COMMANDS.items()))
def test_action_help_lists_exactly_the_actions_the_command_handles(command, module):
    import re

    # Drop the box-drawing characters so a wrapped argument reads as one line.
    # and the colour codes a terminal-less CI run still gets.
    raw = re.sub(r"\x1b\[[0-9;]*m", "", run(command, "--help").output)
    help_text = " ".join(re.sub(r"[\u2500-\u257f]", " ", raw).split())
    listed = re.search(r"Action: ([\w, -]+?) \[", help_text)
    assert listed, help_text
    words = {w for w in re.split(r"[\s,]+", listed.group(1)) if w and w != "or"}

    assert words == _handled_actions(module, command)


def test_sentinel_help_does_not_offer_apply_fix():
    # The engine has apply_rename_fix and the API exposes it; the command
    # never wired it.
    assert "apply-fix" not in run("sentinel", "--help").output


def test_mask_help_lists_every_masking_method():
    from havn.engine.masking import _MASKING_FNS
    from havn.masking_methods import MASKING_METHOD_NAMES

    assert tuple(_MASKING_FNS) == MASKING_METHOD_NAMES
    help_text = flat(run("mask", "--help"))
    for name in MASKING_METHOD_NAMES:
        assert name in help_text


# ---------------------------------------------------------------------------
# 4, 5. havn jobs
# ---------------------------------------------------------------------------


@pytest.fixture
def jobs_project(project):
    orch = project / "orchestration"
    orch.mkdir()
    (orch / "nightly.yml").write_text(
        "name: nightly\ntargets:\n  - silver.orders\n", encoding="utf-8"
    )
    (orch / "bad.yml").write_text("name: bad\ntargets: [unclosed\n  x: : :\n", encoding="utf-8")
    (orch / "empty.yml").write_text("name: empty\n", encoding="utf-8")
    (orch / "broken_targets.yml").write_text(
        "name: broken_targets\ntargets:\n  - nope.*\n  - ingest/missing.py\n", encoding="utf-8"
    )
    return project


def test_jobs_list_is_the_same_table_as_bare_jobs(jobs_project):
    bare = run("jobs", "--project", str(jobs_project))
    listed = run("jobs", "list", "--project", str(jobs_project))

    assert listed.exit_code == 0
    assert listed.output == bare.output
    assert "nightly" in listed.output


def test_jobs_listing_says_which_file_could_not_be_read_and_why(jobs_project):
    out = flat(run("jobs", "--project", str(jobs_project)))

    assert "Skipped orchestration/bad.yml: not valid YAML (line 3, column 4)" in out
    assert "Skipped orchestration/empty.yml: no target/targets defined" in out
    assert "nightly" in out


def test_jobs_run_unknown_name_lists_the_available_jobs(jobs_project):
    result = run("jobs", "run", "nope", "--project", str(jobs_project))

    out = flat(result)
    assert result.exit_code == 1
    assert "Job 'nope' not found." in out
    assert "Available: broken_targets, nightly" in out


@pytest.mark.parametrize("command", ["run", "preview", "enable", "disable"])
def test_unreadable_job_file_is_one_accurate_error(jobs_project, command):
    result = run("jobs", command, "bad", "--project", str(jobs_project))

    out = flat(result)
    assert result.exit_code == 1
    assert "Job 'bad' cannot be loaded (orchestration/bad.yml: not valid YAML" in out
    assert "not found" not in out


def test_jobs_run_prints_the_failed_step_and_its_error(jobs_project):
    result = run("jobs", "run", "broken_targets", "--project", str(jobs_project))

    out = flat(result)
    assert result.exit_code == 1
    assert "fail broken_targets: there is no file ingest/missing.py" in out
    assert "failure" in out


def test_jobs_run_prints_a_failed_model_once(jobs_project):
    (jobs_project / "transform" / "silver" / "broken.sql").write_text(
        "@config materialized=table, schema=silver\n\nSELECT nope FROM silver.orders\n",
        encoding="utf-8",
    )
    (jobs_project / "orchestration" / "broken_model.yml").write_text(
        "name: broken_model\ntargets:\n  - silver.broken\nresolve: none\n", encoding="utf-8"
    )

    result = run("jobs", "run", "broken_model", "--project", str(jobs_project))

    assert result.exit_code == 1
    assert flat(result).count("fail silver.broken") == 1


def test_jobs_preview_flags_a_script_that_does_not_exist(jobs_project):
    (jobs_project / "ingest").mkdir()
    (jobs_project / "ingest" / "real.py").write_text("pass\n", encoding="utf-8")
    (jobs_project / "orchestration" / "scripts.yml").write_text(
        "name: scripts\nresolve: none\ntargets:\n  - ingest/real.py\n  - ingest/missing.py\n",
        encoding="utf-8",
    )

    out = run("jobs", "preview", "scripts", "--project", str(jobs_project)).output

    real = next(line for line in out.splitlines() if "ingest/real.py" in line)
    gone = next(line for line in out.splitlines() if "ingest/missing.py" in line)
    assert "missing" not in real
    assert "missing" in gone and "there is no file" in gone


# ---------------------------------------------------------------------------
# 6. havn macros
# ---------------------------------------------------------------------------

MACRO_SOURCE = '''from havn import macro


@macro
def shout_with_a_long_name(text: str) -> str:
    """Upper-case the text.

    The long part of the docstring, which belongs in the detail view.
    """
    return text.upper()
'''


@pytest.fixture
def macro_project(project):
    (project / "macros").mkdir()
    (project / "macros" / "shout.py").write_text(MACRO_SOURCE, encoding="utf-8")
    return project


def test_macros_table_shows_the_first_docstring_line(macro_project):
    out = run("macros", "--project", str(macro_project), columns=200).output

    assert "Upper-case the text." in out
    assert "The long part" not in out


def test_macros_table_keeps_names_whole_at_80_columns(macro_project):
    out = run("macros", "--project", str(macro_project), columns=80).output

    assert "shout_with_a_long_name" in out
    assert "hash_consistent" in out
    assert all(len(line) <= 80 for line in out.splitlines())


def test_macros_name_prints_the_full_docstring(macro_project):
    out = run("macros", "shout_with_a_long_name", "--project", str(macro_project)).output

    assert "shout_with_a_long_name(text: VARCHAR) -> VARCHAR" in out
    assert "The long part of the docstring, which belongs in the detail view." in out
    # A long temp path wraps at 80 columns, sometimes inside the file name.
    assert "shout.py" in out.replace("\n", "")


def test_macros_unknown_name_is_an_error_that_lists_the_macros(macro_project):
    result = run("macros", "shout", "--project", str(macro_project))

    assert result.exit_code == 1
    assert "Macro 'shout' not found." in result.output
    assert "shout_with_a_long_name" in result.output


# ---------------------------------------------------------------------------
# 7. Tables keep the identifying column whole
# ---------------------------------------------------------------------------

BAD_MODELS = ("bad_cfg", "bad_col", "bad_syntax")


@pytest.fixture
def failed_runs(project):
    for name in BAD_MODELS:
        (project / "transform" / "silver" / f"{name}.sql").write_text(
            "@config materialized=table, schema=silver\n\nSELECT FROM FROM\n", encoding="utf-8"
        )
    run("transform", "--project", str(project))
    return project


@pytest.mark.parametrize("columns", [None, 80, 140])
def test_history_keeps_every_target_whole(failed_runs, columns):
    out = run("history", "--project", str(failed_runs), columns=columns).output

    for name in BAD_MODELS:
        assert f"silver.{name}" in out
    if columns:
        assert all(len(line) <= columns for line in out.splitlines())
    else:
        # To a file or another program: one line for each run, whole.
        for name in BAD_MODELS:
            assert any(f"silver.{name}" in line and "transform" in line for line in out.splitlines())


def test_history_has_no_error_column_when_nothing_failed(project):
    run("transform", "--project", str(project))

    assert "Error" not in run("history", "--project", str(project)).output


LONG_MODEL = "silver_with_a_rather_long_schema_name.customer_lifetime_value_by_region"


def _diff_result(model: str):
    from havn.engine.diff import DiffResult

    return DiffResult(model=model, added=3, removed=1, modified=2, total_before=100, total_after=102)


@pytest.mark.parametrize("columns", [None, 80, 140])
def test_diff_summary_keeps_the_model_name_whole(columns):
    from havn.cli.diff import _print_diff_summary

    buf = io.StringIO()
    from havn.cli import console

    saved = console._width
    console.width = columns or 80
    try:
        with redirect_stdout(buf):
            _print_diff_summary([_diff_result(LONG_MODEL)])
    finally:
        console._width = saved

    # A name too long for the width wraps; it is never cut. Rejoin the lines
    # of the first column to compare.
    first_column = "".join(
        line.split("│")[1].strip() for line in buf.getvalue().splitlines()
        if line.startswith("│") and "Model" not in line
    )
    assert first_column == LONG_MODEL


def test_unit_test_table_keeps_the_model_name_whole(project):
    (project / "transform" / "silver" / "customer_lifetime_value_by_region.sql").write_text(
        "@config materialized=table, schema=silver\n\nSELECT id FROM bronze.src\n",
        encoding="utf-8",
    )
    (project / "tests" / "unit").mkdir(parents=True)
    (project / "tests" / "unit" / "clv.yml").write_text(
        "model: silver.customer_lifetime_value_by_region\n"
        "tests:\n"
        "  - name: returns the one row it selects\n"
        "    given:\n"
        "      bronze.src:\n"
        "        columns: {id: INTEGER}\n"
        "        rows:\n"
        "          - {id: 1}\n"
        "    expect:\n"
        "      rows:\n"
        "        - {id: 1}\n",
        encoding="utf-8",
    )

    out = run("test", "--project", str(project)).output

    assert "silver.customer_lifetime_value_by_region" in out
    assert "1 passed" in out


def test_live_status_with_no_live_models_is_a_plain_line(project):
    run("transform", "--project", str(project))

    out = run("live", "status", "--project", str(project)).output

    assert "No live models. Add live=true to a model's @config." in out
    assert "\u2502" not in out


# ---------------------------------------------------------------------------
# 8. havn query
# ---------------------------------------------------------------------------


@pytest.fixture
def built(project):
    assert run("transform", "--project", str(project)).exit_code == 0
    return project


def test_query_still_runs_several_statements_without_a_server(built):
    """Scripts rely on `SET ...; SELECT ...` in one call."""
    result = run("query", "SELECT 1 AS a; SELECT 2 AS b", "--project", str(built))

    assert result.exit_code == 0, result.output
    assert "b" in flat(result)


@pytest.mark.parametrize(
    "sql", ["SELECT 1 AS a;", "SELECT ';' AS a", "SELECT 1 AS a -- one; two", "SELECT 1 AS a /* ; */"]
)
def test_query_allows_semicolons_that_do_not_end_a_statement(built, sql):
    result = run("query", sql, "--project", str(built))

    assert result.exit_code == 0, result.output


def test_query_json_with_csv_is_a_usage_error(built):
    result = run("query", "SELECT 1 AS a", "--json", "--csv", "--project", str(built))

    assert result.exit_code == 2
    assert "--csv and --json cannot be used together" in flat(result)


def test_query_row_count_uses_the_singular(built):
    one = run("query", "SELECT 1 AS a", "--project", str(built)).output
    two = run("query", "SELECT 1 AS a UNION ALL SELECT 2", "--project", str(built)).output
    none = run("query", "SELECT 1 AS a WHERE false", "--project", str(built)).output

    assert "1 row\n" in one and "1 rows" not in one
    assert "2 rows" in two
    assert "0 rows" in none


# ---------------------------------------------------------------------------
# 9. havn init
# ---------------------------------------------------------------------------


@pytest.fixture
def workdir(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    return tmp_path


@pytest.mark.parametrize("name", ["bad name!", "x;rm", "a b", "q'uote", "dollar$"])
def test_init_refuses_a_name_that_is_not_a_safe_directory_name(workdir, name):
    result = run("init", name)

    assert result.exit_code == 1
    assert "Invalid project name" in flat(result)
    assert list(workdir.iterdir()) == []


@pytest.mark.parametrize("name", ["demo", "my-project", "fjord_bank", "v1.2", "Fjordbank\u00f8st"])
def test_init_accepts_ordinary_names(workdir, name):
    result = run("init", name, "--empty")

    assert result.exit_code == 0, result.output
    assert (workdir / name / "project.yml").exists()
    assert f"cd {name}\n" in result.output.replace("\r", "")


def test_every_yaml_file_a_new_project_is_given_can_be_read(workdir):
    import yaml

    assert run("init", "shop").exit_code == 0
    files = sorted((workdir / "shop").rglob("*.yml"))
    assert files
    for path in files:
        yaml.safe_load(path.read_text(encoding="utf-8"))


def test_init_without_a_name_still_creates_my_project(workdir):
    result = run("init", "--empty")

    assert result.exit_code == 0
    assert "name: \"my-project\"" in (workdir / "my-project" / "project.yml").read_text(encoding="utf-8")


def test_init_dot_names_the_project_after_the_directory(tmp_path, monkeypatch):
    here = tmp_path / "already here"
    here.mkdir()
    monkeypatch.chdir(here)

    result = run("init", ".", "--empty")

    assert result.exit_code == 0, result.output
    assert 'name: "already here"' in (here / "project.yml").read_text(encoding="utf-8")


def test_init_accepts_a_relative_or_absolute_path(tmp_path, monkeypatch):
    inside = tmp_path / "work"
    inside.mkdir()
    monkeypatch.chdir(inside)

    assert run("init", "../sibling", "--empty").exit_code == 0
    assert (tmp_path / "sibling" / "project.yml").exists()
    assert 'name: "sibling"' in (tmp_path / "sibling" / "project.yml").read_text(encoding="utf-8")

    absolute = tmp_path / "elsewhere" / "proj"
    assert run("init", str(absolute), "--empty").exit_code == 0
    assert (absolute / "project.yml").exists()


def test_init_quotes_the_cd_line_when_the_path_needs_it(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    spaced = tmp_path / "my projects" / "demo"

    result = run("init", str(spaced), "--empty", columns=400)

    assert result.exit_code == 0
    cd_lines = [line.strip() for line in result.output.splitlines() if line.strip().startswith("cd ")]
    assert len(cd_lines) == 1
    assert cd_lines[0] in (f'cd "{spaced}"', f"cd '{spaced}'")


def test_init_with_dir_prints_that_directory_in_the_cd_line(workdir):
    result = run("init", "demo", "--dir", "somewhere/else", "--empty")

    assert result.exit_code == 0
    assert f"cd {Path('somewhere/else')}" in result.output
    assert "cd demo" not in result.output


# ---------------------------------------------------------------------------
# 10. Smaller things
# ---------------------------------------------------------------------------


def test_transform_header_is_not_printed_for_a_run_that_selects_nothing(project):
    result = run("transform", "nope.model", "--project", str(project))

    assert result.exit_code == 1
    assert "Selector 'nope.model' matched no models." in flat(result)
    assert "Transform (" not in result.output


def test_transform_header_is_still_printed_for_a_run_that_starts(project):
    result = run("transform", "silver.orders", "--project", str(project))

    assert result.exit_code == 0
    assert "Transform (parallel):" in result.output


@pytest.mark.parametrize("command", ["ls", "transform"])
def test_a_mistyped_model_name_gets_close_matches(project, command):
    result = run(command, "silver.ordres", "--project", str(project))

    assert result.exit_code == 1
    assert "Did you mean: silver.orders?" in flat(result)


def test_a_schemaless_name_is_matched_against_the_model_name_too(project):
    out = flat(run("ls", "orderz", "--project", str(project)))

    assert "Did you mean: silver.orders?" in out


@pytest.mark.parametrize("selector", ["nope", "tag:nope", "silver.zzz*"])
def test_no_close_match_adds_no_suggestion(project, selector):
    out = flat(run("ls", selector, "--project", str(project)))

    assert "Did you mean" not in out


def test_suggestions_are_capped_in_a_large_project(project):
    for i in range(40):
        (project / "transform" / "silver" / f"orders_{i:02d}.sql").write_text(MODEL, encoding="utf-8")

    out = flat(run("ls", "silver.orders_0", "--project", str(project)))

    suggested = out.split("Did you mean:")[1].split("?")[0]
    assert len(suggested.split(",")) <= 3


def test_schedule_history_refuses_an_unknown_status(project):
    result = run("schedule", "--history", "--status", "bogus", "--project", str(project))

    assert result.exit_code == 1
    assert "Unknown status 'bogus'" in flat(result)
    assert "skipped_overlap" in flat(result)


def test_schedule_history_accepts_every_status_the_scheduler_writes(project):
    from havn.engine.schedule_history import STATUSES

    for status in STATUSES:
        result = run("schedule", "--history", "--status", status, "--project", str(project))
        assert "Unknown status" not in result.output


def test_a_name_is_never_cut(tmp_path):
    """`havn ls` gave names with an ellipsis, which the next command does not know."""
    long = "gold.top_products_gross_profit_by_product_month"
    (tmp_path / "project.yml").write_text("name: t\ndatabase:\n  path: w.duckdb\n")
    (tmp_path / "transform/gold").mkdir(parents=True)
    (tmp_path / f"transform/{long.replace('.', '/')}.sql").write_text("@config materialized=table, schema=gold\n\nSELECT 1 AS a\n")
    for columns in (40, 60, 200):
        out = run("ls", "--project", str(tmp_path), columns=columns).output
        assert long in out, out

    from rich.table import Table

    from havn.console import HavnConsole

    kept = io.StringIO()
    table = Table()
    table.add_column("Model")
    table.add_column("State")
    table.add_row(long, "ok")
    HavnConsole(file=kept, width=30).print(table)
    assert "…" not in kept.getvalue()
    assert long in "".join(line.split("│")[1].strip() for line in kept.getvalue().splitlines() if line.startswith("│"))


def test_the_caret_of_an_error_stays_under_its_word():
    from havn.console import HavnConsole

    code = "LINE 1: SELECT a_long_column_name, another_long_column_name, wrong_name, a_fourth_column_name FROM gold.orders"
    out = io.StringIO()
    HavnConsole(file=out, width=80, force_terminal=True, color_system=None).print(
        f"Binder Error: no such column\n{code}\n{' ' * code.index('wrong_name')}^")
    _, line, caret = out.getvalue().rstrip("\n").split("\n")
    assert len(line) <= 80
    assert line[caret.index("^"):].startswith("wrong_name")
    # What fits is left alone.
    out = io.StringIO()
    HavnConsole(file=out, width=80, force_terminal=True, color_system=None).print("LINE 1: SELECT x\n               ^")
    assert out.getvalue() == "LINE 1: SELECT x\n               ^\n"


def test_a_printed_example_goes_where_the_command_prints(capsys):
    """In the server the command prints to whoever asked, not to the server's own log."""
    from havn.cli.unit_tests import test_cmd
    from havn.console import HavnConsole, printed_on

    out = io.StringIO()
    with printed_on(HavnConsole(file=out), HavnConsole(file=out)):
        getattr(test_cmd, "__wrapped__", test_cmd)(example=True)
    assert "expect:" in out.getvalue()
    assert capsys.readouterr().out == ""


def _two_models(project: Path) -> None:
    silver = project / "transform" / "silver"
    (silver / "one.sql").write_text("@config materialized=table, schema=silver\n@assert unique(id)\n\nSELECT 1 AS id\n", encoding="utf-8")
    (silver / "two.sql").write_text(
        "@config materialized=table, schema=silver\n@assert unique(id)\n\nSELECT id, 1 AS n FROM silver.one\n", encoding="utf-8")


def test_check_skips_what_is_not_built_yet(project):
    _two_models(project)
    assert run("transform", "silver.one", "--project", str(project)).exit_code == 0
    done = run("check", "silver.one+", "--project", str(project))
    assert done.exit_code == 0, done.output
    assert "Not built yet: silver.two. 1 check skipped." in done.output and "FAIL" not in done.output


def test_diff_lists_only_what_would_change(project):
    _two_models(project)
    assert run("transform", "silver.one+", "--project", str(project)).exit_code == 0
    two = project / "transform" / "silver" / "two.sql"
    two.write_text(two.read_text(encoding="utf-8").replace("1 AS n", "2 AS n"), encoding="utf-8")
    done = run("diff", "silver.one+", "--project", str(project)).output
    assert "silver.two" in done and "silver.one " not in done and "1 other model would not change" in done
    assert "silver.one" in run("diff", "silver.one+", "--all", "--project", str(project)).output
    assert run("diff", "silver.nope+", "--project", str(project)).exit_code == 1


def test_a_reader_that_stops_early_is_no_error():
    import subprocess
    import sys

    # The server sends more than `head` reads.
    code = (
        "import json, sys\n"
        "from pathlib import Path\n"
        "from havn.cli import through_server as t\n"
        "from havn.engine import server_client, server_key\n"
        "import contextlib\n"
        "server_key.read = lambda p: 'k'\n"
        "server_client.find = lambda p: 'http://127.0.0.1:1'\n"
        "lines = [json.dumps({'out': 'x' * 1000 + chr(10)}).encode()] * 2000 + [json.dumps({'exit': 0}).encode()]\n"
        "server_client.open_request = lambda r, s: contextlib.nullcontext(lines)\n"
        "t._send(Path('.'), 'rewind', {})\n"
    )
    a = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    a.stdout.readline()
    a.stdout.close()
    assert a.wait(60) == 0
    assert a.stderr.read() == b""
    a.stderr.close()
