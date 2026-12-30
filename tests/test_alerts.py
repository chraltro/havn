"""Tests for Slack/webhook alerts and alerts config parsing."""

from __future__ import annotations

import json
import textwrap


class TestAlerts:
    def test_alert_log(self, db):
        from havn.engine.alerts import Alert, AlertConfig, send_alert

        config = AlertConfig(channels=["log"])
        alert = Alert(
            alert_type="test",
            target="test_model",
            message="Test alert",
        )
        results = send_alert(alert, config, conn=db)
        assert len(results) == 1
        assert results[0]["status"] == "sent"

        # Check it was logged
        row = db.execute(
            "SELECT alert_type, channel, target, message, status "
            "FROM _havn.alert_log ORDER BY sent_at DESC LIMIT 1"
        ).fetchone()
        assert row[0] == "test"
        assert row[1] == "log"
        assert row[2] == "test_model"

    def test_alert_pipeline_success(self, db):
        from havn.engine.alerts import AlertConfig, alert_pipeline_success

        config = AlertConfig(channels=["log"])
        results = alert_pipeline_success("daily-refresh", 5.2, config, db, models_built=3)
        assert results[0]["status"] == "sent"

    def test_alert_pipeline_failure(self, db):
        from havn.engine.alerts import AlertConfig, alert_pipeline_failure

        config = AlertConfig(channels=["log"])
        results = alert_pipeline_failure("daily-refresh", 2.1, "Transform failed", config, db)
        assert results[0]["status"] == "sent"

    def test_alert_assertion_failed(self, db):
        from havn.engine.alerts import AlertConfig, alert_assertion_failed

        config = AlertConfig(channels=["log"])
        results = alert_assertion_failed(
            "gold.customers",
            [{"expression": "row_count > 0"}],
            config, db,
        )
        assert results[0]["status"] == "sent"

    def test_alert_stale_models(self, db):
        from havn.engine.alerts import AlertConfig, alert_stale_models

        config = AlertConfig(channels=["log"])
        results = alert_stale_models(
            [{"model": "gold.test", "hours_since_run": 48.0}],
            config, db,
        )
        assert results[0]["status"] == "sent"

    def test_slack_webhook_format(self):
        """Test that Slack payload is correctly formatted (without actually sending)."""
        from unittest.mock import patch

        from havn.engine.alerts import Alert, AlertConfig, _send_slack

        config = AlertConfig(slack_webhook_url="https://hooks.slack.com/test")
        alert = Alert(
            alert_type="pipeline_success",
            target="daily-refresh",
            message="Pipeline completed",
            details={"duration": "5s"},
        )
        # Mock urlopen so we don't depend on network and can verify payload
        with patch("havn.engine.alerts.urlopen") as mock_urlopen:
            _send_slack(alert, config)
            mock_urlopen.assert_called_once()
            call_args = mock_urlopen.call_args
            req = call_args[0][0]
            assert req.full_url == "https://hooks.slack.com/test"
            assert req.get_header("Content-type") == "application/json"

    def _sent(self, alert):
        from unittest.mock import patch

        from havn.engine.alerts import AlertConfig, _send_slack

        with patch("havn.engine.alerts.urlopen") as opened:
            _send_slack(alert, AlertConfig(slack_webhook_url="https://hooks.slack.com/test"))
        return json.loads(opened.call_args[0][0].data)["blocks"]

    def test_a_long_error_is_cut_to_what_slack_takes(self):
        """Slack refuses the whole message over one long section, and a failure would then reach nobody."""
        from havn.engine.alerts import Alert

        error = "Binder Error: <column> not found & more " * 300
        blocks = self._sent(Alert("pipeline_failure", "daily", f"Pipeline `daily` failed: {error}", {"duration": "5s", "error": error}))
        assert all(len(b["text"]["text"]) < 3000 for b in blocks if b["type"] == "section")
        assert "Binder Error" not in blocks[1]["text"]["text"] and "5s" in blocks[1]["text"]["text"]

    def test_what_a_message_holds_is_text_and_no_command(self):
        from havn.engine.alerts import Alert, slack_text

        said = json.dumps(self._sent(Alert("pipeline_failure", "<!here>", "expected <int> for <!channel>", {"a": "<!everyone>"})))
        assert "<" not in said and "&lt;int&gt;" in said
        assert [slack_text("ab<cd", n) for n in (4, 6, 7, 8)] == ["ab\u2026", "ab\u2026", "ab&lt;\u2026", "ab&lt;cd"]

    def test_unknown_channel(self, db):
        from havn.engine.alerts import Alert, AlertConfig, send_alert

        config = AlertConfig(channels=["pigeon_carrier"])
        alert = Alert(alert_type="test", target="test", message="test")
        results = send_alert(alert, config, conn=db)
        assert results[0]["status"] == "error"


class TestAlertsConfig:
    def test_parse_alerts_config(self, tmp_path):
        config_file = tmp_path / "project.yml"
        config_file.write_text(textwrap.dedent("""\
            name: test-project
            database:
              path: warehouse.duckdb
            streams: {}
            alerts:
              slack_webhook_url: https://hooks.slack.com/services/xxx
              channels: [slack, log]
              on_success: true
              on_failure: true
              freshness_hours: 12.0
        """))
        from havn.config import load_project
        config = load_project(tmp_path)
        assert config.alerts.slack_webhook_url == "https://hooks.slack.com/services/xxx"
        assert config.alerts.channels == ["slack", "log"]
        assert config.alerts.freshness_hours == 12.0
        assert config.alerts.on_success is True

    def test_default_alerts_config(self, tmp_path):
        config_file = tmp_path / "project.yml"
        config_file.write_text(textwrap.dedent("""\
            name: test-project
            database:
              path: warehouse.duckdb
            streams: {}
        """))
        from havn.config import load_project
        config = load_project(tmp_path)
        assert config.alerts.slack_webhook_url is None
        assert config.alerts.channels == []
        assert config.alerts.freshness_hours == 24.0
