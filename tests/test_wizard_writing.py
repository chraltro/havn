"""The progress list says what the language model is writing (flows/question/writing.py, ai/agent_stream.py)."""

from __future__ import annotations

import json
import sys
from types import SimpleNamespace

import pytest

from havn.engine.ai import providers
from havn.engine.ai.config import parse_ai_config
from havn.engine.wizard.copy import t
from havn.engine.wizard.flows.question import writing

PLAN = {
    "title": "Left", "steps": ["Adds up"],
    "files": [{"path": "transform/silver/customer.sql", "content": 'SELECT 1 AS "drill", 2 AS "controls"'},
              {"path": "transform/gold/left.sql", "content": "SELECT 1"}, {"path": "metrics/left.yml", "content": "x"}],
    "answer": {"spec": {}}, "drill": {"sql": "SELECT 1"},
    "controls": [{"id": "a", "label": "Invoiced «net»", "sql": "SELECT 1"}, {"id": "b", "label": {"nb": "Timer", "en": "Hours"}, "sql": "x"},
                 {"id": "c", "label": "Sold to [customer_name 1]"}],
    "links": [{"left": "a"}],
}
SAID = ["Thinking through the question and data", "Writing the steps of the calculation", "Writing silver.customer", "Writing gold.left",
        "Writing how the number is calculated", "Finding the rows behind each number", "Writing the checks", "Writing the check “Invoiced «net»”",
        "Writing the check “Timer”", "Writing the checks", "Writing how the sources fit together"]


def _ctx(said: list, **data):
    handle = SimpleNamespace(task=lambda task, status, detail: said.append((task, detail)))
    return SimpleNamespace(handle=handle, data=data, t=lambda key, **fmt: t(key, "en", **fmt))


@pytest.mark.parametrize("step", [1, 7, 40])
def test_each_part_is_named_while_it_is_written(step):
    said: list = []
    heard = writing.follow(_ctx(said), "build_plan")
    heard("")
    text = json.dumps(PLAN, ensure_ascii=False)
    for i in range(0, len(text), step):
        heard(text[i:i + step])
    names = [detail for _, detail in said]
    assert {task for task, _ in said} == {"plan"}
    assert names == SAID if step < 40 else [n for n in SAID if n in names] == list(dict.fromkeys(names))
    assert not any("customer_name" in n for n in names), "what is hidden stays hidden"


def test_what_is_looked_up_or_mended_stands_until_something_is_written():
    for purpose, data, task in (("build_plan", {"lookups": [{}]}, "plan"), ("repair_plan", {}, "repair")):
        said: list = []
        heard = writing.follow(_ctx(said, **data), purpose)
        heard("")
        heard('{"lookups": [')
        assert said == []
        heard('], "files": [{"path": "transform/silver/job.sql"')
        assert said == [(task, "Writing silver.job")]


def test_only_a_plan_somebody_waits_for_is_followed():
    assert writing.follow(_ctx([]), "route_question") is None
    assert writing.follow(SimpleNamespace(handle=None, data={}), "build_plan") is None


CLI = '''
import json, sys, time
args, prompt = sys.argv[1:], sys.stdin.read()
say = lambda **x: print(json.dumps(x), flush=True)
mode = {mode!r}
if "stream-json" not in args:
    print(json.dumps({{"plain": True, "args": args}})); sys.exit()
if mode == "old":
    sys.exit("error: unknown option '--include-partial-messages'")
if mode == "signed out":
    say(type="result", is_error=True, result="Not logged in · Please run /login"); sys.exit(1)
say(type="system"); say(type="stream_event", event={{"type": "message_start"}})
if mode == "stalls":
    time.sleep(60)
for piece in ('{{"n": ', str(len(prompt)), "}}"):
    say(type="stream_event", event={{"type": "content_block_delta", "delta": {{"type": "text_delta", "text": piece}}}})
if mode != "no result":
    say(type="result", result='{{"n": %d}}' % len(prompt))
'''


@pytest.fixture
def claude(tmp_path, monkeypatch):
    def make(mode: str, heard):
        cli = tmp_path / "cli.py"
        cli.write_text(CLI.format(mode=mode), encoding="utf-8")
        monkeypatch.setattr("shutil.which", lambda name: str(cli))
        monkeypatch.setattr("havn.engine.agents.base.resolve_cli_command", lambda cmd: [sys.executable, str(cli), *cmd[1:]])
        provider = providers.provider_from_config(parse_ai_config({"provider": "agent", "agent": "claude"}))
        provider.heard, provider.effort = heard, "low"
        return provider
    return make


def _ask(provider) -> dict:
    return provider.complete_json(system="S", messages=[{"role": "user", "content": "x" * 300_000}])


@pytest.mark.parametrize("mode", ["", "no result"])
def test_the_answer_is_heard_as_it_comes_and_is_the_same(claude, mode):
    pieces: list[str] = []
    out = _ask(claude(mode, pieces.append))
    assert pieces[0] == "" and json.loads("".join(pieces)) == out and out["n"] > 300_000


def test_what_goes_wrong_in_showing_it_does_not_cost_the_answer(claude):
    assert _ask(claude("", lambda piece: 1 / 0))["n"] > 300_000


def test_nothing_is_heard_from_one_that_cannot(claude):
    pieces: list[str] = []
    out = _ask(claude("old", pieces.append))
    assert out["plain"] and pieces == [] and out["args"][out["args"].index("--effort") + 1] == "low"
    assert _ask(claude("", None))["plain"], "as before when nobody listens"


def test_one_that_stalls_is_stopped_and_one_that_is_signed_out_says_so(claude):
    slow = claude("stalls", lambda piece: None)
    slow.timeout = 1.5
    with pytest.raises(providers.ProviderError, match="did not answer within"):
        _ask(slow)
    with pytest.raises(providers.AgentNotSignedIn):
        _ask(claude("signed out", lambda piece: None))


def test_it_says_how_much_was_written():
    assert writing.written(_ctx([]), PLAN) == "Wrote 2 models and 3 checks"
    assert writing.written(_ctx([]), {"files": PLAN["files"][:1], "controls": [{}]}) == "Wrote 1 model and 1 check"
    assert writing.written(_ctx([]), {}) is None
