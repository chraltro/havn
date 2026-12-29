"""Pipeline commands: run, ingest, export, seed, transform, stream, lint, watch, schedule."""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Optional

import typer
from rich.markup import escape
from rich.table import Table

from havn.cli import _load_config, _resolve_project, _say_where_it_builds, _warehouse_exists, app, console
from havn.cli.through_server import in_server, through_server
from havn.clock import said, took
from havn.console import plain

if TYPE_CHECKING:
    from havn.engine.selectors import SelectionResult

logger = logging.getLogger("havn.cli")


@app.command()
@through_server(writes=True)
def run(
    script: Annotated[str, typer.Argument(help="Script path (e.g. ingest/customers.py)")],
    env: Annotated[Optional[str], typer.Option("--env", "-e", help="Environment to use")] = None,
    project_dir: Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory (default: current dir)")] = None,
    force: Annotated[bool, typer.Option("--force", "-f", help="Re-run even if `# @havn: schedule=once` and a prior success exists")] = False,
) -> None:
    """Run a single ingest or export script (.py or .dpnb notebook)."""
    from havn.engine.database import open_warehouse
    from havn.engine.runner import run_script

    project_dir = _resolve_project(project_dir)
    config = _load_config(project_dir, env)
    script_path = project_dir / script

    if not script_path.exists():
        console.print(f"[red]Script not found: {script_path}[/red]")
        raise typer.Exit(1)

    if script_path.is_dir():
        console.print(f"[red]Expected a script file, got a directory: {script_path}[/red]")
        console.print("Hint: use [bold]havn jobs run[/bold] to run a job, or specify a file like [bold]havn run ingest/script.py[/bold]")
        raise typer.Exit(1)

    if script_path.suffix not in (".py", ".dpnb"):
        console.print(
            f"[red]Cannot run {escape(script)}: havn run takes a .py script or a .dpnb notebook.[/red]"
        )
        if script_path.suffix == ".sql":
            from havn.engine.transform import discover_all_models

            model = next(
                (m for m in discover_all_models(project_dir, config)
                 if m.path.resolve() == script_path.resolve()),
                None,
            )
            console.print(
                f"Build a SQL model with [bold]havn transform {model.full_name if model else '<model>'}[/bold]."
            )
        raise typer.Exit(1)

    # Determine script type from immediate parent directory
    parent_name = script_path.parent.name
    if parent_name == "ingest":
        script_type = "ingest"
    elif parent_name == "export":
        script_type = "export"
    else:
        script_type = "script"
    _say_where_it_builds(config)
    console.print(f"[bold]Running {script_type}:[/bold]")

    conn = open_warehouse(config, project_dir)
    try:
        result = run_script(conn, script_path, script_type, force=force)
        if result["status"] == "error":
            raise typer.Exit(1)
    finally:
        conn.close()


def _require_scripts(scripts_dir: Path, kind: str, targets: list[str] | None) -> None:
    """Exit 1, listing what exists, when a named script is not in ``scripts_dir``.

    ``run_scripts_in_dir`` filters silently, so a mistyped name would
    otherwise run nothing and report success.
    """
    if not targets or targets == ["all"]:
        return
    available = sorted(
        p.stem
        for p in [*scripts_dir.glob("*.py"), *scripts_dir.glob("*.dpnb")]
        if not p.name.startswith("_")
    )
    missing = [t for t in targets if t.removesuffix(".py").removesuffix(".dpnb") not in available]
    if not missing:
        return
    console.print(f"[red]No {kind} script named {escape(', '.join(repr(t) for t in missing))}.[/red]")
    if available:
        console.print(f"[dim]Available: {escape(', '.join(available))}[/dim]")
    raise typer.Exit(1)


@app.command()
@through_server(writes=True)
def ingest(
    targets: Annotated[Optional[list[str]], typer.Argument(help="Specific scripts to run (without extension), or omit for all")] = None,
    env: Annotated[Optional[str], typer.Option("--env", "-e", help="Environment to use")] = None,
    project_dir: Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory (default: current dir)")] = None,
    force: Annotated[bool, typer.Option("--force", "-f", help="Re-run scripts marked `# @havn: schedule=once`")] = False,
) -> None:
    """Run all ingest scripts (or specific ones) from ingest/ directory."""
    from havn.engine.database import open_warehouse
    from havn.engine.runner import run_scripts_in_dir

    project_dir = _resolve_project(project_dir)
    config = _load_config(project_dir, env)
    ingest_dir = project_dir / "ingest"

    if not ingest_dir.exists():
        console.print("[yellow]No ingest/ directory found.[/yellow]")
        raise typer.Exit(1)

    _require_scripts(ingest_dir, "ingest", targets)
    _say_where_it_builds(config)
    console.print("[bold]Ingest:[/bold]")
    conn = open_warehouse(config, project_dir)
    try:
        results = run_scripts_in_dir(conn, ingest_dir, "ingest", targets, force=force)
        errors = sum(1 for r in results if r["status"] == "error")
        ok = len(results) - errors
        console.print(f"\n  {ok} succeeded, {errors} failed")
        if errors:
            raise typer.Exit(1)
    finally:
        conn.close()


@app.command()
@through_server(writes=True)
def export(
    targets: Annotated[Optional[list[str]], typer.Argument(help="Specific scripts to run (without extension), or omit for all")] = None,
    env: Annotated[Optional[str], typer.Option("--env", "-e", help="Environment to use")] = None,
    project_dir: Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory (default: current dir)")] = None,
    force: Annotated[bool, typer.Option("--force", "-f", help="Re-run scripts marked `# @havn: schedule=once`")] = False,
) -> None:
    """Run all export scripts (or specific ones) from export/ directory."""
    from havn.engine.database import open_warehouse
    from havn.engine.runner import run_scripts_in_dir

    project_dir = _resolve_project(project_dir)
    config = _load_config(project_dir, env)
    export_dir = project_dir / "export"

    if not export_dir.exists():
        console.print("[yellow]No export/ directory found.[/yellow]")
        raise typer.Exit(1)

    _require_scripts(export_dir, "export", targets)
    _say_where_it_builds(config)
    console.print("[bold]Export:[/bold]")
    conn = open_warehouse(config, project_dir)
    try:
        results = run_scripts_in_dir(conn, export_dir, "export", targets, force=force)
        errors = sum(1 for r in results if r["status"] == "error")
        ok = len(results) - errors
        console.print(f"\n  {ok} succeeded, {errors} failed")
        if errors:
            raise typer.Exit(1)
    finally:
        conn.close()


