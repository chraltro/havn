"""Data quality endpoints: profiles, assertions, freshness, alerts, and contracts."""

from __future__ import annotations

import json

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from havn.server.deps import (
    PageLimit,
    DbConn,
    DbConnReadOnly,
    DETAILS_KEPT_BACK,
    _counts_withheld,
    _checks_without_details,
    _details_withheld,
    _discover_models_cached,
    _get_config,
    _get_project_dir,
    _governed_tables,
    _is_governed,
    _require_permission,
    ensure_meta_table,
)

router = APIRouter()


# --- Pydantic models ---


class TestAlertRequest(BaseModel):
    channel: str = Field(..., pattern=r"^(slack|webhook|log)$")
    slack_webhook_url: str | None = None
    webhook_url: str | None = None


class AnomalyConfigUpdate(BaseModel):
    enabled: bool | None = None
    lookback: int | None = Field(None, ge=3, le=1000)
    threshold: float | None = Field(None, gt=0.0, le=10.0)


# --- Freshness ---


@router.get("/api/freshness")
def get_freshness(
    request: Request,
    conn: DbConnReadOnly,
    max_hours: float = 24.0,
    include_sources: bool = False,
    source_min_rows: int = 0,
) -> list[dict]:
    """Check model freshness: which models are stale?

    With ``include_sources=true`` the response also carries each model's
    upstream row counts and source-freshness check results, computed
    from the model's ``@source_freshness`` directives. ``source_min_rows``
    flips a model to stale if any source has fewer than N rows — direct
    fix for the "0 rows ≠ fresh" footgun.
    """
    user = _require_permission(request, "read")
    from havn.engine.transform import check_freshness

    ensure_meta_table(conn)
    transform_dir = None
    if include_sources:
        from havn.server.routes.models import _get_project_dir

        transform_dir = _get_project_dir() / "transform"
    found = check_freshness(
        conn,
        max_age_hours=max_hours,
        include_sources=include_sources,
        source_min_rows=source_min_rows,
        transform_dir=transform_dir,
    )
    # Counted over every row, and the newest load time is that of rows this reader may not be shown.
    withheld = _counts_withheld(user, conn)
    for entry in found:
        if withheld(entry.get("model")):
            entry["row_count"] = None
        for source in entry.get("sources") or []:
            if withheld(source.get("table")):
                source["row_count"] = None
                source["max_loaded_at"] = None
    return found


# --- Model profiles ---


@router.get("/api/profiles")
def get_profiles(request: Request, conn: DbConnReadOnly) -> list[dict]:
    """Get auto-computed profile stats for all models."""
    user = _require_permission(request, "read")
    ensure_meta_table(conn)
    rows = conn.execute(
        "SELECT model_path, row_count, column_count, null_percentages, distinct_counts, profiled_at "
        "FROM _havn.model_profiles ORDER BY model_path"
    ).fetchall()
    shown = _shown_profile(user, conn)
    return [
        {
            "model": r[0],
            "column_count": r[2],
            **shown(r[0], r[1], r[3], r[4]),
            "profiled_at": str(r[5]) if r[5] else None,
        }
        for r in rows
    ]


def _shown_profile(user: dict, conn):
    """What of a stored profile ``user`` is shown. It was measured over every row and every value.

    So the row count is kept from a reader a row policy filters, and the
    nulls and distinct values of the columns from a reader a mask or a row
    policy applies to.
    """
    governed = _governed_tables(user, conn)
    withheld = _counts_withheld(user, conn)

    def shown(model: str, row_count, nulls, distincts) -> dict:
        open_to_them = not governed(model)
        return {
            "row_count": None if withheld(model) else row_count,
            "null_percentages": json.loads(nulls) if nulls and open_to_them else {},
            "distinct_counts": json.loads(distincts) if distincts and open_to_them else {},
        }

    return shown


