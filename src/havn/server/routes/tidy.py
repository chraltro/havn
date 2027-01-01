"""Models that could be one, and models nobody reads (:mod:`havn.engine.tidy`), for the engineer view."""

from __future__ import annotations

import json
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from havn.engine.ai.config import AIConfigError
from havn.engine.changesets import apply_change_set, create_change_set
from havn.engine.governance.catalog import pinned
from havn.engine.tidy import find, merge, put_away
from havn.engine.wizard import flows, sessions, warehouse
from havn.engine.wizard.config import load_wizard_config, model_name
from havn.server.deps import (
    DbConn,
    DbConnReadOnly,
    audit,
    discover_models_cached,
    get_config,
    get_project_dir,
    require_permission,
)
from havn.server.routes.wizard import session_call
from havn.server.wizard_runtime import ServerRuntime

router = APIRouter()

_ID = r"^[A-Za-z0-9_.+]+$"


class Merging(BaseModel):
    models: list[str] = Field(min_length=2, max_length=20)
    #: ``{condition id: how}``. A condition that is not named holds for the models it holds for today.
    choices: dict[str, Literal["as_now", "everywhere", "nowhere"]] = Field(default_factory=dict, max_length=20)
    locale: Literal["nb", "en"] = "en"


class Apart(BaseModel):
    group: str = Field(min_length=3, max_length=2_000, pattern=_ID)
    apart: bool = True


class Unused(BaseModel):
    model: str = Field(min_length=3, max_length=300, pattern=_ID)


def _can_write() -> bool:
    """Whether there is a language model to write a merge."""
    if not load_wizard_config(get_config()).enabled:
        return False
    try:
        ServerRuntime().provider("builder")
    except (AIConfigError, ValueError):
        return False
    return True


def _going_on(user: dict) -> dict[str, dict[str, str]]:
    """The merges ``user`` has begun and not closed, by the models they are about."""
    return {
        "+".join(sorted(s.data["asked"]["models"])): {"id": s.id, "state": s.state}
        for s in sessions.list_open(get_project_dir(), str(user.get("username") or "local"))
        if s.kind == "tidy_models" and s.data.get("asked")
    }


def _found(conn: Any) -> find.Found:
    models = find.by_name(discover_models_cached(get_project_dir() / "transform"))
    with pinned():
        return find.find(conn, get_project_dir(), get_config(), models)


@router.get("/api/tidy")
def what_to_tidy(request: Request, conn: DbConnReadOnly) -> dict[str, Any]:
    """Models about the same thing, how their rows go together, and the models nothing reads. Changes nothing."""
    user = require_permission(request, "write")
    project_dir, found, begun = get_project_dir(), _found(conn), _going_on(user)
    apart = put_away.listed(project_dir)
    for g in found.groups:
        g["own_rules"] = merge.own_rules(conn, project_dir, [m["name"].lower() for m in g["models"]])
        g["apart"] = apart.get(g["id"])
        g["session"] = begun.pop(g["id"], None)
    return {
        "groups": found.groups,
        "unused": found.unused,
        "all_seen": found.all_seen,
        "compared": found.compared,
        "unclear": found.unclear,
        # A merge that is done has no group any more, and can still be undone.
        "sessions": list(begun.values()),
        "can_merge": _can_write(),
        "who": model_name(get_config()),
    }


@router.post("/api/tidy/merge")
def start_merge(request: Request, req: Merging) -> Any:
    """Have a merge of ``models`` written and checked. Returns the session to follow. Changes nothing yet."""
    user = require_permission(request, "write")
    if not _can_write():
        raise HTTPException(409, "There is no language model to write it")
    asked = {"models": sorted({m.lower() for m in req.models}), "choices": req.choices}
    return session_call(
        lambda: flows.create(ServerRuntime(), "tidy_models", user, req.locale, source=json.dumps(asked))
    )


@router.post("/api/tidy/apart")
def keep_apart(request: Request, req: Apart) -> dict[str, Any]:
    """Say that the models of a group are meant to be different, or take it back."""
    user = require_permission(request, "write")
    put_away.put(get_project_dir(), req.group, user.get("username"), req.apart)
    return {"group": req.group, "apart": put_away.listed(get_project_dir()).get(req.group)}


@router.post("/api/tidy/remove")
def remove_unused(request: Request, req: Unused, conn: DbConn) -> dict[str, Any]:
    """Delete a model nothing reads, its file and its table. The file is kept in the change set."""
    user = require_permission(request, "write")
    project_dir = get_project_dir()
    models = find.by_name(discover_models_cached(get_project_dir() / "transform"))
    if req.model.lower() not in {u["name"].lower() for u in _found(conn).unused}:
        raise HTTPException(409, "Something reads this model now, or it is gone")
    path = models[req.model.lower()].path.resolve().relative_to(project_dir.resolve()).as_posix()
    cs = create_change_set(project_dir, [{"path": path, "content": None}], source="tidy", title=f"Remove {req.model}")
    apply_change_set(project_dir, cs.id, force=True, user=user.get("username"))
    warehouse.drop_relation(conn, *req.model.split(".", 1))
    audit(conn, request, user, "model_removed", req.model, path)
    return {"removed": req.model, "change_set": cs.id}
