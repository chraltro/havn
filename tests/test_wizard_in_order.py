"""What the page says about the order of a list is what the list has."""

from __future__ import annotations

import pytest

from havn.engine.wizard import in_order

LABELS = {"nb": {"result": "Igjen etter felles kostnader", "contribution": "Igjen etter innkjøp"}}


@pytest.mark.parametrize("text,left", [
    ("Listen sorteres med det laveste beløpet etter innkjøp og frakt øverst.", ""),
    ("Alt summeres per vare. Listen begynner med produktet som bidrar minst.", "Alt summeres per vare."),
    ("The table is sorted by sales.", ""),
    ("Beløpet er 1.000 kr. Frakt på konto 6100 er ikke med.", "Beløpet er 1.000 kr. Frakt på konto 6100 er ikke med."),
    ("Første tall trekker fra innkjøpspris og frakt; lønn og husleie er bare med i de to siste.", ""),
    ("Kreditnotaer er ikke med. Lønn og husleie står i egne kolonner.", "Kreditnotaer er ikke med."),
    ("Lista opptil 1. januar.", "Lista opptil 1. januar."),
])
def test_a_plan_does_not_say_it(text, left):
    assert in_order.without(text) == left


def test_the_page_says_the_order_the_list_has():
    answer = {"labels": LABELS, "spec": {"metrics": ["contribution", "result"], "dimensions": ["product"], "order_by": ["result asc"]}}
    given = ["Alt summeres per vare.", "Listen sorteres med det laveste beløpet etter innkjøp øverst."]
    assert in_order.steps(given, answer, "nb") == ["Alt summeres per vare.", "Listen begynner med det laveste: igjen etter felles kostnader."]
    answer["spec"]["order_by"] = [{"field": "contribution", "desc": True}]
    assert in_order.steps(given, answer, "nb")[-1] == "Listen begynner med det høyeste: igjen etter innkjøp."
    answer["spec"]["grain"] = "month"
    assert in_order.steps(given, answer, "nb") == ["Alt summeres per vare."]
