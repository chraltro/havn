"""`havn schedule` with job-only projects, and `havn transform` alerts on the log channel."""

from __future__ import annotations

import duckdb
import pytest
from typer.testing import CliRunner

from havn.cli import app

runner = CliRunner()


@pytest.fixture(autouse=True)
def _not_a_service(monkeypatch):
    monkeypatch.delenv("INVOCATION_ID", raising=False)
    monkeypatch.setattr("os.getppid", lambda: 4321)


def _project(tmp_path, extra_yaml: str = ""):
    (tmp_path / "project.yml").write_text(
        "name: t\ndatabase:\n  path: warehouse.duckdb\n" + extra_yaml, encoding="utf-8"
    )
    (tmp_path / "transform" / "bronze").mkdir(parents=True)
    return tmp_path


class _FakeScheduler:
    """Stands in for SchedulerThread so the command returns instead of blocking."""

    started: list = []

    def __init__(self, project_dir, **kwargs):
        self.project_dir = project_dir

    def start(self):
        _FakeScheduler.started.append(self.project_dir)

    def join(self):
        return None

    def stop(self):
        return None


@pytest.fixture
def fake_scheduler(monkeypatch):
    import havn.engine.scheduler as scheduler

    _FakeScheduler.started = []
    monkeypatch.setattr(scheduler, "SchedulerThread", _FakeScheduler)
    return _FakeScheduler


def test_schedule_starts_for_a_project_with_only_scheduled_jobs(tmp_path, fake_scheduler):
    project = _project(tmp_path)
    (project / "orchestration").mkdir()
    (project / "orchestration" / "nightly.yml").write_text(
        'name: nightly\ntargets:\n  - bronze.*\nschedules:\n  - "0 6 * * *"\n', encoding="utf-8"
    )

    looked = runner.invoke(app, ["schedule", "--project", str(project)])
    assert looked.exit_code == 0, looked.output
    assert "nightly" in looked.output and "0 6 * * *" in looked.output
    assert "No scheduler is running" in looked.output
    assert fake_scheduler.started == []

    result = runner.invoke(app, ["schedule", "start", "--project", str(project)])
    assert result.exit_code == 0, result.output
    assert fake_scheduler.started == [project]


def test_schedule_does_not_start_with_nothing_scheduled(tmp_path, fake_scheduler):
    project = _project(tmp_path)

    result = runner.invoke(app, ["schedule", "start", "--project", str(project)])

    assert result.exit_code == 0, result.output
    assert "No scheduled streams or jobs" in result.output
    assert fake_scheduler.started == []


def test_schedule_ignores_a_disabled_job(tmp_path, fake_scheduler):
    project = _project(tmp_path)
    (project / "orchestration").mkdir()
    (project / "orchestration" / "off.yml").write_text(
        'name: off\nenabled: false\ntargets:\n  - bronze.*\nschedules:\n  - "0 6 * * *"\n',
        encoding="utf-8",
    )

    result = runner.invoke(app, ["schedule", "start", "--project", str(project)])

    assert result.exit_code == 0, result.output
    assert fake_scheduler.started == []


def test_streams_and_jobs_stand_in_one_list_with_one_zone(tmp_path, monkeypatch):
    import time

    monkeypatch.setenv("TZ", "Europe/Oslo")
    time.tzset()
    project = _project(tmp_path, 'streams:\n  sync-x:\n    schedule: "30 5 * * *"\n    steps:\n      - ingest: [x]\n')
    (project / "orchestration").mkdir()
    (project / "orchestration" / "nightly.yml").write_text(
        'name: nightly\ntimezone: Europe/Oslo\ntargets:\n  - bronze.*\nschedules:\n  - "15 5 * * *"\n', encoding="utf-8")
    try:
        for words in (["schedule"], ["jobs"], ["jobs", "list"]):
            r = runner.invoke(app, [*words, "--project", str(project)])
            assert r.exit_code == 0, r.output
            lines = [line for line in r.output.splitlines() if "sync-x" in line or "nightly" in line]
            assert len(lines) == 2 and "Europe/Oslo" in r.output and " local" not in r.output, r.output
            assert any("05:30" in line for line in lines) and any("05:15" in line for line in lines)
    finally:
        monkeypatch.undo()
        time.tzset()
    r = runner.invoke(app, ["jobs", "run", "sync-x", "--project", str(project)])
    assert r.exit_code == 1 and "havn stream sync-x" in r.output


def test_a_service_that_runs_the_old_command_still_starts_it(tmp_path, fake_scheduler, monkeypatch):
    import havn.cli.through_server as through

    project = _project(tmp_path, 'streams:\n  sync-x:\n    schedule: "30 5 * * *"\n    steps:\n      - ingest: [x]\n')
    r = runner.invoke(app, ["schedule", "--project", str(project)])
    assert r.exit_code == 0 and fake_scheduler.started == []

    monkeypatch.setenv("INVOCATION_ID", "4f1c")
    r = runner.invoke(app, ["schedule", "--project", str(project)])
    assert r.exit_code == 0 and "havn schedule start" in r.output, r.output
    assert len(fake_scheduler.started) == 1

    monkeypatch.setattr(through, "_served", lambda params: project)
    runner.invoke(app, ["schedule", "--project", str(project)])
    assert len(fake_scheduler.started) == 1


def test_a_scheduler_is_not_started_beside_a_server(tmp_path, fake_scheduler, monkeypatch):
    import havn.cli.through_server as through

    project = _project(tmp_path)
    monkeypatch.setattr(through, "_served", lambda params: project)
    r = runner.invoke(app, ["schedule", "start", "--project", str(project)])
    assert r.exit_code == 1 and "havn serve --schedule" in r.output
    assert fake_scheduler.started == []


def _alert_rows(project):
    conn = duckdb.connect(str(project / "warehouse.duckdb"))
    try:
        return conn.execute(
            "SELECT alert_type, channel FROM _havn.alert_log ORDER BY sent_at"
        ).fetchall()
    except duckdb.CatalogException:
        return []
    finally:
        conn.close()


def test_transform_alerts_on_the_log_channel_without_a_url(tmp_path):
    project = _project(tmp_path, "alerts:\n  channels: [log]\n")
    (project / "transform" / "bronze" / "one.sql").write_text(
        "@config materialized=table\n\nSELECT 1 AS id\n", encoding="utf-8"
    )

    result = runner.invoke(app, ["transform", "--project", str(project)])

    assert result.exit_code == 0, result.output
    assert ("pipeline_success", "log") in _alert_rows(project)


def test_transform_failure_alert_respects_on_failure_false(tmp_path):
    project = _project(tmp_path, "alerts:\n  channels: [log]\n  on_failure: false\n")
    (project / "transform" / "bronze" / "bad.sql").write_text(
        "@config materialized=table\n\nSELECT * FROM landing.missing_table\n", encoding="utf-8"
    )

    result = runner.invoke(app, ["transform", "--project", str(project), "--skip-check"])

    assert result.exit_code == 1, result.output
    assert _alert_rows(project) == []


def test_transform_failure_alert_is_sent_by_default(tmp_path):
    project = _project(tmp_path, "alerts:\n  channels: [log]\n")
    (project / "transform" / "bronze" / "bad.sql").write_text(
        "@config materialized=table\n\nSELECT * FROM landing.missing_table\n", encoding="utf-8"
    )

    result = runner.invoke(app, ["transform", "--project", str(project), "--skip-check"])

    assert result.exit_code == 1, result.output
    assert ("pipeline_failure", "log") in _alert_rows(project)
