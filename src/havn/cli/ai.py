"""CLI: ``havn ai``, what the language model has used."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Optional

import typer

from havn.cli import _load_config, _resolve_project, _warehouse_exists, app, console

ai_app = typer.Typer(name="ai", help="Token use of the language model, in the simple view and in Ask.", no_args_is_help=True)
app.add_typer(ai_app)


@ai_app.callback()
def _ai() -> None:
    """Token use of the language model, in the simple view and in Ask."""


@ai_app.command("usage")
def usage(
    month: Annotated[Optional[str], typer.Option("--month", "-m", help="YYYY-MM (default: this month, UTC)")] = None,
    as_csv: Annotated[bool, typer.Option("--csv", help="Print CSV")] = False,
    project_dir: Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory (default: current dir)")] = None,
) -> None:
    """Print tokens per day and model, for the simple view and for Ask."""
    import duckdb

    from havn.cli.query import _fetch_via_server
    from havn.engine.database import open_warehouse
    from havn.engine.wizard import warehouse

    project_dir = _resolve_project(project_dir)
    config = _load_config(project_dir)
    try:
        sql = warehouse.usage_sql(month, by_day=True)
    except ValueError:
        console.print("[red]--month must be YYYY-MM, such as 2026-12.[/red]")
        raise typer.Exit(1)
    # A running server holds the warehouse file, so it is asked first.
    fetched = _fetch_via_server(project_dir, sql)
    rows: list = []
    if fetched is not None:
        rows = fetched[1]
    elif _warehouse_exists(config, project_dir):
        conn = open_warehouse(config, project_dir, read_only=True)
        try:
            rows = conn.execute(sql).fetchall()
        except duckdb.CatalogException:
            pass  # No model has been called in this project yet.
        finally:
            conn.close()
    found = warehouse.usage_rows(rows, by_day=True)
    if as_csv:
        import csv
        import sys

        out = csv.writer(sys.stdout, lineterminator="\n")
        columns = ["day", "model", "calls", "input_tokens", "output_tokens", "estimated", "used_by"]
        out.writerow(columns)
        out.writerows([str(r[c]).lower() if c == "estimated" else r[c] for c in columns] for r in found)
        return
    if not found:
        console.print("No calls to a language model in that month." if month else "No calls to a language model this month.")
        return

    from rich.table import Table

    table = Table()
    table.add_column("Day")
    table.add_column("Model")
    table.add_column("Used by")
    for name in ("Calls", "Tokens in", "Tokens out"):
        table.add_column(name, justify="right")
    for r in found:
        mark = "~" if r["estimated"] else ""
        table.add_row(r["day"], r["model"], r["used_by"], str(r["calls"]), f"{mark}{r['input_tokens']:,}", f"{mark}{r['output_tokens']:,}")
    table.add_section()
    table.add_row("Total", "", "", *(f"{sum(r[k] for r in found):,}" for k in ("calls", "input_tokens", "output_tokens")))
    console.print(table)
    if any(r["estimated"] for r in found):
        console.print("[dim]~ estimated from the length of the text: the provider did not report token counts.[/dim]")
