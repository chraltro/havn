"""Anomaly detection via statistical profiling.

Watched for each model: the row count, the average share of empty cells, the
average number of distinct values, and the sum and the average of each number
column (:func:`~havn.engine.transform.quality.summed_columns`). And for each
column the share of empty cells: a join that no longer finds its rows gives no
error, only a column without values (:func:`_emptied`).

Tracks profile metrics over N runs and alerts when current values deviate
significantly from historical baselines using Z-score analysis.
"""

from __future__ import annotations

import json
import logging
import math
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import duckdb

from havn.engine.transform.models import ProfileResult

logger = logging.getLogger("havn.anomaly")

# Default settings
DEFAULT_LOOKBACK = 30
DEFAULT_THRESHOLD = 2.0
MIN_HISTORY = 3
# Builds of the same data hold the same number, so the usual spread is nothing and
# any change would be endlessly far from it. This share of the mean is then the spread.
STEADY_SPREAD = 0.05
# Percentage points more of a column that are empty than in any build looked at, before it is told of.
MORE_EMPTY = 10.0
# Days the answers built on such a table say so, when nothing has settled it.
TOLD_FOR_DAYS = 30


@dataclass
class AnomalyResult:
    """A single anomaly detection result for one metric of one model."""

    model: str
    metric: str  # "row_count", "null_percentage", "distinct_count", "sum(column)", "avg(column)", "empty(column)"
    current_value: float
    mean: float
    stddev: float
    z_score: float | None   # None where no spread is measured
    is_anomaly: bool
    direction: str  # "increase" or "decrease"
    message: str  # Human-readable summary


def _mean(values: list[float]) -> float:
    """Compute arithmetic mean."""
    return sum(values) / len(values)


def _stddev(values: list[float], mean_val: float) -> float:
    """Compute population standard deviation."""
    if len(values) < 2:
        return 0.0
    variance = sum((x - mean_val) ** 2 for x in values) / len(values)
    return math.sqrt(variance)


def _format_number(val: float) -> str:
    """Format a number for human-readable display."""
    if abs(val) >= 1_000_000:
        return f"{val / 1_000_000:.1f}M"
    if abs(val) >= 1_000:
        return f"{val / 1_000:.1f}K"
    if val == int(val):
        return f"{int(val)}"
    return f"{val:.1f}"


def _pct_change(current: float, mean_val: float) -> str:
    """Format percentage change for messages."""
    if mean_val == 0:
        return "from 0"
    pct = abs((current - mean_val) / mean_val) * 100
    direction = "up" if current > mean_val else "down"
    return f"{direction} {pct:.0f}%"


def _check_metric(
    model: str,
    metric: str,
    current: float,
    history: list[float],
    threshold: float,
    least_spread: float = 0.0,
) -> AnomalyResult | None:
    """Check a single metric against its historical values.

    Returns an AnomalyResult if the check could be performed, or None if
    the metric should be skipped (not enough data, or it was always 0).
    ``least_spread`` is the smallest spread to measure by, as a share of the mean.
    """
    # Filter out None values
    valid = [v for v in history if v is not None]

    if len(valid) < MIN_HISTORY:
        return None

    mean_val = _mean(valid)
    std_val = _stddev(valid, mean_val)

    if std_val == 0.0 and current == mean_val:
        return None
    std_val = max(std_val, abs(mean_val) * (least_spread or (STEADY_SPREAD if std_val == 0.0 else 0.0)))
    if std_val == 0.0:
        return None

    z = (current - mean_val) / std_val
    is_anomaly = abs(z) > threshold
    direction = "increase" if z > 0 else "decrease"

    # Build human-readable message
    change = _pct_change(current, mean_val)
    msg = (
        f"{metric} {change} ({_format_number(current)} vs mean {_format_number(mean_val)})"
    )

    return AnomalyResult(
        model=model,
        metric=metric,
        current_value=current,
        mean=mean_val,
        stddev=std_val,
        z_score=round(z, 2),
        is_anomaly=is_anomaly,
        direction=direction,
        message=msg,
    )


