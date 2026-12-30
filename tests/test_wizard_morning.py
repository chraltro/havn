"""The numbers come by themselves from the day a source is connected, and by e-mail in the morning to whoever asked for that."""

from __future__ import annotations

import datetime as dt
import smtplib
import socket
import ssl
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
import yaml

from havn.engine.orchestration import discover_jobs
from havn.engine.wizard.meetings import mail_account, morning_mail
from havn.engine.wizard.sources import loading_times
from tests.test_wizard_disconnect import ready_answer
from tests.test_wizard_new_question import connect_sample
from tests.test_wizard_new_source import client_for, project, provider  # noqa: F401 - fixtures


def _today() -> dt.date:
    """The date where the workspace is, which is another than the server's around midnight."""
    return dt.datetime.now(ZoneInfo("Europe/Oslo")).date()


def job(project) -> dict:  # noqa: F811
    return yaml.safe_load((project / "orchestration" / "simple-demo-accounting.yml").read_text())


def test_a_source_is_loaded_every_morning_from_the_day_it_is_connected(project, provider):  # noqa: F811
    with client_for(project) as c:
        connect_sample(c)
        assert job(project)["schedules"] == ["0 6 * * *"] and job(project)["targets"] == ["ingest/connector_demo_accounting.py"]
        often = c.get("/api/simple/home").json()["sources"][0]["often"]
        assert often["selected"] == "daily" and often["asleep"] and often["next"] is None and often["with"] == [], "nothing starts by itself in a test"
        # An answer joins the job, and does not get one more.
        ready_answer(c)
        assert len(list((project / "orchestration").glob("*.yml"))) == 1 and len(job(project)["targets"]) > 1


def test_the_time_is_changed_at_the_source_and_an_answer_keeps_it(project, provider):  # noqa: F811
    with client_for(project) as c:
        connect_sample(c)
        got = c.put("/api/simple/sources/demo_accounting/often", json={"selected": "manual"})
        assert got.status_code == 200 and got.json()["selected"] == "manual" and got.json()["next"] is None
        ready_answer(c)
        assert not job(project).get("schedules")
        assert c.put("/api/simple/sources/demo_accounting/often", json={"selected": "weekly"}).json()["selected"] == "weekly"
        assert job(project)["schedules"] == ["0 6 * * 1"] and len(job(project)["targets"]) > 1
        assert c.put("/api/simple/sources/nothing/often", json={"selected": "weekly"}).status_code == 404


def test_a_job_of_an_engineers_is_left_alone(project, provider):  # noqa: F811
    with client_for(project) as c:
        connect_sample(c)
        (project / "orchestration" / "simple-demo-accounting.yml").unlink()
        (project / "orchestration" / "nightly.yml").write_text(
            "name: nightly\ntargets: [ingest/connector_demo_accounting.py]\nschedules: ['30 2 * * *']\n")
        assert loading_times.of_sources(project)["demo_accounting"]["selected"] is None
        assert c.put("/api/simple/sources/demo_accounting/often", json={"selected": "weekly"}).status_code == 409


@pytest.fixture
def sent(monkeypatch):
    out = []
    monkeypatch.setattr("havn.engine.reports.send_email", lambda mail, to, smtp: out.append((to, mail)))
    return out


def with_mail(project):  # noqa: F811
    path = project / "project.yml"
    path.write_text(path.read_text() + "\nreports:\n  base_url: https://havn.example.com\n  smtp: {host: mail.example.com, from: havn@example.com}\n")


def test_nobody_is_offered_mail_where_no_server_is_set(project, provider, sent):  # noqa: F811
    with client_for(project) as c:
        connect_sample(c)
        slug = ready_answer(c)
        assert c.get(f"/api/simple/answers/{slug}/morning").json() == {"mail": False, "by_itself": True, "on": None, "last": None}
        assert c.put(f"/api/simple/answers/{slug}/morning", json={"to": "a@example.com"}).status_code == 409 and not sent


def test_the_answer_comes_once_a_day_after_the_load(project, provider, sent, monkeypatch):  # noqa: F811
    from havn.server.deps import get_shared_conn

    with_mail(project)
    monkeypatch.setattr(morning_mail, "FROM_HOUR", 0)
    monkeypatch.setattr(morning_mail, "_aside", lambda work, *args: work(*args))
    with client_for(project) as c:
        connect_sample(c)
        slug = ready_answer(c)
        assert c.put(f"/api/simple/answers/{slug}/morning", json={"to": "not an address"}).status_code == 400
        got = c.put(f"/api/simple/answers/{slug}/morning?locale=nb", json={"to": "roar@example.com"}).json()
        assert got["on"]["to"] == "roar@example.com" and len(sent) == 1, "the first one comes at once"
        to, mail = sent[0]
        assert to == ["roar@example.com"] and "kr" in mail.subject and f"https://havn.example.com/simple/a/{slug}" in mail.text

        conn = get_shared_conn().cursor()
        (theirs,) = discover_jobs(project)
        ended = SimpleNamespace(status="success")
        for trigger in ("manual", "scheduled", "scheduled"):
            morning_mail.after_job(theirs, trigger, ended, conn, project)
        assert len(sent) == 2 and "ikke hentet" not in sent[1][1].text
        assert c.get("/api/simple/morning").json()["mail"][0]["sent"] == _today().isoformat()

        morning_mail._keep(project, lambda all_: [{**w, "sent": None} for w in all_])
        morning_mail.after_job(theirs, "scheduled", SimpleNamespace(status="failure"), conn, project)
        assert "Tallene ble ikke hentet i dag" in sent[2][1].text
        c.delete(f"/api/simple/answers/{slug}/morning")
        assert c.get("/api/simple/morning").json() == {"set_up": True, "yesterday": False, "mail": []}


