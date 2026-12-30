"""What tests/people.py passes on to the tests, and the addresses the tests make their people with."""
from __future__ import annotations

import json
import secrets
import sys

from fastapi import APIRouter, HTTPException, Request

from havn.engine.audit import NoLog
from havn.engine.database import ensure_meta_table, meta_column_exists
from havn.engine.people import OnePerson
from havn.engine.row_policies import create_row_policy, delete_row_policy
from havn.server.deps import DbConn, get_write_queue, require_permission

router = APIRouter()
_COLUMNS = "username, role, display_name, attributes"


def _user(row: tuple) -> dict:
    return {"username": row[0], "role": row[1], "display_name": row[2], "attributes": json.loads(row[3] or "{}")}


def create_user(conn, username: str, password: str, role: str = "viewer", display_name: str | None = None) -> dict:
    ensure_meta_table(conn)
    conn.execute("INSERT INTO _havn.users (username, password_hash, password_salt, role, display_name) "
                 "VALUES (?, ?, '', ?, ?)", [username, password, role, display_name or username])
    return {"username": username, "role": role, "display_name": display_name or username}


def authenticate(conn, username: str, password: str) -> str | None:
    if not conn.execute("SELECT 1 FROM _havn.users WHERE username = ? AND password_hash = ?", [username, password]).fetchall():
        return None
    token = secrets.token_hex(16)
    conn.execute("INSERT INTO _havn.tokens (token, username) VALUES (?, ?)", [token, username])
    return token


def set_user_attributes(conn, username: str, attributes: dict) -> dict:
    conn.execute("UPDATE _havn.users SET attributes = ? WHERE username = ?", [json.dumps(attributes), username])
    return attributes


def update_user(conn, username: str, role: str | None = None, display_name: str | None = None) -> None:
    conn.execute("UPDATE _havn.users SET role = coalesce(?, role), display_name = coalesce(?, display_name) "
                 "WHERE username = ?", [role, display_name, username])


def delete_user(conn, username: str) -> None:
    for table in ("tokens", "users"):
        conn.execute(f"DELETE FROM _havn.{table} WHERE username = ?", [username])


def query_audit_log(conn, limit: int = 100, user: str | None = None, action: str | None = None,
                    resource: str | None = None) -> list[dict]:
    """What the log was told, the last first."""
    ensure_meta_table(conn)
    names = ("id", "user", "action", "resource", "detail", "ip_address", "timestamp")
    rows = conn.execute(f'SELECT {", ".join(chr(34) + n + chr(34) for n in names)} FROM _havn.audit_log ORDER BY id DESC').fetchall()
    said = [dict(zip(names, row, strict=True)) for row in rows]
    return [e for e in said if user in (None, e["user"]) and action in (None, e["action"])
            and (resource or "").lower() in e["resource"].lower()][:limit]


def forget() -> None:
    """Nothing is remembered about anybody between two requests."""


class _People(OnePerson):
    def signs_in(self) -> bool:
        server = sys.modules.get("havn.server.app")
        return server is not None and server.AUTH_ENABLED

    def sign_in_status(self, conn) -> dict:
        return {"auth_enabled": self.signs_in(), "needs_setup": self.signs_in() and not self.any(conn)}

    def by_token(self, token: str) -> dict | None:
        cursor = get_write_queue().cursor()
        try:
            found = cursor.execute(f"SELECT {_COLUMNS} FROM _havn.users WHERE username = "
                                   "(SELECT username FROM _havn.tokens WHERE token = ?)", [token]).fetchall()
        finally:
            cursor.close()
        return _user(found[0]) if found else None

    def everybody(self, conn) -> list[dict]:
        ensure_meta_table(conn)
        return [{**_user(row), "created_at": None, "last_login": None}
                for row in conn.execute(f"SELECT {_COLUMNS} FROM _havn.users ORDER BY created_at").fetchall()]

    def person(self, conn, username: str) -> dict | None:
        if not meta_column_exists(conn, "users", "attributes"):
            return None
        found = conn.execute(f"SELECT {_COLUMNS} FROM _havn.users WHERE username = ?", [username]).fetchall()
        return _user(found[0]) if found else None

    def any(self, conn) -> bool:
        return meta_column_exists(conn, "users") and bool(conn.execute("SELECT 1 FROM _havn.users LIMIT 1").fetchall())


class _Log(NoLog):
    def write(self, conn, user, action, resource, detail=None, ip_address=None) -> None:
        ensure_meta_table(conn)
        conn.execute('INSERT INTO _havn.audit_log ("user", action, resource, detail, ip_address) VALUES (?, ?, ?, ?, ?)',
                     [user, action, resource, detail, ip_address])

    def last(self, conn, action: str) -> dict[str, dict]:
        found: dict[str, dict] = {}
        for entry in query_audit_log(conn, action=action, limit=1000):
            found.setdefault(entry["resource"], {**entry, "timestamp": str(entry["timestamp"])})
        return found


PEOPLE, LOG = _People(), _Log()


@router.post("/api/auth/setup")
def setup(body: dict, conn: DbConn) -> dict:
    if PEOPLE.any(conn):
        raise HTTPException(403, "There are people here already")
    create_user(conn, body["username"], body["password"], "admin", body.get("display_name"))
    return login(body, conn)


@router.post("/api/auth/login")
def login(body: dict, conn: DbConn) -> dict:
    token = authenticate(conn, body["username"], body["password"])
    if not token:
        raise HTTPException(401, "Invalid credentials")
    return {"token": token, "username": body["username"]}


@router.get("/api/users")
def everybody(request: Request, conn: DbConn) -> list[dict]:
    require_permission(request, "manage_users")
    return PEOPLE.everybody(conn)


@router.post("/api/users")
def add(request: Request, body: dict, conn: DbConn) -> dict:
    require_permission(request, "manage_users")
    made = create_user(conn, body["username"], body["password"], body.get("role", "viewer"), body.get("display_name"))
    set_user_attributes(conn, made["username"], {k: True for k in ("simple_only", "no_python") if body.get(k)})
    return made


@router.put("/api/users/{username}")
def change(request: Request, username: str, body: dict, conn: DbConn) -> dict:
    require_permission(request, "manage_users")
    update_user(conn, username, body.get("role"), body.get("display_name"))
    if body.get("password"):
        conn.execute("UPDATE _havn.users SET password_hash = ? WHERE username = ?", [body["password"], username])
        conn.execute("DELETE FROM _havn.tokens WHERE username = ?", [username])
    return {"status": "updated"}


@router.put("/api/users/{username}/attributes")
def attributes(request: Request, username: str, body: dict, conn: DbConn) -> dict:
    require_permission(request, "manage_users")
    return {"username": username, "attributes": set_user_attributes(conn, username, body["attributes"])}


@router.delete("/api/users/{username}")
def remove(request: Request, username: str, conn: DbConn) -> dict:
    require_permission(request, "manage_users")
    delete_user(conn, username)
    return {"status": "deleted"}


@router.post("/api/governance/row-policies")
def rows_seen(request: Request, body: dict, conn: DbConn) -> dict:
    user = require_permission(request, "manage_users")
    return create_row_policy(conn, created_by=user["username"], **body)


@router.delete("/api/governance/row-policies/{policy_id}")
def everything_seen(request: Request, policy_id: str, conn: DbConn) -> dict:
    require_permission(request, "manage_users")
    return {"deleted": delete_row_policy(conn, policy_id)}


@router.get("/api/audit")
def written_down(request: Request, conn: DbConn, action: str | None = None) -> list[dict]:
    require_permission(request, "manage_users")
    return query_audit_log(conn, action=action)
