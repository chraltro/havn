"""Which language model service the simple view uses, and what it says when it cannot."""

from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest

from havn.engine.ai import providers
from havn.engine.wizard import llm
from havn.engine.ai.config import parse_ai_config
from havn.engine.wizard.config import WizardConfigError, provider_for, provider_name
from havn.engine.wizard.flows import WizardProblem


def project_with(ai: dict | None) -> SimpleNamespace:
    return SimpleNamespace(_raw={"ai": ai} if ai is not None else {})


@pytest.fixture
def cli(monkeypatch, tmp_path):
    """A stand-in for the agent CLI; ``cli(body)`` is what it runs."""
    script = tmp_path / "cli.py"
    monkeypatch.setattr("shutil.which", lambda name: str(script))
    monkeypatch.setattr("havn.engine.agents.base.resolve_cli_command", lambda cmd: [sys.executable, str(script), *cmd[1:]])
    return lambda body: script.write_text("import json, os, sys\nsys.stdin.read()\n" + body, encoding="utf-8")


def test_claude_code_when_project_yml_names_nothing(monkeypatch, cli):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-from-env")
    for ai in (None, {"wizard": {"sample_rows": 3}}, {"provider": "agent"}):
        got = provider_for("builder", project_with(ai))
        assert (got.name, got.agent, got.model) == ("agent", "claude", "claude-opus-5-5"), ai


def test_the_key_is_not_given_to_claude_code(monkeypatch, cli):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-from-env")
    monkeypatch.setenv("SOMETHING_ELSE", "kept")
    cli("print(json.dumps({'key': os.environ.get('ANTHROPIC_API_KEY'), 'other': os.environ.get('SOMETHING_ELSE')}))")
    got = provider_for("router", project_with(None)).complete_json(system="s", messages=[{"role": "user", "content": "x"}])
    assert got == {"key": None, "other": "kept"}


def test_a_named_api_keeps_its_key(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-from-env")
    got = provider_for("router", project_with({"provider": "anthropic"}))
    assert isinstance(got, providers.AnthropicProvider) and got.model == "claude-haiku-5-5"
    assert provider_name(project_with({"provider": "anthropic"})) == {
        "provider": "anthropic", "name": "api.anthropic.com", "ready": True}
    local = provider_for("router", project_with({"base_url": "http://localhost:9/v1", "provider": "openai", "model": "m"}))
    assert isinstance(local, providers.OpenAICompatibleProvider)


def test_another_cli_is_used_only_when_named(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr("shutil.which", lambda name: f"/bin/{name}" if name in ("codex", "gemini") else None)
    with pytest.raises(providers.AgentMissing):
        provider_for("builder", project_with(None))
    got = provider_for("builder", project_with({"provider": "codex"}))
    # No Claude model name is passed to it.
    assert got.agent == "codex" and not any("claude" in part for part in got._command("/tmp")[0])
    named = project_with({"provider": "codex", "wizard": {"builder_model": "its-own"}})
    assert "its-own" in provider_for("builder", named)._command("/tmp")[0]
    assert provider_name(project_with(None)) == {"provider": "agent", "name": "Claude Code", "ready": False, "own_sign_in": True}


@pytest.mark.parametrize("locale, words", [("en", "is not signed in"), ("nb", "er ikke logget inn")])
def test_not_signed_in_is_said_plainly(monkeypatch, cli, locale, words):
    cli("print('Invalid API key · Please run /login'); sys.exit(1)")
    recorded = []
    monkeypatch.setattr("havn.engine.wizard.warehouse.record_call", lambda conn, row: recorded.append(row))
    with pytest.raises(WizardProblem) as e:
        llm.call("route_source", system="s", payload={"text": "x"}, schema={"type": "object"},
                 session=SimpleNamespace(locale=locale, user="kari", id="ws_1"), conn=None, tier="router",
                 provider=lambda tier: provider_for(tier, project_with(None)))
    assert words in str(e.value) and "/login" not in str(e.value)
    assert recorded[0]["ok"] is False


def test_not_installed_is_said_plainly(monkeypatch):
    monkeypatch.setattr("shutil.which", lambda name: None)
    monkeypatch.setattr("havn.engine.wizard.warehouse.record_call", lambda conn, row: None)
    with pytest.raises(WizardProblem) as e:
        llm.call("route_source", system="s", payload={}, schema={"type": "object"},
                 session=SimpleNamespace(locale="en", user="kari", id="ws_1"), conn=None, tier="router",
                 provider=lambda tier: provider_for(tier, project_with(None)))
    assert "Claude Code is not on the server" in str(e.value)


def test_how_long_the_model_thinks_is_for_claude_code_only(monkeypatch, cli):
    def asked(**wizard):
        return provider_for("builder", SimpleNamespace(_raw={"ai": {"wizard": wizard}}))._command("/tmp")[0]

    assert asked()[-2:] == ["--effort", "low"]
    assert asked(builder_effort="High")[-2:] == ["--effort", "high"]
    codex = provider_for("builder", SimpleNamespace(_raw={"ai": {"provider": "codex", "wizard": {"builder_effort": "high"}}}))
    assert "--effort" not in codex._command("/tmp")[0]
    with pytest.raises(WizardConfigError, match="builder_effort must be one of low, medium, high, xhigh, max, got 'fast'"):
        asked(builder_effort="fast")
    # havn ask is told nothing.
    assert "--effort" not in providers.provider_from_config(parse_ai_config({"provider": "agent", "agent": "claude"}))._command("/tmp")[0]


def test_a_claude_code_without_the_option_answers_all_the_same(monkeypatch, cli, tmp_path):
    script = tmp_path / "old.py"
    script.write_text("import sys\nif '--effort' in sys.argv:\n    sys.exit(\"error: unknown option '--effort'\")\nprint('{\"a\": 1}')\n")
    monkeypatch.setattr("havn.engine.agents.base.resolve_cli_command", lambda cmd: [sys.executable, str(script), *cmd[1:]])
    got = provider_for("router", SimpleNamespace(_raw={}))
    assert got.complete_json(system="s", messages=[{"role": "user", "content": "m"}]) == {"a": 1}
