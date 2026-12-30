"""Authentication, user management, and secrets endpoints."""

from __future__ import annotations

import logging
import threading

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

logger = logging.getLogger("havn.server")

from havn.engine.auth import MIN_PASSWORD_LENGTH
from havn.server.deps import (
    DbConn,
    _check_login_user_limit,
    _check_rate_limit,
    _get_project_dir,
    _release_rate_limit,
    _require_permission,
    _require_user,
    _get_auth_enabled,
    _get_config,
)

router = APIRouter()


# --- Pydantic models ---


class LoginRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=100)
    # No MIN_PASSWORD_LENGTH here: users created under the older 4-character
    # rule must still be able to sign in.
    password: str = Field(..., min_length=1, max_length=500)


class CreateUserRequest(BaseModel):
    username: str = Field(
        ..., min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_.-]+$"
    )
    password: str = Field(..., min_length=MIN_PASSWORD_LENGTH, max_length=500)
    role: str = Field(default="viewer", pattern=r"^(admin|editor|viewer)$")
    display_name: str | None = Field(default=None, max_length=200)
    #: For an editor: SQL only (engine/no_python.py).
    no_python: bool = False


class NewUserRequest(CreateUserRequest):
    #: Left out: one is made here, and is in the answer to this one request.
    password: str | None = Field(default=None, min_length=MIN_PASSWORD_LENGTH, max_length=500)
    #: Kept to the simple view (engine/wizard/access.py).
    simple_only: bool = False


class SetupRequest(CreateUserRequest):
    setup_code: str | None = Field(default=None, max_length=500)


class UpdateUserRequest(BaseModel):
    role: str | None = Field(default=None, pattern=r"^(admin|editor|viewer)$")
    password: str | None = Field(default=None, min_length=MIN_PASSWORD_LENGTH, max_length=500)
    display_name: str | None = Field(default=None, max_length=200)
    #: Whether an editor is kept from Python (engine/no_python.py). None leaves it as it is.
    no_python: bool | None = None


class TokenRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=60)
    days: int = Field(default=90, ge=1, le=365)
    password: str = Field(..., max_length=500)


class NewPasswordRequest(BaseModel):
    key: str = Field(..., min_length=1, max_length=200)
    #: Without one, the answer is only who the link is for.
    password: str | None = Field(default=None, min_length=MIN_PASSWORD_LENGTH, max_length=500)


class SetSecretRequest(BaseModel):
    key: str = Field(
        ..., min_length=1, max_length=200, pattern=r"^[A-Za-z_][A-Za-z0-9_]*$"
    )
    value: str = Field(..., max_length=10_000)


# --- Auth endpoints ---


@router.post("/api/auth/login")
def login(request: Request, req: LoginRequest, conn: DbConn) -> dict:
    """Authenticate and get a token (rate-limited)."""
    client_ip = request.client.host if request.client else "unknown"
    _check_rate_limit(f"login:{client_ip}")
    # Keyed on the typed username before any lookup, and answered with the
    # same 429, so it says nothing about whether the username exists.
    user_key = _check_login_user_limit(req.username, client_ip)
    from havn.engine.auth import authenticate, name_as_stored

    username = name_as_stored(conn, req.username)
    token = authenticate(conn, username, req.password)
    if token:
        _release_rate_limit(user_key)
    # Audit login attempt
    try:
        from havn.engine.audit import log_audit

        if token:
            log_audit(
                conn,
                user=username,
                action="login",
                resource="auth",
                detail="success",
                ip_address=client_ip,
            )
        else:
            log_audit(
                conn,
                user=req.username,
                action="auth_failed",
                resource="login",
                detail="Invalid credentials",
                ip_address=client_ip,
            )
    except Exception:
        pass  # don't break login on audit failure
    if not token:
        raise HTTPException(401, "Invalid credentials")
    return {"token": token, "username": username}


@router.post("/api/auth/new-password")
def new_password(request: Request, req: NewPasswordRequest, conn: DbConn) -> dict:
    """Choose a new password with a link from an administrator (:mod:`havn.engine.password_links`), and sign in with it."""
    if not _get_auth_enabled():
        raise HTTPException(404, "This server runs without logins")
    client_ip = request.client.host if request.client else "unknown"
    _check_rate_limit(f"new-password:{client_ip}")
    from havn.engine import password_links
    from havn.engine.audit import log_audit
    from havn.engine.auth import authenticate
    from havn.server.deps import invalidate_token_cache

    username = password_links.whose(conn, req.key) if req.password is None else password_links.use(conn, req.key, req.password)
    if username is None:
        raise HTTPException(410, "The link has been used or is too old")
    if req.password is None:
        return {"username": username}
    invalidate_token_cache()
    log_audit(conn, user=username, action="user_update", resource=username, detail="password=changed with a link", ip_address=client_ip)
    return {"username": username, "token": authenticate(conn, username, req.password)}


