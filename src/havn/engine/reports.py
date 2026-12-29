"""Scheduled reports: deliver a dashboard (or one widget) by email and Slack.

A report lives in ``_havn.reports`` and names a dashboard, optionally one
widget, a cron schedule (``engine/cron.py``), recipients, the formats to
attach, fixed filter/parameter values and an optional condition ("only send
when revenue < 1000"). Each run is recorded in ``_havn.report_deliveries``
and in the audit log.

Governance: a report runs as its **owner** (the user who created it), with
the owner's current role, through the shared governed read path. Demoting
the owner narrows what the next delivery contains; deleting the owner stops
the report. Filters and parameters must be ones the dashboard declares.

Scheduling: ``SchedulerThread`` (``engine/scheduler.py``) treats a report
like a scheduled stream or job, with the project's ``scheduler:`` settings
for time zone, overlap and catch-up, and records its fires in
``_havn.schedule_history``. The newest fire is also stored on the report row,
so a restart inside the minute does not send twice.
"""

from __future__ import annotations

import datetime as _dt
import json
import logging
import re
import secrets
import smtplib
import ssl
import unicodedata
from dataclasses import dataclass, field
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from typing import Any

import duckdb

from havn.clock import stamp
from havn.engine.currency import with_currency
from havn.engine.governed_query import QueryIdentity

logger = logging.getLogger("havn.engine.reports")

FORMATS = ("pdf", "png", "csv")
CONDITION_OPS = {
    "gt": ">", "gte": ">=", "lt": "<", "lte": "<=", "eq": "=", "ne": "!=",
    "has_rows": "returns rows", "no_rows": "returns no rows",
}
MAX_RECIPIENTS = 50
_EMAIL_RE = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)+$")
_ENV_REF_RE = re.compile(r"^\$\{(\w+)\}$")
_NAME_PUNCTUATION = " _.-"
MAX_NAME = 100


class ReportError(Exception):
    """A report definition is invalid or cannot run. ``status_code`` follows HTTP."""

    def __init__(self, status_code: int, message: str):
        super().__init__(message)
        self.status_code = status_code


# ---------------------------------------------------------------------------
# Storage
# ---------------------------------------------------------------------------


def ensure_report_tables(conn: duckdb.DuckDBPyConnection) -> None:
    """Kept for compatibility; the table is defined in :mod:`havn.engine.migrations`."""
    from havn.engine.database import ensure_meta_table

    ensure_meta_table(conn)


_REPORT_COLUMNS = (
    "id, name, dashboard_id, widget_id, schedule, enabled, owner, recipients, formats, "
    "filters, parameters, condition, subject, message, created_at, updated_at, "
    "last_run_at, last_status, last_error, last_fired_minute"
)


def _j(v: Any, default: Any) -> Any:
    if v is None:
        return default
    if isinstance(v, (dict, list)):
        return v
    try:
        return json.loads(v)
    except (TypeError, ValueError):
        return default


def _iso(v: Any) -> str | None:
    return stamp(v)


def _now() -> _dt.datetime:
    return _dt.datetime.now().replace(microsecond=0)


def _row_to_report(r: tuple) -> dict:
    return {
        "id": r[0],
        "name": r[1],
        "dashboard_id": r[2],
        "widget_id": r[3],
        "schedule": r[4],
        "enabled": bool(r[5]),
        "owner": r[6],
        "recipients": _j(r[7], {}),
        "formats": _j(r[8], []),
        "filters": _j(r[9], {}),
        "parameters": _j(r[10], {}),
        "condition": _j(r[11], None),
        "subject": r[12] or "",
        "message": r[13] or "",
        "created_at": _iso(r[14]),
        "updated_at": _iso(r[15]),
        "last_run_at": _iso(r[16]),
        "last_status": r[17],
        "last_error": r[18],
        "last_fired_minute": _iso(r[19]),
    }


def list_reports(conn: duckdb.DuckDBPyConnection) -> list[dict]:
    try:
        rows = conn.execute(f"SELECT {_REPORT_COLUMNS} FROM _havn.reports ORDER BY name").fetchall()
    except duckdb.CatalogException:
        return []
    return [_row_to_report(r) for r in rows]


def get_report(conn: duckdb.DuckDBPyConnection, report_id: str) -> dict | None:
    try:
        row = conn.execute(f"SELECT {_REPORT_COLUMNS} FROM _havn.reports WHERE id = ?", [report_id]).fetchone()
    except duckdb.CatalogException:
        return None
    return _row_to_report(row) if row else None


def find_report(conn: duckdb.DuckDBPyConnection, name_or_id: str) -> dict | None:
    """Look a report up by id, then by name (case-insensitive)."""
    report = get_report(conn, name_or_id)
    if report:
        return report
    try:
        row = conn.execute(
            f"SELECT {_REPORT_COLUMNS} FROM _havn.reports WHERE lower(name) = lower(?)", [clean_name(name_or_id)]
        ).fetchone()
    except duckdb.CatalogException:
        return None
    return _row_to_report(row) if row else None


