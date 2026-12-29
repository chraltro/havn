"""Somebody is told: alerts by e-mail, runs that never started, and a watcher outside of the server."""

from __future__ import annotations

import datetime as dt
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import duckdb
import pytest
import yaml
from test_reports import _h, client, project, slack, smtp  # noqa: F401
from test_scheduler_orchestrator import Clock, _project, utc

from havn.config import AlertsConfig, SmtpConfig, load_project
from havn.engine import heartbeat, outgoing
from havn.engine.heartbeat import Heartbeat
from havn.engine.late_runs import message, not_started
from havn.engine.pipeline_alerts import who_is_told
from havn.engine.scheduler import SchedulerThread


@pytest.fixture
def watcher():
    """What stands outside: counts the calls, and answers with ``status``."""
    calls: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        status = 200

        def do_GET(self):  # noqa: N802
            calls.append(self.path)
            self.send_response(Handler.status)
            self.send_header("Location", "http://127.0.0.1:1/")
            self.end_headers()

        def log_message(self, *a):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    server.calls, server.answers = calls, Handler
    server.url = f"http://127.0.0.1:{server.server_address[1]}/ping/abc"
    yield server
    server.shutdown()


# ---- e-mail -------------------------------------------------------------


def test_email_counts_only_with_a_mail_server():
    to = AlertsConfig(email_to=["a@example.com"])
    assert who_is_told(to) == []
    to.smtp = SmtpConfig.model_validate({"host": "smtp.example.com", "from": "havn@example.com"})
    assert who_is_told(to) == ["email"]
    assert who_is_told(to.model_copy(update={"channels": ["log"]})) == ["log"]


def test_a_failure_comes_by_email(client, project, smtp):  # noqa: F811
    ada = _h(project, "ada")
    assert client.post("/api/alerts/test", json={"channel": "email"}, headers=ada).status_code == 400
    refused = client.put("/api/alerts/settings", json={"email_to": ["x@elsewhere.org"]}, headers=ada)
    assert refused.status_code == 400 and "allowed recipient domains" in refused.json()["detail"]
    saved = client.put("/api/alerts/settings", json={"email_to": ["a@example.com", "b@example.com"]}, headers=ada).json()
    assert saved["told"] == ["email"]
    assert client.post("/api/alerts/test", json={"channel": "email"}, headers=ada).status_code == 200

    from havn.engine.pipeline_alerts import send_pipeline_alert

    conn = duckdb.connect()
    send_pipeline_alert(load_project(project).alerts, "job:night", ok=False, duration_s=1.0, conn=conn, error="The disk is full")
    sent = smtp.messages[-1]
    assert sent["rcpts"] == ["a@example.com", "b@example.com"]
    assert "job:night" in sent["message"]["Subject"] and "failed" in sent["message"]["Subject"]


def test_the_mail_server_is_filled_in_on_the_page(client, project, smtp):  # noqa: F811
    ada, eve = _h(project, "ada"), _h(project, "eve")
    assert "mail" not in client.get("/api/alerts/settings", headers=eve).json()
    assert "email_to" not in client.get("/api/alerts/settings", headers=_h(project, "vic")).json()
    form = {"host": "127.0.0.1", "port": smtp.port, "encryption": "none", "from_address": "havn@example.com",
            "username": "", "password": None}
    assert client.put("/api/mail/settings", json=form, headers=eve).status_code == 403
    assert client.post("/api/mail/test", json={"to": "a@example.com"}, headers=eve).status_code == 403

    given = client.put("/api/mail/settings", json={**form, "username": "mailer", "password": "s3cret-word"}, headers=ada)
    assert given.status_code == 200 and "s3cret-word" not in given.text
    assert given.json()["mail"]["password_saved"] is True
    assert "s3cret-word" not in (project / "project.yml").read_text()
    assert 'SMTP_PASSWORD="s3cret-word"' in (project / ".env").read_text()
    written = yaml.safe_load((project / "project.yml").read_text())["reports"]
    assert written["smtp"]["password"] == "${SMTP_PASSWORD}"
    assert written["base_url"] == "https://havn.example.com"

    # The saved password belongs to that server, and is not carried to another one.
    moved = client.put("/api/mail/settings", json={**form, "username": "mailer", "host": "elsewhere.example"}, headers=ada)
    assert moved.status_code == 400 and "Type the password" in moved.json()["detail"]
    assert client.put("/api/mail/settings", json={**form, "host": "a b"}, headers=ada).status_code == 400
    assert client.put("/api/mail/settings", json={**form, "from_address": "x@y.no\nBcc: z@y.no"}, headers=ada).status_code == 400

    assert client.put("/api/mail/settings", json=form, headers=ada).status_code == 200
    assert "SMTP_PASSWORD" not in (project / ".env").read_text()
    assert client.post("/api/mail/test", json={"to": "a@example.com"}, headers=ada).json() == {"status": "sent", "to": "a@example.com"}
    assert smtp.messages[-1]["rcpts"] == ["a@example.com"]


