"""CLI interface for the data platform.

Split into modules by command group for maintainability.
The Typer app and shared helpers live here; each module registers its commands.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.markup import escape

# Force UTF-8 for stdout/stderr so non-ASCII data (Norwegian, German, Asian
# scripts, emoji) renders correctly on Windows consoles where the default is
# cp1252. This must run before Console() is instantiated, otherwise rich
# captures the wrong encoding.
if sys.platform == "win32":
    for stream_name in ("stdout", "stderr"):
        stream = getattr(sys, stream_name, None)
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (AttributeError, OSError):
                pass

def _version_callback(value: bool) -> None:
    if value:
        from havn import __version__
        print(f"havn {__version__}")
        raise typer.Exit()


class _HavnTyper(typer.Typer):
    """Typer that reports a mistyped environment or an unreadable project.yml
    as an error message instead of a traceback.

    Most commands go through ``_load_config``, which already does; this
    catches the ones that call ``load_project`` themselves.
    """

    def __call__(self, *args, **kwargs):
        try:
            return super().__call__(*args, **kwargs)
        except Exception as e:
            # Look the classes up only if havn.config was loaded: nothing can
            # have raised them otherwise, and importing config (pydantic) up
            # front costs ~100 ms on every invocation, --help included.
            config_mod = sys.modules.get("havn.config")
            if config_mod is not None and isinstance(
                e, (config_mod.UnknownEnvironmentError, config_mod.ProjectConfigError)
            ):
                console.print(f"[red]{escape(str(e))}[/red]")
                raise SystemExit(1) from None
            raise


app = _HavnTyper(
    name="havn",
    help="havn — self-hosted data platform. Data in safe waters.",
    no_args_is_help=True,
)
console = Console()


@app.callback(invoke_without_command=True)
def _main(
    version: bool = typer.Option(False, "--version", "-V", callback=_version_callback, is_eager=True, help="Show version and exit."),
) -> None:
    """havn — self-hosted data platform. Data in safe waters."""

# Global environment override, set by --env on commands that support it.
_active_env: str | None = None


def _resolve_project(project_dir: Path | None = None) -> Path:
    project_dir = project_dir or Path.cwd()
    if not (project_dir / "project.yml").exists():
        console.print(f"[red]No project.yml found in {project_dir}[/red]")
        console.print("Run [bold]havn init[/bold] to create a new project.")
        raise typer.Exit(1)
    return project_dir


def _load_config(project_dir: Path, env: str | None = None):
    """Load project config with optional environment override."""
    from havn.config import ProjectConfigError, UnknownEnvironmentError, load_project
    try:
        # The CLI is strict about a stale .havn-env: the user is right there
        # to fix it, and a silent fallback would build into another warehouse.
        config = load_project(project_dir, env=env or _active_env, strict_env_file=True)
        # load_project treats --env as a no-op for a project without
        # environments (the server and tests rely on that). On the command
        # line it is almost always a typo that would run against the default
        # warehouse, so say so.
        if env and not config.environments:
            raise UnknownEnvironmentError(
                f"Unknown environment '{env}': project.yml defines no environments. "
                "Add an environments: section, or leave out --env."
            )
        return config
    except (UnknownEnvironmentError, ProjectConfigError) as e:
        # A typo'd --env / .havn-env or a broken project.yml is a usage
        # error, not a crash.
        console.print(f"[red]{escape(str(e))}[/red]")
        raise typer.Exit(1)


def _exit_model_not_found(name: str, models) -> None:
    """Print ``Model 'name' not found`` with the known models, then exit 1."""
    console.print(f"[red]Model '{escape(name)}' not found.[/red]")
    if models:
        console.print(f"[dim]Available: {', '.join(m.full_name for m in models)}[/dim]")
    raise typer.Exit(1)


def _warehouse_exists(config, project_dir: Path) -> bool:
    """Return True if the configured warehouse has been initialized.

    Backend-aware replacement for checking `db_path.exists()`.
    """
    from havn.engine.backends import create_backend
    return create_backend(config.database, project_dir=project_dir).exists()


# Import submodules so they register their commands on `app`.
# Order doesn't matter for registration, but keep alphabetical for clarity.
from havn.cli import admin  # noqa: E402, F401
from havn.cli import ai  # noqa: E402, F401
from havn.cli import branch  # noqa: E402, F401
from havn.cli import ask  # noqa: E402, F401
from havn.cli import connectors  # noqa: E402, F401
from havn.cli import diff  # noqa: E402, F401
from havn.cli import env  # noqa: E402, F401
from havn.cli.flight import app as flight_app  # noqa: E402
from havn.cli import deploy  # noqa: E402, F401
from havn.cli import jobs  # noqa: E402, F401
from havn.cli import live  # noqa: E402, F401
from havn.cli import macros  # noqa: E402, F401
from havn.cli import mcp  # noqa: E402, F401
from havn.cli.metrics import metrics_app  # noqa: E402
from havn.cli import migrate  # noqa: E402, F401
from havn.cli import models  # noqa: E402, F401
from havn.cli import packages  # noqa: E402, F401
from havn.cli import perf  # noqa: E402, F401
from havn.cli import pipeline  # noqa: E402, F401
from havn.cli import pr  # noqa: E402, F401
from havn.cli import project  # noqa: E402, F401
from havn.cli import quality  # noqa: E402, F401
from havn.cli import query  # noqa: E402, F401
from havn.cli import registry  # noqa: E402, F401
from havn.cli import rename  # noqa: E402, F401
from havn.cli import reports  # noqa: E402, F401
from havn.cli import shell  # noqa: E402, F401
from havn.cli import masking  # noqa: E402, F401
from havn.cli import governance  # noqa: E402, F401
from havn.cli import rewind  # noqa: E402, F401
from havn.cli import sentinel  # noqa: E402, F401
from havn.cli import streaming  # noqa: E402, F401
from havn.cli import unit_tests  # noqa: E402, F401
from havn.cli import version  # noqa: E402, F401

app.add_typer(flight_app, name="flight")
app.add_typer(metrics_app, name="metrics")