def list_deliveries(conn: duckdb.DuckDBPyConnection, report_id: str, limit: int = 20) -> list[dict]:
    try:
        rows = conn.execute(
            "SELECT id, trigger, status, condition_met, channels, summary, error, started_at, finished_at "
            "FROM _havn.report_deliveries WHERE report_id = ? ORDER BY started_at DESC LIMIT ?",
            [report_id, max(1, min(limit, 200))],
        ).fetchall()
    except duckdb.CatalogException:
        return []
    return [
        {
            "id": r[0], "trigger": r[1], "status": r[2], "condition_met": r[3],
            "channels": _j(r[4], []), "summary": _j(r[5], {}), "error": r[6],
            "started_at": _iso(r[7]), "finished_at": _iso(r[8]),
        }
        for r in rows
    ]


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


def validate_recipients(recipients: dict | None, allowed_domains: list[str] | None = None) -> dict:
    """Normalise ``{"email": [...], "slack": [...]}`` and check every entry."""
    recipients = recipients or {}
    if not isinstance(recipients, dict):
        raise ReportError(400, "recipients must be an object with 'email' and/or 'slack' lists")
    emails_in = recipients.get("email") or []
    slack_in = recipients.get("slack") or []
    if isinstance(emails_in, str):
        emails_in = [e for e in re.split(r"[,\s;]+", emails_in) if e]
    if isinstance(slack_in, str):
        slack_in = [slack_in]
    if not isinstance(emails_in, list) or not isinstance(slack_in, list):
        raise ReportError(400, "recipients.email and recipients.slack must be lists")
    emails: list[str] = []
    domains = [d.lower().lstrip("@") for d in (allowed_domains or []) if d]
    for e in emails_in:
        e = str(e).strip()
        if not _EMAIL_RE.match(e) or len(e) > 254:
            raise ReportError(400, f"'{e}' is not a valid email address")
        if domains and e.rsplit("@", 1)[1].lower() not in domains:
            raise ReportError(
                400, f"'{e}' is outside the allowed recipient domains ({', '.join(domains)})"
            )
        if e.lower() not in [x.lower() for x in emails]:
            emails.append(e)
    slack: list[str] = []
    for t in slack_in:
        t = str(t).strip()
        if t == "default" or _ENV_REF_RE.match(t) or re.match(r"^https?://[^\s]+$", t):
            if t not in slack:
                slack.append(t)
        else:
            raise ReportError(
                400, "Slack targets are 'default', a ${VAR} from .env, or a webhook URL"
            )
    if len(emails) + len(slack) > MAX_RECIPIENTS:
        raise ReportError(400, f"At most {MAX_RECIPIENTS} recipients per report")
    return {"email": emails, "slack": slack}


def validate_condition(condition: dict | None, widget_ids: set[str]) -> dict | None:
    if not condition:
        return None
    if not isinstance(condition, dict):
        raise ReportError(400, "condition must be an object")
    op = condition.get("op")
    if op not in CONDITION_OPS:
        raise ReportError(400, f"condition.op must be one of: {', '.join(CONDITION_OPS)}")
    wid = condition.get("widget_id")
    if wid not in widget_ids:
        raise ReportError(400, "condition.widget_id must be a query widget on the dashboard")
    out: dict = {"widget_id": wid, "op": op}
    if condition.get("column"):
        col = str(condition["column"])
        if len(col) > 200:
            raise ReportError(400, "condition.column is too long")
        out["column"] = col
    if op not in ("has_rows", "no_rows"):
        value = condition.get("value")
        try:
            out["value"] = float(value)
        except (TypeError, ValueError):
            raise ReportError(400, "condition.value must be a number")
    return out


def clean_name(name: str | None) -> str:
    """The one spelling of a name: "å" can also be typed as "a" and a combining ring."""
    return unicodedata.normalize("NFC", name or "").strip()


def _is_safe_name(name: str) -> bool:
    """Letters and digits of any language, plus a little punctuation.

    The name ends up in file names, mail headers, URLs and log lines, so
    nothing that is a path part, a control or an invisible formatting
    character is in the list, and it cannot start with a dot or a dash.
    """
    if not 1 <= len(name) <= MAX_NAME or not name[0].isalnum():
        return False
    # Marks (category M) are the vowel signs of scripts such as Devanagari.
    return all(c.isalnum() or c in _NAME_PUNCTUATION or unicodedata.category(c)[0] == "M" for c in name)


def _header_text(text: str) -> str:
    """One line, without control characters: what a mail header can hold."""
    return "".join(c for c in " ".join(text.split()) if unicodedata.category(c) != "Cc")


