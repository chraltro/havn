"""Commands that a running ``havn serve`` carries out, because it has the warehouse open.

Only one process can have a DuckDB file open. A command marked with
:func:`through_server` runs as usual when nothing has the warehouse open. When
the project's server has it, the server runs the same command with the same
arguments and sends back what it prints, so the answer is the same either way.

The server takes these only from somebody who can read ``.havn/serve.key``
(engine/server_key.py), and runs nothing but the commands marked here.
"""

from __future__ import annotations

import functools
import inspect
import json
import os
from collections.abc import Callable
from contextvars import ContextVar
from pathlib import Path
from typing import Any

import typer

#: name -> (the command as written, whether it writes to the warehouse).
COMMANDS: dict[str, tuple[Callable, bool]] = {}

#: True while the server is the one running the command.
_in_server: ContextVar[bool] = ContextVar("havn_command_in_server", default=False)

_SEND_FAILED = 1


def in_server() -> bool:
    """Whether this command runs inside the server, for a person at a command line."""
    return _in_server.get()


def through_server(*, writes: bool = False) -> Callable[[Callable], Callable]:
    """Let the running server carry the command out when it has the warehouse open.

    ``writes`` keeps the command out while another run is in progress, as for
    a run started in the web UI. The function must take ``project_dir``. One
    that asks before it changes files must take ``dry_run`` and ``yes``: the
    question is put here, after what the dry run says.
    """

    def mark(command: Callable) -> Callable:
        name = f"{command.__module__.rpartition('.')[2]}.{command.__name__}"
        COMMANDS[name] = (command, writes)

        @functools.wraps(command)
        def run(*args: Any, **kwargs: Any) -> Any:
            given = inspect.signature(command).bind(*args, **kwargs)
            given.apply_defaults()
            params = dict(given.arguments)
            project_dir = None if in_server() else _served(params)
            if in_server():
                return command(**params)
            if project_dir is None:
                from havn.engine.run_origin import COMMAND_LINE, Origin, started

                with started(Origin(COMMAND_LINE, by=_login())):
                    return command(**params)
            if params.get("dry_run") is False and params.get("yes") is False:
                _send(project_dir, name, {**params, "dry_run": True})
                if not typer.confirm("Make these changes?"):
                    raise typer.Exit(1)
                params["yes"] = True
            _send(project_dir, name, params)
            return None

        return run

    return mark


def _login() -> str | None:
    """Who is signed in on this machine."""
    import getpass

    try:
        return getpass.getuser()
    except (OSError, KeyError, ImportError):
        return None


def served_by(project_dir: Path, env: str | None = None) -> Path | None:
    """The project, when its running server has the warehouse open."""
    return _served({"project_dir": project_dir, "env": env})


def _served(params: dict) -> Path | None:
    """The project, when its running server has the warehouse this command needs."""
    from havn.engine.governance.viewer import run_by_agent

    project_dir = Path(params.get("project_dir") or Path.cwd()).resolve()
    # The sidebar's agent reads through the server as the person who asked, and starts nothing.
    if run_by_agent() or not (project_dir / ".havn" / "serve.json").is_file():
        return None
    from havn.engine import server_client

    if server_client.address(project_dir) is None:
        return None
    from havn.cli.base import load_config
    from havn.cli.query import is_held

    config = load_config(project_dir, params.get("env"))
    if is_held(config, project_dir):
        return project_dir
    if config.branch.active:
        # The branch's own warehouse is free, and it reads the rest from one that may not be.
        from havn.engine.branches import base_warehouse_path
        from havn.engine.defer import target_lockable

        base = base_warehouse_path(config)
        if base.exists() and not target_lockable(base)[0]:
            return project_dir
    return None


