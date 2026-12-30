"""How long work usually takes, and what failed on the way to an answer."""

from __future__ import annotations

from havn.engine.wizard import waits
from havn.engine.wizard.saved.answers import put_right


def test_the_time_in_the_middle_of_the_latest_ones(tmp_path):
    name = waits.key("new_question", "building", "model")
    assert waits.usual(tmp_path, name) is None
    for second in (20, 50, 40):
        waits.note(tmp_path, name, "2026-12-28T10:00:00+00:00", f"2026-12-28T10:00:{second}+00:00")
    assert waits.usual(tmp_path, name) == 40
    assert waits.usual(tmp_path, waits.key("new_question", "building", "playbook")) is None
    # It follows down as soon as most of the last three are quicker.
    for _ in range(2):
        waits.note(tmp_path, name, "2026-12-28T10:00:00+00:00", "2026-12-28T10:00:07+00:00")
    assert waits.usual(tmp_path, name) == 7


def test_a_file_that_cannot_be_read_stops_nobody(tmp_path):
    waits.note(tmp_path, "a", "2026-12-28T10:00:00+00:00", "2026-12-28T10:00:07+00:00")
    waits._path(tmp_path).write_text("not json")
    assert waits.usual(tmp_path, "a") is None
    waits.note(tmp_path, "a", "no time", "2026-12-28T10:00:07+00:00")
    assert waits.usual(tmp_path, "a") is None


FOUND = [{"label": {"nb": "Hver sum stemmer med radene bak", "en": "Every sum equals the rows behind it"},
          "detail": {"nb": "Svaret har 40 for mars, men radene bak gir 41", "en": "The answer has 40 for March, but the rows give 41"},
          "changed": {"nb": "Kreditnotaene er tatt med."}}]


def test_what_was_put_right_is_said_with_the_amounts_only_to_who_may_see_them():
    assert put_right(FOUND, "nb", figures=True) == [
        "Hver sum stemmer med radene bak: Svaret har 40 for mars, men radene bak gir 41. Kreditnotaene er tatt med."]
    assert put_right(FOUND, "nb", figures=False) == ["Hver sum stemmer med radene bak. Kreditnotaene er tatt med."]
    assert put_right([{"label": FOUND[0]["label"], "detail": None}], "en", figures=True) == [
        "Every sum equals the rows behind it. The calculation was rewritten."]
    assert put_right(None, "nb", figures=True) == []
