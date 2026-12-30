"""The log of who did what, in ``_havn.audit_log``, as :mod:`havn.engine.audit` writes to it."""
from __future__ import annotations

import logging

import duckdb

from havn.clock import stamp
from havn.engine.audit import MAX_FIELD, NoLog
from havn.engine.database import ensure_meta_table

logger = logging.getLogger("havn.audit")

# Valid audit actions
VALID_ACTIONS = frozenset({
    "query",
    "transform",
    "ingest",
    "export",
    "file_edit",
    "file_delete",
    "table_drop",
    "login",
    "token_created",
    "token_withdrawn",
    "view_as",
    "command_line",
    "config_change",
    "auth_failed",
    "permission_denied",
    "connector_sync",
    "connector_setup",
    "masking_policy_create",
    "masking_policy_update",
    "masking_policy_delete",
    "row_policy_create",
    "row_policy_update",
    "row_policy_delete",
    "ai_visibility_change",
    "hidden_values_shown",
    "numbers_settings_change",
    "user_create",
    "user_update",
    "user_delete",
    "token_revoke",
    "snapshot_restore",
    "secret_change",
    "dashboard_publish",
    "dashboard_unpublish",
    "report_create",
    "report_update",
    "report_delete",
    "report_delivery",
    "meeting_report_prepare",
    "meeting_report_share",
    "meeting_report_unshare",
    "meeting_report_delete",
    "ask",
    "changeset_submit",
    "changeset_apply",
    "changeset_discard",
})

#: Who may do or see what, and who changed it: the access log in Settings.
ACCESS_ACTIONS = (
    "user_create", "user_update", "user_delete",
    "masking_policy_create", "masking_policy_update", "masking_policy_delete",
    "row_policy_create", "row_policy_update", "row_policy_delete",
    "ai_visibility_change",
    "dashboard_publish", "dashboard_unpublish", "meeting_report_share", "meeting_report_unshare",
    "token_created", "token_withdrawn", "secret_change", "view_as",
)


def _kept(value: str | None) -> str | None:
    return value if value is None or len(value) <= MAX_FIELD else value[:MAX_FIELD - 4] + " ..."


def write(
    conn: duckdb.DuckDBPyConnection,
    user: str,
    action: str,
    resource: str,
    detail: str | None = None,
    ip_address: str | None = None,
) -> None:
    """Write an audit log entry.

    Parameters
    ----------
    conn : DuckDB connection
    user : Username or "anonymous"
    action : One of VALID_ACTIONS
    resource : The resource being acted upon (e.g. SQL query, file path, stream name)
    detail : Optional additional detail
    ip_address : Client IP address
    """
    if action not in VALID_ACTIONS:
        logger.warning("Unknown audit action: %s", action)

    ensure_meta_table(conn)
    conn.execute(
        """
        INSERT INTO _havn.audit_log ("user", action, resource, detail, ip_address)
        VALUES (?, ?, ?, ?, ?)
        """,
        [_kept(user), action, _kept(resource), _kept(detail), ip_address],
    )


def query_audit_log(
    conn: duckdb.DuckDBPyConnection,
    limit: int = 100,
    user: str | None = None,
    action: str | None = None,
    resource: str | None = None,
    *,
    access: bool = False,
) -> list[dict]:
    """Query audit log entries with optional filters.

    Parameters
    ----------
    conn : DuckDB connection
    limit : Maximum entries to return (default 100)
    user : Filter by username
    action : Filter by action type
    resource : Filter by resource (substring match)
    access : Only what changed who may do or see something (ACCESS_ACTIONS)

    Returns
    -------
    List of audit log entries as dicts.
    """
    ensure_meta_table(conn)

    conditions = []
    params: list = []

    if user is not None:
        conditions.append('"user" = ?')
        params.append(user)
    if action is not None:
        conditions.append("action = ?")
        params.append(action)
    if access:
        conditions.append(f"action IN ({', '.join('?' * len(ACCESS_ACTIONS))})")
        params.extend(ACCESS_ACTIONS)
    if resource is not None:
        conditions.append("resource ILIKE ?")
        params.append(f"%{resource}%")

    where = ""
    if conditions:
        where = "WHERE " + " AND ".join(conditions)

    params.append(max(1, min(limit, 1000)))

    rows = conn.execute(
        f"""
        SELECT id, "user", action, resource, detail, ip_address, "timestamp"
        FROM _havn.audit_log
        {where}
        ORDER BY "timestamp" DESC, id DESC
        LIMIT ?
        """,
        params,
    ).fetchall()

    return [
        {
            "id": r[0],
            "user": r[1],
            "action": r[2],
            "resource": r[3],
            "detail": r[4],
            "ip_address": r[5],
            "timestamp": stamp(r[6]),
        }
        for r in rows
    ]


class Log(NoLog):
    def write(self, conn: duckdb.DuckDBPyConnection, user: str, action: str, resource: str,
              detail: str | None = None, ip_address: str | None = None) -> None:
        write(conn, user, action, resource, detail, ip_address)

    def last(self, conn: duckdb.DuckDBPyConnection, action: str) -> dict[str, dict]:
        found: dict[str, dict] = {}
        for entry in query_audit_log(conn, limit=1000, action=action):
            found.setdefault(entry["resource"], entry)
        return found


log = Log()