def test_a_mail_server_that_does_not_answer_is_named(client, project):  # noqa: F811
    ada = _h(project, "ada")
    form = {"host": "127.0.0.1", "port": 1, "encryption": "none", "from_address": "havn@example.com"}
    client.put("/api/mail/settings", json=form, headers=ada)
    answer = client.post("/api/mail/test", json={"to": "a@example.com"}, headers=ada)
    assert answer.status_code == 400 and answer.json()["detail"] == "Nothing answers at 127.0.0.1, port 1"


# ---- runs that did not start --------------------------------------------

NIGHTLY = """\
    name: t
    database: {path: warehouse.duckdb}
    scheduler: {timezone: UTC}
    alerts: {channels: [log]}
    streams:
      nightly:
        schedule: "0 2 * * *"
        steps:
          - ingest: [a]
"""


def _told(folder) -> list[str]:
    conn = duckdb.connect(str(folder / "warehouse.duckdb"))
    try:
        return [m for (m,) in conn.execute(
            "SELECT message FROM _havn.alert_log WHERE alert_type = 'not_started' ORDER BY sent_at").fetchall()]
    finally:
        conn.close()


def _scheduler(folder, clock) -> SchedulerThread:
    return SchedulerThread(folder, clock=clock, runner=lambda task: ("success", None))


def _look(sched) -> None:
    sched._tick()
    if sched._late_look is not None:
        sched._late_look.join(10)


def _end(sched) -> None:
    sched._shutdown_runs()
    sched.release_lock()


def test_a_night_with_the_server_down_is_told_once_when_it_is_up_again(tmp_path):
    folder = _project(tmp_path, NIGHTLY)
    clock = Clock(utc(2026, 5, 1, 12))
    first = _scheduler(folder, clock)
    first._startup()
    _look(first)
    _end(first)
    assert _told(folder) == []

    clock.t = utc(2026, 5, 2, 7, 30)
    second = _scheduler(folder, clock)
    second._startup()
    _look(second)
    clock.t += dt.timedelta(minutes=5)
    _look(second)
    _end(second)
    assert _told(folder) == [
        "The stream `nightly` did not start at 02:00 on 2026-05-02. The scheduler was not running at that time."]


def test_nobody_is_told_before_the_time_is_up_or_when_it_is_turned_off(tmp_path):
    folder = _project(tmp_path, NIGHTLY.replace("[log]}", "[log], not_started_minutes: 0}"))
    clock = Clock(utc(2026, 5, 1, 12))
    first = _scheduler(folder, clock)
    first._startup()
    _look(first)
    _end(first)
    clock.t = utc(2026, 5, 2, 7)
    late = _scheduler(folder, clock)
    late._startup()
    _look(late)
    _end(late)
    assert _told(folder) == []


def _history_rows(rows):
    from havn.engine.database import ensure_meta_table

    conn = duckdb.connect()
    ensure_meta_table(conn)
    conn.executemany(
        "INSERT INTO _havn.schedule_history (id, schedule_kind, schedule_name, cron_expr, scheduled_for, recorded_at, started_at, status, trigger, scheduler_id) "
        "VALUES (?, 'job', 'load', '0 * * * *', ?, ?, ?, ?, 'schedule', 'x')",
        [[str(i), at, at, started, status] for i, (at, started, status) in enumerate(rows)])
    return conn


@pytest.mark.parametrize("rows, found", [
    ([(9, None, "queued")], ["queued"]),
    ([(10, None, "queued")], []),                                   # not long enough ago
    ([(8, 8, "success"), (9, None, "skipped_overlap")], ["skipped_overlap"]),
    ([(8, None, "missed"), (9, 9, "failed")], []),                   # a later one started, and tells for itself
    ([(9, 9, "running")], []),
    ([(9, 9, "interrupted")], ["interrupted"]),
    ([(9, 9, "cancelled")], []),                                    # somebody stopped it
    ([(9, None, "cancelled")], ["cancelled"]),
])
def test_what_counts_as_not_started(rows, found):
    day = lambda hour: dt.datetime(2026, 5, 2, hour) if hour is not None else None  # noqa: E731
    conn = _history_rows([(day(at), day(started), status) for at, started, status in rows])
    late = not_started(conn, utc(2026, 5, 2, 10, 5), 15)
    assert [run["status"] for run in late] == found
    assert all(message(run) for run in late)