def _get_profile_history(
    conn: duckdb.DuckDBPyConnection,
    model_name: str,
    lookback: int,
    exclude_id: str | None = None,
) -> list[dict[str, Any]]:
    """Fetch the last N profile snapshots from profile_history.

    ``exclude_id`` is the history row of the profile being tested (see
    ``ProfileResult.history_id``). It is left out so the baseline is the runs
    before this one: with the current value inside its own baseline, a single
    outlier among n values can reach at most |z| = sqrt(n - 1) under the
    population standard deviation, so with five or fewer runs no spike could
    cross the default threshold of 2.0, and every later z-score was damped.
    """
    from havn.engine.database import meta_column_exists

    try:
        totals = "number_totals" if meta_column_exists(conn, "profile_history", "number_totals") else "NULL"
        rows = conn.execute(
            f"""
            SELECT row_count, null_percentages, distinct_counts, {totals}
            FROM _havn.profile_history
            WHERE model_path = ? AND id IS DISTINCT FROM ?
            ORDER BY profiled_at DESC
            LIMIT ?
            """,
            [model_name, exclude_id, lookback],
        ).fetchall()
    except Exception:
        return []

    return [_figures(*row) for row in rows]


def _figures(row_count: Any, nulls: Any, distincts: Any, totals: Any) -> dict[str, Any]:
    """A row of ``_havn.profile_history``, read."""
    def read(text: Any) -> dict:
        try:
            return json.loads(text) if text else {}
        except (json.JSONDecodeError, TypeError):
            return {}

    return {"number_totals": read(totals), "row_count": row_count, "null_percentages": read(nulls), "distinct_counts": read(distincts)}


def _number(figures: dict[str, Any], metric: str) -> float | None:
    """The value of ``metric`` (see :class:`AnomalyResult`) in what :func:`_figures` gives."""
    if metric == "row_count":
        return figures["row_count"]
    if metric in ("null_percentage", "distinct_count"):
        values = list(figures["null_percentages" if metric == "null_percentage" else "distinct_counts"].values())
        return sum(values) / len(values) if values else None
    name, _, column = metric.rstrip(")").partition("(")
    if name == "empty":
        return figures["null_percentages"].get(column)
    return (figures["number_totals"].get(column) or {}).get(name)


def back_to_usual(
    conn: duckdb.DuckDBPyConnection, found: list[tuple[str, str, float | None, float | None, Any]], threshold: float,
) -> list[Any]:
    """For each ``(model, metric, mean, stddev, detected_at)``: when the first later build had a usual number again, or None.

    Usual is measured by the builds from before the strange one. A wrong
    number that is built again and again becomes a part of the spread, and
    would settle itself by the spread of today.
    """
    from havn.engine.database import meta_column_exists

    if not found:
        return []
    totals = "number_totals" if meta_column_exists(conn, "profile_history", "number_totals") else "NULL"
    later: dict[str, list[tuple[Any, dict[str, Any]]]] = {}
    for model in {f[0] for f in found}:
        since = min(f[4] for f in found if f[0] == model)
        later[model] = [(at, _figures(*rest)) for at, *rest in conn.execute(
            f"SELECT profiled_at, row_count, null_percentages, distinct_counts, {totals} FROM _havn.profile_history "
            "WHERE model_path = ? AND profiled_at > ? ORDER BY profiled_at", [model, since]).fetchall()]
    out = []
    for model, metric, mean, spread, detected_at in found:
        settled = None
        for at, figures in later[model] if mean is not None and spread is not None else ():
            value = _number(figures, metric)
            if at > detected_at and value is not None and abs(value - mean) <= threshold * spread:
                settled = at
                break
        out.append(settled)
    return out


