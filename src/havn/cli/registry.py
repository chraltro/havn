"""CLI: ``havn registry``, the ready questions the simple view has learned."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Annotated, Optional

import typer
from rich.markup import escape

from havn.cli.base import app, console, load_config, resolve_project

registry_app = typer.Typer(
    name="registry",
    help="Review what the simple view has learned and offer it to other workspaces.",
    no_args_is_help=False,
)
app.add_typer(registry_app)

_ProjectOpt = Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory (default: current dir)")]
_IdArg = Annotated[str, typer.Argument(help="Id from havn registry list")]


def _project(project_dir: Path | None) -> Path:
    """The project the registry belongs to; none is needed when HAVN_REGISTRY_DIR names it."""
    if os.environ.get("HAVN_REGISTRY_DIR", "").strip():
        return project_dir or Path.cwd()
    project_dir = resolve_project(project_dir)
    # The server reads .env, so HAVN_REGISTRY_DIR may be set there.
    load_config(project_dir)
    return project_dir


def _missing(playbook_id: str) -> None:
    console.print(f"[red]No candidate named {escape(playbook_id)}.[/red] See [bold]havn registry list[/bold].")
    raise typer.Exit(1)


@registry_app.callback(invoke_without_command=True)
def registry_default(ctx: typer.Context, project_dir: _ProjectOpt = None) -> None:
    """List the registry (same as `havn registry list`)."""
    if ctx.invoked_subcommand is None:
        list_registry(project_dir)


@registry_app.command("list")
def list_registry(project_dir: _ProjectOpt = None) -> None:
    """List approved questions, candidates that wait for review, and requests nobody could answer."""
    from havn.engine.wizard import registry
    from havn.engine.wizard.copy import pick

    root = _project(project_dir)
    approved, waiting, requests = registry.approved_playbooks(root), registry.candidates(root), registry.requests(root)
    console.print(f"[dim]{escape(str(registry.registry_dir(root)))}[/dim]")
    if not (approved or waiting or requests):
        console.print("The registry is empty.")
        return
    for heading, found in (("Candidates", waiting), ("Approved", approved)):
        if not found:
            continue
        console.print(f"\n[bold]{heading}[/bold]")
        for pb in found.values():
            left = len(registry.review_items(pb.plan)) if found is waiting else 0
            note = f"  [yellow]{left} to review[/yellow]" if left else ""
            console.print(f"  {pb.id}  {escape(str(pick(pb.plan.get('title'), 'en')))}{note}", soft_wrap=True)
    if requests:
        console.print("\n[bold]Requests it could not handle[/bold]")
        for r in requests[-20:]:
            console.print(f"  {str(r.get('at'))[:10]}  {r.get('kind')}  {escape(str(r.get('text')))}", soft_wrap=True)


@registry_app.command("show")
def show(playbook_id: _IdArg, project_dir: _ProjectOpt = None) -> None:
    """Print everything in a question that approving it would share."""
    import yaml

    from havn.engine.wizard import registry

    try:
        state, raw = registry.entry(_project(project_dir), playbook_id)
    except KeyError:
        _missing(playbook_id)
    plan = raw.pop("plan", None) or {}
    raw.pop("review", None)
    files = plan.pop("files", None) or []
    review = registry.review_items({**plan, "files": files})
    console.print(f"[bold]{playbook_id}[/bold] ({state})\n")
    console.print(yaml.safe_dump({**raw, "plan": plan}, sort_keys=False, allow_unicode=True),
                  markup=False, highlight=False, soft_wrap=True)
    for f in files:
        console.print(f"[bold]{escape(str(f.get('path')))}[/bold]")
        console.print(str(f.get("content")), markup=False, highlight=False, soft_wrap=True)
    if review:
        console.print("[yellow]Review these values. Any of them may be one customer's data:[/yellow]")
        for item in review:
            console.print(f"  {item}", markup=False, highlight=False, soft_wrap=True)


@registry_app.command("approve")
def approve(
    playbook_id: _IdArg,
    reviewed: Annotated[bool, typer.Option("--reviewed", help="You have read every value on the review list")] = False,
    project_dir: _ProjectOpt = None,
) -> None:
    """Offer a candidate to every workspace that uses this registry and has the data for it."""
    from havn.engine.wizard import registry

    try:
        registry.approve(_project(project_dir), playbook_id, reviewed=reviewed)
    except KeyError:
        _missing(playbook_id)
    except registry.NotApproved as e:
        console.print(f"[red]Not approved.[/red] {escape(str(e))}", soft_wrap=True)
        if not reviewed:
            console.print(f"Read it with [bold]havn registry show {playbook_id}[/bold]. If nothing in it is private, "
                          "approve with [bold]--reviewed[/bold].", soft_wrap=True)
        raise typer.Exit(1)
    console.print(f"[green]Approved[/green] {playbook_id}")


@registry_app.command("reject")
def reject(playbook_id: _IdArg, project_dir: _ProjectOpt = None) -> None:
    """Delete a candidate."""
    from havn.engine.wizard import registry

    try:
        registry.reject(_project(project_dir), playbook_id)
    except KeyError:
        _missing(playbook_id)
    console.print(f"Rejected {playbook_id}")