@app.command()
@through_server(writes=True)
def seed(
    force: Annotated[bool, typer.Option("--force", "-f", help="Force reload all seeds")] = False,
    schema: Annotated[str, typer.Option("--schema", "-s", help="Target schema for seeds")] = "seeds",
    env: Annotated[Optional[str], typer.Option("--env", "-e", help="Environment to use")] = None,
    project_dir: Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory (default: current dir)")] = None,
) -> None:
    """Load CSV files from seeds/ directory into DuckDB tables.

    Seeds are change-detected: only modified CSVs are reloaded.
    Use --force to reload everything.
    """
    from havn.engine.database import open_warehouse
    from havn.engine.seeds import run_seeds

    project_dir = _resolve_project(project_dir)
    config = _load_config(project_dir, env)
    seeds_dir = project_dir / "seeds"

    if not seeds_dir.exists():
        console.print("[yellow]No seeds/ directory found.[/yellow]")
        console.print("Create a seeds/ directory with CSV files to load as seed data.")
        return

    env_label = f" [dim](env={config.active_environment})[/dim]" if config.active_environment else ""
    _say_where_it_builds(config)
    console.print(f"[bold]Loading seeds{env_label}:[/bold]")

    conn = open_warehouse(config, project_dir)
    try:
        results = run_seeds(conn, seeds_dir, schema=schema, force=force)
        if results:
            built = sum(1 for s in results.values() if s == "built")
            skipped = sum(1 for s in results.values() if s == "skipped")
            errors = sum(1 for s in results.values() if s == "error")
            console.print(f"\n  {built} loaded, {skipped} skipped, {errors} errors")
            if errors:
                raise typer.Exit(1)
    finally:
        conn.close()


def _print_suggestions(selection: SelectionResult, models) -> None:
    """Name the models closest to each plain selector that matched nothing.

    Only a model name can be a typo: wildcards, ``tag:`` style methods and
    comma intersections are left alone, and so is a selector with no close
    match, so a large project does not get a list of every model.
    """
    import difflib

    from havn.engine.selectors import strip_graph_operators

    # A selector may be typed without its schema, so tails are candidates too.
    candidates: dict[str, str] = {}
    for m in models:
        candidates[m.full_name] = m.full_name
        candidates.setdefault(m.full_name.split(".")[-1], m.full_name)

    for selector, matched in selection.matched.items():
        if matched:
            continue
        name = strip_graph_operators(selector)[2].lower()
        if not name or any(c in name for c in "*?[:,"):
            continue
        close = difflib.get_close_matches(name, list(candidates), n=3, cutoff=0.7)
        full_names = list(dict.fromkeys(candidates[c] for c in close))
        if full_names:
            console.print(f"[dim]Did you mean: {', '.join(full_names)}?[/dim]")


def _report_selection(selection: SelectionResult, *, verbose: bool, models=()) -> None:
    """Print what a set of selectors resolved to.

    Always loud about a selector that matched nothing, since a typo in a
    selector otherwise looks exactly like a project where everything is
    already up to date. Quiet about the rest unless ``-v`` asked.
    """
    for warning in selection.warnings:
        console.print(f"[yellow]warning: {warning}[/yellow]")
    _print_suggestions(selection, models)

    if not verbose:
        return
    for selector, names in selection.matched.items():
        rendered = ", ".join(names) if names else "(nothing)"
        console.print(f"  [dim]{selector} -> {rendered}[/dim]")
    console.print(f"  [dim]{len(selection.selected)} model(s) selected[/dim]")


def _nothing_changed(selection: SelectionResult, selectors: list[str]) -> bool:
    """True when the selection is empty only because nothing has changed.

    That is every selector being ``state:modified`` (with graph operators):
    an empty answer is then the normal one for CI rather than a typo. Their
    "matched no models" warnings are dropped so they do not contradict it.
    """
    from havn.engine.selectors import is_state_only

    if selection.selected or not selectors or not all(is_state_only(s) for s in selectors):
        return False
    expected = {f"Selector '{s}' matched no models." for s in selectors}
    selection.warnings = [w for w in selection.warnings if w not in expected]
    return True


