"""CLI commands for pull requests."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

import typer
from rich.table import Table
from rich.text import Text

from havn.cli import app, console, load_config, resolve_project, warehouse_exists
from havn.cli.through_server import through_server
from havn.clock import took
from havn.console import plain

pr_app = typer.Typer(
    name="pr",
    help="Pull requests: build, review and merge a branch, as on the Ship page",
    no_args_is_help=False,
)
app.add_typer(pr_app)


def _me(project_dir: Path) -> str:
    """The name on what is done here without one given: the one Git signs commits with."""
    from havn.engine.git import run_git

    return run_git(project_dir, "config", "user.name").stdout.strip() or "local"


@pr_app.callback(invoke_without_command=True)
def list_command(
    ctx: typer.Context,
    status: Optional[str] = typer.Option(None, "--status", "-s", help="Filter by status (open/merged/closed)"),
    project_dir: Optional[Path] = typer.Option(None, "--project", "-p"),
) -> None:
    """List pull requests."""
    if ctx.invoked_subcommand is not None:
        return
    from havn.together.pr import list_prs

    if status is not None and status not in ("open", "merged", "closed"):
        console.print(f"[red]Unknown status '{status}'. Use open, merged or closed.[/red]")
        raise typer.Exit(1)
    project_dir = resolve_project(project_dir)
    prs = list_prs(project_dir, status=status)
    if not prs:
        console.print("[dim]No pull requests found.[/dim]")
        return

    table = Table(title="Pull Requests")
    table.add_column("ID", style="bold")
    table.add_column("Title")
    table.add_column("Status")
    table.add_column("Author")
    table.add_column("Branch")
    table.add_column("Approvers")
    table.add_column("Created")
    for pr in prs:
        status_color = {
            "open": "green",
            "merged": "magenta",
            "closed": "dim",
        }.get(pr.status, "white")
        from havn.together.pr import independent_approvers, pr_head_sha, stale_approvers

        head = pr_head_sha(project_dir, pr)
        current, stale = independent_approvers(project_dir, pr, head), stale_approvers(project_dir, pr, head)
        approvers = ", ".join(current) if current else "-"
        if stale:
            approvers += f" [dim](stale: {', '.join(stale)})[/dim]"
        if pr.change_requesters:
            approvers = f"[red]CHANGES[/red] ({', '.join(pr.change_requesters)})"
        table.add_row(
            pr.id,
            pr.title,
            f"[{status_color}]{pr.status}[/{status_color}]",
            pr.author,
            f"{pr.head_ref} -> {pr.base_ref}",
            approvers,
            pr.created_at[:10] if pr.created_at else "-",
        )
    console.print(table)


@pr_app.command()
def create(
    branch: str = typer.Option(..., "--branch", "-b", help="Head branch (the pull request's source)"),
    title: str = typer.Option(..., "--title", "-t", help="Title"),
    description: str = typer.Option("", "--description", "-d", help="Description"),
    base: Optional[str] = typer.Option(None, "--base", help="Base branch to merge into (default: main, or master)"),
    author: Optional[str] = typer.Option(None, "--author", "-a", help="Author (default: your name in Git)"),
    no_approval: bool = typer.Option(False, "--no-approval", help="Skip approval requirement"),
    project_dir: Optional[Path] = typer.Option(None, "--project", "-p"),
) -> None:
    """Create a new pull request."""
    from havn.engine.git import default_branch
    from havn.together.pr import create_pr

    project_dir = resolve_project(project_dir)
    try:
        pr = create_pr(
            project_dir,
            title=title,
            description=description,
            base_ref=base or default_branch(project_dir),
            head_ref=branch,
            author=author or _me(project_dir),
            require_approval=not no_approval,
        )
    except ValueError as e:
        console.print(f"[red]{e}[/red]")
        raise typer.Exit(1)

    console.print(f"[green]Created {pr.id}[/green]: {pr.title}")
    console.print(f"  {pr.head_ref} -> {pr.base_ref}")
    console.print(f"  File: .havn/prs/{pr.id}.json (commit and push to share)")


@pr_app.command()
@through_server()
def show(
    pr_id: str = typer.Argument(..., help="ID of the pull request"),
    project_dir: Optional[Path] = typer.Option(None, "--project", "-p"),
) -> None:
    """Show details of a pull request."""
    from havn.engine.database import ensure_meta_table, open_warehouse
    from havn.together.pr import get_latest_build, get_pr

    project_dir = resolve_project(project_dir)
    config = load_config(project_dir)
    pr = get_pr(project_dir, pr_id)
    if pr is None:
        console.print(f"[red]There is no pull request {pr_id}[/red]")
        raise typer.Exit(1)

    console.print(f"\n[bold]{pr.id}[/bold] — {pr.title}")
    console.print(f"Status: {pr.status}")
    console.print(f"Author: {pr.author}")
    console.print(f"Branch: {pr.head_ref} -> {pr.base_ref}")
    if pr.description:
        console.print(f"\n{pr.description}")
    from havn.together.pr import independent_approvers, pr_head_sha, stale_approval_message, stale_approvers

    head = pr_head_sha(project_dir, pr)
    current, stale = independent_approvers(project_dir, pr, head), stale_approvers(project_dir, pr, head)
    if current:
        console.print(f"\n[green]Approved by:[/green] {', '.join(current)}")
    if stale:
        console.print(f"[yellow]Not counted:[/yellow] {stale_approval_message(pr, stale)}")
    if pr.change_requesters:
        console.print(f"[red]Changes requested by:[/red] {', '.join(pr.change_requesters)}")

    # Latest build
    if warehouse_exists(config, project_dir):
        conn = open_warehouse(config, project_dir)
        try:
            ensure_meta_table(conn)
            build = get_latest_build(conn, pr.id)
        finally:
            conn.close()
        if build:
            console.print(f"\n[bold]Latest build:[/bold] {build['status']} ({took(build.get('duration_ms', 0))})")
            if build.get("data_diff"):
                mods = [k for k, v in build["data_diff"].items() if v.get("status") == "modified"]
                adds = [k for k, v in build["data_diff"].items() if v.get("status") == "added"]
                removes = [k for k, v in build["data_diff"].items() if v.get("status") == "removed"]
                if adds:
                    console.print(f"  [green]+ new:[/green] {', '.join(adds)}")
                if removes:
                    console.print(f"  [red]- removed:[/red] {', '.join(removes)}")
                if mods:
                    console.print(f"  [yellow]~ modified:[/yellow] {', '.join(mods)}")
            if build.get("error"):
                console.print(f"  [red]error:[/red] {build['error']}")

    if pr.comments:
        console.print("\n[bold]Comments:[/bold]")
        for c in pr.comments:
            prefix = "[cyan][AI][/cyan]" if c.comment_type == "ai_review" else "[dim][review][/dim]"
            console.print(f"  {prefix} [bold]{c.author}[/bold] ({c.created_at[:19]}): {c.body}")


@pr_app.command()
def comment(
    pr_id: str = typer.Argument(...),
    body: str = typer.Argument(..., help="Comment body"),
    author: Optional[str] = typer.Option(None, "--author", "-a", help="Default: your name in Git"),
    project_dir: Optional[Path] = typer.Option(None, "--project", "-p"),
) -> None:
    """Add a comment to a pull request."""
    from havn.together.pr import add_comment

    project_dir = resolve_project(project_dir)
    try:
        c = add_comment(project_dir, pr_id, author or _me(project_dir), body)
    except ValueError as e:
        console.print(f"[red]{e}[/red]")
        raise typer.Exit(1)
    console.print(f"[green]Comment added[/green]: {c.id}")


@pr_app.command()
def approve(
    pr_id: str = typer.Argument(...),
    reviewer: Optional[str] = typer.Option(None, "--reviewer", "-r", help="Default: your name in Git"),
    project_dir: Optional[Path] = typer.Option(None, "--project", "-p"),
) -> None:
    """Approve a pull request."""
    from havn.together.pr import approve_pr

    project_dir = resolve_project(project_dir)
    try:
        pr = approve_pr(project_dir, pr_id, reviewer or _me(project_dir))
    except ValueError as e:
        console.print(f"[red]{e}[/red]")
        raise typer.Exit(1)
    console.print(f"[green]Approved[/green] {pr.id} (approvers: {', '.join(pr.approvers)})")


@pr_app.command("request-changes")
def request_changes_command(
    pr_id: str = typer.Argument(...),
    reviewer: Optional[str] = typer.Option(None, "--reviewer", "-r", help="Default: your name in Git"),
    reason: str = typer.Option("", "--reason"),
    project_dir: Optional[Path] = typer.Option(None, "--project", "-p"),
) -> None:
    """Request changes on a pull request."""
    from havn.together.pr import request_changes

    project_dir = resolve_project(project_dir)
    try:
        pr = request_changes(project_dir, pr_id, reviewer or _me(project_dir), reason=reason)
    except ValueError as e:
        console.print(f"[red]{e}[/red]")
        raise typer.Exit(1)
    console.print(f"[yellow]Changes requested[/yellow] on {pr.id}")


@pr_app.command()
@through_server(writes=True)
def build(
    pr_id: str = typer.Argument(...),
    project_dir: Optional[Path] = typer.Option(None, "--project", "-p"),
) -> None:
    """Build a pull request branch in an isolated worktree and diff against main."""
    from havn.engine.database import ensure_meta_table, open_warehouse
    from havn.together.pr import build_pr

    project_dir = resolve_project(project_dir)
    config = load_config(project_dir)
    conn = open_warehouse(config, project_dir)
    ensure_meta_table(conn)
    try:
        console.print(f"[bold]Building pull request {pr_id}...[/bold]")
        record = build_pr(project_dir, pr_id, conn)
    except (RuntimeError, ValueError) as e:
        console.print(f"[red]{e}[/red]")
        raise typer.Exit(1)
    finally:
        conn.close()

    status_color = "green" if record["status"] == "success" else "red"
    console.print(
        f"[{status_color}]{record['status']}[/{status_color}] — {took(record.get('duration_ms', 0))}"
    )
    if record.get("error"):
        console.print(f"[red]Error: {record['error']}[/red]")
        raise typer.Exit(1)
    diff = record.get("data_diff") or {}
    if diff:
        console.print("\n[bold]Data diff:[/bold]")
        for fqn, d in diff.items():
            status = d.get("status", "")
            if status == "unchanged":
                continue
            delta = (d.get("pr_rows", 0) or 0) - (d.get("main_rows", 0) or 0)
            sign = "+" if delta >= 0 else ""
            console.print(
                f"  {status:<10} {fqn}: {d.get('main_rows', 0)} -> {d.get('pr_rows', 0)} "
                f"({sign}{delta})" + "".join(
                    f", {d[key]} {word}" for key, word in (("added_rows", "added"), ("removed_rows", "removed"), ("modified_rows", "changed"))
                    if d.get(key) and status == "modified")
                + (f" in {', '.join(c['column'] for c in d['changed_columns'][:4])}" if d.get("changed_columns") else "")
            )


@pr_app.command()
@through_server()
def review(
    pr_id: str = typer.Argument(...),
    ai: bool = typer.Option(False, "--ai", help="Print the AI review prompt to stdout"),
    project_dir: Optional[Path] = typer.Option(None, "--project", "-p"),
) -> None:
    """Print an AI-ready review prompt for a pull request.

    Pipe the output to your own agent: ``havn pr review <id> --ai | claude``
    """
    from havn.engine.database import ensure_meta_table, open_warehouse
    from havn.together.pr import build_review_prompt, get_latest_build, get_pr

    project_dir = resolve_project(project_dir)
    config = load_config(project_dir)
    pr = get_pr(project_dir, pr_id)
    if pr is None:
        console.print(f"[red]There is no pull request {pr_id}[/red]")
        raise typer.Exit(1)
    build = None
    if warehouse_exists(config, project_dir):
        conn = open_warehouse(config, project_dir)
        try:
            ensure_meta_table(conn)
            build = get_latest_build(conn, pr_id)
        finally:
            conn.close()

    prompt = build_review_prompt(project_dir, pr, build=build)
    if ai:
        # Plain stdout for piping to an agent
        plain(prompt)
    else:
        console.print(prompt)


@pr_app.command()
@through_server(writes=True)
def merge(
    pr_id: str = typer.Argument(...),
    user: Optional[str] = typer.Option(None, "--user", "-u", help="Default: your name in Git"),
    project_dir: Optional[Path] = typer.Option(None, "--project", "-p"),
) -> None:
    """Merge a pull request into its base branch."""
    from havn.engine.database import ensure_meta_table, open_warehouse
    from havn.together.pr import merge_pr

    project_dir = resolve_project(project_dir)
    config = load_config(project_dir)
    conn = open_warehouse(config, project_dir)
    ensure_meta_table(conn)
    try:
        result = merge_pr(project_dir, pr_id, user or _me(project_dir), conn, author=user)
    finally:
        conn.close()
    if not result["success"]:
        console.print(f"[red]Cannot merge: {result['error']}[/red]")
        raise typer.Exit(1)
    console.print(f"[green]Merged {pr_id}[/green]")
    console.print(f"  Commit: {result.get('merge_commit', '?')[:8]}")
    console.print(f"  {result.get('head_ref')} -> {result.get('base_ref')}")


@pr_app.command()
def undo(
    pr_id: str = typer.Argument(...),
    user: Optional[str] = typer.Option(None, "--user", "-u", help="Default: your name in Git"),
    project_dir: Optional[Path] = typer.Option(None, "--project", "-p"),
) -> None:
    """Take a merged pull request out of its base branch again, with a commit that reverts it."""
    from havn.together.pr import undo_merge

    project_dir = resolve_project(project_dir)
    result = undo_merge(project_dir, pr_id, user or _me(project_dir), author=user)
    if not result["success"]:
        console.print("[red]Cannot undo:[/red]", Text(result["error"]))
        raise typer.Exit(1)
    console.print(f"[green]Undone {pr_id}[/green]")
    console.print(f"  Commit: {result['commit'][:8]} on {result['base_ref']}. The tables change at the next deploy or build.")


@pr_app.command()
def close(
    pr_id: str = typer.Argument(...),
    user: Optional[str] = typer.Option(None, "--user", "-u", help="Default: your name in Git"),
    project_dir: Optional[Path] = typer.Option(None, "--project", "-p"),
) -> None:
    """Close a pull request without merging."""
    from havn.together.pr import close_pr

    project_dir = resolve_project(project_dir)
    try:
        pr = close_pr(project_dir, pr_id, user or _me(project_dir))
    except ValueError as e:
        console.print(f"[red]{e}[/red]")
        raise typer.Exit(1)
    console.print(f"[yellow]Closed[/yellow] {pr.id}")


@pr_app.command()
def diff(
    pr_id: str = typer.Argument(...),
    lines: bool = typer.Option(False, "--lines", "-l", help="Show the changed lines too"),
    project_dir: Optional[Path] = typer.Option(None, "--project", "-p"),
) -> None:
    """Show the files a pull request changes, and with --lines what changes in them."""
    from havn.together.pr import get_pr, pr_changed_files, pr_changed_lines

    project_dir = resolve_project(project_dir)
    pr = get_pr(project_dir, pr_id)
    if pr is None:
        console.print(f"[red]There is no pull request {pr_id}[/red]")
        raise typer.Exit(1)
    files = pr_changed_files(project_dir, pr)
    if not files:
        console.print("[dim]No files changed[/dim]")
        return
    console.print(f"[bold]Files changed ({len(files)}):[/bold]")
    for f in files:
        console.print(f"  {f}")
    if not lines:
        return
    for change in pr_changed_lines(project_dir, pr):
        console.print()
        console.print(Text(change["path"], style="bold"))
        if change["binary"]:
            console.print("[dim]Not a text file[/dim]")
        for row in change["patch"].splitlines():
            style = {"+": "green", "-": "red", "@": "cyan"}.get(row[:1], "")
            console.print(Text(row, style=style), soft_wrap=True)
        if change["cut"]:
            console.print("[dim]The rest is too long to show here[/dim]")
