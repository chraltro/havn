"""Secrets: their names, never their values."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from havn.engine.audit import last_done
from havn.engine.secrets import delete_secret as _delete_secret
from havn.engine.secrets import list_secrets as _list_secrets
from havn.engine.secrets import set_secret as _set_secret
from havn.server.deps import DbConn, audit, get_project_dir, require_permission

router = APIRouter()


class SetSecretRequest(BaseModel):
    key: str = Field(
        ..., min_length=1, max_length=200, pattern=r"^[A-Za-z_][A-Za-z0-9_]*$"
    )
    value: str = Field(..., max_length=10_000)


@router.get("/api/secrets")
def list_secrets(request: Request, conn: DbConn) -> list[dict]:
    """The names of the secrets, whether each is set, and who set it last and when. Never a value."""
    require_permission(request, "manage_secrets")

    secrets = _list_secrets(get_project_dir())
    last = last_done(conn, "secret_change")
    for secret in secrets:
        entry = last.get(secret["key"]) or {}
        secret["changed_by"], secret["changed_at"] = entry.get("user"), entry.get("timestamp")
    return secrets


@router.post("/api/secrets")
def set_secret(request: Request, req: SetSecretRequest, conn: DbConn) -> dict:
    """Set or update a secret."""
    admin = require_permission(request, "manage_secrets")

    try:
        _set_secret(get_project_dir(), req.key, req.value)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    audit(conn, request, admin, "secret_change", req.key, "secret set/updated")
    return {"status": "set", "key": req.key}


@router.delete("/api/secrets/{key}")
def delete_secret(request: Request, key: str, conn: DbConn) -> dict:
    """Delete a secret."""
    admin = require_permission(request, "manage_secrets")

    found = _delete_secret(get_project_dir(), key)
    if not found:
        raise HTTPException(404, f"Secret '{key}' not found")
    audit(conn, request, admin, "secret_change", key, "secret deleted")
    return {"status": "deleted", "key": key}
