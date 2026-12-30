"""Links to prepared reports: made for some days, counted when they are opened, and taken back.

Only the SHA-256 of a key is stored. Unlike a published dashboard a link runs
nothing: it shows the content the report was prepared with.
"""

from __future__ import annotations

import datetime as _dt
import secrets

from havn.engine import meeting_store as store
from havn.together.sharing import hash_token

#: For how long a link may last.
LINK_DAYS = (7, 30, 90)

_LINK = ("id", "report_id", "token_hint", "expires_at", "revoked_at", "revoked_by", "created_by", "created_at",
         "last_viewed_at", "view_count", "names", "sent_to")


class LinkError(Exception):
    """A link that opens nothing. ``status_code`` follows HTTP."""

    def __init__(self, status_code: int, message: str, link: dict | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code
        #: The link that was taken back, for telling its reader who did it.
        self.link = link


def _link(link: dict) -> dict:
    now = store.now().replace(tzinfo=_dt.timezone.utc).isoformat()
    link["status"] = "revoked" if link["revoked_at"] else "expired" if link["expires_at"] <= now else "active"
    return link


def create_link(conn, report_id: str, *, days: int, created_by: str, names: bool = False, sent_to: str | None = None) -> tuple[dict, str]:
    """``(link, key)``. The key is not stored and cannot be shown again. ``names``: hidden names are shown."""
    key = secrets.token_urlsafe(32)
    now = store.now()
    lid = store.new_id("l")
    store.insert(conn, "meeting_report_links", {
        "id": lid, "report_id": report_id, "token_hash": hash_token(key), "token_hint": key[-4:],
        "expires_at": now + _dt.timedelta(days=days), "created_by": created_by, "created_at": now, "names": names, "sent_to": sent_to or None})
    return next(link for link in list_links(conn, report_id) if link["id"] == lid), key


def list_links(conn, report_id: str) -> list[dict]:
    return [_link(link) for link in
            store.select(conn, "meeting_report_links", _LINK, "WHERE report_id = ? ORDER BY created_at DESC, id", [report_id])]


def all_links(conn) -> list[dict]:
    """Every link to a report, the newest first, with the report's ``title``."""
    titles = {r["id"]: r["title"] for r in store.select(conn, "meeting_reports", ("id", "title"))}
    return [{**_link(link), "title": titles.get(link["report_id"])}
            for link in store.select(conn, "meeting_report_links", _LINK, "ORDER BY created_at DESC, id")]


def revoke_link(conn, report_id: str, link_id: str, revoked_by: str) -> dict | None:
    store.write(conn, "UPDATE _havn.meeting_report_links SET revoked_at = ?, revoked_by = ? "
                 "WHERE id = ? AND report_id = ? AND revoked_at IS NULL RETURNING id",
           [store.now(), revoked_by, link_id, report_id])
    return next((link for link in list_links(conn, report_id) if link["id"] == link_id), None)


def open_link(conn, key: str) -> tuple[dict, dict]:
    """``(link, report)`` for a key. Raises :class:`LinkError`: 404 unknown, 410 expired or revoked."""
    rows = []
    if key and len(key) <= 200:
        rows = store.select(conn, "meeting_report_links", _LINK, "WHERE token_hash = ?", [hash_token(key)])
    if not rows:
        raise LinkError(404, "Link not found")
    link = _link(rows[0])
    if link["status"] != "active":
        raise LinkError(410, f"This link has {'been revoked' if link['status'] == 'revoked' else 'expired'}", link if link["status"] == "revoked" else None)
    report = store.get_report(conn, link["report_id"])
    if report is None or report["content"] is None:
        raise LinkError(404, "Link not found")
    return link, report


def record_view(conn, link_id: str) -> None:
    store.write(conn, "UPDATE _havn.meeting_report_links SET view_count = view_count + 1, last_viewed_at = ? "
                 "WHERE id = ? RETURNING id", [store.now(), link_id])


def report_deleted(conn, report_id: str) -> None:
    store.write(conn, "DELETE FROM _havn.meeting_report_links WHERE report_id = ? RETURNING id", [report_id])
