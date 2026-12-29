"""Masking policy CRUD endpoints (admin-only)."""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from havn.server.deps import DbConn, _get_project_dir, _require_permission

logger = logging.getLogger("havn.server")

router = APIRouter()

# Changing a policy changes what every non-exempt user sees, so it is an
# access-control decision like managing users. Making it admin-only keeps an
# editor from switching masking off for viewers through these endpoints. It
# does not make masking a boundary against editors themselves: an editor can
# still read raw data by other means (running Python scripts and notebooks,
# exporting the warehouse via /v1/export/duckdb). Masking protects viewers.
MANAGE_MASKING_PERMISSION = "manage_users"


# --- Pydantic models ---


_VALID_METHODS = (
    "hash|redact|null|partial|email|phone|credit_card|first_initial"
    "|ip_address|range|noise|date_shift|truncate|consistent_hash"
)
_METHOD_RE = rf"^({_VALID_METHODS})$"


class PolicyCreate(BaseModel):
    schema_name: str = Field(..., min_length=1)
    table_name: str = Field(..., min_length=1)
    column_name: str = Field(..., min_length=1)
    method: str = Field(..., pattern=_METHOD_RE)
    method_config: dict | None = None
    condition_column: str | None = None
    condition_value: str | None = None
    exempted_roles: list[str] | None = None
    exempted_users: list[str] | None = Field(None, max_length=200)


class PolicyUpdate(BaseModel):
    schema_name: str | None = None
    table_name: str | None = None
    column_name: str | None = None
    method: str | None = Field(default=None, pattern=_METHOD_RE)
    method_config: dict | None = None
    condition_column: str | None = None
    condition_value: str | None = None
    exempted_roles: list[str] | None = None
    exempted_users: list[str] | None = Field(None, max_length=200)
    #: Only for a policy from the simple view: whether people see the column on its pages, or the language model alone is kept from it.
    people_see: bool | None = None


# --- Endpoints ---


def _column_of(policy: dict) -> str:
    return f"{policy['schema_name']}.{policy['table_name']}.{policy['column_name']}"


def _shown_to(policy: dict) -> str:
    """Who the policy leaves out, for the audit log."""
    who = policy["exempted_roles"] + policy["exempted_users"]
    return f", exempt: {', '.join(who) or 'nobody'}"


@router.get("/api/masking/methods")
def list_methods(request: Request) -> list[dict]:
    """Return available masking methods with descriptions and config schemas."""
    _require_permission(request, "read")
    from havn.engine.masking import list_masking_methods

    return list_masking_methods()


@router.get("/api/masking/policies")
def list_policies(request: Request, conn: DbConn) -> list[dict]:
    """List all masking policies, each with the columns further down it also hides.

    ``people_see`` is on the ones made in the simple view: whether people read the column on the pages there.
    """
    _require_permission(request, "write")
    from havn.engine.ai.gate import seen_by_people
    from havn.engine.governance.catalog import get_snapshot, mask_reach
    from havn.engine.masking import SIMPLE_VIEW
    from havn.engine.masking import list_policies as _list

    policies = _list(conn)
    if not policies:
        return policies
    shown = seen_by_people(conn, [p for p in policies if p["origin"] == SIMPLE_VIEW])
    policies = [{**p, "people_see": p["id"] in shown} if p["origin"] == SIMPLE_VIEW else p for p in policies]
    try:
        snapshot = get_snapshot(conn, _get_project_dir())
    except Exception:
        logger.warning("Where the masking policies reach could not be worked out", exc_info=True)
        return policies
    return [{**p, **mask_reach(snapshot, p)} for p in policies]


