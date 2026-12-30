"""The people of a workspace: inviting them, what each may do, and what each may see."""

from __future__ import annotations

import re
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from havn.engine.audit import log_audit
from havn.engine.no_python import is_no_python
from havn.engine.wizard.access import ATTRIBUTE, is_simple_only
from havn.engine.wizard.sources import who_sees
from havn.server.deps import DbConn, get_auth_enabled, get_project_dir
from havn.server.deps import require_simple_permission as _require_permission
from havn.server.routes.simple.base import locale_of, require_enabled
from havn.server.routes.simple.settings import MAY
from havn.together import password_links
from havn.together.auth import (
    GIVEN_PASSWORD,
    MIN_PASSWORD_LENGTH,
    chose_own_password,
    create_user,
    is_password_of,
    list_users,
    make_password,
    set_user_attributes,
    update_user,
)
from havn.together.routes.auth import UpdateUserRequest, delete_user_endpoint, update_user_endpoint
from havn.together.routes.governance import AttributesUpdate, set_user_attributes_endpoint
from havn.together.sign_in import check_login_user_limit, invalidate_token_cache, release_rate_limit

router = APIRouter()


class InviteRequest(BaseModel):
    username: str = Field(default="", max_length=100)
    name: str | None = Field(default=None, max_length=200)
    may: Literal["see", "ask", "connect"] = "see"
    simple_only: bool = True


@router.post("/api/simple/people")
def invite_person(body: InviteRequest, request: Request, conn: DbConn):
    """Make a login for a person. The password is made here and is in this one answer, and nowhere else."""
    require_enabled()
    admin = _require_permission(request, "manage_users")

    if not get_auth_enabled():
        # The first login of a server is made at setup, as its administrator. One made here would take that place.
        raise HTTPException(409, "This server runs without logins")

    from havn.engine.wizard.copy import t

    username, locale = body.username.strip(), locale_of(request)
    key = ("invite.no_username" if not username else "invite.bad_username" if not re.fullmatch(r"[a-zA-Z0-9_.-]+", username)
           else "invite.taken" if any(u["username"].lower() == username.lower() for u in list_users(conn)) else None)
    if key:
        return JSONResponse(status_code=400, content={"field_errors": {"username": t(key, locale, username=username)}})
    password = make_password()
    conn.execute("BEGIN")
    try:
        # In one step, so there is never a moment when the login exists without its limit.
        create_user(conn, username, password, MAY[body.may], (body.name or "").strip() or None)
        set_user_attributes(conn, username, {GIVEN_PASSWORD: True, **({ATTRIBUTE: True} if body.simple_only else {})})
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    log_audit(conn, user=admin["username"], action="user_create", resource=username,
              detail=f"role={MAY[body.may]}" + (f" {ATTRIBUTE}=true" if body.simple_only else ""),
              ip_address=request.client.host if request.client else None)
    return {"username": username, "password": password}


@router.post("/api/simple/people/{username}/password-link")
def make_password_link(username: str, request: Request, conn: DbConn) -> dict:
    """A link for somebody who has forgotten their password. The key is in this one answer, and nowhere else."""
    require_enabled()
    admin = _require_permission(request, "manage_users")

    if not get_auth_enabled():
        raise HTTPException(409, "This server runs without logins")
    made = password_links.make(conn, username, admin["username"])
    if made is None:
        raise HTTPException(404, "There is no such person here")
    log_audit(conn, user=admin["username"], action="user_update", resource=username, detail="password link made",
              ip_address=request.client.host if request.client else None)
    # After the "#", where a browser keeps it to itself: it is in no log of a server on the way.
    return {"path": f"/simple/new-password#{made[0]}", "hours": password_links.HOURS}


class MayRequest(BaseModel):
    may: Literal["see", "ask", "connect"] | None = None
    #: Only the simple view, where nobody runs code of their own.
    simple_only: bool | None = None


@router.put("/api/simple/people/{username}")
def change_what_a_person_may(username: str, body: MayRequest, request: Request, conn: DbConn) -> dict:
    """What another person may do here. Your own access is changed by somebody else, so nobody locks themselves out."""
    require_enabled()
    admin = _require_permission(request, "manage_users")

    if username == admin["username"]:
        raise HTTPException(409, "Another administrator has to change what you may do")
    if body.simple_only is not None:
        kept = {k: v for k, v in (_limited_person(conn, username).get("attributes") or {}).items() if k != ATTRIBUTE}
        set_user_attributes_endpoint(request, username, AttributesUpdate(attributes={**kept, **({ATTRIBUTE: True} if body.simple_only else {})}), conn)
    if body.may is None:
        return {"status": "updated"}
    return update_user_endpoint(request, username, UpdateUserRequest(role=MAY[body.may]), conn)