def _account(request: Request) -> dict:
    """The person asking, when they have an account that tokens can be made for."""
    user = _require_user(request)
    if user.get("agent"):
        raise HTTPException(403, "The assistant can only read here")
    if not _get_auth_enabled() or user.get("command_line"):
        raise HTTPException(400, "This server has no sign-in, so nothing needs a token" if not _get_auth_enabled()
                            else "Sign in as yourself to make a token")
    return user


class OwnPassword(BaseModel):
    password: str = Field(..., max_length=500)
    new: str = Field(..., min_length=MIN_PASSWORD_LENGTH, max_length=500)


@router.put("/api/auth/password")
def change_password(request: Request, req: OwnPassword, conn: DbConn) -> dict:
    """A new password for whoever is signed in. Their other sessions and their tokens end, and this session goes on."""
    user = _account(request)
    from havn.engine.audit import log_audit
    from havn.engine.auth import is_password_of, update_user
    from havn.server.deps import invalidate_token_cache

    client_ip = request.client.host if request.client else None
    guesses = _check_login_user_limit(user["username"], client_ip)
    if not is_password_of(conn, user["username"], req.password):
        raise HTTPException(403, "That is not your password")
    _release_rate_limit(guesses)
    token = request.headers.get("authorization", "").removeprefix("Bearer ") or None
    update_user(conn, user["username"], password=req.new, keep_token=token)
    invalidate_token_cache()
    log_audit(conn, user=user["username"], action="user_update", resource=user["username"], detail="password=changed", ip_address=client_ip)
    return {"status": "updated"}


def _log_token(conn, request: Request, user: dict, action: str, name: str) -> None:
    try:
        from havn.engine.audit import log_audit

        log_audit(conn, user=user["username"], action=action, resource="token", detail=name,
                  ip_address=request.client.host if request.client else None)
    except Exception:
        pass


@router.get("/api/auth/tokens")
def list_tokens(request: Request, conn: DbConn) -> list[dict]:
    """The tokens you have made for programs. Their text is not kept."""
    from havn.engine.auth import list_own_tokens

    return list_own_tokens(conn, _account(request)["username"])


@router.post("/api/auth/tokens")
def create_token(request: Request, req: TokenRequest, conn: DbConn) -> dict:
    """Make a token for a program that works as you. The answer is the only time it can be read.

    Your password is asked for, so a session somebody else got hold of cannot
    be made to last longer.
    """
    user = _account(request)
    from havn.engine.auth import create_own_token, is_password_of

    client_ip = request.client.host if request.client else "unknown"
    _check_rate_limit(f"login:{client_ip}")
    user_key = _check_login_user_limit(user["username"], client_ip)
    if not is_password_of(conn, user["username"], req.password):
        _log_token(conn, request, user, "auth_failed", "Wrong password when making a token")
        raise HTTPException(403, "That is not your password")
    _release_rate_limit(user_key)
    try:
        made = create_own_token(conn, user["username"], req.name, req.days)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    _log_token(conn, request, user, "token_created", made["name"])
    return made


@router.delete("/api/auth/tokens/{token_id}")
def withdraw_token(request: Request, token_id: str, conn: DbConn) -> dict:
    """Withdraw one of your tokens. Programs that use it are refused at once."""
    user = _account(request)
    from havn.engine.auth import withdraw_own_token
    from havn.server.deps import invalidate_token_cache

    name = withdraw_own_token(conn, user["username"], token_id)
    if name is None:
        raise HTTPException(404, "You have no such token")
    invalidate_token_cache()
    _log_token(conn, request, user, "token_withdrawn", name)
    return {"status": "withdrawn", "name": name}


@router.get("/api/auth/me")
def get_current_user(request: Request) -> dict:
    """Get current authenticated user."""
    return _require_user(request)


@router.get("/api/auth/status")
def get_auth_status(conn: DbConn) -> dict:
    """Check if auth is enabled and if initial setup is needed."""
    if not _get_auth_enabled():
        return {"auth_enabled": False, "needs_setup": False}
    from havn.engine.auth import has_any_users
    from havn.server import setup_guard

    guard = setup_guard.current()
    needs_setup = not guard.closed and not has_any_users(conn)
    status = {"auth_enabled": True, "needs_setup": needs_setup}
    if needs_setup and guard.code is not None:
        status["setup_code_required"] = True
    return status


# Serialises first-run setup: without it two concurrent calls could both see an
# empty users table and both create an admin. The server is the only process
# writing the warehouse (DuckDB holds a file lock), so a process lock suffices.
_setup_lock = threading.Lock()