def _validate_definition(conn: duckdb.DuckDBPyConnection, fields: dict, config) -> dict:
    from havn.engine.cron import CronError, parse_cron
    from havn.engine.dashboards.queries import FilterValueError, load_dashboard, runs_query, validate_viewer_inputs

    out = dict(fields)
    if "name" in out:
        name = clean_name(out["name"])
        if not _is_safe_name(name):
            raise ReportError(400, "name: 1-100 letters, digits, spaces, '.', '_' or '-', starting with a letter or digit")
        out["name"] = name
    dashboard = load_dashboard(conn, out["dashboard_id"])
    if dashboard is None:
        raise ReportError(404, "Dashboard not found")
    query_widgets = {w["id"] for w in dashboard["widgets"] if runs_query(w)}
    all_widgets = {w["id"] for w in dashboard["widgets"]}
    if out.get("widget_id") and out["widget_id"] not in all_widgets:
        raise ReportError(400, "widget_id is not a widget on this dashboard")
    if out.get("schedule"):
        try:
            parse_cron(out["schedule"])
        except CronError as e:
            raise ReportError(400, f"schedule: {e}")
    else:
        out["schedule"] = None
    formats = out.get("formats") or []
    bad = [f for f in formats if f not in FORMATS]
    if bad:
        raise ReportError(400, f"Unknown format(s): {', '.join(bad)}. Use: {', '.join(FORMATS)}")
    out["formats"] = list(dict.fromkeys(formats))
    allowed = getattr(getattr(config, "reports", None), "allowed_recipient_domains", None)
    out["recipients"] = validate_recipients(out.get("recipients"), allowed)
    try:
        f, p, _ = validate_viewer_inputs(dashboard, out.get("filters") or {}, out.get("parameters") or {})
    except FilterValueError as e:
        raise ReportError(400, str(e))
    out["filters"] = f
    out["parameters"] = {k: v for k, v in (out.get("parameters") or {}).items() if k in p}
    out["condition"] = validate_condition(out.get("condition"), query_widgets)
    out["subject"] = (out.get("subject") or "")[:300]
    out["message"] = (out.get("message") or "")[:4000]
    return out


