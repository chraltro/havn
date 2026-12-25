"""Token metering of Ask, and its own monthly limit."""

from __future__ import annotations

import csv
import io

import duckdb
import pytest
from typer.testing import CliRunner

from havn.engine.ai.config import AIConfigError, parse_ai_config
from havn.engine.ai.providers import ProviderError
from test_ask import SECRET_VALUE, FakeProvider, _query, _unanswerable, client, fake, project  # noqa: F401

REVENUE = {"metrics": ["revenue"]}


class Billed(FakeProvider):
    """Reports 100 tokens in and 10 out for every call, also one that fails."""

    def complete_json(self, **kw):
        self.last_usage = {"input_tokens": 100, "output_tokens": 10}
        return super().complete_json(**kw)


@pytest.fixture(autouse=True)
def _reset():
    yield
    from havn.server.deps import reset_shared_conn

    reset_shared_conn()


def _ai(project, extra: str) -> None:
    path = project / "project.yml"
    path.write_text(path.read_text() + extra)


def _calls(project) -> list[tuple]:
    from havn.server.deps import reset_shared_conn

    reset_shared_conn()
    conn = duckdb.connect(str(project / "warehouse.duckdb"), read_only=True)
    try:
        return conn.execute(
            "SELECT purpose, username, input_tokens, output_tokens, ok, error FROM _havn.ai_calls ORDER BY called_at"
        ).fetchall()
    finally:
        conn.close()


def test_the_ask_page_is_metered(client, fake, project):
    fake["provider"] = Billed(_query(REVENUE))
    assert client.post("/api/ask", json={"question": "revenue"}).json()["status"] == "answered"
    assert [r[0] for r in _calls(project)] == ["ask"]
    assert _calls(project)[0][2:5] == (100, 10, True)


def test_every_kind_of_call_is_metered(client, fake, project):
    _ai(project, "  exploratory_sql: true\n  summarize_results: true\n")
    from havn.server.deps import invalidate_config_cache

    invalidate_config_cache()
    fake["provider"] = Billed(
        _query(REVENUE), {"summary": "ok"},
        _unanswerable(), {"sql": "SELECT 1 AS a", "explanation": ""},
    )
    assert client.post("/api/ask", json={"question": "revenue", "summarize": True}).json()["summary"] == "ok"
    assert client.post("/api/ask", json={"question": "odd", "exploratory": True}).json()["status"] == "exploratory"
    assert [r[0] for r in _calls(project)] == ["ask", "ask_summary", "ask", "ask_exploratory"]


def test_a_failed_call_is_metered_without_what_the_model_said(client, fake, project):
    fake["provider"] = Billed(ProviderError(f"the model did not return a JSON object: '{SECRET_VALUE} 1'"))
    assert client.post("/api/ask", json={"question": "revenue"}).json()["status"] == "error"
    (row,) = _calls(project)
    assert row[2:5] == (100, 10, False)
    assert SECRET_VALUE not in row[5] and "did not return" in row[5]


def test_the_command_is_metered(project, fake):
    from havn.cli import app

    fake["provider"] = Billed(_query(REVENUE))
    result = CliRunner().invoke(app, ["ask", "revenue", "--project", str(project)])
    assert result.exit_code == 0, result.output
    assert [r[:4] for r in _calls(project)] == [("ask", "local", 100, 10)]

    out = CliRunner().invoke(app, ["ai", "usage", "--csv", "-p", str(project)]).output
    (row,) = list(csv.DictReader(io.StringIO(out)))
    assert row["used_by"] == "ask" and row["input_tokens"] == "100" and row["model"] == "fake-1"
    assert "ask" in CliRunner().invoke(app, ["ai", "usage", "-p", str(project)]).output


def test_an_answer_does_not_depend_on_being_recorded(project, fake, monkeypatch):
    from havn.cli import app

    def refuse(*a, **k):
        raise duckdb.IOException("read-only file system")

    monkeypatch.setattr("havn.engine.wizard.warehouse.record_call", refuse)
    fake["provider"] = Billed(_query(REVENUE))
    result = CliRunner().invoke(app, ["ask", "revenue", "--project", str(project)])
    assert result.exit_code == 0, result.output


def test_ask_does_not_use_up_the_wizards_cap(client, fake, project):
    from havn.engine.wizard import warehouse
    from havn.server.deps import _get_shared_conn

    fake["provider"] = Billed(_query(REVENUE))
    client.post("/api/ask", json={"question": "revenue"})
    cur = _get_shared_conn().cursor()
    assert warehouse.month_tokens(cur) == 0
    assert warehouse.usage_by(cur) == []


def test_no_limit_unless_one_is_set():
    assert parse_ai_config({"wizard": {"monthly_token_cap": 5}, "provider": "openai"}).ask_monthly_token_cap == 0
    with pytest.raises(AIConfigError, match="ask_monthly_token_cap"):
        parse_ai_config({"provider": "openai", "ask_monthly_token_cap": -1})


@pytest.mark.parametrize("surface", ["server", "command"])
def test_the_limit_stops_ask_when_it_is_reached(project, fake, client, surface):
    from havn.cli import app
    from havn.server.deps import invalidate_config_cache

    _ai(project, "  ask_monthly_token_cap: 110\n")
    invalidate_config_cache()
    prov = fake["provider"] = Billed(_query(REVENUE), _query(REVENUE))

    def question() -> str:
        if surface == "server":
            return str(client.post("/api/ask", json={"question": "revenue"}).json().get("error"))
        return CliRunner().invoke(app, ["ask", "revenue", "--project", str(project)]).output

    assert "limit" not in question()
    assert "limit of 110 tokens for Ask is used up" in " ".join(question().split())
    assert len(prov.calls) == 1
