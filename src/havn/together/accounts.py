"""The people with an account in the warehouse, as :mod:`havn.engine.people` asks for them."""
from __future__ import annotations

import sys
from typing import Any

from fastapi import HTTPException

from havn.engine.database import meta_column_exists
from havn.engine.people import OnePerson
from havn.together import auth, view_as


class Accounts(OnePerson):
    def signs_in(self) -> bool:
        server = sys.modules.get("havn.server.app")
        return server is not None and server.AUTH_ENABLED

    def sign_in_status(self, conn: Any) -> dict:
        if not self.signs_in():
            return super().sign_in_status(conn)
        from havn.server import setup_guard

        guard = setup_guard.current()
        needs_setup = not guard.closed and not auth.has_any_users(conn)
        status = {"auth_enabled": True, "needs_setup": needs_setup}
        if needs_setup and guard.code is not None:
            status["setup_code_required"] = True
        return status

    def by_token(self, token: str) -> dict | None:
        from havn.together.sign_in import cached_validate_token

        return cached_validate_token(token)

    def closed(self, request: Any) -> str | None:
        path = request.scope["path"]
        if view_as.asked(request) and path.startswith("/api/") and not view_as.may_open(request.method, path):
            return view_as.CLOSED
        return None

    def acting(self, request: Any, user: dict | None) -> dict | None:
        said = view_as.asked(request)
        if not said or user is None:
            return user
        if not view_as.may_ask(user):
            raise HTTPException(403, view_as.NOT_YOURS)
        if not view_as.may_open(request.method, request.scope["path"]):
            raise HTTPException(403, view_as.CLOSED)
        from havn.server.deps import get_write_queue

        cursor = get_write_queue().cursor()
        try:
            seen_as = view_as.user_for(said, user, cursor)
        finally:
            cursor.close()
        if seen_as is None:
            raise HTTPException(404, "There is nobody by that name to see havn as")
        return seen_as

    def everybody(self, conn: Any) -> list[dict]:
        return auth.list_users(conn)

    def person(self, conn: Any, username: str) -> dict | None:
        # A failed statement would end the transaction of whoever asks, so the columns are looked for first.
        if not meta_column_exists(conn, "users", "display_name"):
            return None
        attributes = "attributes" if meta_column_exists(conn, "users", "attributes") else "NULL"
        found = conn.execute(
            f"SELECT username, role, display_name, {attributes} FROM _havn.users WHERE username = ?",
            [username]).fetchall()
        if not found:
            return None
        name, role, called, kept = found[0]
        return {"username": name, "role": role, "display_name": called, "attributes": auth.decode_attributes(kept)}

    def any(self, conn: Any) -> bool:
        if not meta_column_exists(conn, "users"):
            return False
        return conn.execute("SELECT count(*) FROM _havn.users").fetchall()[0][0] > 0


accounts = Accounts()
