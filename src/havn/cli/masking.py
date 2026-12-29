"""Masking policy CLI commands: havn mask list|add|exempt|remove."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Optional

import typer
from rich.markup import escape
from rich.table import Table

from havn.masking_methods import MASKING_METHOD_NAMES
from havn.cli import _load_config, _resolve_project, _warehouse_exists, app, console
from havn.cli.through_server import through_server


def _the_ones(policies: list[dict], asked: str) -> list[dict]:
    """The policies whose id starts as asked, one for each. Ends the command when one is not found."""
    found = []
    for start in [i.strip() for i in asked.split(",") if i.strip()]:
        same = [p for p in policies if p["id"].startswith(start)]
        if len(same) != 1:
            console.print(f"[red]{'No policy has' if not same else 'More than one policy has'} an ID that starts with {escape(start)}[/red]")
            raise typer.Exit(1)
        found += same
    return found


@app.command("mask")
@through_server()
def mask(
    action: Annotated[str, typer.Argument(help="Action: list, add, exempt, or remove")],
    schema: Annotated[Optional[str], typer.Option("--schema", "-s", help="Schema name")] = None,
    table: Annotated[Optional[str], typer.Option("--table", "-t", help="Table name")] = None,
    column: Annotated[Optional[str], typer.Option("--column", "-c", help="Column name")] = None,
    method: Annotated[Optional[str], typer.Option("--method", "-m", help="Masking method: " + ", ".join(MASKING_METHOD_NAMES))] = None,
    show_first: Annotated[Optional[int], typer.Option(help="Partial mask: chars to show at start")] = None,
    show_last: Annotated[Optional[int], typer.Option(help="Partial mask: chars to show at end")] = None,
    condition_column: Annotated[Optional[str], typer.Option("--condition-column", help="Only mask when this column...")] = None,
    condition_value: Annotated[Optional[str], typer.Option("--condition-value", help="...equals this value")] = None,
    policy_id: Annotated[Optional[str], typer.Option("--id", help="Policy ID, or the start of it (for remove and exempt; several with commas)")] = None,
    exempt: Annotated[Optional[str], typer.Option("--exempt", help="Roles and people who see the real values, for example admin,ida (default: admin). `nobody` for none")] = None,
    env: Annotated[Optional[str], typer.Option("--env", "-e", help="Environment to use")] = None,
    project_dir: Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory")] = None,
) -> None:
    """Manage column-level data masking policies.

    Actions: list, add, exempt, remove.

    Examples:
        havn mask list
        havn mask add --schema gold --table customers --column email --method redact
        havn mask add --schema gold --table customers --column ssn --method partial --show-first 0 --show-last 4
        havn mask exempt --id 4bbd879c,89865146 --exempt admin,editor
        havn mask remove --id 4bbd879c

    `havn access export` writes all of them to a file, and `havn access apply` reads it back.
    """
    from havn.engine.audit import log_from_command_line
    from havn.engine.database import ensure_meta_table, open_warehouse
    from havn.engine.masking import (
        SIMPLE_VIEW,
        create_policy,
        delete_policy,
        ensure_masking_table,
        list_policies,
        missing_target,
        split_exempt,
        update_policy,
    )

    project_dir = _resolve_project(project_dir)
    config = _load_config(project_dir, env)
    if not _warehouse_exists(config, project_dir):
        console.print("[yellow]No warehouse database found.[/yellow]")
        raise typer.Exit(1)

    conn = open_warehouse(config, project_dir)
    try:
        ensure_meta_table(conn)
        ensure_masking_table(conn)

        if action == "list":
            policies = list_policies(conn)
            if not policies:
                console.print("[yellow]No masking policies defined.[/yellow]")
                return
            tbl = Table(title="Masking Policies")
            conditions = any(p["condition_column"] for p in policies)
            simple = any(p["origin"] == SIMPLE_VIEW for p in policies)
            for heading in ("ID", "Column", "Method", *(("Only when",) if conditions else ()), "Exempt"):
                tbl.add_column(heading, style={"ID": "dim", "Column": "bold"}.get(heading, ""))
            for p in policies:
                cond = f"{p['condition_column']}={p['condition_value']}" if p["condition_column"] else "-"
                tbl.add_row(
                    p["id"][:8],
                    f"{p['schema_name']}.{p['table_name']}.{p['column_name']}",
                    p["method"] + (" *" if p["origin"] == SIMPLE_VIEW else ""),
                    *((cond,) if conditions else ()),
                    ", ".join(p["exempted_roles"] + p["exempted_users"]) or "nobody",
                )
            console.print(tbl)
            if simple:
                console.print("[dim]* set in the simple view[/dim]")

        elif action == "add":
            if not all([schema, table, column, method]):
                console.print("[red]--schema, --table, --column, and --method are required for 'add'.[/red]")
                raise typer.Exit(1)
            method_config = None
            if method == "partial":
                method_config = {
                    "show_first": show_first or 0,
                    "show_last": show_last or 0,
                }
            who = split_exempt(exempt) if exempt is not None else None
            try:
                policy = create_policy(
                    conn,
                    schema_name=schema,
                    table_name=table,
                    column_name=column,
                    method=method,
                    method_config=method_config,
                    condition_column=condition_column,
                    condition_value=condition_value,
                    exempted_roles=who[0] if who else None,
                    exempted_users=who[1] if who else None,
                )
                log_from_command_line(conn, "masking_policy_create", f"{schema}.{table}.{column}", f"method={method}")
                console.print(f"[green]Policy created:[/green] {policy['id'][:8]} "
                              f"({schema}.{table}.{column} -> {method})")
                missing = missing_target(conn, schema, table, column)
                if missing:
                    console.print(f"[yellow]Warning:[/yellow] {missing}")
            except ValueError as e:
                console.print(f"[red]{e}[/red]")
                raise typer.Exit(1)

        elif action == "remove":
            if not policy_id:
                console.print("[red]--id is required for 'remove'.[/red]")
                raise typer.Exit(1)
            for before in _the_ones(list_policies(conn), policy_id):
                delete_policy(conn, before["id"])
                column_name = f"{before['schema_name']}.{before['table_name']}.{before['column_name']}"
                log_from_command_line(conn, "masking_policy_delete", column_name, f"was {before['method']}")
                console.print(f"[green]Deleted:[/green] {column_name}, {before['method']}")

        elif action == "exempt":
            who = split_exempt(exempt) if exempt is not None else None
            if not policy_id or who is None:
                console.print("[red]--id and --exempt are required for 'exempt'.[/red]")
                raise typer.Exit(1)
            for before in _the_ones(list_policies(conn), policy_id):
                try:
                    after = update_policy(conn, before["id"], exempted_roles=who[0], exempted_users=who[1])
                except ValueError as e:
                    console.print(f"[red]{escape(str(e))}[/red]")
                    raise typer.Exit(1)
                column_name = f"{after['schema_name']}.{after['table_name']}.{after['column_name']}"
                shown = ", ".join(who[0] + who[1]) or "nobody"
                log_from_command_line(conn, "masking_policy_update", column_name, f"exempt: {shown}")
                console.print(f"[green]{column_name}[/green] shows its values to: {escape(shown)}")

        else:
            console.print(f"[red]Unknown action: {action}. Use list, add, exempt, or remove.[/red]")
            raise typer.Exit(1)
    finally:
        conn.close()
