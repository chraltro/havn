"""Scheduled reports: definitions, governance, rendering, scheduling and delivery.

Delivery is tested end to end against local servers: a minimal SMTP server
on a socket (no smtpd/aiosmtpd) and an HTTP server standing in for Slack.
"""

from __future__ import annotations

import datetime as dt
import email
import json
import socket
import threading
from email import policy
from http.server import BaseHTTPRequestHandler, HTTPServer

import duckdb
import pytest
from fastapi.testclient import TestClient

# ---------------------------------------------------------------------------
# Local SMTP and Slack stand-ins
# ---------------------------------------------------------------------------


class FakeSMTP:
    """Just enough SMTP (EHLO/MAIL/RCPT/DATA/QUIT) to receive messages."""

    def __init__(self):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(5)
        self.port = self.sock.getsockname()[1]
        self.messages: list[dict] = []
        self._stop = False
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def _serve(self):
        self.sock.settimeout(0.2)
        while not self._stop:
            try:
                conn, _ = self.sock.accept()
            except (socket.timeout, OSError):
                continue
            threading.Thread(target=self._session, args=(conn,), daemon=True).start()

    def _session(self, conn):
        f = conn.makefile("rb")

        def send(line):
            conn.sendall((line + "\r\n").encode())

        send("220 fake ESMTP")
        mail_from, rcpts = None, []
        try:
            while True:
                line = f.readline()
                if not line:
                    break
                cmd = line.decode().strip()
                upper = cmd.upper()
                if upper.startswith(("EHLO", "HELO")):
                    send("250-fake")
                    send("250 8BITMIME")
                elif upper.startswith("MAIL FROM"):
                    mail_from = cmd.split(":", 1)[1].strip()
                    send("250 OK")
                elif upper.startswith("RCPT TO"):
                    rcpts.append(cmd.split(":", 1)[1].strip().strip("<>"))
                    send("250 OK")
                elif upper == "DATA":
                    send("354 go ahead")
                    data = bytearray()
                    while True:
                        chunk = f.readline()
                        if chunk in (b".\r\n", b".\n", b""):
                            break
                        if chunk.startswith(b".."):
                            chunk = chunk[1:]
                        data += chunk
                    self.messages.append({
                        "from": mail_from, "rcpts": rcpts,
                        "message": email.message_from_bytes(bytes(data), policy=policy.default),
                    })
                    rcpts = []
                    send("250 queued")
                elif upper == "QUIT":
                    send("221 bye")
                    break
                else:
                    send("250 OK")
        finally:
            conn.close()

    def close(self):
        self._stop = True
        self.sock.close()


class FakeSlack:
    def __init__(self, status=200):
        received = self.received = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802
                body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                received.append(json.loads(body))
                self.send_response(status)
                self.end_headers()
                self.wfile.write(b"ok")

            def log_message(self, *a):
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/hook"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()


@pytest.fixture
def smtp():
    s = FakeSMTP()
    yield s
    s.close()


@pytest.fixture
def slack():
    s = FakeSlack()
    yield s
    s.close()


# ---------------------------------------------------------------------------
# Project / client
# ---------------------------------------------------------------------------


@pytest.fixture
def project(tmp_path, smtp, slack, monkeypatch):
    (tmp_path / ".env").write_text(
        f"SMTP_PASSWORD=hunter2\nTEAM_SLACK={slack.url}\n", encoding="utf-8"
    )
    monkeypatch.delenv("SMTP_PASSWORD", raising=False)
    monkeypatch.delenv("TEAM_SLACK", raising=False)
    (tmp_path / "project.yml").write_text(
        "name: test\n"
        "database:\n  path: warehouse.duckdb\n"
        "reports:\n"
        "  base_url: https://havn.example.com\n"
        f"  slack_webhook_url: {slack.url}\n"
        "  allowed_recipient_domains: [example.com]\n"
        "  smtp:\n"
        "    host: 127.0.0.1\n"
        f"    port: {smtp.port}\n"
        "    from: havn <reports@example.com>\n"
        "    starttls: false\n",
        encoding="utf-8",
    )
    conn = duckdb.connect(str(tmp_path / "warehouse.duckdb"))
    conn.execute("CREATE SCHEMA landing")
    conn.execute(
        "CREATE TABLE landing.orders AS SELECT i AS id, 'c' || i || '@example.com' AS email, "
        "CASE WHEN i % 2 = 0 THEN 'north' ELSE 'south' END AS region, i * 10.0 AS amount "
        "FROM range(1, 11) t(i)"
    )
    from havn.engine.database import ensure_meta_table
    from havn.engine.masking import create_policy
    from havn.together.auth import authenticate, create_user

    tokens = {}
    for name, role in (("ada", "admin"), ("eve", "editor"), ("ed2", "editor"), ("vic", "viewer")):
        create_user(conn, name, "pw-" + name, role)
        tokens[name] = authenticate(conn, name, "pw-" + name)
    ensure_meta_table(conn)
    create_policy(conn, schema_name="landing", table_name="orders", column_name="email",
                  method="redact", exempted_roles=["admin"])
    conn.close()
    (tmp_path / "tokens.json").write_text(json.dumps(tokens), encoding="utf-8")
    return tmp_path