@router.post("/api/auth/setup")
def initial_setup(request: Request, req: SetupRequest, conn: DbConn) -> dict:
    """Create the first admin user (only works when no users exist)."""
    # Without --auth there is nothing to set up, and /api/auth/status says so,
    # so this endpoint is closed rather than left as an unauthenticated way
    # to create the first admin. It does not stop accounts being made on such
    # a server: with auth off every caller counts as an admin, so POST
    # /api/users and PUT /api/users/{username} create and change accounts
    # (and passwords) that take effect the day --auth is turned on. That is
    # by design: whoever can reach a server without --auth already controls
    # it, and tests manage users through these endpoints with auth off.
    if not _get_auth_enabled():
        raise HTTPException(400, "Authentication is not enabled on this server")
    client_ip = request.client.host if request.client else "unknown"
    _check_rate_limit(f"setup:{client_ip}")
    from havn.engine.auth import authenticate, create_user, has_any_users
    from havn.server import setup_guard

    guard = setup_guard.current()
    if guard.closed:
        raise HTTPException(403, "Setup is turned off on this server")
    with _setup_lock:
        if has_any_users(conn):
            raise HTTPException(400, "Setup already completed")
        if not guard.accepts(req.setup_code):
            logger.warning("Setup refused for %s: the setup code is missing or wrong", client_ip)
            raise HTTPException(403, "The setup code is missing or wrong")
        create_user(conn, req.username, req.password, "admin", req.display_name)
        _log(conn, request, req.username, "user_create", req.username, "role=admin (the first user)")
    token = authenticate(conn, req.username, req.password)
    return {"token": token, "username": req.username, "role": "admin"}


# --- User management ---


def _log(conn, request: Request, who: str, action: str, resource: str, detail: str) -> None:
    from havn.engine.audit import log_audit

    try:
        log_audit(conn, user=who, action=action, resource=resource, detail=detail,
                  ip_address=request.client.host if request.client else None)
    except Exception:
        logger.warning("Could not write %s to the audit log", action, exc_info=True)


@router.get("/api/users")
def list_users(request: Request, conn: DbConn) -> list[dict]:
    """List all users (admin only)."""
    _require_permission(request, "manage_users")
    from havn.engine.auth import list_users as _list_users

    return _list_users(conn)


def _keep_from_python(conn, username: str, kept: bool) -> None:
    from havn.engine.auth import list_users, set_user_attributes
    from havn.engine.no_python import ATTRIBUTE

    has = next((u["attributes"] for u in list_users(conn) if u["username"] == username), {})
    rest = {k: v for k, v in has.items() if k != ATTRIBUTE}
    if kept or rest != has:
        set_user_attributes(conn, username, {**rest, ATTRIBUTE: True} if kept else rest)


@router.post("/api/users")
def create_user_endpoint(
    request: Request, req: NewUserRequest, conn: DbConn
) -> dict:
    """Create a new user (admin only)."""
    admin = _require_permission(request, "manage_users")
    from havn.engine.auth import create_user, make_password, set_user_attributes
    from havn.engine.no_python import ATTRIBUTE
    from havn.engine.wizard.access import ATTRIBUTE as SIMPLE_ONLY

    limits = {**({ATTRIBUTE: True} if req.no_python else {}), **({SIMPLE_ONLY: True} if req.simple_only else {})}
    password = req.password or make_password()
    # In one step, so there is never a moment when the login exists without its limits.
    conn.execute("BEGIN")
    try:
        result = create_user(conn, req.username, password, req.role, (req.display_name or "").strip() or None)
        if limits:
            set_user_attributes(conn, req.username, limits)
        conn.execute("COMMIT")
    except ValueError as e:
        conn.execute("ROLLBACK")
        raise HTTPException(400, str(e))
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    _log(conn, request, admin["username"], "user_create", req.username,
         " ".join([f"role={req.role}", *(f"{k}=true" for k in limits)]))
    if req.password:
        return result
    link = _link_for(conn, req.username, admin["username"])
    return {**result, "link": link} if link else {**result, "password": password}


def _link_for(conn, username: str, made_by: str) -> dict | None:
    """Where somebody new chooses a password. None when the page for it, which is in the simple view, is closed."""
    from havn.engine import password_links
    from havn.engine.wizard.config import load_wizard_config

    if not _get_auth_enabled() or not load_wizard_config(_get_config()).enabled:
        return None
    made = password_links.make(conn, username, made_by)
    # After the "#", where a browser keeps it to itself.
    return {"path": f"/simple/new-password#{made[0]}", "hours": password_links.HOURS} if made else None


def _role_of(conn, username: str) -> str | None:
    from havn.engine.auth import list_users

    return next((u["role"] for u in list_users(conn) if u["username"] == username), None)


