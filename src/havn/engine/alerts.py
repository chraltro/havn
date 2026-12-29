"""Alert and notification engine.

Supports Slack webhooks, generic webhooks, e-mail, and console logging.
Sends notifications for pipeline events: success, failure, assertion failures,
freshness warnings, and anomalies.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from urllib.request import Request, urlopen

import duckdb

from havn.engine.database import ensure_meta_table

logger = logging.getLogger("havn.alerts")


@dataclass
class AlertConfig:
    """Configuration for alert channels."""

    slack_webhook_url: str | None = None
    webhook_url: str | None = None
    channels: list[str] = field(default_factory=list)  # ["slack", "webhook", "email", "log"]
    email_to: list[str] = field(default_factory=list)
    smtp: Any = None    # ``reports.smtp`` of the project


def delivery(alerts: Any, channels: list[str] | None = None) -> AlertConfig:
    """Where ``alerts`` (the project's ``AlertsConfig``, or None) delivers. ``channels`` instead of its own when given."""
    return AlertConfig(
        slack_webhook_url=getattr(alerts, "slack_webhook_url", None),
        webhook_url=getattr(alerts, "webhook_url", None),
        # A copy: send_alert fills an empty list.
        channels=list(channels if channels is not None else getattr(alerts, "channels", None) or []),
        email_to=list(getattr(alerts, "email_to", None) or []),
        smtp=getattr(alerts, "smtp", None),
    )


@dataclass
class Alert:
    """A single alert to be sent."""

    alert_type: str  # "pipeline_success", "pipeline_failure", "assertion_failed", "stale_model", "anomaly"
    target: str  # model or stream name
    message: str
    details: dict[str, Any] = field(default_factory=dict)


def send_alert(
    alert: Alert,
    config: AlertConfig,
    conn: duckdb.DuckDBPyConnection | None = None,
) -> list[dict]:
    """Send an alert to all configured channels.

    Returns a list of {channel, status, error} dicts.
    """
    results = []
    channels = config.channels or []

    if not channels:
        # Auto-detect from config
        if config.slack_webhook_url:
            channels.append("slack")
        if config.webhook_url:
            channels.append("webhook")
        if config.email_to:
            channels.append("email")

    for channel in channels:
        try:
            if channel == "slack":
                _send_slack(alert, config)
                results.append({"channel": "slack", "status": "sent"})
            elif channel == "webhook":
                _send_webhook(alert, config)
                results.append({"channel": "webhook", "status": "sent"})
            elif channel == "email":
                _send_email(alert, config)
                results.append({"channel": "email", "status": "sent"})
            elif channel == "log":
                _send_log(alert)
                results.append({"channel": "log", "status": "sent"})
            else:
                results.append({"channel": channel, "status": "error", "error": f"Unknown channel: {channel}"})
        except Exception as e:
            logger.warning("Alert failed for channel %s: %s", channel, e)
            results.append({"channel": channel, "status": "error", "error": str(e)})

    # Log to database if connection provided
    if conn:
        try:
            ensure_meta_table(conn)
            for r in results:
                conn.execute(
                    """
                    INSERT INTO _havn.alert_log
                        (alert_type, channel, target, message, status, error)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    [alert.alert_type, r["channel"], alert.target, alert.message,
                     r["status"], r.get("error")],
                )
        except Exception as e:
            logger.warning("Failed to log alert: %s", e)

    return results


#: Slack refuses a whole message when one of its sections is longer than 3,000 characters.
SLACK_SECTION = 2900


def slack_text(text: Any, limit: int = SLACK_SECTION) -> str:
    """``text`` as Slack shows it as written.

    Slack reads ``<...>`` as a link or as a call to everyone in the channel, and drops what is neither.
    """
    return _slack_cut(str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"), limit)


def _slack_cut(text: str, limit: int) -> str:
    # Between characters: half of an "&lt;" would be shown as it is.
    return text if len(text) <= limit else re.sub(r"&[a-z]*$", "", text[: limit - 1]) + "\u2026"


def _send_slack(alert: Alert, config: AlertConfig) -> None:
    """Send a Slack message via incoming webhook."""
    if not config.slack_webhook_url:
        raise ValueError("No Slack webhook URL configured")

    emoji = {
        "pipeline_success": ":white_check_mark:",
        "pipeline_failure": ":x:",
        "assertion_failed": ":warning:",
        "stale_model": ":hourglass:",
        "anomaly": ":mag:",
        "live_model_failed": ":x:",
        "live_model_recovered": ":white_check_mark:",
        "not_started": ":alarm_clock:",
    }.get(alert.alert_type, ":bell:")

    blocks = [
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": f"{emoji} *{alert.alert_type.replace('_', ' ').title()}*\n{slack_text(alert.message, SLACK_SECTION - 100)}",
            },
        },
    ]

    # What the message already says at length is not said again under it.
    detail_lines = [f"*{k}:* {slack_text(v, 500)}" for k, v in alert.details.items() if len(str(v)) < 40 or str(v) not in alert.message]
    if detail_lines:
        blocks.append({
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": _slack_cut("\n".join(detail_lines), SLACK_SECTION),
            },
        })

    blocks.append({
        "type": "context",
        "elements": [
            {"type": "mrkdwn", "text": f"havn | {slack_text(alert.target, 200)} | {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"}
        ],
    })

    post_slack_payload(config.slack_webhook_url, {"blocks": blocks})


def post_slack_payload(webhook_url: str, payload: dict, timeout: float = 10) -> None:
    """POST a JSON payload to a Slack incoming webhook (or anything Slack-compatible).

    Raises on a non-2xx response or a transport error. Only http(s) URLs are
    accepted, so a mistyped ``file:`` URL in config cannot be opened.
    """
    if not webhook_url or not webhook_url.lower().startswith(("https://", "http://")):
        raise ValueError("Slack webhook URL must be an http(s) URL")
    req = Request(
        webhook_url,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urlopen(req, timeout=timeout) as resp:  # noqa: S310 - scheme checked above
        resp.read()


def _send_webhook(alert: Alert, config: AlertConfig) -> None:
    """Send a generic webhook notification."""
    if not config.webhook_url:
        raise ValueError("No webhook URL configured")
    if not config.webhook_url.lower().startswith(("https://", "http://")):
        raise ValueError("Webhook URL must be an http(s) URL")

    payload = json.dumps({
        "alert_type": alert.alert_type,
        "target": alert.target,
        "message": alert.message,
        "details": alert.details,
        "timestamp": datetime.now().isoformat(),
    }).encode()

    req = Request(
        config.webhook_url,
        data=payload,
        headers={"Content-Type": "application/json"},
    )
    urlopen(req, timeout=10)


#: What the subject of an e-mail says about the target.
_SUBJECT = {
    "pipeline_failure": "failed", "pipeline_success": "succeeded", "assertion_failed": "did not pass its checks",
    "stale_model": "tables have not been built for a while", "anomaly": "has unusual numbers",
    "live_model_failed": "failed", "live_model_recovered": "works again", "not_started": "did not run as planned",
    "perf_regression": "has become slower", "test": "this is a test",
}


def _send_email(alert: Alert, config: AlertConfig) -> None:
    """Send an e-mail to everybody in ``alerts.email_to``."""
    from havn.engine import mail

    if not config.email_to:
        raise ValueError("No address to send e-mail to: set alerts.email_to")
    what = _SUBJECT.get(alert.alert_type, alert.alert_type.replace("_", " "))
    msg = mail.new_message(f"havn: {alert.target} {what}", config.email_to, config.smtp)
    said = [f"{k.replace('_', ' ')}: {v}" for k, v in alert.details.items() if str(v) not in alert.message]
    msg.set_content("\n".join([
        alert.message.replace("`", ""), "", *said, "", f"Sent by havn at {datetime.now().strftime('%Y-%m-%d %H:%M')}.",
    ]))
    mail.send(msg, config.smtp)


def _send_log(alert: Alert) -> None:
    """Log an alert to the Python logger."""
    level = logging.WARNING if "fail" in alert.alert_type else logging.INFO
    logger.log(level, "[%s] %s: %s", alert.alert_type, alert.target, alert.message)


# --- Convenience functions for common alert types ---


def alert_pipeline_success(
    stream_name: str,
    duration_s: float,
    config: AlertConfig,
    conn: duckdb.DuckDBPyConnection | None = None,
    models_built: int = 0,
) -> list[dict]:
    """Send alert for successful pipeline completion."""
    alert = Alert(
        alert_type="pipeline_success",
        target=stream_name,
        message=f"Pipeline `{stream_name}` completed successfully in {duration_s}s",
        details={"duration": f"{duration_s}s", "models_built": models_built},
    )
    return send_alert(alert, config, conn)


def alert_pipeline_failure(
    stream_name: str,
    duration_s: float,
    error: str,
    config: AlertConfig,
    conn: duckdb.DuckDBPyConnection | None = None,
) -> list[dict]:
    """Send alert for pipeline failure."""
    alert = Alert(
        alert_type="pipeline_failure",
        target=stream_name,
        message=f"Pipeline `{stream_name}` failed after {duration_s}s: {error}",
        details={"duration": f"{duration_s}s", "error": error},
    )
    return send_alert(alert, config, conn)


def alert_assertion_failed(
    model_name: str,
    failed_assertions: list[dict],
    config: AlertConfig,
    conn: duckdb.DuckDBPyConnection | None = None,
) -> list[dict]:
    """Send alert for failed data quality assertions."""
    assertion_list = ", ".join(a["expression"] for a in failed_assertions)
    alert = Alert(
        alert_type="assertion_failed",
        target=model_name,
        message=f"Data quality check failed for `{model_name}`: {assertion_list}",
        details={
            "model": model_name,
            "failed_assertions": len(failed_assertions),
            "assertions": assertion_list,
        },
    )
    return send_alert(alert, config, conn)


def alert_stale_models(
    stale_models: list[dict],
    config: AlertConfig,
    conn: duckdb.DuckDBPyConnection | None = None,
) -> list[dict]:
    """Send alert for stale (outdated) models."""
    model_list = ", ".join(f"`{m['model']}` ({m['hours_since_run']}h)" for m in stale_models[:5])
    alert = Alert(
        alert_type="stale_model",
        target="freshness_check",
        message=f"{len(stale_models)} model(s) are stale: {model_list}",
        details={
            "stale_count": len(stale_models),
            "models": model_list,
        },
    )
    return send_alert(alert, config, conn)
