"""Freshness monitoring of models and sources."""

from __future__ import annotations

import logging
from pathlib import Path

import duckdb

from havn.clock import stamp

from .presence import presence

logger = logging.getLogger("havn.transform")


def check_freshness(
    conn: duckdb.DuckDBPyConnection,
    max_age_hours: float = 24.0,
    *,
    include_sources: bool = False,
    source_min_rows: int = 0,
    transform_dir: Path | None = None,
    project_dir: Path | None = None,
) -> list[dict]:
    """Check freshness of all models. Returns stale models.

    A model is stale if it hasn't been run within ``max_age_hours``.
    When ``include_sources=True`` the source-side row counts and
    max-on-column timestamps from each model's ``@source_freshness``
    contracts are joined into the result. ``source_min_rows > 0``
    additionally flips a model to stale if any source has fewer than
    that many rows (the "0 rows ≠ fresh" guarantee).

    With ``project_dir`` every entry says what the name is (``kind``: model,
    seed or gone), models that were never built are listed as well, and names
    with neither file nor table are left out.
    """
    try:
        rows = conn.execute(
            """
            SELECT model_path, last_run_at, run_duration_ms,
                   -- A view holds no rows of its own, so the 0 recorded for it is not a count.
                   CASE WHEN materialized_as = 'view' THEN NULL ELSE row_count END AS row_count,
                   EXTRACT(EPOCH FROM (current_timestamp - last_run_at)) / 3600 AS hours_since
            FROM _havn.model_state
            ORDER BY last_run_at ASC
            """
        ).fetchall()
    except duckdb.Error as e:
        logger.warning("Failed to check freshness: %s", e)
        return []

    # Build a model_path -> source_specs lookup if sources are requested.
    source_specs_by_model: dict[str, list[dict]] = {}
    # Live models are judged by lag, not by when they last ran: one that has
    # applied everything its sources hold is fresh however long ago that was,
    # and one sitting on data older than live.max_lag is stale however
    # recently it refreshed.
    live_lags: dict[str, float] = {}
    max_lag = 300.0
    if transform_dir is not None:
        try:
            from .discovery import discover_all_models

            project_root = Path(transform_dir).parent
            all_models = discover_all_models(project_root)
            if include_sources:
                for m in all_models:
                    if m.source_freshness:
                        source_specs_by_model[m.full_name] = m.source_freshness
            if any(m.live for m in all_models):
                from havn.engine.live.settings import LiveSettings
                from havn.engine.live.status import live_freshness

                live_lags = live_freshness(conn, all_models)
                try:
                    from havn.config import load_project

                    max_lag = LiveSettings.from_raw(load_project(project_root).live).max_lag
                except Exception:
                    pass
        except Exception as e:
            logger.debug("Couldn't load model source specs: %s", e)

    results = []
    for model_path, last_run, duration_ms, row_count, hours_since in rows:
        entry: dict = {
            "model": model_path,
            "last_run_at": stamp(last_run),
            "hours_since_run": round(hours_since, 1) if hours_since is not None else None,
            "is_stale": hours_since is not None and hours_since > max_age_hours,
            "row_count": row_count,
        }
        if model_path in live_lags:
            lag = live_lags[model_path]
            entry["live"] = True
            entry["lag_seconds"] = round(lag, 3)
            entry["is_stale"] = lag > max_lag
        if include_sources:
            specs = source_specs_by_model.get(model_path, [])
            sources_out: list[dict] = []
            for spec in specs:
                src = {
                    "table": spec["table"],
                    "on": spec.get("on"),
                    "row_count": None,
                    "max_loaded_at": None,
                    "age_seconds": None,
                    "is_stale": False,
                    "error": None,
                }
                try:
                    cnt = conn.execute(f"SELECT COUNT(*) FROM {spec['table']}").fetchone()
                    src["row_count"] = int(cnt[0]) if cnt else 0
                    if spec.get("on"):
                        on = spec["on"]
                        # Cast MAX() to VARCHAR in SQL: returning a bare
                        # TIMESTAMP/TIMESTAMPTZ across the DuckDB→Python
                        # boundary needs pytz on some installs and crashes
                        # if it's missing. The string form is enough for
                        # human-readable surfacing; age comes from EXTRACT.
                        row = conn.execute(
                            f"SELECT CAST(MAX({on}) AS VARCHAR), "
                            f"EXTRACT(EPOCH FROM (current_timestamp - MAX({on}))) "
                            f"FROM {spec['table']}"
                        ).fetchone()
                        if row and row[0] is not None:
                            src["max_loaded_at"] = row[0]
                            src["age_seconds"] = float(row[1]) if row[1] is not None else None
                    max_age = int(spec.get("max_age_seconds") or 0)
                    if src["age_seconds"] is not None and max_age > 0:
                        src["is_stale"] = src["age_seconds"] > max_age
                    if source_min_rows > 0 and (src["row_count"] or 0) < source_min_rows:
                        src["is_stale"] = True
                except Exception as e:
                    src["error"] = str(e)
                    src["is_stale"] = True
                sources_out.append(src)
                # Roll up into the model's overall freshness verdict so
                # CI / alerts can read a single is_stale flag.
                if src["is_stale"]:
                    entry["is_stale"] = True
            entry["sources"] = sources_out
        results.append(entry)

    if project_dir is None:
        return results
    from .discovery import discover_all_models

    kinds = presence(conn, project_dir, [r["model"] for r in results])
    results = [{**r, "kind": kinds[r["model"]]} for r in results if r["model"] in kinds]
    for r in results:
        if r["kind"] == "gone":
            r["is_stale"] = False  # nothing builds it, so it is not late
    seen = {r["model"] for r in results}
    results += [
        {"model": m.full_name, "last_run_at": None, "hours_since_run": None, "is_stale": False, "row_count": None,
         "kind": "model", "inlined": m.materialized == "ephemeral", **({"sources": []} if include_sources else {})}
        for m in discover_all_models(project_dir) if m.full_name not in seen
    ]
    return results