def test_a_mail_that_is_not_taken_is_told_and_nothing_is_kept(project, provider, monkeypatch):  # noqa: F811
    def refuse(mail, to, smtp):
        raise OSError("no route")

    monkeypatch.setattr("havn.engine.reports.send_email", refuse)
    with_mail(project)
    with client_for(project) as c:
        connect_sample(c)
        slug = ready_answer(c)
        assert c.put(f"/api/simple/answers/{slug}/morning", json={"to": "roar@example.com"}).status_code == 502
        assert morning_mail.wanted(project) == []


def test_yesterdays_sales_come_by_themselves_without_an_answer(project, provider, sent, monkeypatch):  # noqa: F811
    from havn.engine.wizard.numbers import first_number
    from havn.server.deps import get_shared_conn

    day = _today() - dt.timedelta(days=1)
    got = {"from": "shop", "start": day.isoformat(), "end": _today().isoformat(), "value": 48_665.0, "unit": "kr", "yesterday": True,
           "left": "Igjen etter innkjøp og frakt: 17 960 kr", "than_usual": None}
    with_mail(project)
    monkeypatch.setattr(morning_mail, "FROM_HOUR", 0)
    monkeypatch.setattr(morning_mail, "_aside", lambda work, *args: work(*args))
    with client_for(project) as c:
        connect_sample(c)
        at = f"/api/simple/answers/{morning_mail.YESTERDAY}/morning"
        assert c.get(at).status_code == 404, "only a shop has sales the morning after"
        monkeypatch.setattr(morning_mail, "sells_by_the_day", lambda project_dir: True)
        monkeypatch.setattr(first_number, "shown", lambda *args, **kw: got)
        assert c.post(f"{at}/now?locale=nb", json={"to": "roar@example.com"}).status_code == 200 and morning_mail.wanted(project) == []
        subject = sent[0][1].subject.replace("\u00a0", " ")
        assert subject == "I går: 48 665 kr" and "17 960 kr" in sent[0][1].text and "https://havn.example.com/simple" in sent[0][1].text
        c.put(f"{at}?locale=nb", json={"to": "roar@example.com"})
        (load,) = discover_jobs(project)
        for _ in range(2):
            morning_mail.after_job(load, "scheduled", SimpleNamespace(status="success"), get_shared_conn().cursor(), project)
        assert len(sent) == 3 and sent[2][1].subject == sent[0][1].subject
        assert c.get("/api/simple/morning?locale=nb").json()["mail"][0]["title"] == "Salget i går"


FORM = {"kind": "gmail", "address": "roar@example.com", "password": "abcd efgh ijkl"}
MAIL = "/api/simple/settings/mail"


def test_the_mail_account_is_set_up_on_a_form_with_its_password_kept_apart(project, provider, monkeypatch):  # noqa: F811
    through = []
    monkeypatch.setattr("havn.engine.reports.send_email", lambda mail, to, smtp: through.append((to, smtp.host, smtp.username, smtp.password, smtp.starttls)))
    (project / "project.yml").write_text("# ours\n" + (project / "project.yml").read_text())
    with client_for(project) as c:
        assert c.get(MAIL).json() == {"set_up": False}
        got = c.put(MAIL, json=FORM)
        assert got.json() == {"set_up": True, "kind": "gmail", "address": "roar@example.com", "host": "smtp.gmail.com", "port": 587}
        assert through == [(["roar@example.com"], "smtp.gmail.com", "roar@example.com", "abcdefghijkl", True)]
        kept = (project / "project.yml").read_text()
        assert "abcdefgh" not in kept + got.text and "${HAVN_MAIL_PASSWORD}" in kept and kept.startswith("# ours")
        assert "abcdefghijkl" in (project / ".env").read_text()
        # The next one goes the same way, with the password read back.
        assert c.post(f"{MAIL}/trial").json() == {"to": "roar@example.com"} and through[1] == through[0]
        assert c.delete(MAIL).json() == {"set_up": False} and "HAVN_MAIL_PASSWORD" not in (project / ".env").read_text()


@pytest.mark.parametrize("wrong, said", [
    (smtplib.SMTPAuthenticationError(535, b"no abcdefghijkl"), "the address and the password"), (socket.gaierror(-2, "x"), "no mail server at that address"),
    (TimeoutError(), "did not answer"), (ConnectionRefusedError(), "did not answer"), (ssl.SSLError("x"), "secure connection")])
def test_a_trial_that_fails_says_why_and_keeps_nothing(project, provider, monkeypatch, caplog, wrong, said):  # noqa: F811
    def refuse(mail, to, smtp):
        raise wrong

    monkeypatch.setattr("havn.engine.reports.send_email", refuse)
    with client_for(project) as c:
        got = c.put(MAIL, json=FORM)
        assert got.status_code == 502 and said in got.json()["detail"] and "abcd" not in got.text + caplog.text
        assert c.get(MAIL).json() == {"set_up": False} and not (project / ".env").is_file() or "HAVN_MAIL" not in (project / ".env").read_text()


def test_a_server_of_ones_own_is_reached_with_a_lock_unless_it_is_on_this_machine():
    def of(host, port=None):
        return mail_account.account("other", "a@example.com", "x", host, port)

    assert (of("smtp.example.com").port, of("smtp.example.com").starttls, of("smtp.example.com", 465).ssl) == (587, True, True)
    assert of("127.0.0.1", 2525).starttls is False and of("smtp.example.com", 25).starttls is True
    with pytest.raises(ValueError):
        of(" ")
