"""One rule for rounding, the same in the browser (frontend/src/charts/rounding.test.ts) as here."""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

import pytest

from havn.engine.rounding import adds_up, places, rounded

CASES = json.loads((Path(__file__).parent / "rounding.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("value, digits, expected", CASES["rounded"])
def test_a_number_is_rounded_once_with_halves_away_from_zero(value, digits, expected):
    got = rounded(value, digits)
    assert got == Decimal(str(expected))
    assert not got.is_signed() or got


@pytest.mark.parametrize("values, unit, how, expected", CASES["places"])
def test_numbers_read_together_have_the_same_decimals_and_none_that_is_not_there(values, unit, how, expected):
    assert places(values, unit, how) == expected


@pytest.mark.parametrize("parts, total, digits, expected", CASES["adds_up"])
def test_it_is_known_when_what_is_shown_does_not_add_up(parts, total, digits, expected):
    assert adds_up(parts, total, digits) is expected
