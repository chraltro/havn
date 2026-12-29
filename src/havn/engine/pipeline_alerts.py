"""Pipeline and assertion alerts driven by the ``alerts:`` block of project.yml.

Shared by the stream runner (``havn stream`` and scheduled streams), by
orchestration jobs and by every model build, so an unattended run alerts the
same way a manual one does. Delivery never raises: an unreachable Slack hook must not turn a
successful run into a failed one, or hide the real error of a failed one.
"""

from __future__ import annotations

import logging

logger = logging.getLogger("havn.alerts")


def alerts_configured(alerts) -> bool:
    """True when ``alerts`` names somewhere to deliver to.

    A URL (Slack or generic webhook) or an explicit ``channels`` list,
    which is how the URL-less ``log`` channel is enabled.
    """
    if alerts is None:
        return False
    return bool(
        getattr(alerts, "slack_webhook_url", None)
        or getattr(alerts, "webhook_url", None)
        or getattr(alerts, "channels", None)
    )


#: The names a job can have in ``notify``. ``none`` is nobody.
CHANNELS = ("slack", "webhook", "log")


def alerts_of(alerts, notify: list[str] | None):
    """``alerts`` for a job with ``notify``: only the channels it names, or the project's when it names none.

    A name that is no channel is passed over, so that a misspelt one does not silence the job.
    """
    names = [str(n).strip().lower() for n in notify or []]
    if "none" in names:
        return None
    named = [n for n in names if n in CHANNELS]
    return alerts.model_copy(update={"channels": named}) if named and alerts is not None else alerts


def who_is_told(alerts) -> list[str]:
    """The channels a failure reaches. Empty when nobody is told."""
    if not alerts_configured(alerts) or not alerts.on_failure:
        return []
    address = {"slack": alerts.slack_webhook_url, "webhook": alerts.webhook_url, "log": True}
    names = alerts.channels or ["slack", "webhook"]
    return [n for n in dict.fromkeys(names) if address.get(n)]


def _channels_of(alerts):
    """The delivery side of ``alerts``, as the alert engine takes it."""
    from havn.engine.alerts import AlertConfig

    return AlertConfig(
        slack_webhook_url=alerts.slack_webhook_url,
        webhook_url=alerts.webhook_url,
        # A copy: send_alert appends auto-detected channels to the list.
        channels=list(alerts.channels or []),
    )


def send_pipeline_alert(
    alerts,
    target: str,
    *,
    ok: bool,
    duration_s: float,
    conn=None,
    error: str | None = None,
    models_built: int = 0,
) -> list[dict]:
    """Send a ``pipeline_success`` or ``pipeline_failure`` alert for ``target``.

    ``alerts`` is the project's ``AlertsConfig``; ``on_failure`` and
    ``on_success`` decide whether anything is sent. Returns the per-channel
    results, or ``[]`` when nothing was sent or delivery itself blew up.
    """
    if not alerts_configured(alerts):
        return []
    if ok and not getattr(alerts, "on_success", True):
        return []
    if not ok and not getattr(alerts, "on_failure", True):
        return []
    try:
        from havn.engine.alerts import alert_pipeline_failure, alert_pipeline_success

        cfg = _channels_of(alerts)
        if ok:
            return alert_pipeline_success(target, duration_s, cfg, conn, models_built=models_built)
        return alert_pipeline_failure(target, duration_s, error or "failed", cfg, conn)
    except Exception as exc:  # never fail a run over its notification
        logger.warning("Pipeline alert for %s could not be sent: %s", target, exc)
        return []


def send_assertion_alert(project_dir, model_name: str, results: list, conn=None) -> list[dict]:
    """Send an ``assertion_failed`` alert for the assertions that rejected a build.

    ``results`` are the build's ``AssertionResult``s. Only a failed assertion
    of severity error counts: a warning does not stop the build and is not
    worth a message. ``alerts.on_assertion_failure`` turns this off. Without a
    ``project_dir`` there is no configuration to read and nothing is sent; the
    live runner builds that way and sends its own alert, once per outage.
    """
    failed = [r for r in results if not r.passed and (r.severity or "error") == "error"]
    if not failed or project_dir is None:
        return []
    try:
        from havn.config import load_project
        from havn.engine.alerts import alert_assertion_failed

        alerts = load_project(project_dir).alerts
        if not alerts_configured(alerts) or not alerts.on_assertion_failure:
            return []
        return alert_assertion_failed(
            model_name, [{"expression": r.expression} for r in failed], _channels_of(alerts), conn,
        )
    except Exception as exc:  # never fail a run over its notification
        logger.warning("Assertion alert for %s could not be sent: %s", model_name, exc)
        return []