class SeesRequest(BaseModel):
    table: str = Field(max_length=400)
    rows: Literal["all", "some", "none"]
    column: str | None = Field(default=None, max_length=200)
    #: As :func:`person_choices` labels them.
    values: list[str] = Field(default_factory=list, max_length=300)


def _limited_person(conn, username: str) -> dict:
    person = next((u for u in list_users(conn) if u["username"] == username), None)
    if person is None:
        raise HTTPException(404, "User not found")
    return person


def _sees_page(conn, person: dict, locale: str) -> dict:
    # Whoever runs code on the server reads its files, and an administrator is not limited by any policy.
    free = "connect" if person["role"] == "admin" else "code" if person["role"] == "editor" and not (is_simple_only(person) or is_no_python(person)) else None
    return {"username": person["username"], "name": person["display_name"] or person["username"], "free": free,
            **who_sees.page(conn, get_project_dir(), person, locale)}


@router.get("/api/simple/people/{username}/sees")
def what_a_person_sees(username: str, request: Request, conn: DbConn) -> dict:
    """Which rows of each source somebody sees."""
    require_enabled()
    _require_permission(request, "manage_users")
    return _sees_page(conn, _limited_person(conn, username), locale_of(request))


@router.get("/api/simple/people/{username}/sees/choices")
def person_choices(username: str, table: str, request: Request, conn: DbConn) -> dict:
    """The columns, with their values, that somebody's rows of ``table`` can be picked by."""
    require_enabled()
    _require_permission(request, "manage_users")

    known = who_sees.tables(conn, get_project_dir(), locale_of(request))
    if table not in known:
        raise HTTPException(404, "Table not found")
    return {"columns": [{**c, "values": [{"label": v["label"], "rows": v["rows"]} for v in c["values"]]}
                        for c in who_sees.choices(conn, table, known[table]["columns"])]}


@router.put("/api/simple/people/{username}/sees")
def decide_what_a_person_sees(username: str, body: SeesRequest, request: Request, conn: DbConn) -> dict:
    """Every row of a source, none of them, or those with one of some values. It holds in every place the person can read."""
    require_enabled()
    admin = _require_permission(request, "manage_users")

    person, locale = _limited_person(conn, username), locale_of(request)
    if person["role"] == "admin":
        raise HTTPException(409, "An administrator sees everything")
    known = who_sees.tables(conn, get_project_dir(), locale)
    if body.table not in known:
        raise HTTPException(404, "Table not found")
    rule: dict[str, Any] = {"rows": body.rows}
    if body.rows == "some":
        column = next((c for c in who_sees.choices(conn, body.table, known[body.table]["columns"]) if c["name"] == body.column), None)
        spelled = [s for v in (column or {}).get("values", []) if v["label"] in body.values for s in v["spelled"]]
        if not spelled:
            raise HTTPException(400, "Choose at least one value")
        rule.update(column=column["name"], values=spelled)
    who_sees.decide(conn, username, person["role"], body.table, rule, known, admin["username"])
    log_audit(conn, user=admin["username"], action="row_policy_person", resource=username,
              detail=f"{body.table}: {body.rows}{f' of {body.column}' if body.rows == 'some' else ''}")
    return _sees_page(conn, person, locale)


@router.delete("/api/simple/people/{username}")
def remove_a_person(username: str, request: Request, conn: DbConn) -> dict:
    """Take away somebody else's login. The answers and dashboards that person made stay."""
    require_enabled()
    admin = _require_permission(request, "manage_users")

    if username == admin["username"]:
        raise HTTPException(409, "Another administrator has to remove your login")
    return delete_user_endpoint(request, username, conn)


class PasswordRequest(BaseModel):
    current: str = Field(default="", max_length=500)
    new: str = Field(default="", max_length=500)


@router.put("/api/simple/password")
def change_own_password(body: PasswordRequest, request: Request, conn: DbConn):
    """A new password for whoever is signed in. Their other sessions end, and this one goes on."""
    require_enabled()
    user = _require_permission(request, "read")

    from havn.engine.wizard.copy import t

    if not get_auth_enabled():
        raise HTTPException(409, "This server runs without logins")
    username, locale = user["username"], locale_of(request)
    if len(body.new) < MIN_PASSWORD_LENGTH:
        return JSONResponse(status_code=400, content={"field_errors": {
            "new": t("password.short", locale, least=MIN_PASSWORD_LENGTH)}})
    guesses = check_login_user_limit(username, request.client.host if request.client else None)
    if not is_password_of(conn, username, body.current):
        return JSONResponse(status_code=400, content={"field_errors": {"current": t("password.wrong", locale)}})
    release_rate_limit(guesses)
    token = request.headers.get("authorization", "").removeprefix("Bearer ") or None
    update_user(conn, username, password=body.new, keep_token=token)
    chose_own_password(conn, username)
    invalidate_token_cache()
    log_audit(conn, user=username, action="user_update", resource=username, detail="password=changed",
              ip_address=request.client.host if request.client else None)
    return {"status": "updated"}
