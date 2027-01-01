"""How a number is rounded: once, from all its decimals, when it is shown.

Every page, sentence, file and drawing that writes a number asks here how
many decimals it gets and what is left of it. A difference is the true
difference, rounded, and never one rounded number taken from another. What
does not add up on the page because of that is said under it, see
:func:`adds_up`.

``charts/rounding.ts`` is the same rule for the browser, and
``tests/rounding.json`` holds what the tests of both read.
"""

from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Context, Decimal
from typing import Any, Iterable

_WIDE = Context(prec=400)
_MONEY = re.compile(r"kr|[A-Z]{3}|[€$£]")
#: From here on an amount is written without its decimals.
WHOLE_FROM = 1000
#: What somebody can ask to have amounts written in: what one of them stands for, and from where on none has a decimal.
_SIZES = {"thousand": (1000, 10_000), "million": (1_000_000, 1_000_000_000)}


def size_of(how: str | None, unit: str | None = None) -> int:
    """What one of the numbers stands for: a thousand where amounts are written in thousands, and never more than one for a percentage."""
    return 1 if unit in ("%", "points") or how not in _SIZES else _SIZES[how][0]


def exact(value: Any) -> Decimal:
    """``value`` without what a sum of floats leaves behind: 0.1 + 0.2 is 0.3."""
    return value if isinstance(value, Decimal) else Decimal(value) if isinstance(value, int) else Decimal(f"{value:.15g}")


def rounded(value: Any, places: int = 0) -> Decimal:
    """``value`` with ``places`` decimals, halves away from zero."""
    return exact(value).quantize(Decimal(1).scaleb(-places), ROUND_HALF_UP, _WIDE) + 0


def _needed(values: list[Decimal], most: int) -> int:
    """The fewest decimals that show every one of ``values`` as ``most`` decimals do."""
    return next((n for n in range(most) if all(rounded(v, n) == rounded(v, most) for v in values)), most)


def places(values: Iterable[Any], unit: str | None = None, how: str | None = None) -> int:
    """The decimals numbers read together get, the same for each of them.

    An amount has two, and none when one of them is a thousand or more or all are whole. A percentage has one, or two
    when all of them are less than one. A count of something else has as many as it needs, and so has one with an
    empty unit. An average goes on for ever, and has one where a number is ten or more.
    ``how`` is ``"ore"`` where somebody asked for every decimal. In thousands or millions a number has one,
    and none from ten thousand and from a milliard up.
    """
    known = [exact(v) for v in values if v is not None]
    if size_of(how, unit) > 1:
        return 0 if not any(known) or any(abs(v) >= _SIZES[str(how)][1] for v in known) else 1
    if unit in ("%", "points"):
        if how == "ore":
            return _needed(known, 2)
        if any(abs(v) >= WHOLE_FROM for v in known) or not _needed(known, 2):
            return 0
        return _needed(known, 2) if all(abs(v) < 1 for v in known) else 1
    money = unit is None or bool(_MONEY.fullmatch(unit))
    if how == "ore":
        return 2 if money else _needed(known, 2)
    if any(abs(v) >= WHOLE_FROM for v in known) or not (needed := _needed(known, 2)):
        return 0
    if money:
        return 2
    # 47.25 hours are what somebody wrote down. 40.333 days are an average, and its hundredths say nothing.
    endless = any(rounded(v, 2) != rounded(v, 9) for v in known)
    return 1 if endless and any(abs(v) >= 10 for v in known) else needed


def unsaid(unit: str | None) -> str | None:
    """A unit said elsewhere on the page, to go by when the number is written: 47.5 hours are no amount of money."""
    return None if unit is None or _MONEY.fullmatch(unit) else "%" if unit == "%" else ""


def adds_up(parts: Iterable[Any], total: Any, digits: int, size: int = 1) -> bool:
    """Whether ``parts`` as they are written come to ``total`` as it is written. ``size`` is what one of the written numbers stands for."""
    return sum((rounded(exact(p) / size, digits) for p in parts if p is not None), Decimal(0)) == rounded(exact(total) / size, digits)
