"""The numbers come by themselves from the day a source is connected, and by e-mail in the morning to whoever asked for that."""

from __future__ import annotations

import datetime as dt
from types import SimpleNamespace

import pytest
import yaml

from havn.engine.orchestration import discover_jobs
from havn.engine.wizard import loading_times, morning
from tests.test_wizard_disconnect import ready_answer
from tests.test_wizard_new_question import connect_sample
from tests.test_wizard_new_source import client_for, project, provider  # noqa: F401 - fixtures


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
    from havn.server.deps import _get_shared_conn

    with_mail(project)
    monkeypatch.setattr(morning, "FROM_HOUR", 0)
    monkeypatch.setattr(morning, "_aside", lambda work, *args: work(*args))
    with client_for(project) as c:
        connect_sample(c)
        slug = ready_answer(c)
        assert c.put(f"/api/simple/answers/{slug}/morning", json={"to": "not an address"}).status_code == 400
        got = c.put(f"/api/simple/answers/{slug}/morning?locale=nb", json={"to": "roar@example.com"}).json()
        assert got["on"]["to"] == "roar@example.com" and len(sent) == 1, "the first one comes at once"
        to, mail = sent[0]
        assert to == ["roar@example.com"] and "kr" in mail.subject and f"https://havn.example.com/simple/a/{slug}" in mail.text

        conn = _get_shared_conn().cursor()
        (theirs,) = discover_jobs(project)
        ended = SimpleNamespace(status="success")
        for trigger in ("manual", "scheduled", "scheduled"):
            morning.after_job(theirs, trigger, ended, conn, project)
        assert len(sent) == 2 and "ikke hentet" not in sent[1][1].text
        assert c.get("/api/simple/morning").json()["mail"][0]["sent"] == dt.date.today().isoformat()

        morning._keep(project, lambda all_: [{**w, "sent": None} for w in all_])
        morning.after_job(theirs, "scheduled", SimpleNamespace(status="failure"), conn, project)
        assert "Tallene ble ikke hentet i dag" in sent[2][1].text
        c.delete(f"/api/simple/answers/{slug}/morning")
        assert c.get("/api/simple/morning").json() == {"mail": []}


def test_a_mail_that_is_not_taken_is_told_and_nothing_is_kept(project, provider, monkeypatch):  # noqa: F811
    def refuse(mail, to, smtp):
        raise OSError("no route")

    monkeypatch.setattr("havn.engine.reports.send_email", refuse)
    with_mail(project)
    with client_for(project) as c:
        connect_sample(c)
        slug = ready_answer(c)
        assert c.put(f"/api/simple/answers/{slug}/morning", json={"to": "roar@example.com"}).status_code == 502
        assert morning.wanted(project) == []
