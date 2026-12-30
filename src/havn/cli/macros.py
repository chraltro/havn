"""Macros command: list registered Python and SQL macros."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Optional

import typer
from rich.markup import escape
from rich.table import Table

from havn.cli.base import app, console, resolve_project


@app.command()
def macros(
    name: Annotated[
        Optional[str],
        typer.Argument(help="Show one macro with its full description"),
    ] = None,
    project_dir: Annotated[
        Optional[Path],
        typer.Option("--project", "-p", help="Project directory (default: current dir)"),
    ] = None,
) -> None:
    """List all registered Python and SQL macros.

    The table shows the first line of each description; `havn macros NAME`
    prints the whole of one.
    """
    from havn.engine.macros import list_macros

    project_dir = resolve_project(project_dir)
    items = list_macros(project_dir)

    if name is not None:
        _show_macro(name, items)
        return

    if not items:
        console.print("[yellow]No macros found. Create a macros/ directory with Python or SQL files.[/yellow]")
        return

    table = Table(title="Registered Macros")
    table.add_column("Name", style="bold", no_wrap=True)
    table.add_column("Kind", style="cyan", no_wrap=True)
    table.add_column("Origin", no_wrap=True)
    table.add_column("Parameters")
    table.add_column("Returns", no_wrap=True)
    table.add_column("Description")

    _KIND_LABELS = {"scalar": "Scalar", "table": "Table", "sql": "SQL"}
    _KIND_STYLES = {"scalar": "green", "table": "magenta", "sql": "cyan"}

    stdlib_count = 0
    package_count = 0
    user_count = 0
    for m in items:
        params_str = ", ".join(
            f"{p['name']}: {p['type']}" for p in m.get("params", [])
        ) if m.get("params") else ""
        kind = m.get("kind", "")
        label = _KIND_LABELS.get(kind, kind)
        style = _KIND_STYLES.get(kind, "")
        kind_cell = f"[{style}]{label}[/{style}]" if style else label
        is_stdlib = bool(m.get("is_stdlib"))
        pkg = m.get("package", "") or ""
        if is_stdlib:
            origin = "[blue]stdlib[/blue]"
            stdlib_count += 1
        elif pkg:
            origin = f"[magenta]{pkg}[/magenta]"
            package_count += 1
        else:
            origin = "user"
            user_count += 1
        table.add_row(
            m["name"],
            kind_cell,
            origin,
            params_str,
            m.get("return_type", ""),
            _first_line(m.get("docstring", "")),
        )

    console.print(table)
    summary = f"{len(items)} macro(s)"
    if stdlib_count or user_count or package_count:
        summary += f" \u2014 {stdlib_count} stdlib, {package_count} package, {user_count} user"
    console.print(f"[dim]{summary}[/dim]")


def _first_line(docstring: str) -> str:
    lines = (docstring or "").strip().splitlines()
    return lines[0].strip() if lines else ""


def _show_macro(name: str, items: list[dict]) -> None:
    import inspect

    match = next((m for m in items if m["name"] == name), None)
    if match is None:
        console.print(f"[red]Macro '{escape(name)}' not found.[/red]")
        console.print(f"[dim]Available: {', '.join(m['name'] for m in items)}[/dim]")
        raise typer.Exit(1)
    params = ", ".join(f"{p['name']}: {p['type']}" for p in match.get("params") or [])
    returns = f" -> {match['return_type']}" if match.get("return_type") else ""
    console.print(f"[bold]{escape(match['name'])}[/bold]({escape(params)}){escape(returns)}")
    console.print(f"[dim]{escape(match.get('source_file') or '')}[/dim]")
    doc = inspect.cleandoc(match.get("docstring") or "")
    if doc:
        console.print()
        console.print(escape(doc), highlight=False)
