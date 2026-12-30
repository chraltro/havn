"""CLI: ``havn test``, running model unit tests from ``tests/unit/*.yml``."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Optional

import typer

from havn.cli.base import app, console, load_config, resolve_project, warehouse_exists
from havn.cli.through_server import through_server
from havn.clock import took
from havn.console import plain


@app.command("test")
@through_server()
def test_cmd(
    model: Annotated[Optional[str], typer.Option("--model", "-m", help="Only run tests for this model")] = None,
    verbose: Annotated[bool, typer.Option("--verbose", "-v", help="Show the differing rows for failing tests")] = False,
    example: Annotated[bool, typer.Option("--example", help="Print a test to start from. With --model, one with that model's own tables and columns")] = False,
    env: Annotated[Optional[str], typer.Option("--env", "-e", help="Environment to use")] = None,
    project_dir: Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory (default: current dir)")] = None,
) -> None:
    """Run model unit tests: fixed input rows in, expected rows out.

    Each test runs the model against its declared fixtures on a throwaway
    in-memory database. Nothing is read from or written to the warehouse,
    so a test can neither pass nor fail because of what is currently built.

    A test is a file such as tests/unit/customers.yml:

        model: silver.customers
        tests:
          - name: counts orders per customer
            given:
              bronze.customers:
                rows:
                  - {customer_id: 1, name: "Ann"}
              bronze.orders:
                rows:
                  - {order_id: 7, customer_id: 1}
            expect:
              rows:
                - {customer_id: 1, order_count: 1}

    havn test --example --model silver.customers prints one with the model's
    own tables and columns, to fill in.
    """
    if example and not model:
        from havn.engine.unit_tests import EXAMPLE

        plain(EXAMPLE, end="")
        return
    project_dir = resolve_project(project_dir)
    config = load_config(project_dir, env)
    if example:
        _print_example(project_dir, config, model)
        return
    ok = run_and_report(project_dir, config, model=model, verbose=verbose)
    if not ok:
        raise typer.Exit(1)


def _print_example(project_dir: Path, config, name: str) -> None:
    from havn.cli.base import exit_model_not_found
    from havn.engine.transform import discover_all_models
    from havn.engine.unit_tests import example_for

    models = discover_all_models(project_dir, config)
    model = next((m for m in models if name.lower() in (m.full_name.lower(), m.name.lower())), None)
    if model is None:
        exit_model_not_found(name, models)
    plain(example_for(model, _warehouse_catalog(project_dir, config)), end="")


def run_and_report(
    project_dir: Path,
    config,
    *,
    model: str | None = None,
    verbose: bool = False,
    quiet_when_empty: bool = False,
    conn=None,
) -> bool:
    """Run the project's unit tests and print a report. Returns True if clean.

    Shared with ``havn check``, which runs the same suite after validation.
    """
    from rich.table import Table

    from havn.engine.unit_tests import run_unit_tests

    if conn is not None:
        from havn.engine.unit_tests import catalog_from_connection

        catalog = catalog_from_connection(conn)
    else:
        catalog = _warehouse_catalog(project_dir, config)
    result = run_unit_tests(project_dir, model=model, catalog=catalog, keep=True)

    for err in result.load_errors:
        console.print(f"  [red]error[/red]  definition: {err}")
    if result.load_errors:
        console.print("[dim]havn test --example shows how a test is written.[/dim]")

    if not result.results:
        if not quiet_when_empty and not result.load_errors:
            if model:
                from havn.cli.base import exit_model_not_found
                from havn.engine.transform import discover_all_models

                known = discover_all_models(project_dir, config)
                if not any(model in (m.full_name, m.name) for m in known):
                    exit_model_not_found(model, known)
            target = f" for {model}" if model else ""
            console.print(f"[yellow]No unit tests found{target}.[/yellow]")
            console.print(
                "Add [bold]tests/unit/<name>.yml[/bold] with a [bold]model:[/bold] and "
                "[bold]tests:[/bold] block. [bold]havn test --example[/bold] prints one to start from."
            )
        return not result.load_errors

    table = Table(title=None)
    table.add_column("", width=4)
    table.add_column("Model", style="cyan", no_wrap=True)
    table.add_column("Test", style="bold", overflow="fold")
    table.add_column("Detail", max_width=60)
    table.add_column("Time", justify="right")
    for res in result.results:
        if res.status == "pass":
            icon = "[green]pass[/green]"
        elif res.status == "fail":
            icon = "[red]FAIL[/red]"
        else:
            icon = "[red]err[/red] "
        table.add_row(icon, res.model, res.name, res.message, f"{took(res.duration_ms)}")
    console.print(table)

    for res in result.results:
        for warning in res.warnings:
            console.print(f"  [yellow]warn[/yellow]  {res.model} / {res.name}: {warning}")

    if verbose:
        for res in result.results:
            if res.status != "fail":
                continue
            console.print()
            console.print(f"[bold]{res.model} / {res.name}[/bold]")
            _print_rows("expected, not produced", res.missing_rows, res.missing_count, "red")
            _print_rows("produced, not expected", res.unexpected_rows, res.unexpected_count, "yellow")

    summary = f"{result.passed} passed"
    if result.failed:
        summary += f", {result.failed} failed"
    if result.errored:
        summary += f", {result.errored} errored"
    color = "green" if result.ok else "red"
    console.print(f"[{color}]{summary}[/{color}] in {took(result.duration_ms)}")
    if not result.ok and not verbose:
        console.print("[dim]Run with -v to see the differing rows.[/dim]")
    return result.ok


def _print_rows(label: str, rows: list[dict], total: int, color: str) -> None:
    from rich.table import Table

    if not rows:
        return
    table = Table(title=f"{label} ({total})", title_style=color, title_justify="left")
    for column in rows[0]:
        table.add_column(str(column))
    for row in rows:
        table.add_row(*["NULL" if v is None else str(v) for v in row.values()])
    console.print(table)
    if total > len(rows):
        console.print(f"  [dim]... and {total - len(rows)} more[/dim]")


def _warehouse_catalog(project_dir: Path, config) -> dict:
    """Snapshot the warehouse column types, if a warehouse is reachable.

    The catalog only supplies types for mocks that don't declare them and
    powers the narrow-mock warning; a missing or locked warehouse is normal
    and must not fail the run.
    """
    from havn.engine.database import open_warehouse
    from havn.engine.unit_tests import catalog_from_connection

    if not warehouse_exists(config, project_dir):
        return {}
    conn = None
    try:
        conn = open_warehouse(config, project_dir, read_only=True)
        return catalog_from_connection(conn)
    except Exception:
        return {}
    finally:
        if conn is not None:
            conn.close()
