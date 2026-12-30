"""Who the server takes the caller for."""

from __future__ import annotations

from fastapi import APIRouter, Request

from havn.engine import people
from havn.server.deps import DbConn, require_user

router = APIRouter()


@router.get("/api/auth/me")
def get_current_user(request: Request) -> dict:
    """Get current authenticated user."""
    return require_user(request)


@router.get("/api/auth/status")
def get_auth_status(conn: DbConn) -> dict:
    """Whether people sign in here, and whether the first account is still to be made."""
    return people.sign_in_status(conn)
