"""Where the simple view's meeting reports live: ``_havn.meeting_*``.

A report is a **draft** or **ready**. A draft holds what a person decided and
wrote (period, answers, comments) and no figures: those are read from the
warehouse each time it is opened. Preparing it stores the figures and the
words together as ``content``, and nothing changes that content except
preparing the report again. While a ready report is open for changes it is a
draft that still has its ``content``, and that is what its links go on showing.
``drafts`` are texts a language model wrote that nobody has saved as theirs;
they are never part of ``content``. ``choices`` say how the report looks, see
:mod:`havn.engine.wizard.meetings.report_layout`. The content of every time it was
prepared is kept as a version, so that what was handed out can be read again.

What the figures are is :mod:`havn.engine.wizard.meetings.meeting`'s business.
"""

from __future__ import annotations

import datetime as _dt
import json
import secrets
from typing import Any, Callable

import duckdb

from havn.engine import links

DRAFT, READY = "draft", "ready"

_REPORT = ("id", "title", "company", "period_kind", "period_start", "period_end", "answers", "summary", "comments",
           "state", "content", "prepared_at", "prepared_by", "schedule_id", "refresh_status", "refresh_at",
           "created_by", "created_at", "updated_at", "drafts", "choices")
_VERSION = ("version", "prepared_at", "prepared_by")
_SCHEDULE = ("id", "title", "company", "period_kind", "answers", "day", "hour", "job", "created_by", "created_at",
             "locale")
_JSON = {"answers", "comments", "content", "drafts", "choices", "made_of"}


def now() -> _dt.datetime:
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


def select(conn, table: str, names: tuple[str, ...], rest: str = "", params: list | None = None) -> list[dict]:
    try:
        rows = conn.execute(f"SELECT {', '.join(names)} FROM _havn.{table} {rest}", params or []).fetchall()
    except (duckdb.CatalogException, duckdb.BinderException):  # a warehouse opened read-only before it was upgraded
        return []
    return [_row(names, r) for r in rows]


def write(conn, sql: str, params: list) -> list[tuple]:
    """One statement, again when another connection wrote the same row at the same time."""
    for attempt in range(5):
        try:
            return conn.execute(sql, params).fetchall()
        except duckdb.TransactionException:
            if attempt == 4:
                raise
    return []


def insert(conn, table: str, values: dict) -> None:
    names = ", ".join(values)
    write(conn, f"INSERT INTO _havn.{table} ({names}) VALUES ({', '.join('?' for _ in values)})", list(values.values()))


def new_id(prefix: str) -> str:
    return prefix + secrets.token_hex(8)


# ---------------------------------------------------------------------------
# Reports
# ---------------------------------------------------------------------------


def create_report(conn, *, title: str, company: str, period_kind: str, period_start: _dt.date, period_end: _dt.date,
                  answers: list[str], created_by: str, schedule_id: str | None = None,
                  refresh_status: str | None = None, choices: dict | None = None) -> dict:
    _ensure(conn)
    at = now()
    rid = new_id("m")
    insert(conn, "meeting_reports", {
        "id": rid, "title": title, "company": company, "period_kind": period_kind, "period_start": period_start,
        "period_end": period_end, "answers": json.dumps(answers), "state": DRAFT, "schedule_id": schedule_id,
        "refresh_status": refresh_status, "refresh_at": at if refresh_status else None,
        "created_by": created_by, "created_at": at, "updated_at": at,
        "choices": json.dumps(choices, ensure_ascii=False) if choices else None})
    return get_report(conn, rid)


def get_report(conn, report_id: str) -> dict | None:
    rows = select(conn, "meeting_reports", _REPORT, "WHERE id = ?", [report_id])
    return rows[0] if rows else None


def list_reports(conn) -> list[dict]:
    """Every report without its content, the latest period first."""
    names = tuple(n for n in _REPORT if n != "content")
    return select(conn, "meeting_reports", names, "ORDER BY period_end DESC, created_at DESC, id")