@pytest.fixture
def client(project):
    import havn.server.app as server_app
    from havn.server.deps import clear_config_cache, reset_shared_conn
    from havn.together.sign_in import invalidate_token_cache

    reset_shared_conn()
    invalidate_token_cache()
    clear_config_cache()
    server_app.PROJECT_DIR = project
    server_app.AUTH_ENABLED = True
    c = TestClient(server_app.app)
    yield c
    server_app.AUTH_ENABLED = False
    reset_shared_conn()


def _h(project, who):
    tokens = json.loads((project / "tokens.json").read_text(encoding="utf-8"))
    return {"Authorization": f"Bearer {tokens[who]}"}


@pytest.fixture
def dashboard(client, project):
    admin = _h(project, "ada")
    did = client.post("/api/dashboards", json={"name": "Sales"}, headers=admin).json()["id"]
    client.put(f"/api/dashboards/{did}", headers=admin, json={
        "filters": [{"id": "f1", "label": "Region", "type": "dropdown", "column": "region"}],
    })
    kpi = client.post(f"/api/dashboards/{did}/widgets", headers=admin, json={
        "widget_type": "kpi", "title": "Revenue", "config": {"prefix": "$"},
        "sql_query": "SELECT SUM(amount) AS revenue FROM landing.orders",
        "position": {"x": 1, "y": 1, "w": 6, "h": 3},
    }).json()["id"]
    chart = client.post(f"/api/dashboards/{did}/widgets", headers=admin, json={
        "widget_type": "chart", "chart_type": "bar", "title": "By region",
        "sql_query": "SELECT region, SUM(amount) AS amount FROM landing.orders GROUP BY 1 ORDER BY 1",
        "position": {"x": 7, "y": 1, "w": 6, "h": 4},
    }).json()["id"]
    table = client.post(f"/api/dashboards/{did}/widgets", headers=admin, json={
        "widget_type": "table", "title": "Orders",
        "sql_query": "SELECT id, email, region, amount FROM landing.orders ORDER BY id",
        "position": {"x": 1, "y": 5, "w": 12, "h": 6},
    }).json()["id"]
    return {"id": did, "kpi": kpi, "chart": chart, "table": table}


def _create(client, project, dashboard, who="eve", **kw):
    body = {
        "name": "Daily sales", "dashboard_id": dashboard["id"], "schedule": "0 7 * * *",
        "recipients": {"email": ["boss@example.com"], "slack": ["default"]},
        "formats": ["pdf", "png", "csv"], **kw,
    }
    r = client.post("/api/reports", json=body, headers=_h(project, who))
    assert r.status_code == 200, r.text
    return r.json()


# ---------------------------------------------------------------------------
# Definitions and permissions
# ---------------------------------------------------------------------------


