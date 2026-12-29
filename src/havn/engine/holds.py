"""Tables that were put back to an earlier state, and stay so until somebody releases them.

A restored table held the right figures until the next build, which wrote the
wrong ones back from the same SQL. Builds leave a held model as it is, forced
or not, and build what reads from it as usual.
"""

from __future__ import annotations

from typing import Any

import duckdb

from havn.clock import stamp
from havn.engine.database import ensure_meta_table, meta_column_exists


def held_models(conn: duckdb.DuckDBPyConnection) -> dict[str, dict[str, Any]]:
    """``{model: {held_at, held_by, reason}}``."""
    if not meta_column_exists(conn, "held_models"):
        return {}
    rows = conn.execute("SELECT model_path, held_at, held_by, reason FROM _havn.held_models ORDER BY model_path").fetchall()
    return {r[0]: {"held_at": stamp(r[1]), "held_by": r[2], "reason": r[3]} for r in rows}


#: How the reason a build skipped a table starts, when somebody holds it.
HELD = "Held since"


def held(conn: duckdb.DuckDBPyConnection, model: str) -> str | None:
    """Why a build leaves ``model`` alone, or None when it does not."""
    if not meta_column_exists(conn, "held_models"):
        return None
    row = conn.execute("SELECT held_at, held_by FROM _havn.held_models WHERE model_path = ?", [model]).fetchone()
    if row is None:
        return None
    who = f" by {row[1]}" if row[1] else ""
    return f"{HELD} {str(row[0])[:16]}{who}, so it was not built. Release it with: havn release {model}"


def hold(conn: duckdb.DuckDBPyConnection, models: list[str], *, by: str | None, reason: str) -> None:
    ensure_meta_table(conn)
    for model in models:
        conn.execute("DELETE FROM _havn.held_models WHERE model_path = ?", [model])
        conn.execute("INSERT INTO _havn.held_models VALUES (?, now()::TIMESTAMP, ?, ?)", [model, by, reason])


def release(conn: duckdb.DuckDBPyConnection, model: str) -> bool:
    """Let builds write ``model`` again, the next one even when its SQL has not changed."""
    if model not in held_models(conn):
        return False
    conn.execute("DELETE FROM _havn.held_models WHERE model_path = ?", [model])
    if meta_column_exists(conn, "model_state"):
        conn.execute("DELETE FROM _havn.model_state WHERE model_path = ?", [model])
    return True


def jobs_that_build(project_dir, model: str, conn: duckdb.DuckDBPyConnection | None = None) -> list[dict[str, Any]]:
    """The scheduled jobs that would write ``model``: ``[{name, next_run}]``, the first to run first."""
    from havn.engine.orchestration import discover_jobs, get_earliest_next_run
    from havn.engine.orchestration.plan import resolve_execution_plan
    from havn.engine.transform import build_dag, discover_all_models

    last: dict[str, str] = {}
    if conn is not None and meta_column_exists(conn, "job_runs"):
        last = {n: str(at) for n, at in conn.execute("SELECT job_name, max(started_at) FROM _havn.job_runs GROUP BY 1").fetchall() if at}
    dag = build_dag(discover_all_models(project_dir))
    out = []
    for job in discover_jobs(project_dir):
        schedules = job.schedules or ([job.cron] if job.cron else [])
        if not job.enabled or not schedules:
            continue
        try:
            plan = resolve_execution_plan(job.targets or [job.target], dag, project_dir, conn, resolve=job.resolve, exclude=job.exclude)
        except Exception:
            continue
        if any(s.type == "transform" and s.target == model for s in plan.steps):
            out.append({"name": job.name, "next_run": get_earliest_next_run(schedules, last_fire_iso=last.get(job.name))})
    out.sort(key=lambda j: j["next_run"] or "~")
    return [{**j, "next_run": stamp(j["next_run"])} for j in out]
