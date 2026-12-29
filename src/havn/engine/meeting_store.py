"""Where the simple view's meeting reports live: ``_havn.meeting_*``.

A report is a **draft** or **ready**. A draft holds what a person decided and
wrote (period, answers, comments) and no figures: those are read from the
warehouse each time it is opened. Preparing it stores the figures and the
words together as ``content``, and nothing changes that content except
preparing the report again. While a ready report is open for changes it is a
draft that still has its ``content``, and that is what its links go on showing.
``drafts`` are texts a language model wrote that nobody has saved as theirs;
they are never part of ``content``. ``choices`` say how the report looks, see
:mod:`havn.engine.wizard.report_layout`. The content of every time it was
prepared is kept as a version, so that what was handed out can be read again.

A share link is a random key whose SHA-256 is all that is stored, as in
:mod:`havn.engine.sharing`. Unlike a published dashboard it runs nothing: it
opens ``content`` and has no identity to run as.

What the figures are is :mod:`havn.engine.wizard.meeting`'s business.
"""

from __future__ import annotations

import datetime as _dt
import json
import secrets
from typing import Any, Callable

import duckdb

from havn.engine.sharing import hash_token

DRAFT, READY = "draft", "ready"
LINK_DAYS = (7, 30, 90)

_REPORT = ("id", "title", "company", "period_kind", "period_start", "period_end", "answers", "summary", "comments",
           "state", "content", "prepared_at", "prepared_by", "schedule_id", "refresh_status", "refresh_at",
           "created_by", "created_at", "updated_at", "drafts", "choices")
_VERSION = ("version", "prepared_at", "prepared_by")
_LINK = ("id", "report_id", "token_hint", "expires_at", "revoked_at", "revoked_by", "created_by", "created_at",
         "last_viewed_at", "view_count", "names", "sent_to")
_SCHEDULE = ("id", "title", "company", "period_kind", "answers", "day", "hour", "job", "created_by", "created_at",
             "locale")
_JSON = {"answers", "comments", "content", "drafts", "choices"}