def test_create_validates(client, project, dashboard):
    h = _h(project, "eve")
    base = {"name": "x", "dashboard_id": dashboard["id"]}
    assert client.post("/api/reports", json={**base, "schedule": "not cron"}, headers=h).status_code == 400
    assert client.post("/api/reports", json={**base, "recipients": {"email": ["a@elsewhere.org"]}},
                       headers=h).status_code == 400
    assert client.post("/api/reports", json={**base, "recipients": {"email": ["nope"]}}, headers=h).status_code == 400
    assert client.post("/api/reports", json={**base, "recipients": {"slack": ["file:///etc"]}},
                       headers=h).status_code == 400
    assert client.post("/api/reports", json={**base, "formats": ["docx"]}, headers=h).status_code == 400
    assert client.post("/api/reports", json={**base, "filters": {"email": "x"}}, headers=h).status_code == 400
    assert client.post("/api/reports", json={**base, "condition": {"widget_id": "zz", "op": "gt", "value": 1}},
                       headers=h).status_code == 400
    assert client.post("/api/reports", json={**base, "dashboard_id": "missing"}, headers=h).status_code == 404
    assert client.post("/api/reports", json=base, headers=_h(project, "vic")).status_code == 403


def test_only_owner_or_admin_changes_a_report(client, project, dashboard):
    rep = _create(client, project, dashboard)
    assert rep["owner"] == "eve" and rep["next_run_at"]
    assert client.put(f"/api/reports/{rep['id']}", json={"enabled": False}, headers=_h(project, "ed2")).status_code == 403
    assert client.post(f"/api/reports/{rep['id']}/send", headers=_h(project, "ed2")).status_code == 403
    assert client.post(f"/api/reports/{rep['id']}/preview", headers=_h(project, "ed2")).status_code == 403
    r = client.put(f"/api/reports/{rep['id']}", json={"enabled": False}, headers=_h(project, "ada"))
    assert r.status_code == 200 and r.json()["enabled"] is False and r.json()["owner"] == "eve"
    assert r.json()["next_run_at"] is None
    assert client.delete(f"/api/reports/{rep['id']}", headers=_h(project, "eve")).status_code == 200


def test_slack_urls_are_masked_and_survive_round_trip(client, project, dashboard, slack):
    rep = _create(client, project, dashboard, recipients={"slack": [slack.url, "${TEAM_SLACK}"]})
    shown = rep["recipients"]["slack"]
    assert slack.url not in json.dumps(rep) and shown[0].endswith("/…") and shown[1] == "${TEAM_SLACK}"
    # The UI sends back what it was shown; the stored URL is kept.
    r = client.put(f"/api/reports/{rep['id']}", json={"recipients": {"slack": shown}}, headers=_h(project, "eve"))
    assert r.status_code == 200
    d = client.post(f"/api/reports/{rep['id']}/send", headers=_h(project, "eve")).json()
    assert d["status"] == "sent" and len(slack.received) == 2


# ---------------------------------------------------------------------------
# Delivery
# ---------------------------------------------------------------------------


def test_send_now_delivers_email_and_slack(client, project, dashboard, smtp, slack):
    rep = _create(client, project, dashboard)
    d = client.post(f"/api/reports/{rep['id']}/send", headers=_h(project, "eve")).json()
    assert d["status"] == "sent", d
    assert {c["channel"] for c in d["channels"]} == {"email", "slack"}

    msg = smtp.messages[0]
    assert msg["rcpts"] == ["boss@example.com"]
    m = msg["message"]
    assert m["Subject"] == "Daily sales"
    html = m.get_body(preferencelist=("html",)).get_content()
    assert "$550" in html  # KPI value inline
    names = sorted(p.get_filename() for p in m.iter_attachments())
    assert "Daily_sales.pdf" in names
    assert any(n.endswith(".csv") for n in names)
    pdf = next(p for p in m.iter_attachments() if p.get_filename().endswith(".pdf")).get_content()
    assert pdf.startswith(b"%PDF")
    csvs = [p.get_content() for p in m.iter_attachments() if p.get_filename().endswith(".csv")]
    assert any("north" in (c if isinstance(c, str) else c.decode("utf-8-sig")) for c in csvs)

    payload = slack.received[0]
    flat = json.dumps(payload)
    assert "Revenue" in flat and "$550" in flat

    detail = client.get(f"/api/reports/{rep['id']}", headers=_h(project, "eve")).json()
    assert detail["last_status"] == "sent" and detail["deliveries"][0]["trigger"] == "manual"
    log = client.get("/api/audit?action=report_delivery", headers=_h(project, "ada")).json()
    assert log and "status=sent" in log[0]["detail"]


