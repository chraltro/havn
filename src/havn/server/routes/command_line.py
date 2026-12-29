"""Commands from this machine's command line, run here because the server has the warehouse open."""

from __future__ import annotations

import json
import logging
import queue
import threading
from collections.abc import Iterator
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from havn.server import deps

logger = logging.getLogger("havn.server")

router = APIRouter()

#: Seconds between two lines at most, so the other end knows the server is still there.
_HEARTBEAT_S = 10.0

#: Commands that stop when their operation is cancelled.
_STOPPABLE = {"pipeline.run", "pipeline.transform", "pipeline.stream", "jobs.run", "connectors.connectors_sync"}


class CommandLineRequest(BaseModel):
    command: str = Field(max_length=100)
    params: dict = Field(default_factory=dict)
    width: int = 80
    color: str | None = Field(default=None, pattern="^(standard|256|truecolor|windows)$")


def _lender(db_config, project_dir):
    """A cursor of the server's own connection, or None for another warehouse than the one it has open."""
    from havn.engine.write_queue import cursor_for

    def file(config) -> str:
        path = str(config.path)
        return path if "://" in path or path.startswith("ducklake:") else str(
            (Path(project_dir or deps._get_project_dir()) / path).resolve())

    if file(db_config) != file(deps._get_config().database):
        return None
    conn = deps._get_shared_conn()
    return cursor_for(conn)


@router.post("/api/command-line")
def run_command_line(request: Request, req: CommandLineRequest) -> StreamingResponse:
    """Run one ``havn`` command and stream what it prints, one JSON object per line.

    Only for the key in ``.havn/serve.key``: a command at the command line is
    not held to roles or masks, so no account can start one here.
    """
    from havn.cli.through_server import COMMANDS, run_here
    from havn.engine.database import lender
    from havn.engine.run_gate import GateBusy, gate_for
    from havn.engine.run_origin import COMMAND_LINE, Origin, started

    user = deps._get_user(request)
    if user is None:
        raise HTTPException(401, "Authentication required")
    if not user.get("command_line") or user.get("agent"):
        raise HTTPException(403, "Only the user who runs the server can do this, from this machine")
    if req.command not in COMMANDS:
        raise HTTPException(404, f"Unknown command: {req.command}")
    writes = COMMANDS[req.command][1]
    project_dir = deps._get_project_dir()
    label = f"havn {req.command.rpartition('.')[2].replace('_', ' ')}"
    origin = Origin(COMMAND_LINE)
    ticket = gate_for(project_dir).try_exclusive(
        label, origin=origin, stoppable=req.command in _STOPPABLE) if writes else None
    if isinstance(ticket, GateBusy):
        raise HTTPException(409, ticket.message)
    if writes:
        deps.log_audit_shared(user["username"], "command_line", label)

    lines: queue.SimpleQueue[dict | None] = queue.SimpleQueue()

    def work() -> None:
        code = 1
        lender.set(_lender)
        # Counted as a request for as long as it runs: the warehouse must not be switched under it.
        deps.request_started()
        try:
            with started(origin):
                code = run_here(req.command, req.params, project_dir=project_dir, width=req.width, color=req.color,
                                write=lambda stream, text: lines.put({stream: text}))
        except Exception as e:
            logger.exception("Command %s failed", req.command)
            lines.put({"err": f"{e}\n"})
        finally:
            deps.request_finished()
            if ticket is not None:
                ticket.release()
            lines.put({"exit": code})

    def stream() -> Iterator[str]:
        while True:
            try:
                line = lines.get(timeout=_HEARTBEAT_S)
            except queue.Empty:
                line = {}
            yield json.dumps(line) + "\n"
            if "exit" in line:
                return

    threading.Thread(target=work, name="havn-command-line", daemon=True).start()
    return StreamingResponse(stream(), media_type="application/x-ndjson")
