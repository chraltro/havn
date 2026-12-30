"""``havn users``: the accounts people sign in with."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Optional

import typer
from rich.markup import escape
from rich.table import Table

from havn.cli import app, console, resolve_project
from havn.cli.through_server import through_server
from havn.clock import said
from havn.console import plain

users_app = typer.Typer(name="users", help="Manage platform users.")
app.add_typer(users_app)


@users_app.command("list")
@through_server()
def users_list(
    project_dir: Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory (default: current dir)")] = None,
    json_output: Annotated[bool, typer.Option("--json", help="Print the users as JSON, for a script to read")] = False,
) -> None:
    """List all users."""
    from havn.config import load_project
    from havn.engine.database import open_warehouse
    from havn.together.auth import list_users

    project_dir = resolve_project(project_dir)
    config = load_project(project_dir)
    conn = open_warehouse(config, project_dir)
    try:
        users = list_users(conn)
        if json_output:
            import json

            plain(json.dumps(users, ensure_ascii=False))
            return
        if not users:
            console.print("[yellow]No users. Create one with: havn users create <username> <password>[/yellow]")
            return

        table = Table(title="Users")
        table.add_column("Username", style="bold")
        table.add_column("Role")
        table.add_column("Display Name")
        table.add_column("Last Login")
        for u in users:
            role_style = {"admin": "red", "editor": "yellow", "viewer": "green"}.get(u["role"], "")
            table.add_row(
                u["username"],
                f"[{role_style}]{u['role']}[/{role_style}]",
                u["display_name"] or "",
                said(u["last_login"]) or "never",
            )
        console.print(table)
    finally:
        conn.close()


@users_app.command("create")
def users_create(
    username: Annotated[str, typer.Argument(help="Username")],
    password: Annotated[Optional[str], typer.Argument(help="Password (at least 8 characters); other users of the machine can see it here, so prefer --password-stdin")] = None,
    role: Annotated[str, typer.Option("--role", "-r", help="Role: admin, editor, viewer")] = "viewer",
    password_stdin: Annotated[bool, typer.Option("--password-stdin", help="Read the password from standard input")] = False,
    attribute: Annotated[Optional[list[str]], typer.Option("--attribute", "-a", help="Attribute as key=value, for example simple_only=true (repeatable)")] = None,
    no_python: Annotated[bool, typer.Option("--no-python", help="For an editor: SQL only, so that masks hold for them everywhere")] = False,
    project_dir: Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory (default: current dir)")] = None,
) -> None:
    """Create a new user."""
    from havn.config import load_project
    from havn.engine.audit import log_from_command_line
    from havn.engine.database import open_warehouse
    from havn.together.auth import MIN_PASSWORD_LENGTH, create_user, normalize_attributes, set_user_attributes

    attributes: dict[str, str] = {}
    for given in attribute or []:
        key, eq, value = given.partition("=")
        key = key.strip().lower()
        if not eq or key in attributes:
            why = "is given twice" if eq else "must be key=value"
            console.print(f"[red]--attribute {escape(given)} {why}.[/red]")
            raise typer.Exit(1)
        attributes[key] = value.strip()
    if no_python:
        attributes["no_python"] = "true"
    try:
        attributes = normalize_attributes(attributes)
    except ValueError as e:
        console.print(f"[red]{escape(str(e))}[/red]")
        raise typer.Exit(1)
    if password_stdin == (password is not None):
        console.print("[red]Give the password either as an argument or with --password-stdin.[/red]")
        raise typer.Exit(1)
    if password_stdin:
        import sys

        password = sys.stdin.read().rstrip("\r\n")
    if len(password) < MIN_PASSWORD_LENGTH:
        console.print(f"[red]Password must be at least {MIN_PASSWORD_LENGTH} characters.[/red]")
        raise typer.Exit(1)
    project_dir = resolve_project(project_dir)
    config = load_project(project_dir)
    conn = open_warehouse(config, project_dir)
    try:
        # One transaction: an account meant to be limited by an attribute
        # must not exist without it.
        conn.begin()
        user = create_user(conn, username, password, role)
        if attributes:
            set_user_attributes(conn, username, attributes)
        log_from_command_line(conn, "user_create", username, " ".join([f"role={role}", *(f"{k}={v}" for k, v in attributes.items())]))
        conn.commit()
        console.print(f"[green]User '{user['username']}' created with role '{user['role']}'[/green]")
        from havn.engine.no_python import is_no_python

        if role == "editor" and not is_no_python({"role": role, "attributes": attributes}):
            console.print("[yellow]This role can read everything, masked or not, since it can run Python.[/yellow] "
                          "[dim]--no-python takes that away.[/dim]")
    except ValueError as e:
        console.print(f"[red]{e}[/red]")
        raise typer.Exit(1)
    finally:
        conn.close()


@users_app.command("delete")
def users_delete(
    username: Annotated[str, typer.Argument(help="Username to delete")],
    project_dir: Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory (default: current dir)")] = None,
) -> None:
    """Delete a user."""
    from havn.config import load_project
    from havn.engine.audit import log_from_command_line
    from havn.engine.database import open_warehouse
    from havn.together.auth import LastAdminError, delete_user

    project_dir = resolve_project(project_dir)
    config = load_project(project_dir)
    conn = open_warehouse(config, project_dir)
    try:
        if delete_user(conn, username):
            from havn.engine.query_store import remove_person

            log_from_command_line(conn, "user_delete", username)

            remove_person(project_dir, username)
            console.print(f"[green]User '{username}' deleted.[/green]")
        else:
            console.print(f"[red]User '{username}' not found.[/red]")
            raise typer.Exit(1)
    except LastAdminError as e:
        console.print(f"[red]{e}[/red]")
        raise typer.Exit(1) from e
    finally:
        conn.close()