@router.get("/api/profiles/{model_name}")
def get_profile(
    request: Request, model_name: str, conn: DbConnReadOnly
) -> dict:
    """Get profile stats for a specific model."""
    user = _require_permission(request, "read")
    ensure_meta_table(conn)
    row = conn.execute(
        "SELECT model_path, row_count, column_count, null_percentages, distinct_counts, profiled_at "
        "FROM _havn.model_profiles WHERE model_path = ?",
        [model_name],
    ).fetchone()
    if not row:
        raise HTTPException(
            404, f"No profile for '{model_name}'. Run havn transform first."
        )
    return {
        "model": row[0],
        "column_count": row[2],
        **_shown_profile(user, conn)(row[0], row[1], row[3], row[4]),
        "profiled_at": str(row[5]) if row[5] else None,
    }


# --- Assertions ---


@router.get("/api/assertions")
def get_assertions(
    request: Request, conn: DbConnReadOnly, limit: PageLimit = 100
) -> list[dict]:
    """The current result of every check: the latest run of each one the
    project still declares.

    This used to return the last ``limit`` rows of the raw history, and the
    page computed its pass rate from them -- so one check counted once per
    run, failures of checks since edited or deleted kept counting, and once
    the history passed ``limit`` rows older models dropped out. ``limit``
    still caps the response size.
    """
    user = _require_permission(request, "read")
    ensure_meta_table(conn)
    from havn.engine.transform.quality import current_assertion_results

    models = _discover_models_cached(_get_project_dir() / "transform")
    rows = current_assertion_results(conn, models)
    rows.sort(key=lambda r: r[5] or "", reverse=True)
    noted = _details_withheld(user, conn)
    return [
        {
            "model": r[0],
            "expression": r[1],
            "passed": r[2],
            # Written from every row: "got 3 rows", or the values that were not expected.
            "detail": DETAILS_KEPT_BACK if r[3] and noted(r[0]) else r[3],
            "severity": r[4],
            "checked_at": str(r[5]) if r[5] else None,
        }
        for r in rows[:limit]
    ]


@router.get("/api/assertions/{model_name}")
def get_model_assertions(
    request: Request, model_name: str, conn: DbConnReadOnly
) -> list[dict]:
    """Get assertion results for a specific model."""
    user = _require_permission(request, "read")
    ensure_meta_table(conn)
    rows = conn.execute(
        """
        SELECT model_path, expression, passed, detail, checked_at
        FROM _havn.assertion_results
        WHERE model_path = ?
        ORDER BY checked_at DESC
        LIMIT 50
        """,
        [model_name],
    ).fetchall()
    kept_back = _details_withheld(user, conn)(model_name)
    return [
        {
            "model": r[0],
            "expression": r[1],
            "passed": r[2],
            "detail": DETAILS_KEPT_BACK if r[3] and kept_back else r[3],
            "checked_at": str(r[4]) if r[4] else None,
        }
        for r in rows
    ]


# --- Alerts ---


@router.get("/api/alerts")
def get_alert_history(
    request: Request, conn: DbConnReadOnly, limit: PageLimit = 50
) -> list[dict]:
    """Get alert history."""
    user = _require_permission(request, "read")
    ensure_meta_table(conn)
    # An alert quotes the error or the check it was sent for, and names a table or a whole pipeline.
    governed, noted = _is_governed(user, conn), _details_withheld(user, conn)
    rows = conn.execute(
        """
        SELECT alert_type, channel, target, message, status, sent_at, error
        FROM _havn.alert_log
        ORDER BY sent_at DESC
        LIMIT ?
        """,
        [limit],
    ).fetchall()
    return [
        {
            "alert_type": r[0],
            "channel": r[1],
            "target": r[2],
            "message": DETAILS_KEPT_BACK if governed and ("." not in str(r[2]) or noted(r[2])) else r[3],
            "status": r[4],
            "sent_at": str(r[5]) if r[5] else None,
            "error": r[6],
        }
        for r in rows
    ]