def create_report(conn: duckdb.DuckDBPyConnection, fields: dict, owner: str, config=None) -> dict:
    ensure_report_tables(conn)
    data = _validate_definition(conn, fields, config)
    if find_report(conn, data["name"]):
        raise ReportError(409, f"A report named '{data['name']}' already exists")
    rid = "r" + secrets.token_hex(8)
    now = _now()
    conn.execute(
        f"""
        INSERT INTO _havn.reports (id, name, dashboard_id, widget_id, schedule, enabled, owner,
            recipients, formats, filters, parameters, condition, subject, message, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [rid, data["name"], data["dashboard_id"], data.get("widget_id") or None, data["schedule"],
         bool(data.get("enabled", True)), owner, json.dumps(data["recipients"]),
         json.dumps(data["formats"]), json.dumps(data["filters"]), json.dumps(data["parameters"]),
         json.dumps(data["condition"]) if data["condition"] else None,
         data["subject"], data["message"], now, now],
    )
    return get_report(conn, rid)


def update_report(conn: duckdb.DuckDBPyConnection, report_id: str, changes: dict, config=None) -> dict:
    current = get_report(conn, report_id)
    if current is None:
        raise ReportError(404, "Report not found")
    merged = {k: current[k] for k in (
        "name", "dashboard_id", "widget_id", "schedule", "enabled", "recipients", "formats",
        "filters", "parameters", "condition", "subject", "message",
    )}
    merged.update({k: v for k, v in changes.items() if k in merged})
    data = _validate_definition(conn, merged, config)
    other = find_report(conn, data["name"])
    if other and other["id"] != report_id:
        raise ReportError(409, f"A report named '{data['name']}' already exists")
    conn.execute(
        """
        UPDATE _havn.reports SET name = ?, dashboard_id = ?, widget_id = ?, schedule = ?, enabled = ?,
            recipients = ?, formats = ?, filters = ?, parameters = ?, condition = ?, subject = ?,
            message = ?, updated_at = ?
        WHERE id = ?
        """,
        [data["name"], data["dashboard_id"], data.get("widget_id") or None, data["schedule"],
         bool(data.get("enabled", True)), json.dumps(data["recipients"]), json.dumps(data["formats"]),
         json.dumps(data["filters"]), json.dumps(data["parameters"]),
         json.dumps(data["condition"]) if data["condition"] else None,
         data["subject"], data["message"], _now(), report_id],
    )
    return get_report(conn, report_id)


def delete_report(conn: duckdb.DuckDBPyConnection, report_id: str) -> bool:
    try:
        deleted = conn.execute("DELETE FROM _havn.reports WHERE id = ? RETURNING id", [report_id]).fetchall()
        conn.execute("DELETE FROM _havn.report_deliveries WHERE report_id = ?", [report_id])
    except duckdb.CatalogException:
        return False
    return bool(deleted)


def disable_reports_for_dashboard(conn: duckdb.DuckDBPyConnection, dashboard_id: str) -> int:
    """Called when a dashboard is deleted: its reports stop, with the reason on the row."""
    try:
        rows = conn.execute(
            "UPDATE _havn.reports SET enabled = FALSE, last_status = 'failed', "
            "last_error = 'The dashboard was deleted' WHERE dashboard_id = ? RETURNING id",
            [dashboard_id],
        ).fetchall()
    except duckdb.CatalogException:
        return 0
    return len(rows)


def public_view(report: dict) -> dict:
    """A report for API responses: Slack webhook URLs reduced to their host (they are secrets)."""
    out = dict(report)
    rec = dict(out.get("recipients") or {})
    rec["slack"] = [_mask_slack_target(t) for t in rec.get("slack") or []]
    out["recipients"] = rec
    return out


def _mask_slack_target(t: str) -> str:
    if t == "default" or _ENV_REF_RE.match(t):
        return t
    m = re.match(r"^(https?://[^/]+)", t)
    return f"{m.group(1)}/…" if m else "…"


# ---------------------------------------------------------------------------
# Identity
# ---------------------------------------------------------------------------


def owner_identity(conn: duckdb.DuckDBPyConnection, owner: str) -> QueryIdentity:
    """The identity a report runs as: its owner with the owner's current role.

    A report created with auth disabled is owned by ``local`` and runs as
    admin, which is what that user was; a deleted owner stops the report.
    """
    try:
        row = conn.execute("SELECT role FROM _havn.users WHERE username = ?", [owner]).fetchone()
    except duckdb.CatalogException:
        row = None
    if row:
        return QueryIdentity(username=owner, role=row[0], source="report")
    if owner == "local":
        return QueryIdentity(username="local", role="admin", source="report")
    raise ReportError(403, f"The report's owner '{owner}' no longer exists; reassign or delete the report")


# ---------------------------------------------------------------------------
# Running
# ---------------------------------------------------------------------------


@dataclass
class RenderedReport:
    subject: str
    html: str
    text: str
    attachments: list[tuple[str, str, bytes]] = field(default_factory=list)  # (filename, mime, content)
    inline_images: dict[str, bytes] = field(default_factory=dict)  # cid -> a PNG or a JPEG
    data: dict = field(default_factory=dict)
    condition_met: bool = True


def _served_config():
    from havn.config import load_project
    from havn.engine.governed_query import _default_project_dir

    return load_project(_default_project_dir())


def _language(config) -> str:
    """The language a report is written in: that of the simple view, and English in a project that does not use it."""
    from havn.engine.wizard.config import WizardConfigError, load_wizard_config

    try:
        wizard = load_wizard_config(config)
    except WizardConfigError:
        return "en"
    return wizard.locale if wizard.enabled else "en"


def collect_report_data(
    conn: duckdb.DuckDBPyConnection, report: dict, identity: QueryIdentity, config=None,
) -> dict:
    """Run the report's widgets as ``identity`` and return the data to render."""
    from havn.engine.dashboards.queries import (
        FilterValueError,
        load_dashboard,
        runs_query,
        validate_viewer_inputs,
    )
    from havn.engine.dashboards.tiles import DashboardRun
    from havn.engine.governed_query import GovernedQueryError
    from havn.engine.report_render import kpi_display

    dashboard = load_dashboard(conn, report["dashboard_id"])
    if dashboard is None:
        raise ReportError(404, "The report's dashboard no longer exists")
    try:
        filters, params, _ = validate_viewer_inputs(dashboard, report.get("filters"), report.get("parameters"))
    except FilterValueError as e:
        raise ReportError(400, str(e))
    max_rows = int(getattr(getattr(config, "reports", None), "max_rows_per_widget", 1000) or 1000)

    selected = dashboard["widgets"]
    if report.get("widget_id"):
        selected = [w for w in selected if w["id"] == report["widget_id"]]
        if not selected:
            raise ReportError(404, "The report's widget no longer exists")
    needed = {w["id"] for w in selected}
    cond = report.get("condition") or None
    if cond:
        needed.add(cond.get("widget_id"))

    from havn.engine.report_charts import units_note
    from havn.engine.report_render import say

    config = config or _served_config()
    locale = _language(config)
    run = DashboardRun(conn, dashboard, identity, config, filters=filters, parameters=params)
    results: dict[str, dict] = {}
    for w in dashboard["widgets"]:
        if w["id"] not in needed:
            continue
        entry = {
            "id": w["id"], "title": w.get("title") or "", "widget_type": w.get("widget_type"),
            "chart_type": w.get("chart_type"), "config": w.get("config") or {},
            "columns": [], "rows": [], "row_count": 0, "truncated": False, "error": None,
        }
        if runs_query(w):
            try:
                r = run.result(w, row_cap=max_rows)
                entry.update({k: r[k] for k in ("columns", "column_types", "rows", "row_count", "truncated", "tile") if k in r})
                entry["config"] = with_currency(entry["config"], r.get("currency"))
                entry["title"] = entry["title"] or (r.get("tile") or {}).get("title") or ""
                if missed := r.get("unfiltered") or (r.get("tile") or {}).get("unfiltered"):
                    entry["title"] = say({"locale": locale}, "unfiltered", title=entry["title"], names=", ".join(missed))
                if (r.get("tile") or {}).get("widget_type"):
                    entry["widget_type"], entry["chart_type"] = r["tile"]["widget_type"], r["tile"]["chart_type"]
            except (GovernedQueryError, FilterValueError) as e:
                entry["error"] = str(e)
        if w.get("widget_type") == "text" and not entry["config"].get("content") and w.get("sql_query"):
            entry["config"] = {**entry["config"], "content": w["sql_query"]}
        if entry["widget_type"] == "kpi" and not entry["error"]:
            entry["kpi"] = kpi_display(entry, locale)
        if entry["title"] and entry["widget_type"] != "table" and (note := units_note(entry["config"], entry["title"], locale)):
            entry["title"] = f"{entry['title']}, {note}"
            if entry.get("kpi"):
                entry["kpi"]["label"] = entry["title"]
        results[w["id"]] = entry

    return {
        "title": report.get("subject") or report.get("name") or dashboard["name"],
        "report_name": report.get("name"),
        "dashboard_name": dashboard["name"],
        "dashboard_id": dashboard["id"],
        "message": report.get("message") or "",
        "locale": locale,
        "generated_at": _now().isoformat(),
        "freshness": run.freshness([w for w in dashboard["widgets"] if w["id"] in needed]),
        "filters": filters,
        "widgets": [results[w["id"]] for w in selected if w["id"] in results],
        "_all_results": results,
        "run_as": {"username": identity.username, "role": identity.role},
    }


def evaluate_condition(condition: dict | None, data: dict) -> tuple[bool, str | None]:
    """(met, description). No condition means always send."""
    if not condition:
        return True, None
    from havn.engine.dashboards.queries import kpi_value
    from havn.engine.report_render import format_number, language, say

    w = data["_all_results"].get(condition["widget_id"])
    if w is None:
        return False, say(data, "gone")
    title = w.get("title") or say(data, "the_widget")
    if w.get("error"):
        return False, say(data, "broken", title=title, why=w["error"])
    op = condition["op"]
    if op == "has_rows":
        return w["row_count"] > 0, say(data, "has_rows", title=title, count=w["row_count"])
    if op == "no_rows":
        return w["row_count"] == 0, say(data, "has_none", title=title)
    # Without a column of its own, a condition is about the number the card shows.
    col, value = kpi_value(w, condition.get("column") or (w.get("config") or {}).get("value_column"))
    try:
        actual = float(value)
    except (TypeError, ValueError):
        return False, say(data, "not_number", title=title)
    target = float(condition["value"])
    met = {
        "gt": actual > target, "gte": actual >= target, "lt": actual < target,
        "lte": actual <= target, "eq": actual == target, "ne": actual != target,
    }[op]
    return met, say(data, "met" if met else "unmet", name=col, how=say(data, op),
                    actual=format_number(actual, language(data)), target=format_number(target, language(data)))


def _dashboard_link(conn: duckdb.DuckDBPyConnection, dashboard_id: str, base_url: str | None) -> str | None:
    """A link for recipients: the dashboard's signed-in share link, when there is one."""
    if not base_url:
        return None
    try:
        row = conn.execute(
            "SELECT id FROM _havn.dashboard_shares WHERE dashboard_id = ? AND mode = 'signed_in' "
            "AND revoked_at IS NULL AND (expires_at IS NULL OR expires_at > ?) "
            "ORDER BY created_at DESC LIMIT 1",
            [dashboard_id, _now()],
        ).fetchone()
    except duckdb.CatalogException:
        row = None
    return f"{base_url.rstrip('/')}/p/{row[0]}" if row else None


def render_report(conn: duckdb.DuckDBPyConnection, report: dict, data: dict, config=None) -> RenderedReport:
    """Turn collected data into the email/Slack payloads and attachments."""
    from havn.engine import logo
    from havn.engine.governed_query import _default_project_dir
    from havn.engine.report_render import (
        charts_available,
        logo_of,
        picture_of,
        render_dashboard_png,
        render_html,
        render_pdf,
        render_text,
        render_widget_png,
        safe_filename,
        say,
        widget_csv,
    )

    rcfg = getattr(config, "reports", None)
    charts = charts_available(getattr(rcfg, "charts", "auto") if rcfg else "auto")
    met, description = evaluate_condition(report.get("condition"), data)
    data["condition"] = {"met": met, "description": description} if description else None
    data["link_url"] = _dashboard_link(conn, report["dashboard_id"], getattr(rcfg, "base_url", None))
    data["logo"] = logo.load(_default_project_dir())
    formats = report.get("formats") or []
    notes: list[str] = []

    inline: dict[str, bytes] = {}
    cids: dict[str, str] = {}
    if charts:
        for w in data["widgets"]:
            png = render_widget_png(w, data.get("locale") or "en")
            if png:
                cid = f"chart-{safe_filename(w['id'])}"
                cids[w["id"]] = cid
                inline[cid] = png
    for w in data["widgets"]:
        if raw := picture_of(w):
            cid = f"picture-{safe_filename(w['id'])}"
            cids[w["id"]] = cid
            inline[cid] = raw
    if raw := logo_of(data):
        cids["logo"] = "logo"
        inline["logo"] = raw

    attachments: list[tuple[str, str, bytes]] = []
    base = safe_filename(report.get("name") or data["dashboard_name"], "report")
    if "pdf" in formats:
        attachments.append((f"{base}.pdf", "application/pdf", render_pdf(data, use_charts=charts)))
        if not charts:
            notes.append(say(data, "text_pdf"))
    if "png" in formats:
        png = render_dashboard_png(data) if charts else None
        if png:
            attachments.append((f"{base}.png", "image/png", png))
        else:
            notes.append(say(data, "nothing" if charts else "no_png"))
    if "csv" in formats:
        for w in data["widgets"]:
            if w.get("columns") and not w.get("error"):
                attachments.append((
                    f"{base}-{safe_filename(w.get('title') or w['id'])}.csv", "text/csv", widget_csv(w),
                ))
    data["notes"] = notes
    if attachments:
        data["attachments_note"] = say(data, "attached", count=len(attachments))
    subject = report.get("subject") or f"{report.get('name') or data['dashboard_name']}"
    if description and report.get("condition"):
        subject = f"{subject}: {description}" if met else subject
    return RenderedReport(
        subject=_header_text(subject)[:250],
        html=render_html(data, cids),
        text=render_text(data),
        attachments=attachments,
        inline_images=inline,
        data=data,
        condition_met=met,
    )


# ---------------------------------------------------------------------------
# Delivery
# ---------------------------------------------------------------------------


def _resolve_secret(value: str | None, what: str) -> str | None:
    if value is None:
        return None
    m = re.search(r"\$\{(\w+)\}", value)
    if m:
        raise ReportError(400, f"{what} references ${{{m.group(1)}}}, which is not set in .env")
    return value


def send_email(rendered: RenderedReport, to: list[str], smtp_cfg) -> None:
    """Send the rendered report to ``to`` via the project's SMTP settings."""
    host = _resolve_secret(getattr(smtp_cfg, "host", None), "reports.smtp.host")
    if not host:
        raise ReportError(400, "Email is not configured: set reports.smtp.host in project.yml")
    sender = _resolve_secret(smtp_cfg.from_address or smtp_cfg.username, "reports.smtp.from")
    if not sender:
        raise ReportError(400, "Set reports.smtp.from in project.yml")
    username = _resolve_secret(smtp_cfg.username, "reports.smtp.username")
    password = _resolve_secret(smtp_cfg.password, "reports.smtp.password")

    msg = EmailMessage()
    msg["Subject"] = rendered.subject
    msg["From"] = sender
    msg["To"] = ", ".join(to)
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain="havn.local")
    from havn.engine.report_render import picture_type

    msg.set_content(rendered.text)
    msg.add_alternative(rendered.html, subtype="html")
    html_part = msg.get_payload()[-1]
    for cid, png in rendered.inline_images.items():
        kind = picture_type(png)
        html_part.add_related(png, maintype="image", subtype=kind, cid=f"<{cid}>", filename=f"{cid}.{kind}")
    for filename, mime, content in rendered.attachments:
        maintype, subtype = mime.split("/", 1)
        msg.add_attachment(content, maintype=maintype, subtype=subtype, filename=filename)

    timeout = getattr(smtp_cfg, "timeout", 30) or 30
    if smtp_cfg.ssl:
        client = smtplib.SMTP_SSL(host, smtp_cfg.port or 465, timeout=timeout, context=ssl.create_default_context())
    else:
        client = smtplib.SMTP(host, smtp_cfg.port or 587, timeout=timeout)
    try:
        client.ehlo()
        if not smtp_cfg.ssl and smtp_cfg.starttls:
            client.starttls(context=ssl.create_default_context())
            client.ehlo()
        if username and password:
            client.login(username, password)
        client.send_message(msg)
    finally:
        try:
            client.quit()
        except Exception:
            pass


