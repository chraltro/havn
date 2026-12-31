"""CLI: ``havn doctor``, what is wrong with a project and its warehouse."""

from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path
from typing import Annotated, Optional

import typer
from rich.markup import escape

from havn.cli.base import app, console, resolve_project
from havn.cli.through_server import through_server


@app.command()
@through_server()
def doctor(
    as_json: Annotated[bool, typer.Option("--json", help="Print what was found as JSON")] = False,
    project_dir: Annotated[
        Optional[Path], typer.Option("--project", "-p", help="Project directory (default: current dir)")] = None,
) -> None:
    """Look for what is wrong with the project and the warehouse, and change nothing.

    Run it after installing a new release. When the tables havn keeps for
    itself are to be upgraded, it tries that on a copy of the warehouse, says
    whether it works and throws the copy away.

    The exit code is 1 when something has to be put right first.
    """
    from havn.engine.doctor import ERROR, OK, WARN, examine

    colors = {OK: "green", WARN: "yellow", ERROR: "red"}
    found = []
    for one in examine(resolve_project(project_dir)):
        found.append(one)
        if not as_json:
            color = colors[one.level]
            console.print(f"[{color}]{one.level:<5}[/{color}] [bold]{one.about}:[/bold] {escape(one.said)}")
            if one.do:
                console.print(f"      {escape(one.do)}")
    if as_json:
        print(json.dumps([asdict(one) for one in found], indent=2))
    if any(one.level == ERROR for one in found):
        raise typer.Exit(1)