def test_a_run_by_hand_settles_it():
    conn = _history_rows([(dt.datetime(2026, 5, 2, 2), None, "missed")])
    now = utc(2026, 5, 2, 10)
    assert len(not_started(conn, now, 15)) == 1
    conn.execute("INSERT INTO _havn.job_runs (id, job_name, job_file, target, status, started_at) VALUES ('r', 'load', 'load.yml', 'x', 'success', ?)",
                 [utc(2026, 5, 2, 8).astimezone().replace(tzinfo=None)])
    assert not_started(conn, now, 15) == []


# ---- the watcher outside ------------------------------------------------


@pytest.mark.parametrize("address, internal, refused", [
    ("93.184.215.14", False, False), ("127.0.0.1", False, True), ("10.0.0.4", False, True), ("::1", False, True),
    ("::ffff:10.0.0.4", False, True), ("100.64.0.1", False, True), ("169.254.169.254", False, True),
    ("10.0.0.4", True, False), ("127.0.0.1", True, False),
    ("169.254.169.254", True, True), ("fe80::1%eth0", True, True), ("::ffff:169.254.169.254", True, True), ("0.0.0.0", True, True),
])
def test_what_stands_beside_the_server_is_not_called(address, internal, refused):
    assert outgoing._refused(address, internal) is refused


@pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://example.com/", "https://", "http://a:b@example.com/", "nonsense"])
def test_only_web_addresses_are_called(url):
    with pytest.raises(outgoing.OutgoingError):
        outgoing.call(url, internal=True)


def test_a_name_that_leads_inside_is_not_called(watcher, monkeypatch):
    monkeypatch.setattr(outgoing.socket, "getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("127.0.0.1", 0))])
    with pytest.raises(outgoing.OutgoingError, match="own network"):
        outgoing.call(watcher.url.replace("127.0.0.1", "watcher.example.com"))
    assert watcher.calls == []


def _beat(watcher, ill=lambda: None, **settings):
    config = type("Config", (), {"alerts": AlertsConfig(heartbeat_url=watcher.url, heartbeat_internal=True, **settings)})
    return Heartbeat(lambda: config, ill)


def test_the_watcher_is_called_at_its_interval(watcher, monkeypatch):
    now = [100.0]
    monkeypatch.setattr(heartbeat.time, "monotonic", lambda: now[0])
    beat = _beat(watcher, heartbeat_minutes=5)
    for now[0] in (100.0, 115.0, 399.0, 400.0):
        beat.tick()
    assert watcher.calls == ["/ping/abc", "/ping/abc"]
    assert beat.problem is None and beat.last_ok


def test_the_watcher_misses_the_call_when_something_is_wrong(watcher):
    beat = _beat(watcher, ill=lambda: "the scheduler has stopped")
    beat.tick()
    assert watcher.calls == [] and beat.problem == "the scheduler has stopped"


def test_a_redirect_is_not_followed(watcher):
    watcher.answers.status = 302
    beat = _beat(watcher)
    beat.tick()
    assert watcher.calls == ["/ping/abc"] and beat.problem == "it answered 302"


def test_the_watcher_is_saved_on_the_page(client, project, watcher):  # noqa: F811
    ada = _h(project, "ada")
    saved = client.put("/api/alerts/settings", json={"heartbeat_url": watcher.url, "heartbeat_minutes": 1}, headers=ada)
    assert saved.json()["addresses"]["heartbeat"] == "127.0.0.1" and "/ping/abc" not in saved.text
    assert "/ping/abc" not in (project / "project.yml").read_text()
    assert "own network" in client.post("/api/alerts/heartbeat/test", headers=ada).json()["detail"]
    client.put("/api/alerts/settings", json={"heartbeat_internal": True}, headers=ada)
    assert client.post("/api/alerts/heartbeat/test", headers=ada).status_code == 200
    assert watcher.calls == ["/ping/abc"]
    assert client.post("/api/alerts/heartbeat/test", headers=_h(project, "eve")).status_code == 403