def slack_payload(rendered: RenderedReport) -> dict:
    """Slack Block Kit message: title, condition, KPI fields, top rows, link."""
    from havn.engine.alerts import slack_text
    from havn.engine.report_render import _made, _told, language, say, table_cells

    data = rendered.data
    blocks: list[dict] = [{"type": "header", "text": {"type": "plain_text", "text": rendered.subject[:150]}}]
    cond = data.get("condition")
    if cond and cond.get("description"):
        blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": f":bell: {say(data, 'because', why=slack_text(cond['description'], 1000))}"}})
    kpis = [w["kpi"] for w in data["widgets"] if w.get("kpi")]
    if kpis:
        blocks.append({
            "type": "section",
            "fields": [{"type": "mrkdwn", "text": f"*{slack_text(k['label'], 300)}*\n{slack_text(k['display'], 300)}"} for k in kpis[:10]],
        })
    for w in data["widgets"]:
        if w.get("kpi") or w.get("widget_type") in ("text", "image", "divider"):
            continue
        if w.get("error"):
            body = f"_{say(data, 'failed', why=slack_text(w['error'], 200))}_"
        else:
            lines = [" | ".join(_told(w, language(data)))]
            lines += [" | ".join(r) for r in table_cells(w, (w.get("rows") or [])[:8], language(data))[0]]
            more = w.get("row_count", 0) - 8
            # Three backticks in a cell would end the block early.
            body = "```" + slack_text("\n".join(lines).replace("```", "\u02cb\u02cb\u02cb"), 2500) + "```" + (f"\n{say(data, 'more_rows', more=more)}" if more > 0 else "")
        blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": f"*{slack_text(w.get('title') or say(data, 'untitled'), 200)}*\n{body}"}})
        if len(blocks) > 45:
            break
    context = f"{say(data, 'report')} \u00b7 {_made(data)}"
    blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": context}]})
    if data.get("link_url"):
        blocks.append({
            "type": "actions",
            "elements": [{"type": "button", "text": {"type": "plain_text", "text": say(data, "open")}, "url": data["link_url"]}],
        })
    return {"text": rendered.subject, "blocks": blocks}