def find_scheduled(conn, schedule_id: str, period_kind: str, period_start: _dt.date) -> dict | None:
    rows = select(conn, "meeting_reports", _REPORT,
                   "WHERE schedule_id = ? AND period_kind = ? AND period_start = ? ORDER BY created_at DESC LIMIT 1",
                   [schedule_id, period_kind, period_start])
    return rows[0] if rows else None


def newest_choices(conn, schedule_id: str) -> dict | None:
    """How the last report ``schedule_id`` made looks, for the next one to look the same."""
    rows = select(conn, "meeting_reports", ("choices",), "WHERE schedule_id = ? ORDER BY period_start DESC, created_at DESC LIMIT 1",
                   [schedule_id])
    return rows[0]["choices"] if rows else None


def update_draft(conn, report_id: str, *, comments: dict[str, str] | None = None, choices: dict | None = None, **changes: Any) -> bool:
    """Change a draft; False when there is no draft with this id any more.

    ``comments`` holds only the comments that changed, and ``choices`` only the
    choices, with None for the usual. They are merged by the statement itself,
    so two people writing on different answers keep both.
    """
    sets, params = ["updated_at = ?"], [now()]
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
    return bool(write(conn, f"UPDATE _havn.meeting_reports SET {', '.join(sets)} WHERE id = ? AND state = '{DRAFT}' "
                             "RETURNING id", [*params, report_id]))


def change_drafts(conn, report_id: str, change: Callable[[dict], dict]) -> None:
    """Store ``change(drafts)`` on a report that is a draft. Asked again when somebody else changed them meanwhile."""
    for _ in range(5):
        found = conn.execute(f"SELECT drafts FROM _havn.meeting_reports WHERE id = ? AND state = '{DRAFT}'", [report_id]).fetchall()
        if not found:
            return
        was = found[0][0]
        text = json.dumps(change(json.loads(was) if was else {}), ensure_ascii=False)
        if text == was or write(conn, "UPDATE _havn.meeting_reports SET drafts = ? WHERE id = ? AND drafts IS NOT DISTINCT FROM ? "
                                       f"AND state = '{DRAFT}' RETURNING id", [text, report_id, was]):
            return


def set_refresh(conn, report_id: str, status: str) -> None:
    write(conn, "UPDATE _havn.meeting_reports SET refresh_status = ?, refresh_at = ? WHERE id = ? RETURNING id",
           [status, now(), report_id])


def set_schedule(conn, report_id: str, schedule_id: str) -> None:
    write(conn, "UPDATE _havn.meeting_reports SET schedule_id = ? WHERE id = ? RETURNING id", [schedule_id, report_id])


def freeze(conn, report_id: str, content: dict, prepared_by: str) -> bool:
    """Store ``content`` as the newest version and close the draft."""
    at, text = now(), json.dumps(content, ensure_ascii=False)
    done = bool(write(
        conn, "UPDATE _havn.meeting_reports SET state = ?, content = ?, prepared_at = ?, prepared_by = ?, updated_at = ? "
              f"WHERE id = ? AND state = '{DRAFT}' RETURNING id",
        [READY, text, at, prepared_by, at, report_id]))
    if done:
        write(conn, "INSERT INTO _havn.meeting_report_versions "
                     "SELECT ?, coalesce(max(version), 0) + 1, ?, ?, ? FROM _havn.meeting_report_versions WHERE report_id = ? RETURNING version",
               [report_id, text, at, prepared_by, report_id])
    return done


def list_versions(conn, report_id: str) -> list[dict]:
    """Every time the report was prepared, the newest first, without the content."""
    return select(conn, "meeting_report_versions", _VERSION, "WHERE report_id = ? ORDER BY version DESC", [report_id])


def get_version(conn, report_id: str, version: int) -> dict | None:
    rows = select(conn, "meeting_report_versions", (*_VERSION, "content"), "WHERE report_id = ? AND version = ?", [report_id, version])
    return rows[0] if rows else None


