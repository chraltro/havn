"""Audit log endpoint."""

from __future__ import annotations

from fastapi import APIRouter, Request

from havn.server.deps import DbConn, PageLimit, _require_permission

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
    _require_permission(request, "manage_users")
    from havn.engine.audit import query_audit_log

    return query_audit_log(
        conn,
        limit=limit,
        user=user,
        action=action,
        resource=resource,
        access=access,
    )