def test_what_a_cell_holds_is_no_command_in_slack():
    from havn.engine.reports import RenderedReport, slack_payload

    data = {"widgets": [{"title": "<!here>", "columns": ["who"], "rows": [["<!channel>"], ["``` & <b>"]], "row_count": 2, "config": {}}],
            "generated_at": "2026-01-01T00:00:00", "locale": "en"}
    made = RenderedReport.__new__(RenderedReport)
    made.data, made.subject = data, "Daily"
    table = next(b["text"]["text"] for b in slack_payload(made)["blocks"] if b["type"] == "section")
    assert "<" not in table and "&lt;!channel&gt;" in table and table.count("```") == 2


def test_report_runs_as_owner_masking_applies(client, project, dashboard, smtp):
    as_editor = _create(client, project, dashboard, name="editor copy", formats=["csv"],
                        recipients={"email": ["boss@example.com"]})
    as_admin = _create(client, project, dashboard, who="ada", name="admin copy", formats=["csv"],
                       recipients={"email": ["boss@example.com"]})
    # An admin pressing send on the editor's report still gets the editor's view.
    client.post(f"/api/reports/{as_editor['id']}/send", headers=_h(project, "ada"))
    client.post(f"/api/reports/{as_admin['id']}/send", headers=_h(project, "ada"))

    def body(i):
        m = smtp.messages[i]["message"]
        parts = [m.get_body(preferencelist=("html",)).get_content()]
        parts += [p.get_content() for p in m.iter_attachments()]
        return "".join(p if isinstance(p, str) else p.decode("utf-8-sig") for p in parts)

    assert "c1@example.com" not in body(0)
    assert "c1@example.com" in body(1)


def test_owner_deleted_stops_report(client, project, dashboard, smtp):
    rep = _create(client, project, dashboard, recipients={"email": ["boss@example.com"]})
    client.delete("/api/users/eve", headers=_h(project, "ada"))
    d = client.post(f"/api/reports/{rep['id']}/send", headers=_h(project, "ada")).json()
    assert d["status"] == "failed" and "no longer exists" in d["error"]
    assert smtp.messages == []


def test_condition_skips_and_force_sends(client, project, dashboard, smtp):
    rep = _create(client, project, dashboard, recipients={"email": ["boss@example.com"]},
                  condition={"widget_id": dashboard["kpi"], "op": "lt", "value": 100})
    d = client.post(f"/api/reports/{rep['id']}/send", headers=_h(project, "eve")).json()
    assert d["status"] == "skipped" and d["condition_met"] is False
    assert smtp.messages == []
    d = client.post(f"/api/reports/{rep['id']}/send?force=true", headers=_h(project, "eve")).json()
    assert d["status"] == "sent"

    met = _create(client, project, dashboard, name="alert", recipients={"email": ["boss@example.com"]},
                  condition={"widget_id": dashboard["kpi"], "op": "gt", "value": 100})
    d = client.post(f"/api/reports/{met['id']}/send", headers=_h(project, "eve")).json()
    assert d["status"] == "sent" and d["condition_met"] is True
    subject = smtp.messages[-1]["message"]["Subject"]
    assert "revenue is 550" in subject


def test_report_filters_apply(client, project, dashboard, smtp):
    rep = _create(client, project, dashboard, formats=["csv"], widget_id=dashboard["table"],
                  filters={"region": "north"}, recipients={"email": ["boss@example.com"]})
    client.post(f"/api/reports/{rep['id']}/send", headers=_h(project, "eve"))
    m = smtp.messages[0]["message"]
    csvs = [p.get_content() for p in m.iter_attachments()]
    text = "".join(c if isinstance(c, str) else c.decode("utf-8-sig") for c in csvs)
    assert "north" in text and "south" not in text
    assert len(csvs) == 1  # single-widget report


def test_failed_channel_is_partial(client, project, dashboard, smtp):
    bad = FakeSlack(status=500)
    try:
        rep = _create(client, project, dashboard, recipients={"email": ["boss@example.com"], "slack": [bad.url]})
        d = client.post(f"/api/reports/{rep['id']}/send", headers=_h(project, "eve")).json()
    finally:
        bad.close()
    assert d["status"] == "partial"
    assert any(c["status"] == "failed" for c in d["channels"])


