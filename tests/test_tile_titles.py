"""What a tile on a new dashboard is called (wizard/dashboards/tile_titles.py)."""

from havn.engine.wizard.dashboards import tile_titles


def _titles(monkeypatch, saved: list[str], *on: str) -> list[str]:
    monkeypatch.setattr(tile_titles.answers, "list_answers", lambda _: [{"title": {"en": t}} for t in saved])
    return tile_titles.on_board(None, [{"answer": {"title": {"en": t}}} for t in on], "en")


def test_the_number_goes_when_the_other_one_is_not_there(monkeypatch):
    assert _titles(monkeypatch, ["Earned", "Earned 2", "Sales"], "Earned 2", "Sales") == ["Earned", ""]


def test_two_beside_each_other_are_still_told_apart(monkeypatch):
    saved = ["Earned", "Earned 2", "Earned 3"]
    assert _titles(monkeypatch, saved, "Earned", "Earned 2") == ["", ""]
    assert _titles(monkeypatch, saved, "Earned 2", "Earned 3") == ["", ""]


def test_a_number_that_belongs_to_the_name_stays(monkeypatch):
    assert _titles(monkeypatch, ["Sales in hall 2", "Budget 2026"], "Sales in hall 2", "Budget 2026") == ["", ""]