@app.command(name="ls")
@through_server()
def ls(
    targets: Annotated[Optional[list[str]], typer.Argument(help="Graph selectors (default: every model)")] = None,
    select: Annotated[Optional[list[str]], typer.Option("--select", "-s", help="Graph selector, repeatable")] = None,
    exclude: Annotated[Optional[list[str]], typer.Option("--exclude", "-x", help="Graph selector whose matches are removed")] = None,
    names_only: Annotated[bool, typer.Option("--names", "-n", help="Print bare model names, one per line, for piping")] = False,
    env: Annotated[Optional[str], typer.Option("--env", "-e", help="Environment to use (e.g. dev, prod)")] = None,
    project_dir: Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory (default: current dir)")] = None,
) -> None:
    """List the models a selector resolves to, without building anything.

    A dry run for the selector grammar that `havn transform` takes, so an
    `@`, a `state:modified+` or a wildcard can be checked before it drives a
    build. Prints schema, materialization and tags for each match.
    """
    from havn.engine.database import open_warehouse
    from havn.engine.selectors import select_models
    from havn.engine.transform import discover_all_models

    project_dir = _resolve_project(project_dir)
    config = _load_config(project_dir, env)

    selectors = list(targets or []) + list(select or [])
    exclusions = list(exclude or [])

    models = discover_all_models(project_dir, config)
    by_name = {m.full_name: m for m in models}

    # Only `state:` selectors need the warehouse; opening it otherwise would
    # make `havn ls` fail in a project that has never been built.
    conn = None
    if any("state:" in s for s in selectors + exclusions):
        if _warehouse_exists(config, project_dir):
            conn = open_warehouse(config, project_dir)
        else:
            # Nothing has ever been built, so every model is modified. That is
            # what `havn transform state:modified` answers on the same project,
            # because it opens (and thereby creates) the warehouse and finds no
            # model_state. `ls` must not create a file as a side effect of
            # listing, so it reads an empty in-memory database instead, which
            # gives the same answer. Passing conn=None would select nothing and
            # exit 1, contradicting the line printed right here.
            import duckdb

            conn = duckdb.connect()
            console.print(
                "[yellow]No warehouse yet; state: selectors match every model.[/yellow]"
            )

    try:
        selection = select_models(
            selectors or ["all"],
            models,
            conn=conn,
            project_dir=project_dir,
            exclude=exclusions or None,
        )
    finally:
        if conn is not None:
            conn.close()

    unchanged = _nothing_changed(selection, selectors)
    for warning in selection.warnings:
        console.print(f"[yellow]warning: {warning}[/yellow]")
    _print_suggestions(selection, models)

    if not selection.selected:
        if unchanged:
            if not names_only:
                console.print("[dim]Nothing has changed.[/dim]")
            return
        console.print("[dim]No models selected.[/dim]")
        raise typer.Exit(1)

    if names_only:
        for name in selection.selected:
            plain(name)
        return

    # The package column only earns its width when a package is installed.
    has_packages = any(getattr(by_name[n], "package", None) for n in selection.selected)
    # Likewise the language column, once a Python model is in the selection.
    has_python = any(getattr(by_name[n], "is_python", False) for n in selection.selected)
    table = Table(title=f"{len(selection.selected)} model(s)")
    table.add_column("model", style="bold")
    table.add_column("schema")
    table.add_column("materialized")
    if has_python:
        table.add_column("language")
    if has_packages:
        table.add_column("package")
    table.add_column("tags")
    for name in selection.selected:
        model = by_name[name]
        row = [name, model.schema, model.materialized]
        if has_python:
            row.append(model.language)
        if has_packages:
            row.append(getattr(model, "package", None) or "[dim]-[/dim]")
        row.append(", ".join(getattr(model, "tags", []) or []) or "[dim]-[/dim]")
        table.add_row(*row)
    if console.measure(table, options=console.options.update(width=10_000)).maximum <= console.width:
        console.print(table)
        return
    # Too narrow for the table: a line each, so that a name can still be copied whole.
    widest = max(len(n) for n in selection.selected)
    console.print(f"{len(selection.selected)} model(s)")
    for name in selection.selected:
        model = by_name[name]
        console.print("  ".join([f"[bold]{name}[/bold]".ljust(widest + 13), model.materialized, *(getattr(model, "tags", []) or [])]),
                      soft_wrap=True)


