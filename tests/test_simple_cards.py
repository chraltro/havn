"""What a card on the first page keeps of an answer's chart."""

from __future__ import annotations

import importlib
import sys
import threading

from havn.server.routes.simple.base import on_a_card


def card(rows, **over):
    drawn = {"form": "bars", "grain": None, "order": "desc", "ends": None, "rows": rows, "shown": len(rows), "names": 38, **over}
    return on_a_card({"periods": [], "period": None, "picture": drawn})[0]["picture"]


def test_a_card_keeps_both_ends_and_loses_no_single_name():
    rows = [[f"K{i}", 10 - i] for i in range(6)]
    assert [r[0] for r in card(rows)["rows"]] == ["K0", "K1", "K2"]
    both = card(rows, ends=[3, 3])
    assert [r[0] for r in both["rows"]] == ["K0", "K1", "K5"] and both["ends"] == [2, 1] and both["shown"] == 3
    assert len(card(rows[:5])["rows"]) == 5 and len(card(rows, order="own")["rows"]) == 6


def test_two_questions_at_once_right_after_a_start(monkeypatch):
    """The second one was told that there is no such kind of question, while the first was loading them."""
    from havn.engine.wizard import flows

    monkeypatch.setattr(flows, "_builtin_loaded", False)
    monkeypatch.setattr(flows, "FLOWS", {})
    entered, go = threading.Event(), threading.Event()

    def slow(name):
        entered.set()
        go.wait(5)
        flows.FLOWS.setdefault(name.rsplit(".", 1)[1], object())

    monkeypatch.setattr(importlib, "import_module", slow)
    first = threading.Thread(target=lambda: flows.flow_for("new_question"))
    first.start()
    entered.wait(5)
    got = []
    second = threading.Thread(target=lambda: got.append(flows.flow_for("new_question")))
    second.start()
    go.set()
    first.join(5), second.join(5)
    assert got and "havn.engine.wizard.flows" in sys.modules
