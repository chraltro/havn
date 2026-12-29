"""The size of a chart's text: from the word of a plan to the setting, what it is said as, and where it has no place."""

from __future__ import annotations

import pytest
from jsonschema import ValidationError, validate

from havn.engine.dashboards import look
from havn.engine.wizard.copy import COPY, t

BOTH = {"slug": "a", "spec": {"metrics": ["income", "cost"], "dimensions": [], "grain": "month"},
        "chart": {"type": "grouped"}, "labels": {"nb": {"income": "Inntekter", "cost": "Kostnader"}}}


def settle(raw, form="grouped"):
    validate(raw, look.SCHEMA)
    return look.settle(raw, BOTH, form, "Salg", "nb")


@pytest.mark.parametrize("size", ["small", "large", "huge"])
def test_the_word_becomes_the_setting_and_the_setting_the_same_word(size):
    settings, why = settle({"text": size})
    assert (settings, why) == ({"textSize": size}, [])
    assert look.told(settings) == {"text": size}
    assert look.of_config({"textSize": size, "step": "year"}) == {"textSize": size}


def test_only_the_three_sizes_are_read():
    for raw in ("medium", "LARGE", "", 14, True, None, ["large"]):
        assert look.read({"text": raw}, BOTH) == ({}, []), raw
    with pytest.raises(ValidationError):
        validate({"text": "medium"}, look.SCHEMA)
    validate({"text": None}, look.SCHEMA)
    # A size somebody wrote into a widget by hand is not passed on as a word.
    assert look.told({"textSize": "giant"}) is None


def test_it_is_said_in_both_languages():
    assert look.said({"textSize": "large"}, BOTH, "nb") == ["Stor tekst"]
    assert look.said({"textSize": "small"}, BOTH, "nb") == ["Liten tekst"]
    assert look.said({"textSize": "large"}, BOTH, "en") == ["Large text"]
    assert look.said({"textSize": "small"}, BOTH, "en") == ["Small text"]
    for key in ("look.text_small", "look.text_large", "look.auto_text", "look.word_text"):
        assert COPY[key]["nb"] and COPY[key]["en"], key


def test_the_usual_size_again():
    settings, why = settle({"auto": ["text"]})
    assert (settings, why) == ({"textSize": None}, [])
    assert look.said(settings, BOTH, "nb") == ["Vanlig størrelse på teksten"]
    assert look.merged({"textSize": "large", "step": "year"}, settings) == {"step": "year"}
    assert look.news(settings, {"step": "year"}) == {}


def test_it_is_kept_beside_what_a_widget_has_already():
    config = {"showDataLabels": True, "textSize": "small"}
    settings, _ = settle({"text": "large"})
    assert look.merged(config, settings) == {"showDataLabels": True, "textSize": "large"}
    assert look.news(settings, {"textSize": "large"}) == {}


def test_a_table_has_no_chart_to_set_it_on_and_a_figure_is_the_number_itself():
    settings, why = settle({"text": "large"}, form="table")
    assert settings == {} and why == [f"«Salg» vises som {t('form.table', 'nb').lower()}, og der kan dette ikke endres: størrelsen på teksten."]
    assert look.misplaced({"textSize": "large"}, "table", BOTH) == ["text"]
    assert settle({"text": "huge"}, form="figure") == ({"textSize": "huge"}, [])


@pytest.mark.parametrize("form", ["line", "column", "grouped", "stacked", "pie", "bars"])
def test_every_chart_has_a_place_for_it(form):
    assert look.misplaced({"textSize": "large"}, form, BOTH) == []
    assert settle({"text": "large"}, form=form) == ({"textSize": "large"}, [])
