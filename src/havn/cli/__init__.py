"""CLI interface for the data platform.

Split into modules by command group for maintainability.
The Typer app and shared helpers live here; each module registers its commands.
"""

from __future__ import annotations

import sys
from pathlib import Path

import typer
from rich.markup import escape

from havn.console import HavnConsole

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

    Most commands go through ``load_config``, which already does; this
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
            held = _held_warehouse(e) or _has_accounts(e)
            if held:
                console.print(f"[red]{escape(held)}[/red]", soft_wrap=True)
                raise SystemExit(1) from None
            raise


def _has_accounts(error: BaseException) -> str:
    """What to say when a command was about to change the warehouse of several people, or ""."""
    people = sys.modules.get("havn.engine.people")
    return str(error) if people is not None and isinstance(error, people.NotForOnePerson) else ""


def _held_warehouse(error: BaseException) -> str:
    """What to say when a command failed because another process has the warehouse open, or ""."""
    import re

    text = str(error)
    if type(error).__name__ not in ("IOException", "WarehouseLockedError") or not re.search(
        r"set lock on file|being used by another process|already open", text
    ):
        return ""
    file = re.search(r'file "([^"]+)"', text)
    pid = re.search(r"PID (\d+)", text)
    who = f"Another process{f' (PID {pid[1]})' if pid else ''}"
    if file:
        from havn.engine import server_client

        for folder in Path(file[1]).resolve().parents:
            if (folder / "project.yml").exists():
                if server_client.address(folder):
                    who = f"havn serve{f' (PID {pid[1]})' if pid else ''}"
                break
    return (
        f"{who} has the warehouse{f' {file[1]}' if file else ''} open, and only one process can. "
        "This command does not go through a running server. Stop it and try again, or do this in the web UI."
    )


app = _HavnTyper(
    name="havn",
    help="havn — self-hosted data platform. Data in safe waters.",
    no_args_is_help=True,
)
console = HavnConsole()


@app.callback(invoke_without_command=True)
def _main(
    version: bool = typer.Option(False, "--version", "-V", callback=_version_callback, is_eager=True, help="Show version and exit."),
) -> None:
    """havn — self-hosted data platform. Data in safe waters."""

# Global environment override, set by --env on commands that support it.
_active_env: str | None = None


def resolve_project(project_dir: Path | None = None) -> Path:
    project_dir = project_dir or Path.cwd()
    if not (project_dir / "project.yml").exists():
        console.print(f"[red]No project.yml found in {project_dir}[/red]")
        console.print("Run [bold]havn init[/bold] to create a new project.")
        raise typer.Exit(1)
    return project_dir


def load_config(project_dir: Path, env: str | None = None):
    """Load project config with optional environment override."""
    from havn.cli.through_server import in_server
    from havn.config import ProjectConfigError, UnknownEnvironmentError, load_project
    if in_server() and not env:
        from havn.engine.branches import on_its_own
        from havn.server.deps import get_config

        # A server with sign-in keeps to one warehouse. A command does what it would without the server.
        return on_its_own(get_config())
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


def say_where_it_builds(config) -> None:
    """On a branch: which tables the command writes to."""
    from havn.engine.branches import numbers_from, shared_sentence

    if config.branch.active:
        console.print(
            f"On branch {escape(str(config.branch.git_branch))}. It builds into {escape(config.database.path)}, and "
            "nobody else's tables change. havn branch diff shows the difference."
        )
    said = shared_sentence(numbers_from(config), config.database.path)
    if said:
        console.print(f"[yellow]{escape(said)}[/yellow]")


def exit_model_not_found(name: str, models) -> None:
    """Print ``Model 'name' not found`` with the known models, then exit 1."""
    console.print(f"[red]Model '{escape(name)}' not found.[/red]")
    if models:
        console.print(f"[dim]Available: {', '.join(m.full_name for m in models)}[/dim]")
    raise typer.Exit(1)


def pick_models(targets: list[str], models, config, project_dir: Path, conn=None) -> list:
    """The models ``targets`` picks, with the selectors of ``havn transform``. A name there is no model for ends the command."""
    from havn.engine.selectors import select_models, unknown_names

    opened = None
    if conn is None and any("state:" in t for t in targets) and warehouse_exists(config, project_dir):
        from havn.engine.database import open_warehouse

        conn = opened = open_warehouse(config, project_dir)
    try:
        chosen = select_models([t.lower() if ":" not in t else t for t in targets], models, conn=conn, project_dir=project_dir)
    finally:
        if opened is not None:
            opened.close()
    # A bracket is more often a slip than a wildcard, so one that matches nothing is said like a name.
    for name in [*unknown_names(chosen), *(t for t, found in chosen.matched.items() if "[" in t and not found)]:
        exit_model_not_found(name, models)
    picked = set(chosen.selected)
    return [m for m in models if m.full_name in picked]


def warehouse_exists(config, project_dir: Path) -> bool:
    """Return True if the configured warehouse has been initialized.

    Backend-aware replacement for checking `db_path.exists()`.
    """
    from havn.engine.backends import create_backend
    return create_backend(config.database, project_dir=project_dir).exists()


# Import submodules so they register their commands on `app`.
# Order doesn't matter for registration, but keep alphabetical for clarity.
import havn.cli.access  # noqa: E402, F401
import havn.cli.admin  # noqa: E402, F401
import havn.cli.ai  # noqa: E402, F401
import havn.cli.ask  # noqa: E402, F401
import havn.cli.branch  # noqa: E402, F401
import havn.cli.connectors  # noqa: E402, F401
import havn.cli.deploy  # noqa: E402, F401
import havn.cli.diff  # noqa: E402, F401
import havn.cli.env  # noqa: E402, F401
import havn.cli.governance  # noqa: E402, F401
import havn.cli.jobs  # noqa: E402, F401
import havn.cli.live  # noqa: E402, F401
import havn.cli.macros  # noqa: E402, F401
import havn.cli.masking  # noqa: E402, F401
import havn.cli.mcp  # noqa: E402, F401
import havn.cli.migrate  # noqa: E402, F401
import havn.cli.models  # noqa: E402, F401
import havn.cli.packages  # noqa: E402, F401
import havn.cli.perf  # noqa: E402, F401
import havn.cli.pipeline  # noqa: E402, F401
import havn.cli.project  # noqa: E402, F401
import havn.cli.quality  # noqa: E402, F401
import havn.cli.query  # noqa: E402, F401
import havn.cli.registry  # noqa: E402, F401
import havn.cli.rename  # noqa: E402, F401
import havn.cli.reports  # noqa: E402, F401
import havn.cli.rewind  # noqa: E402, F401
import havn.cli.sentinel  # noqa: E402, F401
import havn.cli.serve  # noqa: E402, F401
import havn.cli.shell  # noqa: E402, F401
import havn.cli.streaming  # noqa: E402, F401
import havn.cli.unit_tests  # noqa: E402, F401
import havn.cli.version  # noqa: E402, F401
from havn import parts  # noqa: E402
from havn.cli.metrics import metrics_app  # noqa: E402

app.add_typer(metrics_app, name="metrics")
parts.add_commands()
