"""Admin commands: snapshot, ci, secrets."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Optional

import typer
from rich.table import Table

from havn.cli.base import app, console, resolve_project, warehouse_exists
from havn.cli.through_server import through_server
from havn.clock import said

# --- snapshot ---


snapshot_app = typer.Typer(name="snapshot", help="Manage named snapshots of project + data state.")
app.add_typer(snapshot_app)


@snapshot_app.command("create")
@through_server(writes=True)
def snapshot_create(
    name: Annotated[Optional[str], typer.Argument(help="Snapshot name (auto-generated if omitted)")] = None,
    project_dir: Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory (default: current dir)")] = None,
) -> None:
    """Create a named snapshot of the current project and data state."""
    from havn.config import load_project
    from havn.engine.database import ensure_meta_table, open_warehouse
    from havn.engine.snapshot import create_snapshot

    project_dir = resolve_project(project_dir)
    config = load_project(project_dir)

    conn = open_warehouse(config, project_dir)
    try:
        ensure_meta_table(conn)
        result = create_snapshot(conn, project_dir, name)
        console.print(f"[green]Snapshot '{result['name']}' created.[/green]")
        console.print(f"  Tables: {result['table_count']}, Files: {result['file_count']}")
    finally:
        conn.close()


@snapshot_app.command("list")
@through_server()
def snapshot_list(
    project_dir: Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory (default: current dir)")] = None,
) -> None:
    """List all snapshots."""
    from havn.config import load_project
    from havn.engine.database import ensure_meta_table, open_warehouse
    from havn.engine.snapshot import list_snapshots

    project_dir = resolve_project(project_dir)
    config = load_project(project_dir)
    if not warehouse_exists(config, project_dir):
        console.print("[yellow]No warehouse database found.[/yellow]")
        return

    conn = open_warehouse(config, project_dir)
    try:
        ensure_meta_table(conn)
        snapshots = list_snapshots(conn)
        if not snapshots:
            console.print("[yellow]No snapshots. Create one with: havn snapshot create[/yellow]")
            return

        table = Table(title="Snapshots")
        table.add_column("Name", style="bold")
        table.add_column("Created")
        table.add_column("Tables", justify="right")
        table.add_column("Files", justify="right")
        for s in snapshots:
            sigs = s.get("table_signatures", {})
            manifest = s.get("file_manifest", {})
            table.add_row(
                s["name"],
                said(s["created_at"]),
                str(len(sigs) if isinstance(sigs, dict) else 0),
                str(len(manifest) if isinstance(manifest, dict) else 0),
            )
        console.print(table)
    finally:
        conn.close()


@snapshot_app.command("delete")
@through_server(writes=True)
def snapshot_delete(
    name: Annotated[str, typer.Argument(help="Snapshot name to delete")],
    project_dir: Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory (default: current dir)")] = None,
) -> None:
    """Delete a snapshot."""
    from havn.config import load_project
    from havn.engine.database import ensure_meta_table, open_warehouse
    from havn.engine.snapshot import delete_snapshot

    project_dir = resolve_project(project_dir)
    config = load_project(project_dir)
    if not warehouse_exists(config, project_dir):
        console.print("[red]No warehouse database found.[/red]")
        raise typer.Exit(1)

    conn = open_warehouse(config, project_dir)
    try:
        ensure_meta_table(conn)
        if delete_snapshot(conn, name):
            console.print(f"[green]Snapshot '{name}' deleted.[/green]")
        else:
            console.print(f"[red]Snapshot '{name}' not found.[/red]")
            raise typer.Exit(1)
    finally:
        conn.close()


# --- ci ---


ci_app = typer.Typer(name="ci", help="GitHub Actions CI integration.")
app.add_typer(ci_app)


@ci_app.command("generate")
def ci_generate(
    project_dir: Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory (default: current dir)")] = None,
) -> None:
    """Generate GitHub Actions workflows that put a data diff on every pull request."""
    from havn.engine.ci import generate_workflow

    project_dir = resolve_project(project_dir)
    result = generate_workflow(project_dir)
    console.print(f"[green]Generated {result['path']}[/green] [dim](pull requests: build what changed, post the data diff)[/dim]")
    console.print(f"[green]Generated {result['base_path']}[/green] [dim](pushes to {result['main']}: build and upload the base warehouse)[/dim]")
    console.print()
    console.print("[bold]Next steps:[/bold]")
    console.print(f"  1. Check how {result['base_path']} builds the base: [bold]{result['build']}[/bold]")
    console.print("  2. Commit and push to your repository; the base workflow runs on the first push")
    console.print("  3. Open a pull request to see the row-level data diff as a PR comment")


@ci_app.command("comment")
def ci_comment(
    markdown: Annotated[str, typer.Option("--markdown", "-m", help="Markdown file to post (from havn branch diff --markdown)")] = "havn-data-diff.md",
    repo: Annotated[Optional[str], typer.Option("--repo", help="GitHub repo (owner/repo)")] = None,
    pr: Annotated[Optional[int], typer.Option("--pr", help="Pull request number")] = None,
) -> None:
    """Post a markdown data diff to a pull request, updating havn's earlier comment."""
    from havn.engine.ci import post_markdown_comment

    result = post_markdown_comment(markdown, repo, pr)
    if result.get("error"):
        console.print(f"[red]{result['error']}[/red]")
        raise typer.Exit(1)
    verb = "Updated" if result.get("updated") else "Posted"
    console.print(f"[green]{verb} the data diff on PR #{result.get('pr')}[/green]")


