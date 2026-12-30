"""A link that lets somebody who has forgotten their password choose a new one.

An administrator makes it and sends it in whatever way the two of them talk.
It works once, for :data:`HOURS` hours, and a new one for the same person takes
the place of the old. Only a hash of the key is kept. The person's password
stays as it is until the link is used, so a link made by mistake changes nothing.
"""

from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone

import duckdb

from havn.engine.database import ensure_meta_table
from havn.together.auth import chose_own_password, hash_token, update_user

HOURS = 24


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def make(conn: duckdb.DuckDBPyConnection, username: str, made_by: str) -> tuple[str, datetime] | None:
    """``(key, when it ends, in UTC)``, or None when there is no such person."""
    ensure_meta_table(conn)
    if not conn.execute("SELECT 1 FROM _havn.users WHERE username = ?", [username]).fetchall():
        return None
    key, until = secrets.token_urlsafe(32), _now() + timedelta(hours=HOURS)
    conn.execute("DELETE FROM _havn.password_links WHERE username = ? OR expires_at < ?", [username, _now()])
    conn.execute("INSERT INTO _havn.password_links VALUES (?, ?, ?, ?)", [hash_token(key), username, made_by, until])
    return key, until


def whose(conn: duckdb.DuckDBPyConnection, key: str) -> str | None:
    """Who a key is for, as long as it works."""
    ensure_meta_table(conn)
    rows = conn.execute(
        "SELECT l.username FROM _havn.password_links l JOIN _havn.users u ON u.username = l.username "
        "WHERE l.key_hash = ? AND l.expires_at > ?", [hash_token(key), _now()]).fetchall()
    return rows[0][0] if rows else None


def use(conn: duckdb.DuckDBPyConnection, key: str, password: str) -> str | None:
    """Set the password and end the link, and every session the person had. Returns who it was, or None when it does not work."""
    username = whose(conn, key)
    if username is None:
        return None
    conn.execute("BEGIN")
    try:
        # The row is gone before the password is set, so that of two at once only one gets through.
        gone = conn.execute("DELETE FROM _havn.password_links WHERE key_hash = ? RETURNING username",
                            [hash_token(key)]).fetchall()
        if gone:
            update_user(conn, username, password=password)
            chose_own_password(conn, username)
        conn.execute("COMMIT")
    except duckdb.TransactionException:
        conn.execute("ROLLBACK")
        return None
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    return username if gone else None