def _send(project_dir: Path, name: str, params: dict) -> None:
    """Have the server run the command, and print what it prints. Raises ``typer.Exit`` as the command would."""
    import sys
    import urllib.error
    import urllib.request

    from rich.markup import escape

    from havn.cli.base import console
    from havn.cli.query import err_console
    from havn.console import printed_whole
    from havn.engine import server_client, server_key

    def fail(message: str) -> typer.Exit:
        err_console().print(f"[red]{escape(message)}[/red]", soft_wrap=True)
        return typer.Exit(_SEND_FAILED)

    key = server_key.read(project_dir)
    if not key:
        raise fail(
            "havn serve has the warehouse open, and only the user who started it can run this command "
            "through it. Run it as that user, stop the server first, or use the web UI."
        )
    request = urllib.request.Request(
        server_client.find(project_dir) + "/api/command-line",
        data=json.dumps({
            "command": name,
            "params": {k: _packed(v) for k, v in params.items()},
            "width": 1000 if printed_whole(console) else console.width,
            "color": console.color_system if console.is_terminal else None,
        }).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"},
        method="POST",
    )
    try:
        # A line comes at least every few seconds, also while a model builds.
        with server_client.open_request(request, 60) as answer:
            for line in answer:
                said = json.loads(line)
                if "exit" in said:
                    if said["exit"]:
                        raise typer.Exit(said["exit"])
                    return
                stream = sys.stderr if "err" in said else sys.stdout
                try:
                    stream.write(said.get("out") or said.get("err") or "")
                    stream.flush()
                except BrokenPipeError:
                    # Whoever read this, such as `head`, has what it wanted.
                    os.dup2(os.open(os.devnull, os.O_WRONLY), stream.fileno())
                    return
        raise fail("The server stopped before the command was finished.")
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise fail("The running server is an older version of havn. Restart it and try again.") from None
        raise fail(server_client.error_message(e.read().decode("utf-8", "replace"), e.code)) from None
    except KeyboardInterrupt:
        err_console().print("[yellow]Stopped watching. The server finishes the command.[/yellow]")
        raise typer.Exit(130) from None
    except OSError as e:
        raise fail(f"The server did not answer: {e}") from None


def _packed(value: Any) -> Any:
    if isinstance(value, Path):
        return {"path": str(value.absolute())}
    return [_packed(v) for v in value] if isinstance(value, (list, tuple)) else value


def _unpacked(value: Any) -> Any:
    if isinstance(value, dict):
        return Path(str(value["path"]))
    return [_unpacked(v) for v in value] if isinstance(value, list) else value


def run_here(name: str, params: dict, *, project_dir: Path, width: int, color: str | None,
             write: Callable[[str, str], None]) -> int:
    """In the server: run a marked command for ``project_dir``, giving what it prints to ``write(stream, text)``.

    Returns the exit code. The caller has set ``havn.engine.database.lender``.
    """
    import logging

    from havn.console import HavnConsole, printed_on

    command, _writes = COMMANDS[name]
    known = inspect.signature(command).parameters
    given = {k: _unpacked(v) for k, v in params.items() if k in known}
    given["project_dir"] = project_dir

    class Sink:
        def __init__(self, stream: str) -> None:
            self.stream = stream

        def write(self, text: str) -> int:
            if text:
                write(self.stream, text)
            return len(text)

        def flush(self) -> None:
            pass

    options: dict[str, Any] = {
        "width": max(20, min(width, 1000)), "force_terminal": color is not None,
        "color_system": color, "legacy_windows": False,
    }
    out = HavnConsole(file=Sink("out"), **options)
    err = HavnConsole(file=Sink("err"), stderr=True, **options)
    token = _in_server.set(True)
    try:
        with printed_on(out, err):
            command(**given)
        return 0
    except typer.Exit as e:
        return int(e.exit_code or 0)
    except typer.BadParameter as e:
        err.print(e.format_message(), markup=False)
        return e.exit_code
    except (typer.Abort, SystemExit):
        return 1
    except Exception as e:
        logging.getLogger("havn.server").exception("Command %s failed", name)
        err.print(f"{type(e).__name__}: {e}", markup=False, soft_wrap=True)
        return 1
    finally:
        _in_server.reset(token)