def resolve_slack_target(target: str, config) -> str:
    """Turn a stored Slack target into a webhook URL."""
    import os

    if target == "default":
        url = getattr(getattr(config, "reports", None), "slack_webhook_url", None) or getattr(
            getattr(config, "alerts", None), "slack_webhook_url", None
        )
        if not url:
            raise ReportError(400, "No default Slack webhook: set reports.slack_webhook_url or alerts.slack_webhook_url")
        return _resolve_secret(url, "reports.slack_webhook_url")
    m = _ENV_REF_RE.match(target)
    if m:
        url = os.environ.get(m.group(1))
        if not url:
            raise ReportError(400, f"${{{m.group(1)}}} is not set in .env")
        return url
    return target


def deliver(rendered: RenderedReport, report: dict, config) -> list[dict]:
    """Send to every recipient; returns one result per channel target."""
    from havn.engine.alerts import post_slack_payload

    results: list[dict] = []
    recipients = report.get("recipients") or {}
    emails = recipients.get("email") or []
    if emails:
        try:
            send_email(rendered, emails, config.reports.smtp)
            results.append({"channel": "email", "target": ", ".join(emails), "status": "sent"})
        except Exception as e:
            logger.warning("Report %s email failed: %s", report.get("name"), e)
            results.append({"channel": "email", "target": ", ".join(emails), "status": "failed", "error": str(e)[:500]})
    payload = None
    for target in recipients.get("slack") or []:
        shown = _mask_slack_target(target)
        try:
            payload = payload or slack_payload(rendered)
            post_slack_payload(resolve_slack_target(target, config), payload)
            results.append({"channel": "slack", "target": shown, "status": "sent"})
        except Exception as e:
            logger.warning("Report %s Slack delivery failed: %s", report.get("name"), e)
            results.append({"channel": "slack", "target": shown, "status": "failed", "error": str(e)[:500]})
    return results


