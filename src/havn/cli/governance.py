"""``havn pii``: which columns hold personal data, and what hides them."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Optional

import typer
from rich.table import Table

from havn.cli.base import app, console, load_config, resolve_project, warehouse_exists
from havn.cli.through_server import through_server


def open_governed(project_dir: Optional[Path], env: Optional[str]):
    from havn.engine.database import ensure_meta_table, open_warehouse

    project_dir = resolve_project(project_dir)
    config = load_config(project_dir, env)
    if not warehouse_exists(config, project_dir):
        console.print("[yellow]No warehouse database found.[/yellow]")
        raise typer.Exit(1)
    conn = open_warehouse(config, project_dir)
    ensure_meta_table(conn)
    return conn, project_dir, config


@app.command("pii")
@through_server()
def pii(
    relation: Annotated[Optional[str], typer.Argument(help="Only this schema.table")] = None,
    env: Annotated[Optional[str], typer.Option("--env", "-e", help="Environment to use")] = None,
    project_dir: Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory")] = None,
) -> None:
    """Show PII classifications, including those inherited through lineage.

    A column is classified by a masking policy, an @pii tag in its model, or
    by being derived from a classified column (unless the model says
    @declassify). Inherited masking applies at query time like explicit policies.
    """
    from havn.engine.governance.report import governance_warnings, pii_report

    conn, project_dir, config = open_governed(project_dir, env)
    try:
        report = pii_report(conn, project_dir)
        warnings = governance_warnings(conn, project_dir, config)
    finally:
        conn.close()
    table = Table(title="Classified columns")
    for col in ("Column", "Masking", "Source", "From"):
        table.add_column(col)
    rows = 0
    for entry in report["classifications"]:
        if relation and entry["relation"] != relation.lower():
            continue
        for c in entry["columns"]:
            rows += 1
            masking = c.get("method") or "[red]none[/red]"
            table.add_row(f"{entry['relation']}.{c['column']}", masking, c["source"], ", ".join(c.get("from") or []))
    if rows:
        console.print(table)
    else:
        console.print("[dim]No classified columns.[/dim]")
    if report.get("declassified"):
        console.print("\n[bold]Declassified[/bold]")
        for d in report["declassified"]:
            console.print(f"  {d['relation']}.{d['column']}: {d['reason'] or '(no reason given)'}")
    inherited = [p for p in report["row_policies"] if p.get("inherited_from")]
    if inherited:
        console.print("\n[bold]Inherited row policies[/bold]")
        for p in inherited:
            what = "shows its subjects no rows" if p["deny"] else "worked out from the rows its subjects see" if p["worked_out"] else p["filter_sql"]
            console.print(f"  {p['relation']} (from {p['inherited_from']}): {what}")
    for w in warnings:
        console.print(f"[yellow]warning[/yellow] {w.model}: {w.message}")
