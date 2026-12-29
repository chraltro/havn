"""The company's look and the others that are saved: colours, a font and how amounts are written."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from havn.server.deps import DbConn, _get_project_dir
from havn.server.deps import _require_simple_permission as _require_permission

router = APIRouter()


class Look(BaseModel):
    #: What engine/looks.py `checked` reads.
    look: dict
    #: The one it takes the place of; a new one without.
    id: str | None = Field(default=None, max_length=100)
    #: Make it the company's as well.
    company: bool = False


class Company(BaseModel):
    #: None for how havn itself looks.
    id: str | None = Field(default=None, max_length=100)


class ThemeFile(BaseModel):
    text: str = Field(max_length=2_000_000)


def _shown(user: dict) -> dict:
    from havn.engine import looks
    from havn.engine.auth import has_permission

    now = looks.load(_get_project_dir())
    role = user.get("role", "viewer")
    return {"company": now["company"], "looks": [{**look, "id": i, "palette": looks.palette(look.get("colors") or [])} for i, look in now["looks"].items()],
            "can": {"save": has_permission(role, "write"), "company": has_permission(role, "manage_users")}}


def _said(request: Request, error: Exception) -> HTTPException:
    from havn.engine.wizard.copy import t
    from havn.server.routes.simple import _locale

    return HTTPException(400, t(f"looks.{error}", _locale(request)))


def _changing(request: Request, *, company: bool) -> dict:
    """The one who changes it. What the company looks like is for an administrator, as its logo is."""
    return _require_permission(request, "manage_users" if company else "write")


def _audit(conn, request: Request, user: dict, detail: str) -> None:
    from havn.engine.audit import log_audit

    log_audit(conn, user=str(user.get("username") or "local"), action="look_changed", resource="simple/looks", detail=detail,
              ip_address=request.client.host if request.client else None)


@router.get("/api/simple/looks")
def list_looks(request: Request) -> dict:
    return _shown(_require_permission(request, "read"))


@router.put("/api/simple/looks")
def save_look(body: Look, request: Request, conn: DbConn) -> dict:
    from havn.engine import looks

    project_dir = _get_project_dir()
    user = _changing(request, company=body.company or (body.id is not None and body.id == looks.load(project_dir)["company"]))
    try:
        look_id, _ = looks.save(project_dir, body.look, body.id)
        if body.company:
            looks.choose(project_dir, look_id)
    except looks.LookError as e:
        raise _said(request, e)
    _audit(conn, request, user, f"saved={look_id}{' company' if body.company else ''}")
    return {**_shown(user), "id": look_id}


@router.put("/api/simple/looks/company")
def choose_look(body: Company, request: Request, conn: DbConn) -> dict:
    from havn.engine import looks

    user = _changing(request, company=True)
    try:
        looks.choose(_get_project_dir(), body.id)
    except looks.LookError as e:
        raise _said(request, e)
    _audit(conn, request, user, f"company={body.id or 'none'}")
    return _shown(user)


@router.delete("/api/simple/looks/{look_id}")
def delete_look(look_id: str, request: Request, conn: DbConn) -> dict:
    """A dashboard that names it stands on the company's from then on."""
    from havn.engine import looks

    project_dir = _get_project_dir()
    user = _changing(request, company=look_id == looks.load(project_dir)["company"])
    looks.delete(project_dir, look_id)
    _audit(conn, request, user, f"deleted={look_id}")
    return _shown(user)


@router.post("/api/simple/looks/read")
def read_theme_file(body: ThemeFile, request: Request) -> dict:
    """What a theme file from Power BI says, and what of it has no place here. Nothing is saved."""
    _require_permission(request, "write")
    from havn.engine import looks

    try:
        look, left_out = looks.read_power_bi(body.text)
    except looks.LookError as e:
        raise _said(request, e)
    return {"look": {**look, "palette": looks.palette(look.get("colors") or [])}, "left_out": left_out}