class LinkError(Exception):
    """A link that opens nothing. ``status_code`` follows HTTP."""

    def __init__(self, status_code: int, message: str, link: dict | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code
        #: The link that was taken back, for telling its reader who did it.
        self.link = link


def _now() -> _dt.datetime:
    return _dt.datetime.now(_dt.timezone.utc).replace(tzinfo=None)


def _ensure(conn) -> None:
    from havn.engine.database import ensure_meta_table

    ensure_meta_table(conn)


def _row(names: tuple[str, ...], row: tuple) -> dict:
    out: dict[str, Any] = {}
    for name, value in zip(names, row):
        if name in _JSON:
            value = json.loads(value) if value else None
        elif isinstance(value, _dt.datetime):
            value = value.replace(tzinfo=_dt.timezone.utc).isoformat()
        out[name] = value
    return out


def _select(conn, table: str, names: tuple[str, ...], rest: str = "", params: list | None = None) -> list[dict]:
    try:
        rows = conn.execute(f"SELECT {', '.join(names)} FROM _havn.{table} {rest}", params or []).fetchall()
    except (duckdb.CatalogException, duckdb.BinderException):  # a warehouse opened read-only before it was upgraded
        return []
    return [_row(names, r) for r in rows]


def _write(conn, sql: str, params: list) -> list[tuple]:
    """One statement, again when another connection wrote the same row at the same time."""
    for attempt in range(5):
        try:
            return conn.execute(sql, params).fetchall()
        except duckdb.TransactionException:
            if attempt == 4:
                raise
    return []


def _insert(conn, table: str, values: dict) -> None:
    names = ", ".join(values)
    _write(conn, f"INSERT INTO _havn.{table} ({names}) VALUES ({', '.join('?' for _ in values)})", list(values.values()))


def _id(prefix: str) -> str:
    return prefix + secrets.token_hex(8)


# ---------------------------------------------------------------------------
# Reports
# ---------------------------------------------------------------------------


def create_report(conn, *, title: str, company: str, period_kind: str, period_start: _dt.date, period_end: _dt.date,
                  answers: list[str], created_by: str, schedule_id: str | None = None,
                  refresh_status: str | None = None, choices: dict | None = None) -> dict:
    _ensure(conn)
    now = _now()
    rid = _id("m")
    _insert(conn, "meeting_reports", {
        "id": rid, "title": title, "company": company, "period_kind": period_kind, "period_start": period_start,
        "period_end": period_end, "answers": json.dumps(answers), "state": DRAFT, "schedule_id": schedule_id,
        "refresh_status": refresh_status, "refresh_at": now if refresh_status else None,
        "created_by": created_by, "created_at": now, "updated_at": now,
        "choices": json.dumps(choices, ensure_ascii=False) if choices else None})
    return get_report(conn, rid)


def get_report(conn, report_id: str) -> dict | None:
    rows = _select(conn, "meeting_reports", _REPORT, "WHERE id = ?", [report_id])
    return rows[0] if rows else None


def list_reports(conn) -> list[dict]:
    """Every report without its content, the latest period first."""
    names = tuple(n for n in _REPORT if n != "content")
    return _select(conn, "meeting_reports", names, "ORDER BY period_end DESC, created_at DESC, id")


def find_scheduled(conn, schedule_id: str, period_kind: str, period_start: _dt.date) -> dict | None:
    rows = _select(conn, "meeting_reports", _REPORT,
                   "WHERE schedule_id = ? AND period_kind = ? AND period_start = ? ORDER BY created_at DESC LIMIT 1",
                   [schedule_id, period_kind, period_start])
    return rows[0] if rows else None


def newest_choices(conn, schedule_id: str) -> dict | None:
    """How the last report ``schedule_id`` made looks, for the next one to look the same."""
    rows = _select(conn, "meeting_reports", ("choices",), "WHERE schedule_id = ? ORDER BY period_start DESC, created_at DESC LIMIT 1",
                   [schedule_id])
    return rows[0]["choices"] if rows else None


def update_draft(conn, report_id: str, *, comments: dict[str, str] | None = None, choices: dict | None = None, **changes: Any) -> bool:
    """Change a draft; False when there is no draft with this id any more.

    ``comments`` holds only the comments that changed, and ``choices`` only the
    choices, with None for the usual. They are merged by the statement itself,
    so two people writing on different answers keep both.
    """
    sets, params = ["updated_at = ?"], [_now()]
    for name, value in changes.items():
        if name not in ("title", "company", "summary", "period_kind", "period_start", "period_end", "answers"):
            raise ValueError(f"a draft has no field {name!r}")
        sets.append(f"{name} = ?")
        params.append(json.dumps(value) if name in _JSON else value)
    if comments:
        sets.append("comments = CAST(json_merge_patch(CAST(comments AS JSON), CAST(? AS JSON)) AS VARCHAR)")
        params.append(json.dumps(comments))
    if choices:
        sets.append("choices = CAST(json_merge_patch(CAST(coalesce(choices, '{}') AS JSON), CAST(? AS JSON)) AS VARCHAR)")
        params.append(json.dumps(choices, ensure_ascii=False))
    return bool(_write(conn, f"UPDATE _havn.meeting_reports SET {', '.join(sets)} WHERE id = ? AND state = '{DRAFT}' "
                             "RETURNING id", [*params, report_id]))


def change_drafts(conn, report_id: str, change: Callable[[dict], dict]) -> None:
    """Store ``change(drafts)`` on a report that is a draft. Asked again when somebody else changed them meanwhile."""
    for _ in range(5):
        found = conn.execute(f"SELECT drafts FROM _havn.meeting_reports WHERE id = ? AND state = '{DRAFT}'", [report_id]).fetchall()
        if not found:
            return
        was = found[0][0]
        text = json.dumps(change(json.loads(was) if was else {}), ensure_ascii=False)
        if text == was or _write(conn, "UPDATE _havn.meeting_reports SET drafts = ? WHERE id = ? AND drafts IS NOT DISTINCT FROM ? "
                                       f"AND state = '{DRAFT}' RETURNING id", [text, report_id, was]):
            return


def set_refresh(conn, report_id: str, status: str) -> None:
    _write(conn, "UPDATE _havn.meeting_reports SET refresh_status = ?, refresh_at = ? WHERE id = ? RETURNING id",
           [status, _now(), report_id])


def set_schedule(conn, report_id: str, schedule_id: str) -> None:
    _write(conn, "UPDATE _havn.meeting_reports SET schedule_id = ? WHERE id = ? RETURNING id", [schedule_id, report_id])


def freeze(conn, report_id: str, content: dict, prepared_by: str) -> bool:
    """Store ``content`` as the newest version and close the draft."""
    now, text = _now(), json.dumps(content, ensure_ascii=False)
    done = bool(_write(
        conn, "UPDATE _havn.meeting_reports SET state = ?, content = ?, prepared_at = ?, prepared_by = ?, updated_at = ? "
              f"WHERE id = ? AND state = '{DRAFT}' RETURNING id",
        [READY, text, now, prepared_by, now, report_id]))
    if done:
        _write(conn, "INSERT INTO _havn.meeting_report_versions "
                     "SELECT ?, coalesce(max(version), 0) + 1, ?, ?, ? FROM _havn.meeting_report_versions WHERE report_id = ? RETURNING version",
               [report_id, text, now, prepared_by, report_id])
    return done


def list_versions(conn, report_id: str) -> list[dict]:
    """Every time the report was prepared, the newest first, without the content."""
    return _select(conn, "meeting_report_versions", _VERSION, "WHERE report_id = ? ORDER BY version DESC", [report_id])


def get_version(conn, report_id: str, version: int) -> dict | None:
    rows = _select(conn, "meeting_report_versions", (*_VERSION, "content"), "WHERE report_id = ? AND version = ?", [report_id, version])
    return rows[0] if rows else None


def reopen(conn, report_id: str) -> bool:
    """Open a ready report for changes. Its content stays, and stays what its links show."""
    return bool(_write(conn, "UPDATE _havn.meeting_reports SET state = ?, updated_at = ? "
                             f"WHERE id = ? AND state = '{READY}' RETURNING id", [DRAFT, _now(), report_id]))


def restore(conn, report: dict) -> bool:
    """Drop the changes made since ``report`` was last prepared."""
    was = report["content"]
    return bool(_write(
        conn, "UPDATE _havn.meeting_reports SET state = ?, title = ?, company = ?, summary = ?, comments = ?, answers = ?, "
              "period_kind = ?, period_start = CAST(? AS DATE), period_end = CAST(? AS DATE), updated_at = ?, choices = ?, drafts = ? "
              f"WHERE id = ? AND state = '{DRAFT}' AND content IS NOT NULL RETURNING id",
        [READY, was["title"], was["company"], was["summary"],
         json.dumps({s["slug"]: s["comment"] for s in was["sections"] if s.get("comment")}),
         json.dumps([s["slug"] for s in was["sections"]]),
         was["period"]["kind"], was["period"]["start"], was["period"]["end"], _now(),
         json.dumps(was["choices"], ensure_ascii=False) if was.get("choices") else None,
         json.dumps({"texts": was["taken"]}, ensure_ascii=False) if was.get("taken") else None, report["id"]]))


def delete_report(conn, report_id: str) -> bool:
    _write(conn, "DELETE FROM _havn.meeting_report_links WHERE report_id = ? RETURNING id", [report_id])
    _write(conn, "DELETE FROM _havn.meeting_report_versions WHERE report_id = ? RETURNING version", [report_id])
    return bool(_write(conn, "DELETE FROM _havn.meeting_reports WHERE id = ? RETURNING id", [report_id]))


# ---------------------------------------------------------------------------
# Links
# ---------------------------------------------------------------------------


def _link(link: dict) -> dict:
    now = _now().replace(tzinfo=_dt.timezone.utc).isoformat()
    link["status"] = "revoked" if link["revoked_at"] else "expired" if link["expires_at"] <= now else "active"
    return link


def create_link(conn, report_id: str, *, days: int, created_by: str, names: bool = False, sent_to: str | None = None) -> tuple[dict, str]:
    """``(link, key)``. The key is not stored and cannot be shown again. ``names``: hidden names are shown."""
    key = secrets.token_urlsafe(32)
    now = _now()
    lid = _id("l")
    _insert(conn, "meeting_report_links", {
        "id": lid, "report_id": report_id, "token_hash": hash_token(key), "token_hint": key[-4:],
        "expires_at": now + _dt.timedelta(days=days), "created_by": created_by, "created_at": now, "names": names, "sent_to": sent_to or None})
    return next(link for link in list_links(conn, report_id) if link["id"] == lid), key


def list_links(conn, report_id: str) -> list[dict]:
    return [_link(link) for link in
            _select(conn, "meeting_report_links", _LINK, "WHERE report_id = ? ORDER BY created_at DESC, id", [report_id])]


def all_links(conn) -> list[dict]:
    """Every link to a report, the newest first, with the report's ``title``."""
    titles = {r["id"]: r["title"] for r in _select(conn, "meeting_reports", ("id", "title"))}
    return [{**_link(link), "title": titles.get(link["report_id"])}
            for link in _select(conn, "meeting_report_links", _LINK, "ORDER BY created_at DESC, id")]


def revoke_link(conn, report_id: str, link_id: str, revoked_by: str) -> dict | None:
    _write(conn, "UPDATE _havn.meeting_report_links SET revoked_at = ?, revoked_by = ? "
                 "WHERE id = ? AND report_id = ? AND revoked_at IS NULL RETURNING id",
           [_now(), revoked_by, link_id, report_id])
    return next((link for link in list_links(conn, report_id) if link["id"] == link_id), None)


def open_link(conn, key: str) -> tuple[dict, dict]:
    """``(link, report)`` for a key. Raises :class:`LinkError`: 404 unknown, 410 expired or revoked."""
    rows = []
    if key and len(key) <= 200:
        rows = _select(conn, "meeting_report_links", _LINK, "WHERE token_hash = ?", [hash_token(key)])
    if not rows:
        raise LinkError(404, "Link not found")
    link = _link(rows[0])
    if link["status"] != "active":
        raise LinkError(410, f"This link has {'been revoked' if link['status'] == 'revoked' else 'expired'}", link if link["status"] == "revoked" else None)
    report = get_report(conn, link["report_id"])
    if report is None or report["content"] is None:
        raise LinkError(404, "Link not found")
    return link, report


def record_view(conn, link_id: str) -> None:
    _write(conn, "UPDATE _havn.meeting_report_links SET view_count = view_count + 1, last_viewed_at = ? "
                 "WHERE id = ? RETURNING id", [_now(), link_id])


# ---------------------------------------------------------------------------
# Schedules
# ---------------------------------------------------------------------------


def new_schedule_id() -> str:
    return _id("p")


def create_schedule(conn, schedule_id: str, *, title: str, company: str, period_kind: str, answers: list[str], day: int,
                    hour: int, job: str, created_by: str, locale: str | None = None) -> dict:
    _ensure(conn)
    _insert(conn, "meeting_schedules", {
        "id": schedule_id, "title": title, "company": company, "period_kind": period_kind,
        "answers": json.dumps(answers), "day": day, "hour": hour, "job": job, "created_by": created_by,
        "created_at": _now(), "locale": locale})
    return get_schedule(conn, schedule_id)


def get_schedule(conn, schedule_id: str) -> dict | None:
    rows = _select(conn, "meeting_schedules", _SCHEDULE, "WHERE id = ?", [schedule_id])
    return rows[0] if rows else None


def list_schedules(conn) -> list[dict]:
    return _select(conn, "meeting_schedules", _SCHEDULE, "ORDER BY created_at, id")


def delete_schedule(conn, schedule_id: str) -> bool:
    return bool(_write(conn, "DELETE FROM _havn.meeting_schedules WHERE id = ? RETURNING id", [schedule_id]))
