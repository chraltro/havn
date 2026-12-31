"""One rule for rounding, the same in the browser (frontend/src/charts/rounding.test.ts) as here."""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

import pytest

from havn.engine.rounding import adds_up, places, rounded, size_of, unsaid

CASES = json.loads((Path(__file__).parent / "rounding.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("value, digits, expected", CASES["rounded"])
def test_a_number_is_rounded_once_with_halves_away_from_zero(value, digits, expected):
    got = rounded(value, digits)
    assert got == Decimal(str(expected))
    assert not got.is_signed() or got


@pytest.mark.parametrize("values, unit, how, expected", CASES["places"])
def test_numbers_read_together_have_the_same_decimals_and_none_that_is_not_there(values, unit, how, expected):
    assert places(values, unit, how) == expected


@pytest.mark.parametrize("how, unit, expected", CASES["size"])
def test_amounts_in_thousands_or_millions_stand_for_as_much_and_percentages_never(how, unit, expected):
    assert size_of(how, unit) == expected


@pytest.mark.parametrize("unit, expected", CASES["unsaid"])
def test_a_unit_that_is_said_elsewhere_still_says_whether_it_is_money(unit, expected):
    assert unsaid(unit) == expected


@pytest.mark.parametrize("parts, total, digits, expected, size", [[*c, 1][:5] for c in CASES["adds_up"]])
def test_it_is_known_when_what_is_shown_does_not_add_up(parts, total, digits, expected, size):
    assert adds_up(parts, total, digits, size) is expected
