"""The order of the answers on somebody's own front page."""

from __future__ import annotations

from havn.engine.wizard.saved import front_page

KARI, OLA = {"username": "kari"}, {"username": "ola"}


def order(project, user) -> list[str]:
    there = front_page.answers_of(project, user)
    return sorted(there, key=lambda slug: there[slug])


def test_they_stand_as_they_were_put_and_what_comes_later_is_last(tmp_path):
    for slug in ("a", "b", "c"):
        front_page.put_answer(tmp_path, KARI, slug, True)
        front_page.put_answer(tmp_path, OLA, slug, True)
    assert front_page.order_answers(tmp_path, KARI, ["c", "a", "b"]) == ["c", "a", "b"]
    front_page.put_answer(tmp_path, KARI, "d", True)
    assert order(tmp_path, KARI) == ["c", "a", "b", "d"]
    assert order(tmp_path, OLA) == ["a", "b", "c"], "everybody has their own"


def test_only_what_is_there_is_ordered_and_nothing_is_lost(tmp_path):
    for slug in ("a", "b", "c"):
        front_page.put_answer(tmp_path, KARI, slug, True)
    # One was put there in another window meanwhile, and one was taken off.
    assert front_page.order_answers(tmp_path, KARI, ["c", "gone", "c", "a"]) == ["c", "a", "b"]
    assert order(tmp_path, KARI) == ["c", "a", "b"]
