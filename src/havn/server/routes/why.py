"""What havn did and why (:mod:`havn.engine.why`), for administrators: it has what everybody asked."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from havn.engine import why
from havn.server.deps import get_project_dir, require_permission

router = APIRouter()


def _admin(request: Request) -> None:
    if require_permission(request, "manage_users").get("agent"):
        raise HTTPException(403, "An agent does not read what others have asked.")


@router.get("/api/why")
def list_why(request: Request) -> dict:
    """What was started in the last days, the newest first."""
    _admin(request)
    here = get_project_dir()
    return {"threads": why.threads(here), "days": why.KEEP_DAYS, "in_server_log": why.tells_server(here)}


class ServerLog(BaseModel):
    on: bool


@router.put("/api/why/server-log")
def put_server_log(request: Request, req: ServerLog) -> dict:
    """Whether the texts go to the server's own log as well, for whoever looks after the server."""
    _admin(request)
    why.tell_server(get_project_dir(), req.on)
    return {"in_server_log": req.on}


@router.get("/api/why/{thread_id}")
def one_why(request: Request, thread_id: str) -> dict:
    """Everything that happened in one of them, in order."""
    _admin(request)
    if not (found := why.entries(get_project_dir(), thread_id)):
        raise HTTPException(404, "Nothing is written down about this.")
    return {"id": thread_id, "entries": found}
