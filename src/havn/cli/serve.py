"""``havn serve``: the web page, and what runs beside it."""

from __future__ import annotations

import signal
import socket
import sys
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Any, Iterator, Optional

import typer
from rich.markup import escape

from havn import parts
from havn.cli import app, console, resolve_project

#: Seconds a stopping server gives the answers it is still writing.
_LAST_ANSWERS_S = 5
#: How many ports after the asked one are tried when it is taken.
_NEIGHBOURS = 10


@dataclass
class Serving:
    """How a server is to run."""

    project_dir: Path
    host: str = "127.0.0.1"
    port: int = 3000
    watch: bool = False
    schedule: bool = False
    env: str | None = None
    #: Whether people sign in.
    auth: bool = False
    #: Proxies whose word on where a request comes from is believed.
    proxies: list[str] = field(default_factory=list)
    #: What starts and stops with it: each has ``start(serving)`` and ``stop()``.
    beside: list[Any] = field(default_factory=list)


@app.command()
def serve(
    port: Annotated[int, typer.Option(help="Port to bind to")] = 3000,
    watch_files: Annotated[bool, typer.Option("--watch", "-w", help="Watch files for changes")] = False,
    scheduler_on: Annotated[
        bool, typer.Option("--schedule", "-s", envvar="HAVN_SCHEDULE", help="Enable cron scheduler")] = False,
    env: Annotated[Optional[str], typer.Option("--env", "-e", help="Environment to use")] = None,
    project_dir: Annotated[
        Optional[Path], typer.Option("--project", "-p", help="Project directory (default: current dir)")] = None,
) -> None:
    """Start havn in the browser, for the person at this computer."""
    run(Serving(resolve_project(project_dir), port=port, watch=watch_files, schedule=scheduler_on, env=env))


def run(serving: Serving) -> None:
    """Serve until told to stop."""
    from havn import setup_logging

    setup_logging()
    _refuse_a_second(serving)

    import havn.server.app as server_app
    from havn.server import setup_guard
    from havn.server.trusted_proxy import forwarding_options

    # Before anything that could run a script: this takes the setup code out
    # of the environment.
    try:
        setup_guard.configure(serving.project_dir)
        forwarding = forwarding_options(serving.proxies)
    except (setup_guard.SetupGuardError, ValueError) as e:
        console.print(f"[red]{escape(str(e))}[/red]")
        raise typer.Exit(1)

    server_app.PROJECT_DIR = serving.project_dir
    server_app.AUTH_ENABLED = serving.auth
    server_app.ACTIVE_ENV = serving.env
    _refuse_accounts()

    if serving.watch:
        _start_watcher(serving)
    scheduler = _start_scheduler(serving) if serving.schedule else None
    if serving.env:
        console.print(f"[bold]Environment: {serving.env}[/bold]")
    serving.port = _free_port(serving.host, serving.port)

    beside = [*serving.beside, *(service() for service in parts.brought("services"))]
    with _ending_as_told():
        try:
            for service in beside:
                service.start(serving)
            console.print(f"[bold]Starting havn server at http://{serving.host}:{serving.port}[/bold]")
            with _known_to_commands(serving):
                _serve(server_app.app, serving, scheduler, forwarding)
        finally:
            for service in reversed(beside):
                service.stop()
            if scheduler is not None:
                # No new runs; cancel queued ones, give running ones the
                # scheduler's grace period and then stop them. Its workers are
                # daemon threads, so a run that goes on ends with the process.
                from havn.engine.scheduler import STOP_SECONDS

                scheduler.stop()
                scheduler.join(timeout=scheduler.shutdown_grace + STOP_SECONDS + 5)


def _refuse_a_second(serving: Serving) -> None:
    from havn.engine import server_client

    other = server_client.running(serving.project_dir)
    if other is not None and other.get("env") == serving.env:
        console.print(
            f"[red]havn serve already runs for this project at "
            f"{server_client.base_url(other.get('host') or '127.0.0.1', int(other.get('port', 3000)))} "
            f"(PID {other.get('pid')}). Only one process can have the warehouse open: stop that one first.[/red]",
            soft_wrap=True,
        )
        raise typer.Exit(1)


def _refuse_accounts() -> None:
    """Stop before anything is served when this is the warehouse of several people and nobody would be asked to sign in."""
    if parts.the("people") is not None:
        return
    from havn.engine.people import NotForOnePerson
    from havn.server.deps import get_shared_conn

    try:
        get_shared_conn()
    except NotForOnePerson as e:
        console.print(f"[red]{escape(str(e))}[/red]", soft_wrap=True)
        raise typer.Exit(1)
    except Exception:
        return  # The page says what is wrong with the warehouse.