@app.command()
@through_server(writes=True)
def transform(
    targets: Annotated[Optional[list[str]], typer.Argument(help="Graph selectors picking what to build (default: everything)")] = None,
    select: Annotated[Optional[list[str]], typer.Option("--select", "-s", help="Graph selector, repeatable; same grammar as the positional argument")] = None,
    exclude: Annotated[Optional[list[str]], typer.Option("--exclude", "-x", help="Graph selector whose matches are removed from the selection")] = None,
    force: Annotated[bool, typer.Option("--force", "-f", help="Force rebuild all models")] = False,
    sequential: Annotated[bool, typer.Option("--sequential", help="Disable parallel execution; run models one at a time")] = False,
    workers: Annotated[int, typer.Option("--workers", "-w", min=1, help="Max parallel workers")] = 4,
    env: Annotated[Optional[str], typer.Option("--env", "-e", help="Environment to use (e.g. dev, prod)")] = None,
    skip_check: Annotated[bool, typer.Option("--skip-check", hidden=True, help="No effect; kept for scripts that pass it")] = False,
    event_time_start: Annotated[Optional[str], typer.Option("--event-time-start", help="Backfill microbatch models from this event time (UTC), e.g. 2024-01-01")] = None,
    event_time_end: Annotated[Optional[str], typer.Option("--event-time-end", help="Backfill microbatch models up to this event time (UTC), exclusive")] = None,
    defer: Annotated[Optional[bool], typer.Option("--defer/--no-defer", help="Read models this warehouse has not built from the environment's defer target (default: on when one is configured)")] = None,
    defer_snapshot: Annotated[bool, typer.Option("--defer-snapshot", help="Defer to a consistent copy of the target, for when it is locked by a running job")] = False,
    unit_tests: Annotated[Optional[bool], typer.Option("--unit-tests/--no-unit-tests", help="Run the models' unit tests first, and hold back a model whose test fails (default: quality.unit_tests_before_build)")] = None,
    shared: Annotated[bool, typer.Option("--shared", help="On a branch beside a server with sign-in: build into the tables everybody reads")] = False,
    verbose: Annotated[bool, typer.Option("--verbose", "-v", help="Print the resolved selection and which selector matched what")] = False,
    project_dir: Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory (default: current dir)")] = None,
) -> None:
    """Parse SQL models, resolve DAG, execute in dependency order.

    Targets are dbt-style graph selectors:

      havn transform                        every model
      havn transform gold.orders            exactly that model
      havn transform +gold.orders           it and everything it depends on
      havn transform gold.orders+           it and everything downstream
      havn transform 1+gold.orders          one hop of upstream only
      havn transform @silver.customers      it, its downstream, and their upstream
      havn transform 'gold.fct_*'           fnmatch wildcards
      havn transform tag:daily              models tagged daily
      havn transform path:transform/gold/   models under a path
      havn transform config.materialized:incremental
      havn transform state:modified+        what changed, plus downstream
      havn transform 'tag:daily,gold.*'     comma intersects
      havn transform -s tag:daily -x gold.experimental

    Microbatch models normally resume from their own recorded window state.
    To backfill an explicit range instead:

      havn transform gold.events --event-time-start 2024-01-01 --event-time-end 2024-03-01

    When the active environment declares `defer: <other env>`, models this
    warehouse has not built are read from that environment's warehouse and
    everything still writes here. Its file must not be open for writing
    anywhere else; if it is, --defer-snapshot reads a consistent copy instead.

    Supports incremental models, data quality assertions, auto-profiling,
    and parallel execution of independent models.
    """
    from havn.engine.database import open_warehouse
    from havn.engine.transform import BatchRange, parse_event_time, run_transform

    batch_range = None
    if event_time_start or event_time_end:
        try:
            batch_range = BatchRange(
                start=parse_event_time(event_time_start, "--event-time-start")
                if event_time_start else None,
                end=parse_event_time(event_time_end, "--event-time-end")
                if event_time_end else None,
            )
        except ValueError as e:
            console.print(f"[red]{e}[/red]")
            raise typer.Exit(1) from e
        if batch_range.start and batch_range.end and batch_range.start >= batch_range.end:
            console.print(
                "[red]--event-time-start must be before --event-time-end.[/red]"
            )
            raise typer.Exit(1)

    if skip_check:
        console.print(
            "[yellow]--skip-check has no effect: havn transform runs no check before the build. "
            "Use havn check to check first.[/yellow]"
        )

    project_dir = _resolve_project(project_dir)
    config = _load_config(project_dir, env)
    transform_dir = project_dir / "transform"

    if in_server() and not shared and not env:
        # Others read the tables of a server with sign-in, and this branch is not reviewed.
        from havn.engine.branches import on_its_own
        from havn.server.deps import _get_auth_enabled

        if _get_auth_enabled():
            config = on_its_own(config, unless_said=True)
    _say_where_it_builds(config)

    from havn.engine.defer import DeferError, resolve_defer

    try:
        defer_spec = resolve_defer(
            config, project_dir,
            enabled=defer, snapshot=defer_snapshot, verbose=verbose,
        )
    except DeferError as e:
        console.print(f"[red]{e}[/red]")
        raise typer.Exit(1) from e

    selectors = list(targets or []) + list(select or [])
    exclusions = list(exclude or [])

    # The parallel runner opens the warehouse once more for each worker, which the server must not do.
    parallel = not sequential and not in_server()
    mode = "parallel" if parallel else "sequential"

    conn = open_warehouse(config, project_dir)

    # Resolve the selection up front so the user is told what will run (and
    # which selector matched nothing) before any of the work starts.
    resolved: Optional[list[str]] = None
    if selectors or exclusions:
        from havn.engine.selectors import select_models
        from havn.engine.transform import discover_all_models

        all_models = discover_all_models(project_dir, config)
        selection = select_models(
            selectors or ["all"],
            all_models,
            conn=conn,
            project_dir=project_dir,
            exclude=exclusions or None,
        )
        unchanged = _nothing_changed(selection, selectors)
        _report_selection(selection, verbose=verbose, models=all_models)
        if not selection.selected:
            conn.close()
            if unchanged:
                console.print("Nothing has changed; nothing to build.")
                raise typer.Exit(0)
            console.print("[red]Nothing selected; nothing to build.[/red]")
            raise typer.Exit(1)
        resolved = selection.selected

    # After the selection is resolved: a run that selects nothing never starts.
    console.print(f"[bold]Transform[/bold] [dim]({mode})[/dim]:")

    # Register Python SQL macros (macros/ directory) so they're available in transforms
    macros_dir = project_dir / "macros"
    if macros_dir.is_dir():
        from havn.engine.macros import register_macros
        n_macros = register_macros(conn, project_dir)
        if n_macros:
            console.print(f"  [dim]{n_macros} macro(s) registered[/dim]")

    # Schema Sentinel: check for upstream schema changes before executing
    if config.sentinel.enabled:
        try:
            from havn.engine.sentinel import (
                SentinelConfig as _SC,
                get_source_names_from_models,
                run_sentinel_check,
            )
            source_names = get_source_names_from_models(project_dir)
            # Filter to sources that actually exist in the warehouse
            existing_sources = []
            for sn in source_names:
                parts = sn.split(".")
                if len(parts) == 2:
                    try:
                        exists = conn.execute(
                            "SELECT COUNT(*) FROM information_schema.tables "
                            "WHERE table_catalog = current_database() "
                            "AND table_schema = ? AND table_name = ?",
                            [parts[0], parts[1]],
                        ).fetchone()[0]
                        if exists:
                            existing_sources.append(sn)
                    except Exception:
                        pass

            if existing_sources:
                sc = _SC(
                    enabled=config.sentinel.enabled,
                    on_change=config.sentinel.on_change,
                    track_ordering=config.sentinel.track_ordering,
                    rename_inference=config.sentinel.rename_inference,
                    auto_fix=config.sentinel.auto_fix,
                    select_star_warning=config.sentinel.select_star_warning,
                )
                diffs = run_sentinel_check(project_dir, conn, existing_sources, config=sc)
                if diffs:
                    breaking = [d for d in diffs if d.has_breaking]
                    for diff in diffs:
                        n_changes = len(diff.changes)
                        severity_label = "[red]BREAKING[/red]" if diff.has_breaking else "[yellow]WARNING[/yellow]"
                        console.print(
                            f"  {severity_label}  Schema change in [bold]{diff.source_name}[/bold]: "
                            f"{n_changes} change(s)"
                        )
                        for ch in diff.changes:
                            sev = {"breaking": "[red]", "warning": "[yellow]", "info": "[dim]"}
                            sev_close = {"breaking": "[/red]", "warning": "[/yellow]", "info": "[/dim]"}
                            s = sev.get(ch.severity, "")
                            sc_ = sev_close.get(ch.severity, "")
                            detail = ""
                            if ch.old_value and ch.new_value:
                                detail = f" ({ch.old_value} -> {ch.new_value})"
                            elif ch.old_value:
                                detail = f" (was: {ch.old_value})"
                            elif ch.new_value:
                                detail = f" (type: {ch.new_value})"
                            console.print(f"           {s}{ch.change_type}{sc_}: {ch.column_name}{detail}")

                    if breaking and config.sentinel.on_change == "pause":
                        console.print(
                            "\n  [red]Pipeline paused due to breaking schema changes.[/red]"
                        )
                        console.print(
                            "  Run [bold]havn sentinel[/bold] for details, or set "
                            "[bold]sentinel.on_change: continue[/bold] in project.yml to skip."
                        )
                        conn.close()
                        raise typer.Exit(1)
        except typer.Exit:
            raise
        except Exception as e:
            logger.warning("Schema Sentinel check failed: %s", e)

    # Start a Pipeline Rewind run if enabled
    run_id = None
    if config.rewind.enabled:
        from havn.engine.snapshots import finish_run, run_gc, start_run
        run_id = start_run(project_dir, trigger="manual")

    try:
        results = run_transform(
            conn, transform_dir, targets=resolved, force=force,
            parallel=parallel, max_workers=workers,
            db_config=config.database,
            project_dir=project_dir, rewind_config=config.rewind, run_id=run_id,
            batch_range=batch_range,
            defer=defer_spec,
            unit_tests=unit_tests,
        )
        if not results:
            return
        built = sum(1 for s in results.values() if s == "built")
        skipped = sum(1 for s in results.values() if s == "skipped" or str(s).startswith("skipped_"))
        errors = sum(1 for s in results.values() if s == "error")
        assertions_failed = sum(1 for s in results.values() if s == "assertion_failed")
        policy_denied = sum(1 for s in results.values() if s == "policy_denied")
        source_stale = sum(1 for s in results.values() if s == "source_stale")
        inlined = sum(1 for s in results.values() if s == "inlined")
        stopped = sum(1 for s in results.values() if s == "cancelled")
        console.print()
        parts = [f"{built} built", f"{skipped} skipped", f"{errors} errors"]
        if inlined:
            parts.append(f"{inlined} inlined")
        if stopped:
            parts.append(f"{stopped} stopped")
        if assertions_failed:
            parts.append(f"{assertions_failed} assertion failures")
        if policy_denied:
            parts.append(f"{policy_denied} policy denials")
        if source_stale:
            parts.append(f"{source_stale} source-stale skips")
        console.print(f"  {', '.join(parts)}")

        # Finish the Pipeline Rewind run
        if run_id and config.rewind.enabled:
            status = "failed" if errors or policy_denied else ("partial" if assertions_failed or stopped else "success")
            models_run = list(results.keys())
            finish_run(project_dir, run_id, status, models_run)
            # Run garbage collection
            try:
                from havn.engine.snapshots import RewindConfig as _RC
                rw_cfg = _RC(
                    enabled=config.rewind.enabled,
                    retention=config.rewind.retention,
                    max_storage=config.rewind.max_storage,
                    dedup=config.rewind.dedup,
                    exclude=config.rewind.exclude,
                )
                deleted = run_gc(project_dir, rw_cfg)
                if deleted:
                    console.print(f"  [dim]rewind: {deleted} expired snapshot(s) cleaned up[/dim]")
            except Exception as gc_err:
                logger.warning("Snapshot GC failed: %s", gc_err)

        # Send alerts if configured. Through the shared helper, so a project
        # with only `channels: [log]` (no Slack or webhook URL) alerts here
        # the same way streams and jobs do, and delivery cannot fail the run.
        failed = bool(errors or assertions_failed or policy_denied)
        if failed or built > 0:
            from havn.engine.pipeline_alerts import send_pipeline_alert

            send_pipeline_alert(
                config.alerts, "transform", ok=not failed, duration_s=0, conn=conn,
                error=f"{errors} errors, {assertions_failed} assertion failures"
                      + (f", {policy_denied} policy denials" if policy_denied else ""),
                models_built=built,
            )

        if failed:
            raise typer.Exit(1)
    finally:
        conn.close()


