"""Diff command: compare model SQL output against materialized tables."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Optional

import typer
from rich.markup import escape
from rich.table import Table

from havn.cli.base import app, console, pick_models, resolve_project, warehouse_exists
from havn.cli.through_server import through_server
from havn.console import count, lean_table, plain


@app.command()
@through_server()
def diff(
    targets: Annotated[Optional[list[str]], typer.Argument(help="Models to compare, with the same selectors as havn transform, for example gold.orders+ (default: all)")] = None,
    target: Annotated[Optional[str], typer.Option("--target", "-t", help="Diff all models in a schema")] = None,
    format: Annotated[str, typer.Option("--format", "-f", help="Output format: table or json")] = "table",
    rows: Annotated[bool, typer.Option("--rows", help="Include sample rows in output")] = False,
    full: Annotated[bool, typer.Option("--full", help="Show all changed rows, not just samples")] = False,
    every: Annotated[bool, typer.Option("--all", "-a", help="List the models that would not change as well")] = False,
    against: Annotated[Optional[str], typer.Option("--against", help="Only diff models changed vs a git branch/ref")] = None,
    snapshot: Annotated[Optional[str], typer.Option("--snapshot", help="Compare current state against a snapshot")] = None,
    exit_nonzero_on_change: Annotated[bool, typer.Option("--exit-nonzero-on-change", help="Exit with code 2 if any model has added/removed/modified rows or schema changes (for CI)")] = False,
    project_dir: Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory (default: current dir)")] = None,
) -> None:
    """Show what would change if transforms are run now. Compares model SQL output against materialized tables.

    Only the models that would change are listed. A model you name is always listed.
    """
    import json as json_mod

    from havn.config import load_project
    from havn.engine.database import ensure_meta_table, open_warehouse
    from havn.engine.diff import diff_models

    if format not in ("table", "json"):
        console.print(f"[red]Unknown format '{format}'. Use table or json.[/red]")
        raise typer.Exit(1)
    project_dir = resolve_project(project_dir)
    config = load_project(project_dir)
    transform_dir = project_dir / "transform"
    if not warehouse_exists(config, project_dir):
        console.print("[yellow]No warehouse database found. Run a pipeline first.[/yellow]")
        raise typer.Exit(1)

    # Snapshot comparison mode
    if snapshot:
        from havn.engine.snapshot import diff_against_snapshot
        conn = open_warehouse(config, project_dir)
        try:
            snap_results = diff_against_snapshot(conn, project_dir, snapshot)
            if snap_results is None:
                console.print(f"[red]Snapshot '{snapshot}' not found.[/red]")
                raise typer.Exit(1)
            if format == "json":
                plain(json_mod.dumps(snap_results, indent=2, default=str))
            else:
                _print_snapshot_diff(snap_results)
        finally:
            conn.close()
        return

    # Git-aware diff: only diff models whose SQL files changed
    filter_targets = None
    if against:
        from havn.engine.git import diff_files_between, is_git_repo, run_git
        from havn.engine.transform import discover_models as _discover
        if not is_git_repo(project_dir):
            console.print("[red]Not a git repository. Cannot use --against.[/red]")
            raise typer.Exit(1)
        if run_git(project_dir, "rev-parse", "--verify", "--quiet", f"{against}^{{commit}}").returncode != 0:
            console.print(f"[red]There is no branch, tag or commit '{against}'.[/red]")
            raise typer.Exit(1)
        changed_files = diff_files_between(project_dir, against, "HEAD")
        # Map changed .sql files to model targets
        models = _discover(transform_dir)
        model_by_path = {m.path.relative_to(project_dir).as_posix(): m.full_name for m in models}
        filter_targets = []
        for f in changed_files:
            if f in model_by_path:
                filter_targets.append(model_by_path[f])
        if not filter_targets:
            if format == "json":
                plain("[]")
            else:
                console.print(f"[green]No model SQL files changed vs {against}. Nothing to diff.[/green]")
            return

    conn = open_warehouse(config, project_dir)
    try:
        ensure_meta_table(conn)
        diff_targets = targets or filter_targets
        below: set[str] = set()
        if filter_targets and not targets:
            from havn.engine.selectors import select_models
            from havn.engine.transform import discover_all_models

            reach = select_models([f"{m}+" for m in filter_targets], discover_all_models(project_dir, config), conn=conn).selected
            below = set(reach) - set(filter_targets)
            diff_targets = [*filter_targets, *sorted(below)]
        if targets:
            from havn.engine.transform import discover_all_models

            diff_targets = [m.full_name for m in pick_models(targets, discover_all_models(project_dir, config), config,
                                                             project_dir, conn)]
            if not diff_targets:
                if format == "json":
                    plain("[]")
                else:
                    console.print("Nothing selected; nothing to compare.")
                return
        results = diff_models(
            conn,
            transform_dir,
            targets=diff_targets,
            target_schema=target,
            project_config=config,
            full=full,
        )
        results = [r for r in results if r.model not in below or _has_changes([r])]

        if not results:
            if format == "json":
                plain("[]")
            else:
                console.print("[yellow]No models found to diff.[/yellow]")
            return

        if format == "json":
            json_out = [_diff_result_to_dict(r) for r in results]
            plain(json_mod.dumps(json_out, indent=2, default=str))
        else:
            named = set(diff_targets) if targets and len(diff_targets) == len(targets) else set()
            shown = [r for r in results if every or r.model in named or _has_changes([r])]
            _print_diff_summary(shown, unchanged=len(results) - len(shown))
            # Detailed output for a single model; an error is only in the
            # summary as a marker, so its message is always printed here.
            detailed = (targets and len(results) == 1) or (rows or full)
            for r in shown:
                if detailed or r.error:
                    _print_diff_detail(r, show_rows=rows or full)

        if exit_nonzero_on_change and _has_changes(results):
            # Exit code 2 (distinct from 1 for engine errors) so CI can
            # tell "diff has content" apart from "diff failed".
            raise typer.Exit(2)
        if any(r.error for r in results):
            raise typer.Exit(1)
    finally:
        conn.close()


def _has_changes(results) -> bool:
    """Return True if any DiffResult shows row or schema changes."""
    for r in results:
        if r.error:
            # Treat errors as changes — CI should investigate either way.
            return True
        if r.is_new or r.old_inputs:
            return True
        if (r.added or 0) + (r.removed or 0) + (r.modified or 0) > 0:
            return True
        if r.schema_changes:
            return True
    return False


def _diff_result_to_dict(r) -> dict:
    """Convert a DiffResult to a JSON-serializable dict."""
    return {
        "model": r.model,
        "added": r.added,
        "removed": r.removed,
        "modified": r.modified,
        "total_before": r.total_before,
        "total_after": r.total_after,
        "is_new": r.is_new,
        "error": r.error,
        "because": r.because,
        "old_inputs": r.old_inputs,
        "schema_changes": [
            {"column": sc.column, "change_type": sc.change_type,
             "old_type": sc.old_type, "new_type": sc.new_type}
            for sc in r.schema_changes
        ],
        "sample_added": r.sample_added,
        "sample_removed": r.sample_removed,
        "sample_modified": r.sample_modified,
        "sample_before": r.sample_before,
        "primary_key": r.primary_key,
        "changed_columns": r.changed_columns,
        "key_problem": r.key_problem,
    }


def _print_diff_summary(results, unchanged: int = 0) -> None:
    """Print a summary table of diff results, and how many models are left out of it because nothing changes in them."""
    from havn.engine.diff_words import say_changed

    if not results:
        console.print(f"[green]Nothing would change in {count(unchanged, 'model')}.[/green]")
        return
    columns = [
        ("Model", {"style": "bold", "overflow": "fold"}), ("Before", {"justify": "right"}), ("After", {"justify": "right"}),
        ("Added", {"justify": "right", "style": "green"}), ("Removed", {"justify": "right", "style": "red"}),
        ("Modified", {"justify": "right", "style": "yellow"}), ("Schema", {}),
    ]
    rows: list[list[str]] = []

    for r in results:
        if r.error:
            rows.append([r.model, "", "", "", "", "", "[red]ERROR[/red]"])
            continue

        before = "NEW" if r.is_new else f"{r.total_before:,}"
        after = f"{r.total_after:,}"
        added = f"+{r.added:,}" if r.added else ""
        removed = f"{r.removed:,}" if r.removed else ""
        modified = f"{r.modified:,}" if r.modified else ""

        schema_label = ""
        if r.schema_changes:
            adds = sum(1 for sc in r.schema_changes if sc.change_type == "added")
            removes = sum(1 for sc in r.schema_changes if sc.change_type == "removed")
            changes = sum(1 for sc in r.schema_changes if sc.change_type == "type_changed")
            parts = []
            if adds:
                parts.append(f"+{adds} col")
            if removes:
                parts.append(f"-{removes} col")
            if changes:
                parts.append(f"~{changes} col")
            schema_label = "[blue]" + ", ".join(parts) + "[/blue]"

        name = f"{r.model}\n[dim]reads {', '.join(r.because)}[/dim]" if r.because else r.model
        rows.append([name, before, after, added, removed, modified, schema_label])

    console.print(lean_table(columns, rows, title="Diff Summary"))
    for r in results:
        if r.changed_columns:
            console.print(f"[bold]{r.model}[/bold] changed in {escape(say_changed(r.changed_columns))}")
        if r.key_problem and (r.added or r.removed):
            console.print(f"[yellow]{r.model}: {escape(r.key_problem)}, so a changed row counts as one removed and one added.[/yellow]")
    if not _has_changes(results):
        console.print("[green]Nothing would change.[/green]")
    stale = [r.model for r in results if r.old_inputs]
    if stale:
        console.print(f"[yellow]{', '.join(stale)} read a changed model from Python, and were compared with its rows as they are now.[/yellow]")
    if unchanged:
        console.print(f"[dim]{count(unchanged, 'other model')} would not change. --all lists them.[/dim]")


def _print_diff_detail(r, show_rows: bool = False) -> None:
    """Print detailed diff output for a single model."""
    from havn.engine.diff_words import before_and_after

    if r.error:
        console.print(f"\n[red]Error diffing {escape(r.model)}: {escape(r.error)}[/red]")
        return

    if r.schema_changes:
        console.print(f"\n[bold]Schema changes for {r.model}:[/bold]")
        for sc in r.schema_changes:
            if sc.change_type == "added":
                console.print(f"  [green]+[/green] {sc.column} ({sc.new_type})")
            elif sc.change_type == "removed":
                console.print(f"  [red]-[/red] {sc.column} ({sc.old_type})")
            elif sc.change_type == "type_changed":
                console.print(f"  [yellow]~[/yellow] {sc.column}: {sc.old_type} -> {sc.new_type}")

    if show_rows:
        if r.sample_added:
            console.print(f"\n[green]Added rows ({r.added}):[/green]")
            _print_sample_table(r.sample_added)
        if r.sample_removed:
            console.print(f"\n[red]Removed rows ({r.removed}):[/red]")
            _print_sample_table(r.sample_removed)
        if r.sample_modified:
            console.print(f"\n[yellow]Modified rows ({r.modified}):[/yellow]")
            _print_sample_table(before_and_after(r.sample_modified, r.sample_before))


def _print_sample_table(rows: list[dict]) -> None:
    """Print a list of dicts as a Rich table."""
    if not rows:
        return
    table = Table()
    for col in rows[0]:
        table.add_column(col)
    for row in rows:
        table.add_row(*[str(v) for v in row.values()])
    console.print(table)


def _print_snapshot_diff(snap_results: dict) -> None:
    """Print snapshot comparison results."""
    console.print(f"[bold]Snapshot: {snap_results['snapshot_name']}[/bold]")
    console.print(f"Created: {snap_results['created_at']}")
    console.print()

    # File changes
    file_changes = snap_results.get("file_changes", {})
    if file_changes.get("added") or file_changes.get("removed") or file_changes.get("modified"):
        console.print("[bold]File changes:[/bold]")
        for f in file_changes.get("added", []):
            console.print(f"  [green]+[/green] {f}")
        for f in file_changes.get("removed", []):
            console.print(f"  [red]-[/red] {f}")
        for f in file_changes.get("modified", []):
            console.print(f"  [yellow]~[/yellow] {f}")
        console.print()

    # Table changes
    table_changes = snap_results.get("table_changes", [])
    if table_changes:
        table = Table(title="Table Changes")
        table.add_column("Table", style="bold", overflow="fold")
        table.add_column("Status")
        table.add_column("Before Rows", justify="right")
        table.add_column("After Rows", justify="right")
        for tc in table_changes:
            table.add_row(
                tc["table"],
                tc["status"],
                str(tc.get("snapshot_rows", "")),
                str(tc.get("current_rows", "")),
            )
        console.print(table)
    else:
        console.print("[green]No table changes detected.[/green]")
