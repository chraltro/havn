"""The models to choose between are those Claude Code says it has."""

from __future__ import annotations

import json

import pytest

from havn.config import load_project
from havn.engine.ai import claude_models as cm
from havn.engine.wizard.config import MODELS, model_choice


def told(*models) -> str:
    answer = {"type": "control_response", "response": {"request_id": "models", "response": {"models": list(models)}}}
    return "\n".join(["not json", "[1]", json.dumps({"type": "system"}), json.dumps(answer)])


NEXT = told({"value": "default", "resolvedModel": "claude-opus-7-1", "displayName": "Default (recommended)"},
            {"value": "opus", "resolvedModel": "claude-opus-7-1"}, {"value": "haiku", "resolvedModel": "claude-haiku-7"},
            {"value": "claude-opus-5-6", "resolvedModel": "claude-opus-5-6", "overflow": True}, {"no": "value"}, None)


@pytest.fixture
def claude(monkeypatch):
    """Claude Code is installed, and says ``says[0]``. How often it was asked is in ``says[1]``."""
    says = [NEXT, 0]

    def ask():
        says[1] += 1
        return cm.read(says[0])

    monkeypatch.setattr(cm, "_had", {})
    monkeypatch.setattr(cm, "_ask", ask)
    monkeypatch.setattr(cm.shutil, "which", lambda name: f"/usr/bin/{name}")
    return says


def simple_view(project, chosen: str) -> dict:
    (project / "project.yml").write_text(f"name: t\nai:\n  wizard:\n    builder_model: {chosen}\n")
    return model_choice(load_project(project))


def test_a_model_that_came_after_this_version_of_havn_is_offered(claude, tmp_path):
    assert [(m.id, m.name, m.older) for m in cm.offered()] == [
        ("", "Opus 7.1", False), ("opus", "Opus 7.1", False), ("haiku", "Haiku 7", False), ("claude-opus-5-6", "Opus 5.6", True)]
    # The simple view keeps the one it has among them, and has the others by the model's own name.
    choice = simple_view(tmp_path, "claude-opus-5-6")
    assert choice["models"] == [{"id": "claude-opus-7-1", "name": "Opus 7.1"}, {"id": "claude-haiku-7", "name": "Haiku 7"},
                                {"id": "claude-opus-5-6", "name": "Opus 5.6"}]
    assert claude[1] == 1


def test_the_known_names_are_used_when_it_does_not_say(claude, tmp_path):
    claude[0] = "Error: unknown option"
    assert cm.offered() == cm.offered() == () and claude[1] == 1
    assert [m["id"] for m in simple_view(tmp_path, MODELS[0])["models"]] == list(MODELS)


def test_an_answer_there_was_is_kept_when_the_next_one_fails(claude, monkeypatch):
    had = cm.offered()
    claude[0] = ""
    monkeypatch.setattr(cm, "KEPT", -1)
    assert cm.offered() == had and claude[1] == 2


@pytest.mark.parametrize("model, name", [
    ("claude-haiku-4-5-20251001", "Haiku 4.5"), ("claude-sonnet-5", "Sonnet 5"), ("claude-sonnet-4-20250514", "Sonnet 4"), ("gpt-9", "gpt-9")])
def test_what_a_model_is_called(model, name):
    assert cm.called(model) == name