def test_missing_smtp_secret_is_reported(client, project, dashboard):
    yml = project / "project.yml"
    yml.write_text(yml.read_text(encoding="utf-8") + "    username: bot\n    password: ${NOT_SET_ANYWHERE}\n",
                   encoding="utf-8")
    from havn.server.deps import clear_config_cache

    clear_config_cache()
    rep = _create(client, project, dashboard, recipients={"email": ["boss@example.com"]})
    d = client.post(f"/api/reports/{rep['id']}/send", headers=_h(project, "eve")).json()
    assert d["status"] == "failed" and "NOT_SET_ANYWHERE" in d["error"]


def test_preview_does_not_send(client, project, dashboard, smtp):
    rep = _create(client, project, dashboard)
    p = client.post(f"/api/reports/{rep['id']}/preview", headers=_h(project, "eve")).json()
    assert "<html" in p["html"] and "cid:" not in p["html"]
    assert {a["filename"] for a in p["attachments"]} >= {"Daily_sales.pdf"}
    assert smtp.messages == []


# ---------------------------------------------------------------------------
# Scheduling
# ---------------------------------------------------------------------------


UTC = dt.timezone.utc


def _local(*args) -> dt.datetime:
    """A server local time as an instant."""
    return dt.datetime(*args).astimezone(UTC)


class _Scheduler:
    """A scheduler driven by hand, at injected times."""

    def __init__(self, project, start: dt.datetime, **kw):
        from havn.engine.scheduler import SchedulerThread

        self.now = start
        self.thread = SchedulerThread(project, clock=lambda: self.now, **kw)
        self.thread._startup(start)
        assert self.thread.wait_idle(20)

    def at(self, now: dt.datetime) -> None:
        self.now = now
        self.thread._tick(now)
        assert self.thread.wait_idle(20)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.thread.stop()


def _fires(project) -> list[tuple[str, str, str]]:
    from havn.config import load_project
    from havn.engine.database import open_warehouse
    from havn.engine.schedule_history import read_history

    conn = open_warehouse(load_project(project), project)
    try:
        return [(h["scheduled_for"], h["status"], h["trigger"])
                for h in reversed(read_history(conn)) if h["kind"] == "report"]
    finally:
        conn.close()


def _set_scheduler(project, text: str) -> None:
    path = project / "project.yml"
    path.write_text(path.read_text(encoding="utf-8") + text, encoding="utf-8")


def _set_row(rep: dict, **values) -> None:
    import havn.server.deps as deps

    cur = deps.get_shared_conn().cursor()
    for column, value in values.items():
        cur.execute(f"UPDATE _havn.reports SET {column} = ? WHERE id = ?", [value, rep["id"]])
    cur.close()


#: Before the days these tests put the scheduler's clock at.
LONG_AGO = dt.datetime(2026, 1, 1)
BOSS = {"email": ["boss@example.com"]}


def _scheduled(client, project, dashboard, **kw) -> dict:
    rep = _create(client, project, dashboard, **{"schedule": "30 6 * * *", "recipients": BOSS, **kw})
    _set_row(rep, updated_at=LONG_AGO)
    return rep


def test_scheduler_fires_once_per_minute(client, project, dashboard, smtp):
    """Without a time zone: the server's local time."""
    rep = _scheduled(client, project, dashboard)
    _scheduled(client, project, dashboard, name="disabled", enabled=False)
    with _Scheduler(project, _local(2026, 10, 9, 6, 29)) as s:
        s.at(_local(2026, 10, 9, 6, 29, 30))
        assert smtp.messages == []
        s.at(_local(2026, 10, 9, 6, 30, 5))
        s.at(_local(2026, 10, 9, 6, 30, 40))
        assert len(smtp.messages) == 1
    # A restart in the same minute does not send it again.
    with _Scheduler(project, _local(2026, 10, 9, 6, 30, 50)) as s:
        s.at(_local(2026, 10, 9, 6, 30, 55))
        assert len(smtp.messages) == 1
        s.at(_local(2026, 10, 10, 6, 30, 1))
    assert len(smtp.messages) == 2
    deliveries = client.get(f"/api/reports/{rep['id']}", headers=_h(project, "eve")).json()["deliveries"]
    assert [(d["status"], d["trigger"]) for d in deliveries] == [("sent", "schedule")] * 2


