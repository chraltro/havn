"""Telling somebody that a scheduled run did not start.

A run that fails sends its own alert. One that never started cannot: the
server was down, the one before it still ran, or something held the project.
The scheduler looks for those here once a minute, and first of all when it
starts again. Each stop is told once, and not at all when a later run has
started, by the clock or by hand.
"""

from __future__ import annotations

import datetime
import logging
from typing import Any

logger = logging.getLogger("havn.alerts")

#: Older than this and it is no news.
LOOK_BACK = datetime.timedelta(days=2)

#: Why, by the status its row in ``_havn.schedule_history`` has.
_WHY = {
    "missed": "The scheduler was not running at that time.",
    "skipped_overlap": "The run before it had not ended.",
    "queued": "It is waiting for another run to end.",
    "cancelled": "The server stopped before it could start.",
    "interrupted": "It was cut off when the server stopped.",
}


def not_started(conn, now: datetime.datetime, minutes: int) -> list[dict[str, Any]]:
    """The schedules whose newest run did not start within ``minutes`` of its time, and that nobody has been told of.

    ``[{"ids", "kind", "name", "at", "status", "error", "count"}]``, ``at`` aware.
    """
    from havn.engine.schedule_history import from_utc_naive, utc_naive
    from havn.engine.schedule_time import as_instant

    rows = conn.execute(
        """
        WITH fires AS (
            SELECT *, status IN ('missed', 'skipped_overlap', 'queued', 'interrupted')
                      OR (status = 'cancelled' AND started_at IS NULL) AS stood
            FROM _havn.schedule_history WHERE scheduled_for > ?
        ), good AS (
            SELECT schedule_kind, schedule_name, max(scheduled_for) AS at FROM fires WHERE NOT stood GROUP BY 1, 2
        )
        SELECT f.schedule_kind, f.schedule_name, list(f.id), max(f.scheduled_for),
               arg_max(f.status, f.scheduled_for), arg_max(f.error, f.scheduled_for)
        FROM fires f LEFT JOIN good g USING (schedule_kind, schedule_name)
        WHERE f.stood AND f.scheduled_for <= ? AND (g.at IS NULL OR f.scheduled_for > g.at)
        GROUP BY 1, 2 HAVING count(f.told_at) = 0 ORDER BY 4
        """,
        [utc_naive(now - LOOK_BACK), utc_naive(now - datetime.timedelta(minutes=minutes))],
    ).fetchall()
    by_hand = {}
    for name, file, at in conn.execute(
        "SELECT job_name, job_file, max(started_at) FROM _havn.job_runs WHERE status IN ('success', 'running') GROUP BY 1, 2"
    ).fetchall() if rows else []:
        # A stream's row is named "stream (<name>)".
        by_hand[("stream", name[8:-1]) if file == "stream" else ("job", name)] = as_instant(at) if at else None
    found = []
    for kind, name, ids, at, status, error in rows:
        planned = from_utc_naive(at)
        since = by_hand.get((kind, name))
        if since is None or since < planned:
            found.append({"kind": kind, "name": name, "ids": ids, "at": planned, "status": status, "error": error, "count": len(ids)})
    return found


def message(run: dict[str, Any], zone=None) -> str:
    when = run["at"].astimezone(zone).strftime("%H:%M on %Y-%m-%d")
    did = "did not finish the run of" if run["status"] == "interrupted" else "did not start at"
    more = f" It is the newest of {run['count']} in a row." if run["count"] > 1 else ""
    why = run["error"].rstrip(".") + "." if run["status"] == "cancelled" and run["error"] else _WHY[run["status"]]
    return f"The {run['kind']} `{run['name']}` {did} {when}. {why}{more}"


def tell(conn, alerts, target: str, text: str, details: dict[str, Any] | None = None) -> bool:
    """Send one ``not_started`` alert. True when it reached somebody."""
    from havn.engine.alerts import Alert, delivery, send_alert

    sent = send_alert(Alert("not_started", target, text, details or {}), delivery(alerts), conn)
    return any(r["status"] == "sent" for r in sent)


def tell_late(conn, config, specs: list, now: datetime.datetime, project_dir) -> int:
    """Tell about every scheduled run that has not started in time. How many were told."""
    from havn.engine.orchestration import _find_job
    from havn.engine.pipeline_alerts import alerts_configured, alerts_of
    from havn.engine.schedule_history import utc_naive

    known = {(s.kind, s.name): s for s in specs}
    told = 0
    for run in not_started(conn, now, config.alerts.not_started_minutes):
        spec = known.get((run["kind"], run["name"]))
        if spec is None:
            continue
        job = _find_job(project_dir, spec.name) if spec.kind == "job" else None
        alerts = alerts_of(config.alerts, job.notify if job else None)
        if not alerts_configured(alerts):
            continue
        if tell(conn, alerts, run["name"], message(run, spec.zone())):
            conn.executemany("UPDATE _havn.schedule_history SET told_at = ? WHERE id = ?",
                             [[utc_naive(now), i] for i in run["ids"]])
            told += 1
    return told
