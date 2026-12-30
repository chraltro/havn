"""``havn rls``: the rows each person may see."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Optional

import typer
from rich.table import Table

from havn.cli import app, console
from havn.cli.governance import open_governed
from havn.cli.through_server import through_server


@app.command("rls")
@through_server()
def rls(
    action: Annotated[str, typer.Argument(help="Action: list, add, remove")],
    table_name: Annotated[Optional[str], typer.Option("--table", "-t", help="schema.table")] = None,
    filter_sql: Annotated[Optional[str], typer.Option("--filter", "-f", help="SQL boolean filter")] = None,
    roles: Annotated[Optional[str], typer.Option("--roles", help="Comma list of roles it applies to")] = None,
    users: Annotated[Optional[str], typer.Option("--users", help="Comma list of users it applies to")] = None,
    exempt: Annotated[Optional[str], typer.Option("--exempt", help="Exempt roles (default: admin)")] = None,
    name: Annotated[Optional[str], typer.Option("--name", help="Policy name")] = None,
    policy_id: Annotated[Optional[str], typer.Option("--id", help="Policy ID (for remove)")] = None,
    env: Annotated[Optional[str], typer.Option("--env", "-e", help="Environment to use")] = None,
    project_dir: Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory")] = None,
) -> None:
    """Manage row-level security policies.

    Examples:
        havn rls list
        havn rls add -t silver.customers -f "region = havn_attr('region')" --roles viewer,editor
        havn rls remove --id <policy-id>
    """
    from havn.engine.audit import log_from_command_line
    from havn.engine.database import ensure_meta_table
    from havn.engine.masking import missing_target
    from havn.engine.row_policies import create_row_policy, delete_row_policy, load_row_policies

    def split(v: Optional[str]) -> list[str] | None:
        return [x.strip() for x in v.split(",") if x.strip()] if v else None

    conn, _project_dir, _config = open_governed(project_dir, env)
    try:
        ensure_meta_table(conn)
        if action == "list":
            policies = load_row_policies(conn)
            if not policies:
                console.print("[dim]No row policies.[/dim]")
                return
            t = Table(title="Row policies")
            for col in ("ID", "Table", "Filter", "Applies to", "Exempt", "Enabled"):
                t.add_column(col)
            for p in policies:
                applies = ", ".join(p["applies_to_roles"] + p["applies_to_users"]) or "everyone"
                t.add_row(p["id"][:12], f"{p['schema_name']}.{p['table_name']}", p["filter_sql"],
                          applies, ", ".join(p["exempted_roles"] + p["exempted_users"]),
                          "yes" if p["enabled"] else "no")
            console.print(t)
        elif action == "add":
            if not table_name or "." not in table_name or not filter_sql:
                console.print("[red]add needs --table schema.table and --filter[/red]")
                raise typer.Exit(1)
            schema, _, rel = table_name.partition(".")
            try:
                p = create_row_policy(
                    conn, schema_name=schema, table_name=rel, filter_sql=filter_sql, name=name,
                    applies_to_roles=split(roles), applies_to_users=split(users),
                    exempted_roles=split(exempt) if exempt is not None else None,
                    created_by="cli",
                )
            except ValueError as e:
                console.print(f"[red]{e}[/red]")
                raise typer.Exit(1)
            log_from_command_line(conn, "row_policy_create", f"{schema}.{rel}", f"filter={p['filter_sql'][:200]}")
            console.print(f"[green]Row policy created[/green] {p['id']}")
            missing = missing_target(conn, schema, rel)
            if missing:
                console.print(f"[yellow]Warning:[/yellow] {missing}")
        elif action == "remove":
            if not policy_id:
                console.print("[red]remove needs --id[/red]")
                raise typer.Exit(1)
            matches = [p for p in load_row_policies(conn) if p["id"].startswith(policy_id)]
            if len(matches) != 1 or not delete_row_policy(conn, matches[0]["id"]):
                console.print(f"[red]No single row policy matches {policy_id}[/red]")
                raise typer.Exit(1)
            gone = matches[0]
            log_from_command_line(conn, "row_policy_delete", f"{gone['schema_name']}.{gone['table_name']}", f"was filter={gone['filter_sql'][:200]}")
            console.print("[green]Row policy removed[/green]")
        else:
            console.print(f"[red]Unknown action {action}: use list, add or remove[/red]")
            raise typer.Exit(1)
    finally:
        conn.close()