def test_schedule_is_in_the_workspaces_time_zone(client, project, dashboard, smtp):
    _set_scheduler(project, "scheduler:\n  timezone: Asia/Tokyo\n")
    rep = _scheduled(client, project, dashboard, schedule="0 7 * * *")
    with _Scheduler(project, dt.datetime(2026, 10, 9, 21, 58, tzinfo=UTC)) as s:
        s.at(dt.datetime(2026, 10, 9, 21, 59, tzinfo=UTC))
        assert smtp.messages == []
        s.at(dt.datetime(2026, 10, 9, 22, 0, 10, tzinfo=UTC))  # 07:00 in Tokyo
        assert len(smtp.messages) == 1
    from havn.server.deps import clear_config_cache

    clear_config_cache()
    shown = client.get(f"/api/reports/{rep['id']}", headers=_h(project, "eve")).json()
    assert shown["next_run_at"].endswith("T07:00:00+09:00")


def test_a_fire_between_two_polls_is_sent_late(client, project, dashboard, smtp):
    _scheduled(client, project, dashboard)
    with _Scheduler(project, _local(2026, 10, 9, 6, 0)) as s:
        s.at(_local(2026, 10, 9, 6, 1))
        s.at(_local(2026, 10, 9, 6, 47))
    assert len(smtp.messages) == 1


def test_a_report_waits_for_the_stream_that_holds_the_worker(client, project, dashboard, smtp):
    _set_scheduler(project, 'streams:\n  long:\n    schedule: "0 6 * * *"\n    steps:\n      - transform: [all]\n')
    _scheduled(client, project, dashboard)
    from havn.engine.scheduler import SchedulerThread

    release, started = threading.Event(), threading.Event()

    def runner(task):
        if task.spec.kind == "stream":
            started.set()
            assert release.wait(20)
            return "success", None
        return thread._default_runner(task)

    now = [_local(2026, 10, 9, 5, 59)]
    thread = SchedulerThread(project, clock=lambda: now[0], runner=runner, max_concurrent=1)
    thread._startup(now[0])
    try:
        for t in (_local(2026, 10, 9, 6, 0, 5), _local(2026, 10, 9, 6, 30, 5), _local(2026, 10, 9, 6, 31, 5)):
            now[0] = t
            thread._tick(t)
            assert started.wait(10)
        assert smtp.messages == []
        now[0] = _local(2026, 10, 9, 6, 45)
        release.set()
        assert thread.wait_idle(20)
        assert len(smtp.messages) == 1
    finally:
        release.set()
        thread.stop()


@pytest.mark.parametrize("catchup, sent", [(False, 0), (True, 1)])
def test_fires_missed_while_down_follow_catchup(client, project, dashboard, smtp, catchup, sent):
    _set_scheduler(project, f"scheduler:\n  catchup: {str(catchup).lower()}\n  timezone: UTC\n")
    _scheduled(client, project, dashboard)
    with _Scheduler(project, dt.datetime(2026, 10, 7, 12, 0, tzinfo=UTC)) as s:
        s.at(dt.datetime(2026, 10, 7, 12, 1, tzinfo=UTC))
    with _Scheduler(project, dt.datetime(2026, 10, 9, 8, 0, tzinfo=UTC)) as s:
        s.at(dt.datetime(2026, 10, 9, 8, 1, tzinfo=UTC))
    assert len(smtp.messages) == sent
    newest = ("success", "catchup") if catchup else ("missed", "schedule")
    assert _fires(project) == [
        ("2026-10-08T06:30:00Z", "missed", "schedule"), ("2026-10-09T06:30:00Z", *newest),
    ]


def test_a_paused_report_does_not_send_what_passed_meanwhile(client, project, dashboard, smtp):
    rep = _scheduled(client, project, dashboard)
    with _Scheduler(project, _local(2026, 10, 9, 6, 0)) as s:
        s.at(_local(2026, 10, 9, 6, 1))
        _set_row(rep, enabled=False)
        s.at(_local(2026, 10, 9, 6, 11))
        s.at(_local(2026, 10, 9, 6, 40))
        _set_row(rep, enabled=True)
        s.at(_local(2026, 10, 9, 7, 1))
        assert smtp.messages == []
        s.at(_local(2026, 10, 10, 6, 30))
        assert len(smtp.messages) == 1


