"""CLI commands for orchestration jobs."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

import typer
from rich.markup import escape
from rich.table import Table

from havn.cli import _load_config, _resolve_project, _say_where_it_builds, _warehouse_exists, app, console
from havn.cli.through_server import through_server
from havn.clock import said, took

jobs_app = typer.Typer(
    name="jobs",
    help="Manage orchestration jobs.",
    no_args_is_help=False,
)
app.add_typer(jobs_app)


def _find_job_or_exit(project_dir: Path, name: str):
    """The job called ``name``, or one error that says why there is none.

    A file that could not be read is reported as that, not as a missing job.
    """
    from havn.engine.orchestration import discover_jobs, match_job

    problems: list = []
    jobs = discover_jobs(project_dir, problems)
    job = match_job(jobs, name)
    if job is not None:
        return job
    for file, reason in problems:
        if file.stem == name:
            console.print(
                f"[red]Job '{escape(name)}' cannot be loaded "
                f"(orchestration/{escape(file.name)}: {escape(reason)})[/red]"
            )
            raise typer.Exit(1)
    if name in _load_config(project_dir).streams:
        console.print(f"[red]'{escape(name)}' is a stream in project.yml, not a job.[/red] Run it with `havn stream {escape(name)}`.")
        raise typer.Exit(1)
    console.print(f"[red]Job '{escape(name)}' not found.[/red]")
    if jobs:
        console.print(f"[dim]Available: {', '.join(escape(j.name) for j in jobs)}[/dim]")
    raise typer.Exit(1)


@jobs_app.callback(invoke_without_command=True)
def list_jobs(
    ctx: typer.Context,
    project_dir: Optional[Path] = typer.Option(None, "--project", "-p"),
) -> None:
    """List all orchestration jobs."""
    if ctx.invoked_subcommand is not None:
        return
    list_command(project_dir)


@jobs_app.command("list")
@through_server()
def list_command(
    project_dir: Optional[Path] = typer.Option(None, "--project", "-p"),
) -> None:
    """List all orchestration jobs, and the streams of project.yml (the same as `havn jobs`)."""
    _show_jobs(project_dir)


def _show_jobs(project_dir: Path | None) -> None:
    from havn.cli.pipeline import _next_text, _starts
    from havn.engine.orchestration import discover_jobs

    project_dir = _resolve_project(project_dir)
    config = _load_config(project_dir)
    problems: list = []
    jobs = discover_jobs(project_dir, problems)
    for file, reason in problems:
        console.print(
            f"[yellow]Skipped orchestration/{escape(file.name)}: {escape(reason)}[/yellow]"
        )
    if not jobs and not config.streams:
        console.print("[dim]No orchestration jobs found. Create YAML files in orchestration/[/dim]")
        return

    found = _starts(project_dir, config)
    planned = {(e["kind"], e["name"]): e for e in found["starts"]}
    table = Table(title="Jobs and streams")
    wide = console.room >= 110
    for heading in ("Name", "Kind", "Schedule", "On", "Last run", "Next run", *(("Runs",) if wide else ())):
        table.add_column(heading, style="bold" if heading == "Name" else "")

    def add(kind: str, name: str, what: str, enabled: bool) -> None:
        entry = planned.get((kind, name))
        last = found["last_runs"].get(f"{kind}:{name}")
        status = last["status"] if last else "-"
        color = {"success": "green", "failed": "red"}.get(status, "dim")
        table.add_row(
            name, kind, ", ".join(entry["when"]) if entry else "-",
            "[green]on[/green]" if enabled else "[dim]off[/dim]", f"[{color}]{status}[/{color}]",
            f"{_next_text(entry)} {entry['timezone'] or ''}".strip() if entry and entry["next_run"] else "-",
            *((what,) if wide else ()),
        )

    for job in jobs:
        add("job", job.name, ", ".join(job.targets or [job.target]) + (" and all before" if job.resolve == "upstream" else ""),
            job.enabled)
    for name, stream in config.streams.items():
        add("stream", name, ", ".join(f"{s.action} {', '.join(s.targets)}".strip() for s in stream.steps) or "-", True)
    console.print(table)
    if not wide:
        console.print("[dim]What a job runs: `havn jobs preview NAME`.[/dim]")
    if config.streams:
        console.print("[dim]Run a job with `havn jobs run NAME`, and a stream with `havn stream NAME`.[/dim]")


@jobs_app.command()
@through_server()
def preview(
    name: str = typer.Argument(..., help="Job name or filename stem"),
    project_dir: Optional[Path] = typer.Option(None, "--project", "-p"),
) -> None:
    """Preview the resolved execution plan for a job."""
    from havn.engine.database import ensure_meta_table, open_warehouse
    from havn.engine.orchestration import preview_plan
    from havn.engine.transform.discovery import build_dag, discover_all_models

    project_dir = _resolve_project(project_dir)
    config = _load_config(project_dir)
    job = _find_job_or_exit(project_dir, name)

    models = discover_all_models(project_dir, config)
    dag = build_dag(models)
    conn = None
    if _warehouse_exists(config, project_dir):
        conn = open_warehouse(config, project_dir)
        ensure_meta_table(conn)
    try:
        plan = preview_plan(
            job.targets or [job.target], dag, project_dir, conn=conn,
            resolve=job.resolve, exclude=job.exclude or None,
        )
    finally:
        if conn:
            conn.close()

    console.print(f"\n[bold]{job.name}[/bold] \u2014 {job.target}")
    console.print(
        f"Steps: {plan['total_steps']} "
        f"({plan['ingest_count']} ingest, {plan['transform_count']} transform, {plan['export_count']} export)"
    )
    if plan["total_estimated_ms"]:
        console.print(f"Estimated: {took(plan['total_estimated_ms'])}\n")
    for s in plan["steps"]:
        icon = {
            "ingest": "[cyan]ING[/cyan]",
            "transform": "[blue]TRF[/blue]",
            "export": "[magenta]EXP[/magenta]",
        }.get(s["type"], s["type"])
        est = f" (~{took(s['estimated_duration_ms'])})" if s["estimated_duration_ms"] else ""
        console.print(f"  {s['step']:>3}. {icon}  {s['target']}{est}")
    for problem in plan["problems"]:
        console.print(f"  [red]missing[/red]  {escape(problem)}")


@jobs_app.command()
@through_server(writes=True)
def run(
    name: str = typer.Argument(..., help="Job name or filename stem"),
    force: bool = typer.Option(False, "--force", "-f", help="Rebuild every model, changed or not"),
    env: Optional[str] = typer.Option(None, "--env", "-e", help="Environment to use"),
    project_dir: Optional[Path] = typer.Option(None, "--project", "-p"),
) -> None:
    """Trigger a job manually.

    Models are built as `havn transform` builds them and their assertions
    run. Every model is rebuilt unless the job sets `full_refresh: false`,
    in which case unchanged ones are skipped (--force rebuilds them anyway).
    """
    from havn.engine.database import ensure_meta_table, open_warehouse
    from havn.engine.orchestration import (
        ensure_job_runs_table,
        execute_job,
        resolve_execution_plan,
    )
    from havn.engine.transform.discovery import build_dag, discover_all_models

    project_dir = _resolve_project(project_dir)
    config = _load_config(project_dir, env)
    job = _find_job_or_exit(project_dir, name)
    _say_where_it_builds(config)

    conn = open_warehouse(config, project_dir)
    ensure_meta_table(conn)
    ensure_job_runs_table(conn)
    try:
        models = discover_all_models(project_dir, config)
        dag = build_dag(models)
        plan = resolve_execution_plan(
            job.targets or [job.target], dag, project_dir, conn=conn,
            resolve=job.resolve, exclude=job.exclude or None,
        )
        console.print(f"[bold]Running {job.name}[/bold] \u2014 {len(plan.steps)} steps")
        result = execute_job(job, plan, conn, project_dir, trigger="manual", force=force)
        color = "green" if result.status == "success" else "red"
        counts = [f"{result.steps_completed} ran"]
        if result.steps_skipped:
            counts.append(f"{result.steps_skipped} skipped")
        if result.steps_failed:
            counts.append(f"{result.steps_failed} failed")
        console.print(
            f"[{color}]{result.status}[/{color}] \u2014 "
            f"{', '.join(counts)} of {result.steps_total} steps, {took(result.duration_ms)}"
        )
        if result.error:
            console.print(f"[red]Error: {result.error}[/red]")
    finally:
        conn.close()
    # Non-zero so cron, CI and scripts can tell a failed job from a good one.
    if result.status != "success":
        raise typer.Exit(1)


@jobs_app.command()
@through_server()
def history(
    job: Optional[str] = typer.Option(None, "--job", "-j", help="Filter by job name"),
    limit: int = typer.Option(20, "--limit", "-n"),
    project_dir: Optional[Path] = typer.Option(None, "--project", "-p"),
) -> None:
    """Show recent job runs."""
    from havn.engine.database import ensure_meta_table, open_warehouse
    from havn.engine.orchestration import ensure_job_runs_table
    from havn.engine.run_origin import origins

    project_dir = _resolve_project(project_dir)
    config = _load_config(project_dir)
    if not _warehouse_exists(config, project_dir):
        console.print("[dim]No database found[/dim]")
        return
    conn = open_warehouse(config, project_dir)
    ensure_meta_table(conn)
    ensure_job_runs_table(conn)
    try:
        query = (
            "SELECT job_name, status, steps_completed, steps_total, duration_ms, "
            "trigger, started_at, id FROM _havn.job_runs"
        )
        params: list = []
        if job:
            query += " WHERE job_name = ?"
            params.append(job)
        query += " ORDER BY started_at DESC LIMIT ?"
        params.append(limit)
        rows = conn.execute(query, params).fetchall()
        started = origins(conn, [r[7] for r in rows])
    finally:
        conn.close()
    if not rows:
        console.print("[dim]No job runs found[/dim]")
        return
    table = Table(title="Job Runs")
    table.add_column("Job")
    table.add_column("Status")
    table.add_column("Steps")
    table.add_column("Duration")
    table.add_column("Trigger")
    table.add_column("Started")
    for r in rows:
        color = (
            "green"
            if r[1] == "success"
            else "red"
            if r[1] == "failure"
            else "yellow"
        )
        dur = took(r[4]) if r[4] else "-"
        how = started.get(r[7], {})
        table.add_row(
            r[0],
            f"[{color}]{r[1]}[/{color}]",
            f"{r[2]}/{r[3]}",
            dur,
            ", ".join(x for x in (how.get("trigger") or r[5], how.get("started_by")) if x) or "-",
            (str(r[6])[:19] if r[6] else "-") + (f" (planned {said(how['planned_for'])[11:16]})" if how.get("planned_for") else ""),
        )
    console.print(table)


@jobs_app.command()
def enable(
    name: str,
    project_dir: Optional[Path] = typer.Option(None, "--project", "-p"),
) -> None:
    """Enable a job."""
    _toggle_enabled(name, True, project_dir)


@jobs_app.command()
def disable(
    name: str,
    project_dir: Optional[Path] = typer.Option(None, "--project", "-p"),
) -> None:
    """Disable a job."""
    _toggle_enabled(name, False, project_dir)


def _toggle_enabled(name: str, enabled: bool, project_dir: Path | None) -> None:
    from havn import yamlio

    project_dir = _resolve_project(project_dir)
    job = _find_job_or_exit(project_dir, name)
    # Edited in place: the job file's comments and formatting survive.
    try:
        with yamlio.edit_yaml(job.file_path) as data:
            yamlio.set_value(data, "enabled", enabled)
    except yamlio.YamlLoadError as e:
        console.print(f"[red]Cannot change job '{name}': {e}[/red]")
        raise typer.Exit(1)
    console.print(f"Job '{name}' {'enabled' if enabled else 'disabled'}")