@router.post("/api/alerts/test")
def test_alert(request: Request, req: TestAlertRequest) -> dict:
    """Send a test alert to verify configuration."""
    _require_permission(request, "execute")
    from havn.engine.alerts import Alert, AlertConfig, send_alert

    config = AlertConfig(
        slack_webhook_url=req.slack_webhook_url,
        webhook_url=req.webhook_url,
        channels=[req.channel],
    )
    alert = Alert(
        alert_type="test",
        target="havn_test",
        message="This is a test alert from havn. If you see this, alerts are working!",
        details={"source": "havn alerts test"},
    )
    results = send_alert(alert, config)
    if results and results[0].get("status") == "sent":
        return {"status": "sent", "channel": req.channel}
    error = (
        results[0].get("error", "Unknown error")
        if results
        else "No channels configured"
    )
    raise HTTPException(400, f"Alert test failed: {error}")


# --- Data Contracts ---


@router.get("/api/contracts")
def list_contracts(request: Request) -> list[dict]:
    """List all discovered contracts."""
    _require_permission(request, "read")
    from havn.engine.contracts import discover_contracts

    contracts_dir = _get_project_dir() / "contracts"
    contracts = discover_contracts(contracts_dir)
    return [
        {
            "name": c.name,
            "model": c.model,
            "description": c.description,
            "severity": c.severity,
            "assertions": c.assertions,
            "notify": c.notify,
            "escalate_after": c.escalate_after,
            "path": str(c.path) if c.path else None,
            "columns": [
                {
                    "name": col.name,
                    "type": col.type,
                    "nullable": col.nullable,
                    "description": col.description,
                }
                for col in c.columns
            ],
            "strict": c.strict,
            "on_widen": c.on_widen,
            "errors": c.errors,
        }
        for c in contracts
    ]


@router.post("/api/contracts/run")
def run_contracts_endpoint(request: Request, conn: DbConn) -> dict:
    """Run all data contracts and return results."""
    user = _require_permission(request, "read")
    from havn.engine.contracts import run_contracts

    contracts_dir = _get_project_dir() / "contracts"
    results = run_contracts(conn, contracts_dir)
    return {
        "total": len(results),
        "passed": sum(1 for r in results if r.passed),
        "failed": sum(1 for r in results if not r.passed),
        "results": _checks_without_details(_details_withheld(user, conn), [
            {
                "contract_name": r.contract_name,
                "model": r.model,
                "passed": r.passed,
                "severity": r.severity,
                "duration_ms": r.duration_ms,
                "error": r.error,
                "assertions": r.results,
                "consecutive_failures": r.consecutive_failures,
                "schema_findings": [
                    {
                        "column": f.column,
                        "kind": f.kind,
                        "severity": f.severity,
                        "message": f.message,
                        "declared": f.declared,
                        "actual": f.actual,
                    }
                    for f in r.schema_findings
                ],
            }
            for r in results
        ]),
    }


@router.get("/api/contracts/history")
def get_contracts_history(
    request: Request, conn: DbConnReadOnly
) -> list[dict]:
    """Get recent contract evaluation history."""
    user = _require_permission(request, "read")
    from havn.engine.contracts import get_contract_history

    return _checks_without_details(_details_withheld(user, conn), get_contract_history(conn, limit=100))


@router.get("/api/contracts/{model_name}/history")
def get_contract_model_history(
    request: Request, model_name: str, conn: DbConnReadOnly
) -> list[dict]:
    """Get contract evaluation history for a specific model with trends."""
    user = _require_permission(request, "read")
    from havn.engine.contracts import get_contract_model_history

    return _checks_without_details(_details_withheld(user, conn),
                                   get_contract_model_history(conn, model_name, limit=50))


# --- Anomaly Detection ---