def _record(conn, report: dict, *, trigger: str, status: str, condition_met: bool | None,
            channels: list[dict], summary: dict, error: str | None, started: _dt.datetime) -> dict:
    did = "d" + secrets.token_hex(8)
    finished = _now()
    try:
        conn.execute(
            """
            INSERT INTO _havn.report_deliveries
                (id, report_id, trigger, status, condition_met, channels, summary, error, started_at, finished_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [did, report["id"], trigger, status, condition_met, json.dumps(channels),
             json.dumps(summary, default=str), error, started, finished],
        )
        conn.execute(
            "UPDATE _havn.reports SET last_run_at = ?, last_status = ?, last_error = ? WHERE id = ?",
            [finished, status, error, report["id"]],
        )
    except Exception:
        logger.warning("Failed to record delivery for report %s", report.get("name"), exc_info=True)
    try:
        from havn.engine.audit import log_audit

        sent_to = ", ".join(f"{c['channel']}:{c['target']}={c['status']}" for c in channels) or "none"
        log_audit(
            conn, user=report.get("owner") or "unknown", action="report_delivery",
            resource=f"report={report.get('name')}",
            detail=f"trigger={trigger} status={status} to={sent_to}" + (f" error={error[:200]}" if error else ""),
        )
    except Exception:
        logger.debug("Audit write failed for report delivery", exc_info=True)
    return {
        "id": did, "report_id": report["id"], "trigger": trigger, "status": status,
        "condition_met": condition_met, "channels": channels, "summary": summary, "error": error,
        "started_at": _iso(started), "finished_at": _iso(finished),
    }


def _summary(data: dict) -> dict:
    return {
        "kpis": [
            {"label": w["kpi"]["label"], "value": w["kpi"]["value"], "display": w["kpi"]["display"]}
            for w in data.get("widgets", []) if w.get("kpi")
        ],
        "widgets": len(data.get("widgets", [])),
        "errors": [w["title"] or w["id"] for w in data.get("widgets", []) if w.get("error")],
        "condition": (data.get("condition") or {}).get("description"),
        "run_as": data.get("run_as"),
    }


def prepare_report(conn: duckdb.DuckDBPyConnection, report: dict, config=None) -> RenderedReport:
    """Collect and render a report as its owner, without sending anything."""
    identity = owner_identity(conn, report["owner"])
    data = collect_report_data(conn, report, identity, config)
    return render_report(conn, report, data, config)


def run_report(
    conn: duckdb.DuckDBPyConnection, report: dict, config, *, trigger: str = "manual", force: bool = False,
) -> dict:
    """Collect, render and deliver one report, and record the delivery.

    ``force`` sends even when the report's condition is not met (used by
    "send now" when the user asks for it). Never raises for delivery
    problems; they are recorded on the delivery with status ``failed``.
    """
    ensure_report_tables(conn)
    started = _now()
    try:
        rendered = prepare_report(conn, report, config)
    except ReportError as e:
        return _record(conn, report, trigger=trigger, status="failed", condition_met=None,
                       channels=[], summary={}, error=str(e), started=started)
    except Exception as e:
        logger.exception("Report %s failed to render", report.get("name"))
        return _record(conn, report, trigger=trigger, status="failed", condition_met=None,
                       channels=[], summary={}, error=f"Rendering failed: {e}", started=started)
    summary = _summary(rendered.data)
    if not rendered.condition_met and not force:
        return _record(conn, report, trigger=trigger, status="skipped", condition_met=False,
                       channels=[], summary=summary,
                       error=None, started=started)
    recipients = report.get("recipients") or {}
    if not (recipients.get("email") or recipients.get("slack")):
        return _record(conn, report, trigger=trigger, status="failed", condition_met=rendered.condition_met,
                       channels=[], summary=summary, error="The report has no recipients", started=started)
    channels = deliver(rendered, report, config)
    sent = sum(1 for c in channels if c["status"] == "sent")
    status = "sent" if sent == len(channels) else ("partial" if sent else "failed")
    errors = "; ".join(f"{c['channel']}: {c['error']}" for c in channels if c.get("error")) or None
    return _record(conn, report, trigger=trigger, status=status, condition_met=rendered.condition_met,
                   channels=channels, summary=summary, error=errors, started=started)


# ---------------------------------------------------------------------------
# Scheduling
# ---------------------------------------------------------------------------


def mark_fired(conn: duckdb.DuckDBPyConnection, report_id: str, fire: _dt.datetime) -> None:
    """Record the cron fire a scheduled run is for (stored as server local time)."""
    minute = fire.astimezone().replace(second=0, microsecond=0, tzinfo=None) if fire.tzinfo else fire
    conn.execute(
        "UPDATE _havn.reports SET last_fired_minute = ? WHERE id = ? "
        "AND (last_fired_minute IS NULL OR last_fired_minute < ?)",
        [minute, report_id, minute],
    )


def next_run_at(report: dict, config) -> str | None:
    """When the report's schedule fires next, as an ISO timestamp.

    In ``scheduler.timezone`` with its offset, or, without that setting, in
    server local time without one.
    """
    from havn.engine.schedule_time import ScheduleTimezoneError, load_zone, next_fire

    if not report.get("enabled") or not report.get("schedule"):
        return None
    try:
        tz = load_zone(getattr(getattr(config, "scheduler", None), "timezone", None))
    except ScheduleTimezoneError:
        return None
    fire = next_fire(report["schedule"], _dt.datetime.now(_dt.timezone.utc), tz)
    if fire is None:
        return None
    return fire.astimezone(tz).isoformat() if tz is not None else fire.astimezone().isoformat()


def inline_images(html: str, images: dict[str, bytes]) -> str:
    """Swap ``cid:`` references for data URIs so the HTML renders outside a mail client."""
    import base64

    from havn.engine.report_render import picture_type

    for cid, png in images.items():
        html = html.replace(f'src="cid:{cid}"', f'src="data:image/{picture_type(png)};base64,{base64.b64encode(png).decode()}"')
    return html


def render_file(conn: duckdb.DuckDBPyConnection, report: dict, config, fmt: str) -> tuple[bytes, str, str]:
    """Render a report to one file for preview/download: ``(content, media type, filename)``."""
    from havn.engine.report_render import charts_available, render_dashboard_png, render_pdf, safe_filename

    fmt = (fmt or "html").lower()
    if fmt not in ("html", "pdf", "png"):
        raise ReportError(400, "format must be html, pdf or png")
    rendered = prepare_report(conn, report, config)
    base = safe_filename(report.get("name") or "report", "report")
    rcfg = getattr(config, "reports", None)
    charts = charts_available(getattr(rcfg, "charts", "auto") if rcfg else "auto")
    if fmt == "pdf":
        return render_pdf(rendered.data, use_charts=charts), "application/pdf", f"{base}.pdf"
    if fmt == "png":
        png = render_dashboard_png(rendered.data) if charts else None
        if png is None:
            raise ReportError(
                400,
                'PNG needs matplotlib on the server (pip install "havn[reports]")' if not charts
                else "Nothing in this report can be drawn as a chart",
            )
        return png, "image/png", f"{base}.png"
    html = inline_images(rendered.html, rendered.inline_images)
    return html.encode("utf-8"), "text/html; charset=utf-8", f"{base}.html"
