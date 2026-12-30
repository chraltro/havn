"""``havn access``: masks and row rules as a file."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Optional

import typer
from rich.markup import escape

from havn.cli.base import app, console
from havn.cli.governance import open_governed
from havn.cli.through_server import through_server

access_app = typer.Typer(name="access", help="Keep masks and row rules in a file, for Git and review.", no_args_is_help=True)
app.add_typer(access_app)

_File = Annotated[Optional[Path], typer.Argument(help="The file (default: access.yml in the project)")]
_Env = Annotated[Optional[str], typer.Option("--env", "-e", help="Environment to use")]
_Project = Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory")]


@access_app.command("export")
@through_server()
def access_export(file: _File = None, env: _Env = None, project_dir: _Project = None) -> None:
    """Write every mask and row rule of the warehouse to a file.

    The file has names of tables, columns, roles and people, and no values.
    """
    from havn.engine import access_file

    conn, project_dir, _config = open_governed(project_dir, env)
    try:
        text = access_file.text_of(conn)
        both = access_file.held(conn)
    finally:
        conn.close()
    path = file or access_file.default_path(project_dir)
    path.write_text(text, encoding="utf-8")
    console.print(f"[green]Wrote[/green] {escape(str(path))}: {len(both['masks'])} masks and {len(both['rows'])} row rules")


@access_app.command("apply")
@through_server()
def access_apply(
    file: _File = None,
    remove: Annotated[bool, typer.Option("--remove", help="Also remove what the warehouse has and the file has not")] = False,
    dry_run: Annotated[bool, typer.Option("--dry-run", help="Say what would change, and change nothing")] = False,
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Do not ask")] = False,
    env: _Env = None,
    project_dir: _Project = None,
) -> None:
    """Make the masks and row rules of the warehouse the same as the file says.

    Says what it will change and asks first. What the warehouse has and the
    file has not is named and left alone, unless --remove is given.
    """
    from havn.engine import access_file
    from havn.engine.audit import log_from_command_line
    from havn.engine.masking import missing_target

    conn, project_dir, _config = open_governed(project_dir, env)
    try:
        path = file or access_file.default_path(project_dir)
        try:
            found = access_file.changes(conn, access_file.read(path.read_text(encoding="utf-8")))
        except (OSError, UnicodeDecodeError) as e:
            console.print(f"[red]{escape(str(path))} could not be read:[/red] {escape(str(e))}")
            raise typer.Exit(1)
        except access_file.AccessFileError as e:
            console.print(f"[red]{escape(str(path))}:[/red] {escape(str(e))}")
            raise typer.Exit(1)
        for _kind, now, want in found["changed"]:
            console.print(f"[yellow]change[/yellow]  {escape(access_file.said(_kind, now))}\n     to  {escape(access_file.said(_kind, want))}")
        for kind, _now, want in found["new"]:
            console.print(f"[green]add[/green]     {escape(access_file.said(kind, want))}")
            missing = missing_target(conn, want["schema_name"], want["table_name"], want.get("column_name"))
            if missing:
                console.print(f"        [yellow]{escape(missing)}[/yellow]")
        for kind, now, _want in found["extra"]:
            console.print(("[red]remove[/red]  " if remove else "[dim]not in the file, left as it is:[/dim] ") + escape(access_file.said(kind, now)))
        if not (found["new"] or found["changed"] or (remove and found["extra"])):
            console.print("Nothing to change: the warehouse says what the file says.")
            return
        if dry_run:
            return
        if not yes and not typer.confirm("Make these changes?"):
            raise typer.Exit(1)
        try:
            access_file.apply(conn, found, remove=remove, by="cli")
        except ValueError as e:
            console.print(f"[red]Nothing is changed.[/red] {escape(str(e))}")
            raise typer.Exit(1)
        for what, action in (("new", "create"), ("changed", "update"), ("extra", "delete")):
            for kind, now, want in found[what] if what != "extra" or remove else []:
                p = want or now
                log_from_command_line(conn, f"{'masking' if kind == 'mask' else 'row'}_policy_{action}",
                                      ".".join(p[k] for k in ("schema_name", "table_name", "column_name") if p.get(k)),
                                      f"from {path.name}: {access_file.said(kind, p)}"[:500])
        console.print("[green]Done.[/green]")
    finally:
        conn.close()
