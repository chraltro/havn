"""The log of what havn did and why."""

from __future__ import annotations

import json
import logging
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from havn.engine import why
from havn.engine.ai import agent_stream

pytestmark = pytest.mark.filterwarnings("ignore")


def test_what_belongs_together_is_found_in_order(tmp_path):
    with why.thread(tmp_path, "ws_1", "new_question", "kari"):
        why.note(why.ASKED, "pressed continue on goal", text="revenue per month")
        why.note(why.DECIDED, "a is written to b", "a stands until b is kept")
    with why.thread(tmp_path, "ws_2", "ask"):
        why.note(why.FAILED, "no answer")
    (newest, first) = why.threads(tmp_path)
    assert (newest["id"], newest["failed"]) == ("ws_2", 1)
    assert (first["asked"], first["user"], first["entries"]) == ("revenue per month", "kari", 2)
    assert [e["kind"] for e in why.entries(tmp_path, "ws_1")] == ["asked", "decided"]
    assert why.entries(tmp_path, "ws_1")[1]["why"] == "a stands until b is kept"
    assert (tmp_path / ".havn/why/.gitignore").read_text() == "*\n"


def test_what_somebody_wrote_is_not_in_the_servers_log(tmp_path, caplog):
    with caplog.at_level(logging.INFO, "havn.why"), why.thread(tmp_path, "ws_1", "ask"):
        why.note(why.ASKED, "asked", text="what does Ola earn", more={"answer": "Ola"})
    assert "asked" in caplog.text and "Ola" not in caplog.text


def test_a_password_is_taken_out(tmp_path):
    with why.thread(tmp_path, "ws_1", "agent"):
        why.note(why.DID, "wrote", text="postgres://me:hemmelig99@db/x")
    assert "hemmelig99" not in json.dumps(why.entries(tmp_path, "ws_1"))


def test_old_days_go_and_a_line_cut_off_is_passed_over(tmp_path):
    old = (date.today() - timedelta(days=why.KEEP_DAYS + 5)).isoformat()
    path = why.folder(tmp_path)
    (path / f"{old}.jsonl").write_text('{"thread": "x"}\n')
    with why.thread(tmp_path, "ws_1", "ask"):
        why.note(why.DID, "something")
    assert not (path / f"{old}.jsonl").exists()
    with open(next(path.glob("*.jsonl")), "a") as f:
        f.write('{"thread": "ws_1", "ki')
    assert len(why.threads(tmp_path)) == 1


def test_a_log_that_cannot_be_written_stops_nothing(tmp_path):
    (tmp_path / ".havn").write_text("a file where the folder should be")
    with why.thread(tmp_path, "ws_1", "ask"):
        why.note(why.DID, "something")


def test_what_the_model_thought_is_kept_apart_from_its_answer(tmp_path):
    said = [{"event": {"type": "message_start"}}, {"event": {"delta": {"type": "thinking_delta", "thinking": "It asks for months."}}},
            {"event": {"delta": {"type": "text_delta", "text": '{"a": 1}'}}}]
    thought: list[str] = []
    assert agent_stream._read([json.dumps(x) for x in said], None, thought) == '{"a": 1}'
    assert thought == ["It asks for months."]
    with why.thread(tmp_path, "ws_1", "new_question"):
        why.model("build_plan", SimpleNamespace(model="m", thought="".join(thought)), 0.0, {"a": 1})
    thinking, answer = why.entries(tmp_path, "ws_1")
    assert (thinking["kind"], thinking["text"]) == ("thought", "It asks for months.")
    assert answer["more"] == {"answer": {"a": 1}}


def test_texts_go_to_the_servers_log_once_that_is_turned_on(tmp_path, caplog):
    why.tell_server(tmp_path, True)
    with caplog.at_level(logging.INFO, "havn.why"), why.thread(tmp_path, "ws_1", "new_question"):
        why.note(why.THOUGHT, "about build_plan", text="It asks for months, pwd=hemmelig99 is not needed.")
        why.note(why.FAILED, "building stopped", text="The sum is 48 213 and not 50 000")
    assert "It asks for months" in caplog.text and "hemmelig99" not in caplog.text
    assert "48 213" not in caplog.text, "figures of a check stay in the file"
    why.tell_server(tmp_path, False)
    assert not why.tells_server(tmp_path)