def test_a_failed_delivery_is_a_failed_fire(client, project, dashboard, smtp):
    _scheduled(client, project, dashboard, recipients={"slack": ["${NOT_SET_ANYWHERE}"]})
    with _Scheduler(project, _local(2026, 10, 9, 6, 29)) as s:
        s.at(_local(2026, 10, 9, 6, 30, 5))
    ((_, status, _),) = _fires(project)
    assert status == "failed"


@pytest.mark.parametrize("given, stored", [
    ("Månedsrapport for Ærfugl og Østbyen", None),
    ("Ma\u030anedsrapport", "Månedsrapport"),  # as a Mac types it: a + combining ring
    ("売上レポート 2026", None),
    ("बिक्री रिपोर्ट", None),
    ("Q3 v1.2_b-c", None),
])
def test_a_name_in_any_language_survives_mail_file_and_download(client, project, dashboard, smtp, given, stored):
    from urllib.parse import unquote

    from havn.engine.report_render import safe_filename

    name = stored or given
    rep = _create(client, project, dashboard, name=given, recipients=BOSS, formats=["csv", "pdf"])
    assert rep["name"] == name
    admin = _h(project, "ada")
    assert client.post(f"/api/reports/{rep['id']}/send", headers=admin, json={}).status_code == 200
    message = smtp.messages[0]["message"]
    assert message["Subject"] == name
    files = [part.get_filename() for part in message.iter_attachments()]
    base = safe_filename(name)
    assert f"{base}.pdf" in files and all(f.startswith(base) for f in files)
    got = client.get(f"/api/reports/{rep['id']}/render?format=html", headers=admin)
    assert got.status_code == 200
    header = got.headers["content-disposition"]
    assert header.isascii()
    said = header.partition("filename*=UTF-8''")[2] or header.partition('filename="')[2].rstrip('"')
    assert unquote(said) == f"{base}.html"


@pytest.mark.parametrize("name", [
    "", " ", ".skjult", "..", "../x", "a/b", "a\\b", "a\nBcc: x@example.com", "a\x00b", "a\u202eb", "a\u200bb",
    '"a"', "a;b", "-a", "\u030aa", "a" * 101,
])
def test_a_name_that_is_not_safe_as_a_file_or_header_is_refused(client, project, dashboard, name):
    r = client.post("/api/reports", headers=_h(project, "eve"),
                    json={"name": name, "dashboard_id": dashboard["id"], "recipients": BOSS})
    assert r.status_code in (400, 422), r.text


def test_names_differing_only_in_how_a_letter_is_encoded_are_the_same(client, project, dashboard):
    _create(client, project, dashboard, name="Månedsrapport", recipients=BOSS)
    r = client.post("/api/reports", headers=_h(project, "eve"),
                    json={"name": "Ma\u030anedsrapport", "dashboard_id": dashboard["id"], "recipients": BOSS})
    assert r.status_code == 409
    import havn.server.deps as deps
    from havn.engine.reports import find_report

    cur = deps.get_shared_conn().cursor()
    assert find_report(cur, "ma\u030anedsrapport")["name"] == "Månedsrapport"
    cur.close()


def test_a_line_break_in_the_subject_does_not_stop_the_mail(client, project, dashboard, smtp):
    rep = _create(client, project, dashboard, recipients=BOSS, subject="Uke 41\r\nBcc: x@example.com")
    assert client.post(f"/api/reports/{rep['id']}/send", headers=_h(project, "ada"), json={}).status_code == 200
    ((message),) = [m["message"] for m in smtp.messages]
    assert message["Subject"] == "Uke 41 Bcc: x@example.com" and message["Bcc"] is None


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------


def _data():
    return {
        "title": "T <script>", "dashboard_name": "D", "generated_at": "2026-10-09T07:00:00",
        "freshness": {"as_of": "2026-10-09T06:00:00"},
        "widgets": [
            {"id": "k", "title": "Rev", "widget_type": "kpi", "config": {}, "columns": ["v"], "rows": [[1234567]],
             "row_count": 1, "kpi": {"label": "Rev", "display": "1.2M", "value": 1234567, "delta_pct": None}},
            {"id": "c", "title": "Chart", "widget_type": "chart", "chart_type": "line", "config": {},
             "columns": ["d", "a", "b"], "rows": [["x", 1, 2], ["y", 3, 4], ["z", 2, 5]], "row_count": 3},
            {"id": "t", "title": "Tbl", "widget_type": "table", "config": {},
             "columns": ["name"], "rows": [["<b>x</b>"]], "row_count": 1},
        ],
    }