def keep_vouchers(conn, report_id: str, found: dict[str, dict]) -> None:
    """What the figures of the version just prepared were made of, by the answer's slug."""
    newest = max((v["version"] for v in list_versions(conn, report_id)), default=None)
    for slug, made_of in found.items() if newest else ():
        insert(conn, "meeting_report_vouchers", {"report_id": report_id, "version": newest, "slug": slug,
                                                 "made_of": json.dumps(made_of, ensure_ascii=False)})


def vouchers_of(conn, report_id: str, version: int) -> dict[str, dict]:
    """:func:`keep_vouchers`, for one version."""
    rows = select(conn, "meeting_report_vouchers", ("slug", "made_of"),
                  "WHERE report_id = ? AND version = ?", [report_id, version])
    return {r["slug"]: r["made_of"] for r in rows}


def reopen(conn, report_id: str) -> bool:
    """Open a ready report for changes. Its content stays, and stays what its links show."""
    return bool(write(conn, "UPDATE _havn.meeting_reports SET state = ?, updated_at = ? "
                             f"WHERE id = ? AND state = '{READY}' RETURNING id", [DRAFT, now(), report_id]))


def restore(conn, report: dict) -> bool:
    """Drop the changes made since ``report`` was last prepared."""
    was = report["content"]
    return bool(write(
        conn, "UPDATE _havn.meeting_reports SET state = ?, title = ?, company = ?, summary = ?, comments = ?, answers = ?, "
              "period_kind = ?, period_start = CAST(? AS DATE), period_end = CAST(? AS DATE), updated_at = ?, choices = ?, drafts = ? "
              f"WHERE id = ? AND state = '{DRAFT}' AND content IS NOT NULL RETURNING id",
        [READY, was["title"], was["company"], was["summary"],
         json.dumps({s["slug"]: s["comment"] for s in was["sections"] if s.get("comment")}),
         json.dumps([s["slug"] for s in was["sections"]]),
         was["period"]["kind"], was["period"]["start"], was["period"]["end"], now(),
         json.dumps(was["choices"], ensure_ascii=False) if was.get("choices") else None,
         json.dumps({"texts": was["taken"]}, ensure_ascii=False) if was.get("taken") else None, report["id"]]))


def delete_report(conn, report_id: str) -> bool:
    links.report_deleted(conn, report_id)
    for kept in ("meeting_report_versions", "meeting_report_vouchers"):
        write(conn, f"DELETE FROM _havn.{kept} WHERE report_id = ? RETURNING version", [report_id])
    return bool(write(conn, "DELETE FROM _havn.meeting_reports WHERE id = ? RETURNING id", [report_id]))


# ---------------------------------------------------------------------------
# Schedules
# ---------------------------------------------------------------------------


def new_schedule_id() -> str:
    return new_id("p")


def create_schedule(conn, schedule_id: str, *, title: str, company: str, period_kind: str, answers: list[str], day: int,
                    hour: int, job: str, created_by: str, locale: str | None = None) -> dict:
    _ensure(conn)
    insert(conn, "meeting_schedules", {
        "id": schedule_id, "title": title, "company": company, "period_kind": period_kind,
        "answers": json.dumps(answers), "day": day, "hour": hour, "job": job, "created_by": created_by,
        "created_at": now(), "locale": locale})
    return get_schedule(conn, schedule_id)


def get_schedule(conn, schedule_id: str) -> dict | None:
    rows = select(conn, "meeting_schedules", _SCHEDULE, "WHERE id = ?", [schedule_id])
    return rows[0] if rows else None


def list_schedules(conn) -> list[dict]:
    return select(conn, "meeting_schedules", _SCHEDULE, "ORDER BY created_at, id")


def delete_schedule(conn, schedule_id: str) -> bool:
    return bool(write(conn, "DELETE FROM _havn.meeting_schedules WHERE id = ? RETURNING id", [schedule_id]))