@router.put("/api/users/{username}")
def update_user_endpoint(
    request: Request, username: str, req: UpdateUserRequest, conn: DbConn
) -> dict:
    """Update a user (admin only)."""
    admin = _require_permission(request, "manage_users")
    from havn.engine.auth import LastAdminError, update_user
    from havn.server.deps import invalidate_token_cache

    # A password change ends every session of that user (update_user does
    # it). An admin changing their own password keeps the session making this
    # request, so they are not signed out mid-action; their other sessions end.
    keep_token = None
    was = _role_of(conn, username)
    if req.password and username == admin["username"]:
        auth_header = request.headers.get("authorization", "")
        if auth_header.startswith("Bearer "):
            keep_token = auth_header[7:]
    try:
        found = update_user(
            conn, username, req.role, req.password, req.display_name, keep_token=keep_token
        )
        if not found:
            raise HTTPException(404, f"User '{username}' not found")
        if req.no_python is not None:
            _keep_from_python(conn, username, req.no_python)
        # Clear the token cache so a role change, or the sessions a password
        # change revoked, take effect now rather than after the 30 s TTL.
        invalidate_token_cache()
        changes = []
        if req.role:
            changes.append(f"role={req.role} (was {was})")
        if req.password:
            changes.append("password=changed")
        if req.no_python is not None:
            changes.append(f"no_python={str(req.no_python).lower()}")
        if req.display_name is not None:
            changes.append(f"display_name={req.display_name}")
        _log(conn, request, admin["username"], "user_update", username, ", ".join(changes) or "no changes")
        return {"status": "updated"}
    except LastAdminError as e:
        raise HTTPException(409, str(e)) from e
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.delete("/api/users/{username}")
def delete_user_endpoint(request: Request, username: str, conn: DbConn) -> dict:
    """Delete a user (admin only)."""
    admin = _require_permission(request, "manage_users")
    from havn.engine.auth import LastAdminError, delete_user
    from havn.server.deps import invalidate_token_cache

    was = _role_of(conn, username)
    try:
        found = delete_user(conn, username)
    except LastAdminError as e:
        raise HTTPException(409, str(e)) from e
    if not found:
        raise HTTPException(404, f"User '{username}' not found")
    invalidate_token_cache()
    from havn.engine import query_store
    from havn.server.deps import _get_project_dir

    query_store.remove_person(_get_project_dir(), username)
    _log(conn, request, admin["username"], "user_delete", username, f"was {was}")
    return {"status": "deleted"}


# --- Secrets management ---


@router.get("/api/secrets")
def list_secrets(request: Request, conn: DbConn) -> list[dict]:
    """The names of the secrets, whether each is set, and who set it last and when. Never a value."""
    _require_permission(request, "manage_secrets")
    from havn.engine.audit import query_audit_log
    from havn.engine.secrets import list_secrets as _list_secrets

    secrets = _list_secrets(_get_project_dir())
    last: dict[str, dict] = {}
    for entry in query_audit_log(conn, limit=1000, action="secret_change"):
        last.setdefault(entry["resource"], entry)
    for secret in secrets:
        entry = last.get(secret["key"]) or {}
        secret["changed_by"], secret["changed_at"] = entry.get("user"), entry.get("timestamp")
    return secrets


@router.post("/api/secrets")
def set_secret(request: Request, req: SetSecretRequest, conn: DbConn) -> dict:
    """Set or update a secret."""
    admin = _require_permission(request, "manage_secrets")
    from havn.engine.secrets import set_secret as _set_secret

    try:
        _set_secret(_get_project_dir(), req.key, req.value)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    try:
        from havn.engine.audit import log_audit

        client_ip = request.client.host if request.client else None
        log_audit(
            conn,
            user=admin["username"],
            action="secret_change",
            resource=req.key,
            detail="secret set/updated",
            ip_address=client_ip,
        )
    except Exception:
        pass
    return {"status": "set", "key": req.key}


@router.delete("/api/secrets/{key}")
def delete_secret(request: Request, key: str, conn: DbConn) -> dict:
    """Delete a secret."""
    admin = _require_permission(request, "manage_secrets")
    from havn.engine.secrets import delete_secret as _delete_secret

    found = _delete_secret(_get_project_dir(), key)
    if not found:
        raise HTTPException(404, f"Secret '{key}' not found")
    try:
        from havn.engine.audit import log_audit

        client_ip = request.client.host if request.client else None
        log_audit(
            conn,
            user=admin["username"],
            action="secret_change",
            resource=key,
            detail="secret deleted",
            ip_address=client_ip,
        )
    except Exception:
        pass
    return {"status": "deleted", "key": key}