def test_html_escapes_values():
    from havn.engine.report_render import render_html

    html = render_html(_data())
    assert "<script>" not in html and "&lt;script&gt;" in html
    assert "<b>x</b>" not in html and "1.2M" in html


def test_pdf_without_matplotlib(monkeypatch):
    import havn.engine.report_render as rr

    monkeypatch.setattr(rr, "charts_available", lambda setting="auto": False)
    pdf = rr.render_pdf(_data())
    assert pdf.startswith(b"%PDF-1.4") and pdf.rstrip().endswith(b"%%EOF") and b"Rev: 1.2M" in pdf


def test_charts_when_matplotlib_present():
    from havn.engine.report_render import charts_available, render_dashboard_png, render_pdf, render_widget_png

    if not charts_available():
        pytest.skip("matplotlib not installed (or not importable)")

    data = _data()
    assert render_widget_png(data["widgets"][1]).startswith(b"\x89PNG")
    assert render_widget_png(data["widgets"][2]) is None  # tables are not charts
    assert render_dashboard_png(data).startswith(b"\x89PNG")
    assert render_pdf(data).startswith(b"%PDF")


def test_charts_off_degrades_gracefully(client, project, dashboard, smtp):
    yml = project / "project.yml"
    yml.write_text(yml.read_text(encoding="utf-8").replace("reports:\n", "reports:\n  charts: off\n"),
                   encoding="utf-8")
    from havn.server.deps import clear_config_cache

    clear_config_cache()
    rep = _create(client, project, dashboard, recipients={"email": ["boss@example.com"]})
    p = client.post(f"/api/reports/{rep['id']}/preview", headers=_h(project, "eve")).json()
    assert "data:image/png" not in p["html"]
    assert any("No PNG snapshot" in n for n in p["notes"])
    names = {a["filename"] for a in p["attachments"]}
    assert "Daily_sales.pdf" in names and "Daily_sales.png" not in names


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def test_cli_list_preview_send(project, dashboard, client, smtp, tmp_path):
    rep = _create(client, project, dashboard, recipients={"email": ["boss@example.com"]})
    from havn.server.deps import reset_shared_conn

    reset_shared_conn()  # release the warehouse so the CLI can open it
    from typer.testing import CliRunner

    from havn.cli import app

    runner = CliRunner()
    r = runner.invoke(app, ["reports", "list", "--project", str(project)])
    assert r.exit_code == 0, r.output
    assert "Daily sales" in r.output
    out = tmp_path / "preview.html"
    r = runner.invoke(app, ["reports", "preview", "Daily sales", "--out", str(out), "--project", str(project)])
    assert r.exit_code == 0, r.output
    assert out.exists() and "<html" in out.read_text(encoding="utf-8")
    pdf = tmp_path / "preview.pdf"
    r = runner.invoke(app, ["reports", "preview", rep["id"], "--format", "pdf", "--out", str(pdf), "--project", str(project)])
    assert r.exit_code == 0, r.output
    assert pdf.read_bytes().startswith(b"%PDF")
    assert smtp.messages == []
    r = runner.invoke(app, ["reports", "send", "Daily sales", "--project", str(project)])
    assert r.exit_code == 0, r.output
    assert len(smtp.messages) == 1
    r = runner.invoke(app, ["reports", "send", "nope", "--project", str(project)])
    assert r.exit_code != 0


def test_a_note_is_written_in_a_report_as_it_was_set():
    from havn.engine.report_render import note_look, render_html

    note = {"id": "n", "widget_type": "text", "title": "", "config": {"content": "Goals", "noteSize": "huge", "noteAlign": "center", "noteColor": "#e4572e"}}
    page = render_html({**_data(), "widgets": [note]})
    assert "font-size:32px" in page and "text-align:center" in page and "color:#e4572e" in page
    # A color goes into the page as it is, so nothing but a color gets there.
    assert note_look({"config": {"noteSize": [], "noteAlign": "x;", "noteColor": 'red"><script>'}}) == (1, "left", None)