def _emptied(
    model: str, profile: ProfileResult, history: list[dict[str, Any]], threshold: float,
) -> list[AnomalyResult]:
    """Columns that lost their values: empty in every row though the last build had values, or far emptier than ever.

    ``history`` has the newest build first.
    """
    out = []
    filled = [h["null_percentages"] for h in history if h["row_count"]]
    for column, now in profile.null_percentages.items():
        earlier = [float(h[column]) for h in filled if h.get(column) is not None]
        # A build that lost them too is no measure of how it should be.
        before = [share for share in earlier if share < 100.0]
        if not before or now <= max(before):
            continue
        if earlier[0] >= 100.0 if now >= 100.0 else (len(before) < MIN_HISTORY or now < max(before) + MORE_EMPTY):
            continue
        usual, most = _mean(before), max(before)
        # So wide that a build with no more empty cells than there ever were is back to usual.
        spread = max(most - usual, 0.1) / threshold
        out.append(AnomalyResult(
            model=model, metric=f"empty({column})", current_value=now, mean=usual, stddev=spread,
            z_score=None, is_anomaly=True, direction="increase",
            message=(f"{column} is empty in every row, and had values before" if now >= 100.0
                     else f"{column} is empty in {now:g}% of the rows, and never in more than {most:g}% before"),
        ))
    return out


def lost_values(conn: duckdb.DuckDBPyConnection, threshold: float = DEFAULT_THRESHOLD) -> list[dict[str, Any]]:
    """The columns that lost their values lately and have not got them back.

    ``{"model", "column", "share"}``; ``share`` is a figure from the whole table.
    """
    from havn.engine.database import meta_column_exists

    if not meta_column_exists(conn, "anomaly_log"):
        return []
    found = conn.execute(
        f"""
        SELECT model_name, metric, mean_value, stddev_value, detected_at, current_value FROM _havn.anomaly_log
        WHERE starts_with(metric, 'empty(') AND detected_at >= now() - INTERVAL {TOLD_FOR_DAYS} DAY
        QUALIFY row_number() OVER (PARTITION BY model_name, metric ORDER BY detected_at DESC) = 1
        ORDER BY model_name, metric
        """).fetchall()
    settled = back_to_usual(conn, [row[:5] for row in found], threshold)
    return [{"model": model, "column": metric[len("empty("):-1], "share": share}
            for (model, metric, _, _, _, share), over in zip(found, settled) if over is None]


def detect_anomalies(
    conn: duckdb.DuckDBPyConnection,
    model_name: str,
    current_profile: ProfileResult,
    lookback: int = DEFAULT_LOOKBACK,
    threshold: float = DEFAULT_THRESHOLD,
) -> list[AnomalyResult]:
    """Check current profile against historical for anomalies.

    Args:
        conn: DuckDB connection.
        model_name: Fully qualified model name (e.g. "bronze.customers").
        current_profile: The freshly computed profile. If it has been saved
            already (``_save_profile`` sets ``history_id``), its own history
            row is excluded from the baseline; an unsaved profile is compared
            with every stored row.
        lookback: Number of historical profiles to consider.
        threshold: Z-score threshold for anomaly flagging.

    Returns:
        List of AnomalyResult for metrics that were checked.
        Only includes results where sufficient data exists.
    """
    history = _get_profile_history(
        conn, model_name, lookback,
        exclude_id=getattr(current_profile, "history_id", None),
    )

    results: list[AnomalyResult] = _emptied(model_name, current_profile, history, threshold)
    if len(history) < MIN_HISTORY:
        return results

    # 1. Row count
    row_counts = [h["row_count"] for h in history if h["row_count"] is not None]
    rc = _check_metric(model_name, "row_count", float(current_profile.row_count), [float(x) for x in row_counts], threshold)
    if rc is not None:
        results.append(rc)

    # 2. Average null percentage across all columns
    if current_profile.null_percentages:
        current_avg_null = sum(current_profile.null_percentages.values()) / len(current_profile.null_percentages) if current_profile.null_percentages else 0.0
        hist_avg_nulls = []
        for h in history:
            pcts = h.get("null_percentages", {})
            if pcts:
                hist_avg_nulls.append(sum(pcts.values()) / len(pcts))
        nc = _check_metric(model_name, "null_percentage", current_avg_null, hist_avg_nulls, threshold)
        if nc is not None:
            results.append(nc)

    # 3. Average distinct count across all columns
    if current_profile.distinct_counts:
        current_avg_distinct = sum(current_profile.distinct_counts.values()) / len(current_profile.distinct_counts) if current_profile.distinct_counts else 0.0
        hist_avg_distincts = []
        for h in history:
            cts = h.get("distinct_counts", {})
            if cts:
                hist_avg_distincts.append(sum(cts.values()) / len(cts))
        dc = _check_metric(model_name, "distinct_count", current_avg_distinct, [float(x) for x in hist_avg_distincts], threshold)
        if dc is not None:
            results.append(dc)

    # 4. The sum of each number column, and its average where the sum says nothing.
    for column, figures in current_profile.number_totals.items():
        for name in ("sum", "avg"):
            before = [h["number_totals"][column][name] for h in history if column in h["number_totals"]]
            found = _check_metric(model_name, f"{name}({column})", figures[name], before, threshold, STEADY_SPREAD)
            if found is not None:
                results.append(found)
            if found is None or found.is_anomaly:
                break

    return results