@app.command()
@through_server(writes=True)
def stream(
    name: Annotated[str, typer.Argument(help="Stream name from project.yml")],
    force: Annotated[bool, typer.Option("--force", "-f", help="Force rebuild all models")] = False,
    env: Annotated[Optional[str], typer.Option("--env", "-e", help="Environment to use")] = None,
    project_dir: Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory (default: current dir)")] = None,
) -> None:
    """Run a full stream: ingest -> transform -> export as defined in project.yml."""
    from havn.engine.stream_runner import run_stream

    project_dir = _resolve_project(project_dir)
    config = _load_config(project_dir, env)

    if name not in config.streams:
        console.print(f"[red]Stream '{name}' not found in project.yml[/red]")
        available = ", ".join(config.streams.keys()) or "(none)"
        console.print(f"Available streams: {available}")
        raise typer.Exit(1)

    stream_config = config.streams[name]
    _say_where_it_builds(config)
    console.print(f"[bold]Stream: {name}[/bold]")
    if stream_config.description:
        console.print(f"  {stream_config.description}")
    if stream_config.retries:
        console.print(f"  [dim]retries: {stream_config.retries}, delay: {stream_config.retry_delay}s[/dim]")
    console.print()

    result = run_stream(config, project_dir, name, force=force, on_event=_print_stream_event)
    if not result.ok:
        raise typer.Exit(1)


_STEP_HEADINGS = {"ingest": "Ingest", "transform": "Transform", "export": "Export", "seed": "Seeds"}


def _print_stream_event(event: str, data: dict) -> None:
    """Render the stream runner's progress events as `havn stream` output."""
    if event == "macros":
        console.print(f"  [dim]{data['count']} macro(s) registered[/dim]")
        console.print()
    elif event == "step_start":
        heading = _STEP_HEADINGS.get(data["action"], data["action"])
        console.print(f"[bold]{heading}:[/bold]")
    elif event == "step_end":
        if data["ok"]:
            console.print()
        elif data.get("error"):
            console.print(f"[red]{data['error']}[/red]")
    elif event == "retry":
        what = f"{data['action']} {data['name']}" if data.get("name") else data["action"]
        console.print(
            f"[yellow]Retrying {what} (attempt {data['attempt']}/{data['retries']}) "
            f"after {data['delay']}s...[/yellow]"
        )
    elif event == "validation":
        colour = "red" if data.get("severity") == "error" else "yellow"
        line = f":{data['line']}" if data.get("line") is not None else ""
        console.print(f"  [{colour}]{data.get('severity')}[/{colour}]  {data.get('model')}{line}: "
                      f"{escape(str(data.get('message')))}")
    elif event == "node_end":
        # Scripts and models print their own lines as they run; seeds, and
        # anything held back by a failure above it, are reported here.
        if data.get("held"):
            console.print(f"  [yellow]skip[/yellow]  [bold]{data['name']}[/bold]: {escape(str(data['error']))}")
        elif data.get("kind") == "seed":
            label = f"[bold]{data['name']}[/bold]"
            if data["status"] == "skipped":
                console.print(f"  [dim]skip[/dim]  {label}")
            elif data["status"] == "error":
                console.print(f"  [red]fail[/red]  {label}: {escape(str(data.get('error')))}")
            else:
                console.print(f"  [green]done[/green]  {label} "
                              f"({data.get('row_count', 0):,} rows, {took(data.get('duration_ms', 0))})")
    elif event == "finished":
        if data["ok"]:
            console.print(f"[green]Stream completed successfully in {data['duration_s']}s.[/green]")
        else:
            why = f": {escape(str(data['error']))}" if data.get("error") else "."
            console.print(f"[red]Stream failed after {data['duration_s']}s{why}[/red]")
    elif event == "gc":
        console.print(f"  [dim]rewind: {data['deleted']} expired snapshot(s) cleaned up[/dim]")
    elif event == "webhook":
        if data.get("error"):
            console.print(f"[yellow]Webhook failed: {data['error']}[/yellow]")
        else:
            console.print(f"[dim]Webhook sent to {data['url']}[/dim]")


