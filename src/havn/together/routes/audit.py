"""Audit log endpoint."""

from __future__ import annotations

from fastapi import APIRouter, Request

from havn.server.deps import DbConn, PageLimit, require_permission
from havn.together.log import query_audit_log

router = APIRouter()


@router.get("/api/audit")
def get_audit_log(
    request: Request,
    conn: DbConn,
    limit: PageLimit = 100,
    user: str | None = None,
    action: str | None = None,
    resource: str | None = None,
    access: bool = False,
) -> list[dict]:
    """Return recent audit log entries with optional filters. ``access``: only who may do or see what, and who changed it."""
    # Who signed in from where, what each person asked the warehouse, which secrets changed.
    require_permission(request, "manage_users")

    return query_audit_log(
        conn,
        limit=limit,
        user=user,
        action=action,
        resource=resource,
        access=access,
    )
