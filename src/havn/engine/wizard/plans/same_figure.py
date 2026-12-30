"""Whether the large number of a new answer already stands in a saved one, calculated in another way.

:mod:`.already_built` holds tables with many rows against each other. A total of everything has one row, and the customers' own
balances and the ledger's receivables are then the same amount under two names, which nobody finds out before both are open.
"""

from __future__ import annotations

import logging
from decimal import Decimal
from pathlib import Path

from havn.engine.ai.spec import spec_of
from havn.engine.wizard.saved import answers

logger = logging.getLogger("havn.wizard")

#: Fewer digits than this can be alike by chance.
DIGITS = 5


def tells(value) -> bool:
    """Whether a number is so particular that the same one in two places is the same thing."""
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        return False
    return len(str(abs(round(value * 100))).strip("0")) >= DIGITS


def _first(answer: dict) -> str | None:
    return spec_of(answer).metric or None


def among(conn, project_dir: Path, new: dict, value: float, saved: list[dict], metrics: dict, user: dict, locale: str) -> dict | None:
    """The first of ``saved`` that opens with ``value`` and counts it with another metric than ``new`` does, as ``user`` reads it."""
    for answer in saved:
        if _first(answer) == _first(new):
            continue
        try:
            head = answers.headline(conn, answer, metrics, user, answers.read_answer(conn, answer, metrics, user, locale), locale, project_dir=project_dir)
        except Exception:  # noqa: BLE001 - an answer that cannot be read has no number to compare
            logger.info("The number of answer %s could not be compared", answer.get("slug"), exc_info=True)
            continue
        other = head.get("value")
        if tells(other) and round(float(other), 2) == round(float(value), 2):
            return answer
    return None