@app.command()
def lint(
    fix: Annotated[bool, typer.Option("--fix", help="Auto-fix violations")] = False,
    style: Annotated[bool, typer.Option("--style", help="Include layout/naming/capitalisation rules (off by default; correctness-only)")] = False,
    project_dir: Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory (default: current dir)")] = None,
) -> None:
    """Lint SQL files in the transform directory with SQLFluff.

    By default, only correctness rules run (ambiguity, references, unused
    CTEs, NULL-equality, etc.). Pass ``--style`` for the full SQLFluff rule
    set including layout, naming, and capitalisation. ``rules`` in a
    project-level ``.sqlfluff`` file replaces the default set, and its other
    settings apply to both.
    """
    from havn.config import load_project
    from havn.lint.linter import LintRefused
    from havn.lint.linter import lint as run_lint
    from havn.lint.linter import print_violations

    project_dir = _resolve_project(project_dir)
    config = load_project(project_dir)
    transform_dir = project_dir / "transform"

    action = "Fixing" if fix else "Linting"
    mode = "style+correctness" if style else "correctness-only"
    console.print(f"[bold]{action} SQL files ({mode})...[/bold]")

    try:
        count, violations, fixed = run_lint(
            transform_dir,
            fix=fix,
            dialect=config.lint.dialect,
            rules=config.lint.rules or None,
            style=style,
        )
    except LintRefused as e:
        console.print(f"[red]{e}[/red]")
        raise typer.Exit(1)

    print_violations(violations)

    if fix:
        if fixed > 0:
            console.print(f"[green]{fixed} fixed.[/green]")
        if count > 0:
            console.print(f"[yellow]{count} violation(s) remain (unfixable by SQLFluff).[/yellow]")
            raise typer.Exit(1)
        if fixed == 0 and count == 0:
            console.print("[green]All clean — no violations found.[/green]")
    elif count > 0:
        console.print(f"\n[red]{count} violation(s) found.[/red] Run [bold]havn lint --fix[/bold] to auto-fix.")
        raise typer.Exit(1)
    else:
        console.print("[green]All clean — no violations found.[/green]")


@app.command()
def watch(
    route: Annotated[Optional[list[str]], typer.Option("--route", help="Glob to filter watched files; only matching paths trigger a rebuild, and only that model is rebuilt. Repeatable.")] = None,
    project_dir: Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory (default: current dir)")] = None,
) -> None:
    """Watch for file changes and auto-rebuild transforms.

    By default, edits to any file under ``transform/`` rebuild the full
    DAG. ``--route 'transform/gold/route_b_*.sql'`` (repeatable) narrows
    the watcher: only matching paths trigger a rebuild, and only the
    matching model is rebuilt — useful when iterating on one model
    without paying for the full pipeline on every save.
    """
    from havn.engine.scheduler import FileWatcher

    project_dir = _resolve_project(project_dir)
    console.print("[bold]Watching for changes...[/bold] (Ctrl+C to stop)")
    console.print(f"  transform/  -> auto-rebuild SQL models")
    if route:
        for r in route:
            console.print(f"  route filter: {r}")

    watcher = FileWatcher(project_dir, route_globs=list(route) if route else None)
    watcher.start()

    try:
        watcher.join()
    except KeyboardInterrupt:
        watcher.stop()
        console.print("\n[dim]Watcher stopped.[/dim]")


@app.command()
def schedule(
    action: Annotated[Optional[str], typer.Argument(metavar="[start]", help="`start` starts a scheduler here. Without it, the list is shown and nothing is started")] = None,
    history: Annotated[bool, typer.Option("--history", help="Show what the scheduler has started (runs, skips, missed runs) instead of what is planned")] = False,
    name: Annotated[Optional[str], typer.Option("--name", "-n", help="With --history: only this stream or job")] = None,
    status: Annotated[Optional[str], typer.Option("--status", help="With --history: only this status (success, failed, skipped_overlap, missed, ...)")] = None,
    limit: Annotated[int, typer.Option("--limit", help="With --history: number of rows")] = 30,
    env: Annotated[Optional[str], typer.Option("--env", "-e", help="Environment to use (e.g. dev, prod)")] = None,
    project_dir: Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory (default: current dir)")] = None,
) -> None:
    """Show what starts by itself, or start the scheduler with `havn schedule start`.

    The list has the streams, jobs and reports with a schedule, when each
    is next, and whether a scheduler is running. `havn schedule start` runs
    them from this terminal, for a project without `havn serve --schedule`.
    Scheduled runs build the environment's warehouse, as `havn stream
    --env` does (default: the active environment, see `havn env use`).
    With --history, one row for each time something was due, with how late
    it started and how it ended.
    """
    project_dir = _resolve_project(project_dir)
    if action not in (None, "start"):
        console.print(f"[red]Unknown word '{escape(action)}'.[/red] Use `havn schedule` to look, or `havn schedule start`.")
        raise typer.Exit(2)
    if history:
        from havn.engine.schedule_history import STATUSES

        if status and status not in STATUSES:
            console.print(f"[red]Unknown status '{escape(status)}'.[/red]")
            console.print(f"[dim]Statuses: {', '.join(STATUSES)}[/dim]")
            raise typer.Exit(1)
        _print_schedule_history(project_dir=project_dir, env=env, name=name, status=status, limit=limit)
    elif action == "start":
        _start_scheduler(project_dir, env)
    elif _started_by_a_service() and not _scheduler_or_server_runs(project_dir, env):
        console.print("[yellow]`havn schedule` without `start` only shows the list. It was started by a service, so the scheduler "
                      "starts as before. Change the service to `havn schedule start`.[/yellow]")
        _start_scheduler(project_dir, env)
    else:
        _print_schedule(project_dir=project_dir, env=env)


