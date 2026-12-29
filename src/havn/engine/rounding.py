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
    empty unit. ``how`` is ``"ore"`` where somebody asked for every decimal.
    """
    known = [exact(v) for v in values if v is not None]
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
    return 2 if money else needed


def adds_up(parts: Iterable[Any], total: Any, digits: int) -> bool:
    """Whether ``parts`` as they are written come to ``total`` as it is written."""
    return sum((rounded(p, digits) for p in parts if p is not None), Decimal(0)) == rounded(total, digits)
