"""Who is asking, who else there is, and what each of them may do.

havn by itself is for the one person at the computer: nobody signs in, there
is nobody else, and that person may do everything. A part that brings more
people (:mod:`havn.parts`) has a class of its own in place of
:class:`OnePerson`. The rest of havn asks here and need not know which it is.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from havn import parts
from havn.engine.database import meta_column_exists

ROLE_PERMISSIONS = {
    "admin": {"read", "write", "execute", "manage_users", "manage_secrets"},
    "editor": {"read", "write", "execute"},
    "viewer": {"read"},
}

#: Who everybody is where nobody signs in.
LOCAL_ADMIN = {"username": "local", "role": "admin", "display_name": "Local User"}


def has_permission(role: str, permission: str) -> bool:
    """Whether a role may do something."""
    return permission in ROLE_PERMISSIONS.get(role, set())


class OnePerson:
    """havn by itself. Also what others inherit from, so that a question it learns later has an answer there too."""

    def before_start(self, project_dir: Path) -> None:
        """Read what decides who gets in, before any script of the project can run. ``ValueError`` keeps the server from starting."""

    def signs_in(self) -> bool:
        """Whether this server asks people who they are."""
        return False

    def sign_in_status(self, conn: Any) -> dict:
        """What the page asks before anything else: ``{"auth_enabled", "needs_setup"}``."""
        return {"auth_enabled": False, "needs_setup": False}

    def by_token(self, token: str) -> dict | None:
        """The user a token stands for, ``{"username", "role", "display_name", ...}``."""
        return None

    def closed(self, request: Any) -> str | None:
        """Why the address a request goes to is closed to it, when that is known without looking anybody up."""
        return None

    def acting(self, request: Any, user: dict | None) -> dict | None:
        """Whom to answer a request as: ``user``, or somebody ``user`` may see havn as."""
        return user

    def everybody(self, conn: Any) -> list[dict]:
        """Those with an account in this warehouse, the oldest account first."""
        return []

    def person(self, conn: Any, username: str) -> dict | None:
        """One of :meth:`everybody`. Never a failed statement: ``conn`` may be in the middle of a transaction."""
        return None

    def any(self, conn: Any) -> bool:
        """Whether there are accounts in this warehouse. Never a failed statement, as above."""
        return False


_ALONE = OnePerson()


def _asked() -> OnePerson:
    return parts.the("people") or _ALONE


class NotForOnePerson(Exception):
    """havn by itself was asked to open the warehouse of several people."""

    def __init__(self) -> None:
        super().__init__(
            "This warehouse has accounts, and havn by itself does not ask who is asking: everybody would see and "
            "change everything. Open it where people sign in, or open a project that is only yours.")


def only_yours(conn: Any) -> None:
    """Raise when this warehouse has accounts and there is no part that asks people to sign in."""
    if parts.the("people") is None and meta_column_exists(conn, "users") \
            and conn.execute("SELECT count(*) FROM _havn.users").fetchall()[0][0]:
        raise NotForOnePerson


def before_start(project_dir: Path) -> None:
    _asked().before_start(project_dir)


def signs_in() -> bool:
    return _asked().signs_in()


def sign_in_status(conn: Any) -> dict:
    return _asked().sign_in_status(conn)


def by_token(token: str) -> dict | None:
    return _asked().by_token(token)


def closed(request: Any) -> str | None:
    return _asked().closed(request)


def acting(request: Any, user: dict | None) -> dict | None:
    return _asked().acting(request, user)


def everybody(conn: Any) -> list[dict]:
    return _asked().everybody(conn)


def person(conn: Any, username: str) -> dict | None:
    return _asked().person(conn, username)


def any_in(conn: Any) -> bool:
    return conn is not None and _asked().any(conn)


def name_of(conn: Any, username: str) -> str:
    """The name ``username`` goes by on the pages of others."""
    return (person(conn, username) or {}).get("display_name") or username


def who_writes(conn: Any, username: str) -> dict | None:
    """The account something scheduled reads as. None when it is gone, or may not write any more."""
    if not any_in(conn):
        return {"username": username, "role": "admin"}
    found = person(conn, username)
    return found if found and has_permission(found["role"], "write") else None