def _starts(project_dir: Path, config) -> dict:
    """What starts by itself, from the server when it is the one running this command."""
    from havn.cli.through_server import in_server
    from havn.engine.database import open_warehouse
    from havn.engine.starts import everything_that_starts

    conn = open_warehouse(config, project_dir, read_only=True) if _warehouse_exists(config, project_dir) else None
    try:
        if in_server():
            from havn.server.routes.pipeline import all_starts

            return all_starts(conn, reports=True, always_next=True)
        return everything_that_starts(project_dir, config, conn, always_next=True)
    finally:
        if conn is not None:
            conn.close()


def _next_text(entry: dict) -> str:
    """When something is next due, on the clock of its schedule."""
    import datetime as _dt

    from havn.engine.schedule_time import ScheduleTimezoneError, load_zone

    if entry["problem"] and not entry["next_run"]:
        return "[red]never[/red]"
    if entry.get("paused"):
        return "[dim]paused[/dim]"
    if not entry["next_run"]:
        return "-"
    at = _dt.datetime.fromisoformat(entry["next_run"])
    try:
        at = at.astimezone(load_zone((entry["timezone"] or "").removeprefix("server time, ") or None))
    except ScheduleTimezoneError:
        at = at.astimezone()
    return at.strftime("%Y-%m-%d %H:%M")


@through_server()
def _started_by_a_service() -> bool:
    """True under systemd, or as a container's own command, with nobody at a terminal."""
    if any(s is not None and s.isatty() for s in (sys.stdin, sys.stdout)):
        return False
    return os.getpid() == 1 or os.getppid() == 1 or bool(os.environ.get("INVOCATION_ID"))


def _scheduler_or_server_runs(project_dir: Path, env: str | None) -> bool:
    from havn.cli.through_server import served_by

    return served_by(project_dir, env) is not None or bool(_starts(project_dir, _load_config(project_dir, env))["scheduler_runs"])


def _print_schedule(*, project_dir: Path, env: str | None) -> None:
    """`havn schedule`: what starts by itself, and nothing started."""
    from havn.engine.scheduler import collect_schedules

    config = _load_config(project_dir, env)
    _, errors, _ = collect_schedules(project_dir, config)
    found = _starts(project_dir, config)
    entries = found["starts"]
    if entries:
        zones = {e["timezone"] for e in entries if e["timezone"]}
        one_zone = zones.pop() if len(zones) == 1 else None
        table = Table(title="Starts by itself" + (f", time zone {one_zone}" if one_zone else ""))
        rules = console.room >= 100 or any(e["catchup"] or e["overlap"] not in (None, "skip") for e in entries)
        for heading in ("Name", "Kind", "When", *(() if one_zone else ("Time zone",)), "Next", *(("Overlap",) if rules else ()), "Last run"):
            table.add_column(heading, style="bold" if heading == "Name" else "")
        for e in entries:
            last = str(e["last_run"] or "")[5:16].replace("T", " ")
            table.add_row(e["name"], e["kind"], ", ".join(e["when"]), *(() if one_zone else (e["timezone"] or "-",)), _next_text(e),
                          *(((e["overlap"] or "-") + (", catchup" if e["catchup"] else ""),) if rules else ()), f"{last} {e['last_status'] or ''}".strip() or "-")
        console.print(table)
        for e in entries:
            if e["problem"]:
                console.print(f"[red]{escape(e['name'])}:[/red] {escape(e['problem'])}")
    else:
        console.print("[yellow]No scheduled streams or jobs found[/yellow]")
        console.print("Add a schedule to a stream in project.yml:")
        console.print('  schedule: "0 6 * * *"  # 6am daily')
        console.print("or to a job in orchestration/<name>.yml:")
        console.print('  schedules: ["0 6 * * *"]')
    if errors:
        console.print("[red]The scheduler cannot start:[/red]")
        for problem in errors:
            console.print(f"  [red]-[/red] {escape(problem)}")
        raise typer.Exit(1)
    if entries and found["scheduler_runs"]:
        console.print("A scheduler is running. [dim]havn schedule --history[/dim] shows what it has done.")
    elif entries:
        console.print("[yellow]No scheduler is running, so none of these start now.[/yellow] "
                      "Start one with `havn serve --schedule`, or `havn schedule start` without a server.")