@ci_app.command("diff-comment")
def ci_diff_comment(
    json_path: Annotated[str, typer.Option("--json", help="Path to diff-results.json")] = "diff-results.json",
    repo: Annotated[Optional[str], typer.Option("--repo", help="GitHub repo (owner/repo)")] = None,
    pr: Annotated[Optional[int], typer.Option("--pr", help="Pull request number")] = None,
) -> None:
    """Post a formatted diff comment to a GitHub pull request."""
    from havn.engine.ci import post_diff_comment

    result = post_diff_comment(json_path, repo, pr)
    if result.get("error"):
        console.print(f"[red]{result['error']}[/red]")
        raise typer.Exit(1)
    console.print(f"[green]Posted diff comment to PR #{result.get('pr')}[/green]")


# --- secrets ---

secrets_app = typer.Typer(name="secrets", help="Manage .env secrets.")
app.add_typer(secrets_app)


@secrets_app.command("list")
def secrets_list(
    project_dir: Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory (default: current dir)")] = None,
) -> None:
    """List all secrets (keys only, values masked)."""
    from havn.engine.secrets import list_secrets

    project_dir = resolve_project(project_dir)
    secrets = list_secrets(project_dir)

    if not secrets:
        console.print("[yellow]No secrets found. Add them to .env[/yellow]")
        return

    table = Table(title="Secrets")
    table.add_column("Key", style="bold")
    table.add_column("Value (masked)")
    table.add_column("Set?")
    for s in secrets:
        table.add_row(s["key"], s["masked_value"], "[green]Yes[/green]" if s["is_set"] else "[red]No[/red]")
    console.print(table)


@secrets_app.command("set")
def secrets_set(
    key: Annotated[str, typer.Argument(help="Secret key")],
    value: Annotated[str, typer.Argument(help="Secret value")],
    project_dir: Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory (default: current dir)")] = None,
) -> None:
    """Set or update a secret in .env."""
    from havn.engine.secrets import set_secret

    project_dir = resolve_project(project_dir)
    try:
        set_secret(project_dir, key, value)
    except ValueError as e:
        console.print(f"[red]{e}[/red]")
        raise typer.Exit(1) from e
    console.print(f"[green]Secret '{key}' set.[/green]")


@secrets_app.command("delete")
def secrets_delete(
    key: Annotated[str, typer.Argument(help="Secret key")],
    project_dir: Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory (default: current dir)")] = None,
) -> None:
    """Delete a secret from .env."""
    from havn.engine.secrets import delete_secret

    project_dir = resolve_project(project_dir)
    if delete_secret(project_dir, key):
        console.print(f"[green]Secret '{key}' deleted.[/green]")
    else:
        console.print(f"[red]Secret '{key}' not found.[/red]")
        raise typer.Exit(1)