@router.get("/api/anomalies")
def get_anomalies(
    request: Request,
    conn: DbConnReadOnly,
    limit: PageLimit = 100,
    model: str | None = None,
) -> list[dict]:
    """List recent anomalies, optionally filtered by model."""
    user = _require_permission(request, "read")
    ensure_meta_table(conn)
    if model:
        rows = conn.execute(
            """
            SELECT model_name, metric, current_value, mean_value, stddev_value,
                   z_score, direction, message, detected_at
            FROM _havn.anomaly_log
            WHERE model_name = ?
            ORDER BY detected_at DESC
            LIMIT ?
            """,
            [model, limit],
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT model_name, metric, current_value, mean_value, stddev_value,
                   z_score, direction, message, detected_at
            FROM _havn.anomaly_log
            ORDER BY detected_at DESC
            LIMIT ?
            """,
            [limit],
        ).fetchall()
    return _shown_anomalies(user, conn, rows)


def _shown_anomalies(user: dict, conn, rows: list[tuple]) -> list[dict]:
    """Rows of the anomaly log as ``user`` is shown them."""
    governed = _governed_tables(user, conn)
    return [
        {
            "model": r[0],
            "metric": r[1],
            "direction": r[6],
            "detected_at": str(r[8]) if r[8] else None,
            # Measured over every row and every value, the ones this reader is not shown too.
            **({"current_value": None, "mean_value": None, "stddev_value": None, "z_score": None,
                "message": "The figures are kept back: a mask or a row policy applies to what you read of this table."}
               if governed(r[0]) else
               {"current_value": r[2], "mean_value": r[3], "stddev_value": r[4], "z_score": r[5], "message": r[7]}),
        }
        for r in rows
    ]


@router.get("/api/anomalies/config")
def get_anomaly_config(request: Request) -> dict:
    """Get current anomaly detection configuration."""
    _require_permission(request, "read")
    config = _get_config()
    ad = config.quality.anomaly_detection
    return {
        "enabled": ad.enabled,
        "lookback": ad.lookback,
        "threshold": ad.threshold,
        "notify": ad.notify,
    }


@router.put("/api/anomalies/config")
def update_anomaly_config(request: Request, req: AnomalyConfigUpdate) -> dict:
    """Update anomaly detection settings in project.yml."""
    _require_permission(request, "write")
    from havn import yamlio

    project_dir = _get_project_dir()
    config_path = project_dir / "project.yml"
    if not config_path.exists():
        raise HTTPException(404, "project.yml not found")

    # Edited in place, keeping the user's comments and formatting.
    try:
        with yamlio.edit_yaml(config_path) as raw:
            anomaly = yamlio.ensure_map(raw, "quality", "anomaly_detection")

            if req.enabled is not None:
                yamlio.set_value(anomaly, "enabled", req.enabled)
            if req.lookback is not None:
                yamlio.set_value(anomaly, "lookback", req.lookback)
            if req.threshold is not None:
                yamlio.set_value(anomaly, "threshold", req.threshold)
    except yamlio.YamlLoadError as e:
        raise HTTPException(400, str(e))

    return {
        "status": "updated",
        "enabled": anomaly.get("enabled", True),
        "lookback": anomaly.get("lookback", 30),
        "threshold": anomaly.get("threshold", 2.0),
    }


@router.get("/api/anomalies/{model_name}")
def get_model_anomalies(
    request: Request, model_name: str, conn: DbConnReadOnly, limit: PageLimit = 50
) -> list[dict]:
    """Get anomalies for a specific model."""
    user = _require_permission(request, "read")
    ensure_meta_table(conn)
    rows = conn.execute(
        """
        SELECT model_name, metric, current_value, mean_value, stddev_value,
               z_score, direction, message, detected_at
        FROM _havn.anomaly_log
        WHERE model_name = ?
        ORDER BY detected_at DESC
        LIMIT ?
        """,
        [model_name, limit],
    ).fetchall()
    return _shown_anomalies(user, conn, rows)


@router.get("/api/anomalies/{model_name}/history")
def get_model_profile_history(
    request: Request, model_name: str, conn: DbConnReadOnly, limit: PageLimit = 30
) -> list[dict]:
    """Get profile history for a model (for sparkline/trend visualization)."""
    user = _require_permission(request, "read")
    ensure_meta_table(conn)
    rows = conn.execute(
        """
        SELECT row_count, null_percentages, distinct_counts, profiled_at
        FROM _havn.profile_history
        WHERE model_path = ?
        ORDER BY profiled_at ASC
        LIMIT ?
        """,
        [model_name, limit],
    ).fetchall()
    shown = _shown_profile(user, conn)
    return [
        {**shown(model_name, r[0], r[1], r[2]), "profiled_at": str(r[3]) if r[3] else None}
        for r in rows
    ]