def _start_scheduler(project_dir: Path, env: str | None) -> None:
    """`havn schedule start`: run what is due from this terminal until it is stopped."""
    from havn.cli.through_server import served_by
    from havn.engine import heartbeat
    from havn.engine.scheduler import SchedulerConfigError, SchedulerThread, collect_schedules, report_schedules

    config = _load_config(project_dir, env)
    if served_by(project_dir, env) is not None:
        console.print("[red]havn serve has this project open, and only one process can write to the warehouse.[/red]")
        console.print("Its own scheduler starts with `havn serve --schedule`. `havn schedule` shows whether one is running.")
        raise typer.Exit(1)
    specs, errors, warnings = collect_schedules(project_dir, config)
    for w in warnings:
        console.print(f"[yellow]Warning:[/yellow] {escape(w)}")
    if errors:
        console.print("[red]The scheduler cannot start:[/red]")
        for e in errors:
            console.print(f"  [red]-[/red] {escape(e)}")
        raise typer.Exit(1)
    if not specs and _warehouse_exists(config, project_dir):
        from havn.engine.database import open_warehouse

        conn = open_warehouse(config, project_dir, read_only=True)
        try:
            specs = report_schedules(conn, config)
        finally:
            conn.close()
    if not specs:
        _print_schedule(project_dir=project_dir, env=env)
        return

    workers = config.scheduler.max_concurrent
    env_label = f", env={config.active_environment}" if config.active_environment else ""
    console.print(
        f"[bold]Starting scheduler...[/bold] ({len(specs)} schedule{'s' if len(specs) != 1 else ''}, at most {workers} run{'s' if workers != 1 else ''} "
        f"at a time{env_label}; Ctrl+C to stop)"
    )
    # Re-read on every tick with the same environment, as `havn stream
    # --env` resolves it.
    scheduler = SchedulerThread(project_dir, config_loader=lambda: _load_config(project_dir, env))
    try:
        scheduler.start()
    except SchedulerConfigError as e:
        console.print(f"[red]{e}[/red]")
        raise typer.Exit(1)

    heartbeat.start(lambda: _load_config(project_dir, env),
                    lambda: None if scheduler.is_alive() else "the scheduler has stopped")
    try:
        scheduler.join()
    except KeyboardInterrupt:
        scheduler.stop()
        grace = int(getattr(scheduler, "shutdown_grace", 0) or 0)
        console.print(
            f"\n[dim]Stopping: no new runs start; waiting up to {grace}s for running ones "
            "(Ctrl+C again to quit now)...[/dim]"
        )
        try:
            scheduler.join()
        except KeyboardInterrupt:
            pass
        console.print("[dim]Scheduler stopped.[/dim]")


@through_server()
def _print_schedule_history(*, project_dir: Path, env: str | None, name: str | None, status: str | None,
                            limit: int) -> None:
    """`havn schedule --history`: the newest rows of _havn.schedule_history."""
    import datetime as _dt

    from havn.engine.database import open_warehouse
    from havn.engine.schedule_history import read_history
    from havn.engine.scheduler import format_in_zone

    config = _load_config(project_dir, env)
    if not _warehouse_exists(config, project_dir):
        console.print("[yellow]No warehouse database found. Nothing has been scheduled yet.[/yellow]")
        return
    conn = open_warehouse(config, project_dir, read_only=True)
    try:
        rows = read_history(conn, limit=limit, name=name, status=status)
    finally:
        conn.close()
    if not rows:
        console.print("[yellow]No schedule history recorded yet.[/yellow]")
        return

    def _instant(text):
        if not text:
            return None
        return _dt.datetime.fromisoformat(text.rstrip("Z")).replace(tzinfo=_dt.timezone.utc)

    def _dur(ms):
        if ms is None:
            return "-"
        secs = ms / 1000
        if secs < 60:
            return f"{secs:.1f}s"
        if secs < 3600:
            return f"{secs / 60:.1f}m"
        return f"{secs / 3600:.1f}h"

    colours = {"success": "green", "failed": "red", "missed": "yellow", "skipped_overlap": "yellow",
               "interrupted": "red", "cancelled": "dim", "running": "blue", "queued": "blue"}
    table = Table(title="Schedule history (newest first)")
    table.add_column("Scheduled for")
    table.add_column("Kind")
    table.add_column("Name", style="bold")
    table.add_column("Status")
    table.add_column("Late", justify="right")
    table.add_column("Duration", justify="right")
    table.add_column("Note")
    for r in rows:
        colour = colours.get(r["status"], "white")
        note = r["error"] or ""
        if r["trigger"] == "catchup":
            note = f"catch-up run. {note}".strip()
        table.add_row(
            format_in_zone(_instant(r["scheduled_for"]), r["timezone"]),
            r["kind"],
            r["name"],
            f"[{colour}]{r['status']}[/{colour}]",
            _dur(r["lateness_ms"]),
            _dur(r["duration_ms"]),
            note[:80],
        )
    console.print(table)


# --- cdc ---


@app.command()
@through_server()
def cdc(
    action: Annotated[str, typer.Argument(help="Action: status, reset")] = "status",
    connector: Annotated[Optional[str], typer.Option("--connector", "-c", help="Connector name")] = None,
    table_name: Annotated[Optional[str], typer.Option("--table", "-t", help="Table name (for reset)")] = None,
    project_dir: Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory")] = None,
) -> None:
    """View and manage CDC (Change Data Capture) state.

    Examples:
      havn cdc status                         # Show all CDC state
      havn cdc status --connector prod_users  # Show state for one connector
      havn cdc reset --connector prod_users   # Reset all watermarks for a connector
      havn cdc reset --connector prod --table users  # Reset one table
    """
    from havn.config import load_project
    from havn.engine.cdc import get_cdc_status, reset_watermark
    from havn.engine.database import open_warehouse

    project_dir = _resolve_project(project_dir)
    config = load_project(project_dir)
    if not _warehouse_exists(config, project_dir):
        console.print("[yellow]No warehouse database found. Run a pipeline first.[/yellow]")
        raise typer.Exit(1)

    conn = open_warehouse(config, project_dir)
    try:
        if action == "status":
            entries = get_cdc_status(conn, connector)
            if not entries:
                console.print("[yellow]No CDC state tracked yet.[/yellow]")
                return
            tbl = Table(title="CDC State")
            tbl.add_column("Connector", style="bold")
            tbl.add_column("Table")
            tbl.add_column("Mode")
            tbl.add_column("Watermark")
            tbl.add_column("Last Sync")
            tbl.add_column("Rows", justify="right")
            for e in entries:
                tbl.add_row(
                    e["connector"],
                    e["table"],
                    e["cdc_mode"],
                    e["watermark"] or "-",
                    said(e["last_sync_at"]) or "-",
                    str(e["rows_synced"]),
                )
            console.print(tbl)

        elif action == "reset":
            if not connector:
                console.print("[red]--connector is required for reset[/red]")
                raise typer.Exit(1)
            target = f"{connector}.{table_name}" if table_name else connector
            if not reset_watermark(conn, connector, table_name):
                console.print(f"[red]There is no CDC state for {target}[/red]")
                raise typer.Exit(1)
            console.print(f"[green]CDC state reset for {target}[/green]")

        else:
            console.print(f"[red]Unknown action: {action}[/red]")
            console.print("Available: status, reset")
            raise typer.Exit(1)
    finally:
        conn.close()