@router.post("/api/masking/policies")
def create_policy(request: Request, req: PolicyCreate, conn: DbConn) -> dict:
    """Create a new masking policy (admin-only).

    When auth is disabled, the default of ``exempted_roles=["admin"]`` would
    make the policy silently inert for the local user (who is admin in
    no-auth mode). To prevent that footgun, when ``exempted_roles`` is not
    provided AND auth is disabled, default to ``[]`` so the policy actually
    masks for the caller.
    """
    user = _require_permission(request, MANAGE_MASKING_PERMISSION)
    from havn.engine.masking import create_policy as _create, missing_target
    from havn.server import app as _server_app

    exempted = req.exempted_roles
    if exempted is None and not getattr(_server_app, "AUTH_ENABLED", False):
        exempted = []

    try:
        result = _create(
            conn,
            schema_name=req.schema_name,
            table_name=req.table_name,
            column_name=req.column_name,
            method=req.method,
            method_config=req.method_config,
            condition_column=req.condition_column,
            condition_value=req.condition_value,
            exempted_roles=exempted,
            exempted_users=req.exempted_users,
        )
        try:
            from havn.engine.audit import log_audit

            client_ip = request.client.host if request.client else None
            log_audit(
                conn,
                user=user["username"],
                action="masking_policy_create",
                resource=f"{req.schema_name}.{req.table_name}.{req.column_name}",
                detail=f"method={req.method}{_shown_to(result)}",
                ip_address=client_ip,
            )
        except Exception:
            pass
        return {**result, "warning": missing_target(conn, req.schema_name, req.table_name, req.column_name)}
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/api/masking/policies/{policy_id}")
def get_policy(request: Request, policy_id: str, conn: DbConn) -> dict:
    """Get a single masking policy by ID."""
    _require_permission(request, "write")
    from havn.engine.masking import get_policy as _get

    policy = _get(conn, policy_id)
    if not policy:
        raise HTTPException(404, "Policy not found")
    return policy


@router.put("/api/masking/policies/{policy_id}")
def update_policy(request: Request, policy_id: str, req: PolicyUpdate, conn: DbConn) -> dict:
    """Update a masking policy."""
    user = _require_permission(request, MANAGE_MASKING_PERMISSION)
    from havn.engine.masking import get_policy as _get
    from havn.engine.masking import update_policy as _update

    updates = req.model_dump(exclude_none=True)
    if not updates:
        raise HTTPException(400, "No fields to update")
    before = _get(conn, policy_id)
    from havn.engine.ai.gate import PEOPLE
    from havn.engine.masking import SIMPLE_VIEW

    people = updates.pop("people_see", None)
    if before and before["origin"] == SIMPLE_VIEW:
        was = before["method_config"] or {}
        if people is None:
            people = was.get(PEOPLE)
        if people is not None and (people != was.get(PEOPLE) or "method_config" in updates):
            # Another method has settings of its own. Who sees the column is not one of them.
            updates["method_config"] = {**updates.get("method_config", was), PEOPLE: people}
    elif people is not None:
        raise HTTPException(400, "Only a policy from the simple view tells people and the language model apart")
    try:
        result = _update(conn, policy_id, **updates)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if not result:
        raise HTTPException(404, "Policy not found")
    try:
        from havn.engine.audit import log_audit

        client_ip = request.client.host if request.client else None
        log_audit(
            conn,
            user=user["username"],
            action="masking_policy_update",
            resource=_column_of(result),
            detail=f"method={result['method']}" + (f" (was {before['method']})" if before and before["method"] != result["method"] else "")
            + f", updated fields: {', '.join(updates.keys())}"
            + (_shown_to(result) if {"exempted_roles", "exempted_users"} & set(updates) else ""),
            ip_address=client_ip,
        )
    except Exception:
        pass
    return result


@router.delete("/api/masking/policies/{policy_id}")
def delete_policy(request: Request, policy_id: str, conn: DbConn) -> dict:
    """Delete a masking policy."""
    user = _require_permission(request, MANAGE_MASKING_PERMISSION)
    from havn.engine.masking import delete_policy as _delete
    from havn.engine.masking import get_policy as _get

    before = _get(conn, policy_id)
    if not _delete(conn, policy_id):
        raise HTTPException(404, "Policy not found")
    try:
        from havn.engine.audit import log_audit

        client_ip = request.client.host if request.client else None
        log_audit(
            conn,
            user=user["username"],
            action="masking_policy_delete",
            resource=_column_of(before) if before else f"policy_id={policy_id}",
            detail="policy deleted" + (f", was {before['method']}" if before else ""),
            ip_address=client_ip,
        )
    except Exception:
        pass
    return {"status": "deleted", "id": policy_id}