def detect_all_anomalies(
    conn: duckdb.DuckDBPyConnection,
    profiles: dict[str, ProfileResult],
    lookback: int = DEFAULT_LOOKBACK,
    threshold: float = DEFAULT_THRESHOLD,
) -> list[AnomalyResult]:
    """Check all models after a transform run.

    Args:
        conn: DuckDB connection.
        profiles: Dict of model_name -> ProfileResult from the current run.
        lookback: Number of historical profiles to consider.
        threshold: Z-score threshold for anomaly flagging.

    Returns:
        List of all anomalies detected across all models.
    """
    all_anomalies: list[AnomalyResult] = []
    for model_name, profile in profiles.items():
        anomalies = detect_anomalies(conn, model_name, profile, lookback, threshold)
        all_anomalies.extend(a for a in anomalies if a.is_anomaly)
    return all_anomalies


def log_anomalies(
    conn: duckdb.DuckDBPyConnection,
    anomalies: list[AnomalyResult],
) -> None:
    """Save detected anomalies to the anomaly_log table."""
    for a in anomalies:
        try:
            conn.execute(
                """
                INSERT INTO _havn.anomaly_log
                    (model_name, metric, current_value, mean_value, stddev_value,
                     z_score, direction, message)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    a.model,
                    a.metric,
                    a.current_value,
                    a.mean,
                    a.stddev,
                    a.z_score,
                    a.direction,
                    a.message,
                ],
            )
        except Exception as e:
            logger.warning("Failed to log anomaly for %s: %s", a.model, e)


def without_figures(
    conn: duckdb.DuckDBPyConnection, anomalies: list[AnomalyResult], project_dir: Path | None,
) -> list[AnomalyResult]:
    """The anomalies as they may be sent and printed: no figures from a table that somebody may only read in part."""
    from havn.engine.governance import viewer_policies

    try:
        vp = viewer_policies(conn, {"username": "", "role": "viewer"}, project_dir)
        base, known = vp.governed_base_tables(), vp.snapshot.catalog

        def kept(model: str) -> bool:
            key = tuple(model.lower().split(".", 1))
            return key in vp.rows or key in vp.masked or key in vp.opaque or bool(set(known.closure(key)) & base)
    except Exception as e:
        logger.warning("Could not see which figures to keep back: %s", e)

        def kept(model: str) -> bool:
            return True

    return [replace(a, message=f"{a.metric} is far from the usual. The figures are under Quality, Anomalies.") if kept(a.model) else a
            for a in anomalies]


def alert_anomalies(
    anomalies: list[AnomalyResult],
    alert_config: Any,
    conn: duckdb.DuckDBPyConnection | None = None,
) -> None:
    """Send alerts for detected anomalies via the alerting system."""
    if not anomalies:
        return

    from havn.engine.alerts import Alert, delivery, send_alert
    from havn.engine.pipeline_alerts import alerts_configured

    if not alerts_configured(alert_config):
        return
    config = delivery(alert_config)

    # Group anomalies by model for compact alerts
    by_model: dict[str, list[AnomalyResult]] = {}
    for a in anomalies:
        by_model.setdefault(a.model, []).append(a)

    for model, model_anomalies in by_model.items():
        detail_lines = [a.message for a in model_anomalies]
        alert = Alert(
            alert_type="anomaly",
            target=model,
            message=f"Anomaly detected in `{model}`: {'; '.join(detail_lines)}",
            details={
                "model": model,
                "anomaly_count": len(model_anomalies),
                "metrics": ", ".join(a.metric for a in model_anomalies),
            },
        )
        send_alert(alert, config, conn)
