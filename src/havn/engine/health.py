"""What a monitor needs to know about a workspace: is it running and refreshing?

``/api/health`` answers anyone, so it gets :func:`summary`: counts and
booleans, no names. ``/api/health/details`` gets the whole of
:func:`inspect_workspace`.

A schedule is *failing* when the newest thing that happened to it went wrong:
its run failed, was cut off when the server stopped, or never took place
because no scheduler was running. A later run that succeeds clears it, for a
job or a stream also one started by hand.
"""

from __future__ import annotations

import datetime
import logging
import shutil
from pathlib import Path

import duckdb

logger = logging.getLogger("havn.health")

UTC = datetime.timezone.utc

#: The scheduler writes its heartbeat every poll (30 s).
SCHEDULER_SILENT_AFTER = datetime.timedelta(minutes=3)

#: Below this much free space, or less than the warehouse itself takes (a
#: backup needs that much), the disk counts as low.
MIN_FREE_BYTES = 1024**3

BAD = ("failed", "interrupted", "missed")


def disk_state(db_path: Path) -> dict | None:
    folder = db_path.parent
    try:
        usage = shutil.disk_usage(folder)
        size = db_path.stat().st_size if db_path.is_file() else 0
    except OSError:
        return None
    return {
        "free_bytes": usage.free,
        "total_bytes": usage.total,
        "low": usage.free < max(MIN_FREE_BYTES, size),
    }


def _rows(conn, sql: str) -> list[tuple]:
    """Rows of a metadata table; none when nothing has created it yet."""
    try:
        return conn.execute(sql).fetchall()
    except duckdb.CatalogException:
        return []


def _last_seen(conn) -> datetime.datetime | None:
    rows = _rows(conn, "SELECT max(last_seen) FROM _havn.scheduler_state WHERE name = 'scheduler'")
    return rows[0][0].replace(tzinfo=UTC) if rows and rows[0][0] is not None else None


def schedule_states(conn, project_dir: Path, config) -> list[dict]:
    """The last outcome of everything that is scheduled now."""
    from havn.engine.schedule_time import as_instant
    from havn.engine.scheduler import collect_schedules, report_schedules

    specs, _, _ = collect_schedules(project_dir, config)
    specs += report_schedules(conn, config)

    # {key: [(instant, status)]}: the newest good and the newest bad outcome.
    outcomes: dict[str, list[tuple[datetime.datetime, str]]] = {}
    for kind, name, status, at in _rows(
        conn,
        "SELECT schedule_kind, schedule_name, status, max(coalesce(finished_at, scheduled_for)) "
        "FROM _havn.schedule_history WHERE status IN ('success', 'failed', 'interrupted', 'missed') "
        "GROUP BY 1, 2, 3",
    ):
        outcomes.setdefault(f"{kind}:{name}", []).append((at.replace(tzinfo=UTC), status))
    for name, file, at in _rows(
        conn,
        "SELECT job_name, job_file, max(finished_at) FROM _havn.job_runs "
        "WHERE status = 'success' AND finished_at IS NOT NULL GROUP BY 1, 2",
    ):
        # Written with current_timestamp: server local time.
        # A stream's row is named "stream (<name>)" (pipeline_engine.stream_spec).
        key = f"stream:{name[8:-1]}" if file == "stream" else f"job:{name}"
        outcomes.setdefault(key, []).append((as_instant(at), "success"))

    out = []
    for spec in specs:
        seen = outcomes.get(spec.key, [])
        good = max((at for at, status in seen if status == "success"), default=None)
        last = max(seen, default=None)
        bad = max(((at, status) for at, status in seen if status in BAD), default=None)
        out.append({
            "kind": spec.kind,
            "name": spec.name,
            "last_status": last[1] if last else None,
            "last_success_at": _iso(good),
            "last_failure_at": _iso(bad[0]) if bad else None,
            "failing": bad is not None and (good is None or good < bad[0]),
        })
    return out


def _iso(at: datetime.datetime | None) -> str | None:
    return at.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z") if at else None


def inspect_workspace(conn, project_dir: Path, config, db_path: Path) -> dict:
    """The full picture. ``conn`` is None when the warehouse cannot be read."""
    out: dict = {
        "database": False,
        "disk": disk_state(Path(db_path)),
        "scheduler": {"running": False, "last_seen": None},
        "schedules": None,
        "last_failure": None,
    }
    if conn is not None:
        try:
            conn.execute("SELECT 1").fetchone()
            out["database"] = True
            seen = _last_seen(conn)
            now = datetime.datetime.now(UTC)
            out["scheduler"] = {
                "running": seen is not None and now - seen < SCHEDULER_SILENT_AFTER,
                "last_seen": _iso(seen),
            }
            out["schedules"] = schedule_states(conn, project_dir, config)
        except Exception as e:
            logger.warning("Could not read the state of the scheduled runs: %s", e)
    out["last_failure"] = last_failure(out["schedules"] or [])
    out["healthy"] = _is_healthy(out)
    return out


def last_failure(schedules: list[dict]) -> dict | None:
    """The schedule that failed most recently and has not succeeded since."""
    failing = [s for s in schedules if s["failing"]]
    if not failing:
        return None
    newest = max(failing, key=lambda s: s["last_failure_at"])
    return {k: newest[k] for k in ("kind", "name", "last_status", "last_failure_at")}


def _is_healthy(state: dict) -> bool:
    schedules = state["schedules"]
    return (
        state["database"]
        and schedules is not None
        and not any(s["failing"] for s in schedules)
        and (state["scheduler"]["running"] or not schedules)
        and not (state["disk"] or {}).get("low", False)
    )


def summary(state: dict) -> dict:
    """The part that may be shown to anyone: counts and booleans."""
    schedules = state["schedules"]
    return {
        "healthy": state["healthy"],
        "disk_low": state["disk"]["low"] if state["disk"] else None,
        "scheduler_running": state["scheduler"]["running"],
        "schedules": len(schedules) if schedules is not None else None,
        "schedules_failing": sum(s["failing"] for s in schedules) if schedules is not None else None,
    }