def _start_watcher(serving: Serving) -> None:
    from havn.engine.scheduler import FileWatcher
    from havn.engine.write_queue import cursor_for
    from havn.server.deps import get_config_cached, get_shared_conn, reregister_macros_on_shared_conns

    FileWatcher(
        serving.project_dir,
        on_macro_change=reregister_macros_on_shared_conns,
        # Rebuild on a cursor of the server's shared connection, never
        # a second connection of its own in this process.
        connect=lambda: cursor_for(get_shared_conn()),
        config_loader=get_config_cached,
        sign_in=serving.auth,
    ).start()
    console.print("[bold]File watcher enabled[/bold]")


def _start_scheduler(serving: Serving) -> Any:
    from havn.engine.scheduler import SchedulerConfigError, SchedulerThread
    from havn.server.deps import get_config_cached

    # The server's own resolution (--env, the environment switched to
    # in the UI, the checked-out branch's warehouse), so scheduled runs
    # build the warehouse the UI shows.
    scheduler = SchedulerThread(serving.project_dir, config_loader=get_config_cached, sign_in=serving.auth)
    try:
        scheduler.start()
    except SchedulerConfigError as e:
        console.print(f"[red]{e}[/red]")
        raise typer.Exit(1)
    console.print("[bold]Scheduler enabled[/bold]")
    return scheduler


def _free_port(host: str, port: int) -> int:
    """``port``, or one of the next when it is taken and nobody asked for it by name.

    Going past an explicit --port trips automation up: it kept talking to a
    stale server because havn had silently moved.
    """

    def is_busy(p: int) -> bool:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            return s.connect_ex((host, p)) == 0

    if not is_busy(port):
        return port
    if any(arg == "--port" or arg.startswith("--port=") for arg in sys.argv):
        console.print(f"[red]Port {port} is already in use. Stop the other process or pick a different --port.[/red]")
        raise typer.Exit(code=2)
    free = next((p for p in range(port + 1, port + _NEIGHBOURS + 1) if not is_busy(p)), None)
    if free is None:
        console.print(f"[red]No free port found in range {port}-{port + _NEIGHBOURS}.[/red]")
        raise typer.Exit(code=2)
    console.print(f"[yellow]Port {port} in use, using {free}. Pass --port {port} to fail fast instead.[/yellow]")
    return free


@contextmanager
def _known_to_commands(serving: Serving) -> Iterator[None]:
    """Leave word of the server in the project, so that ``havn query`` and the others go through it.

    DuckDB's lock on the warehouse keeps every other process out, also one that only reads.
    """
    import json
    import os

    from havn.engine import server_client, server_key

    at = serving.project_dir / ".havn" / "serve.json"
    at.parent.mkdir(parents=True, exist_ok=True)
    other = server_client.running(serving.project_dir)
    if other is None:
        at.write_text(json.dumps({
            "host": serving.host,
            "port": serving.port,
            # A copy of this folder brings the file along, and has no server.
            "project": str(serving.project_dir.resolve()),
            "pid": os.getpid(),
            "auth": serving.auth,
            "env": serving.env,
        }), encoding="utf-8")
        server_key.create(serving.project_dir)
    else:
        console.print(
            f"[yellow]Commands such as havn query keep going to the server at port {other.get('port')}, "
            "which was here first.[/yellow]"
        )
    try:
        yield
    finally:
        try:
            if json.loads(at.read_text(encoding="utf-8")).get("pid") == os.getpid():
                at.unlink()
                server_key.drop(serving.project_dir)
        except (OSError, ValueError):
            pass


@contextmanager
def _ending_as_told() -> Iterator[None]:
    """After the cleanup, let whoever sent SIGTERM (systemd, Docker) see that signal and not an error.

    uvicorn raises SIGTERM again once it has shut down. The default action
    would end the process there, before the cleanup.
    """
    terminated = False

    def on_sigterm(_signum, _frame):
        nonlocal terminated
        terminated = True
        raise SystemExit

    signal.signal(signal.SIGTERM, on_sigterm)
    try:
        yield
    finally:
        if terminated:
            signal.raise_signal(signal.SIGTERM)


def _serve(web: Any, serving: Serving, scheduler: Any, forwarding: dict) -> None:
    import uvicorn

    from havn.engine import heartbeat
    from havn.server.deps import get_config, warehouse_answers

    def ill() -> str | None:
        if scheduler is not None and not scheduler.is_alive():
            return "the scheduler has stopped"
        return warehouse_answers()

    heartbeat.start(get_config, ill)
    web.state.warm_up = True
    try:
        # A browser tab keeps a stream open for as long as it is there.
        uvicorn.run(web, host=serving.host, port=serving.port, timeout_graceful_shutdown=_LAST_ANSWERS_S, **forwarding)
    finally:
        # From here a second SIGTERM ends the process at once.
        signal.signal(signal.SIGTERM, signal.SIG_DFL)
        heartbeat.stop()
