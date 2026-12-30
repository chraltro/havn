"""Which date a number goes by, where the same sales can be counted by more than one.

An order that is placed in September and invoiced in October is sales in September in an answer that goes by the date
of the order, and in October in one that goes by the invoice. Both are right, so where two saved answers count the
same rows by different dates, each says which one it goes by (:func:`said`).
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any

from havn.engine.ai.spec import spec_of
from havn.engine.wizard.numbers import coverage, past_balances
from havn.engine.wizard.saved import answers

logger = logging.getLogger("havn.wizard.dated_by")

#: What a date column is the date of, the one that decides first: a line without an invoice falls back on its order.
_KINDS = {"posting": re.compile(r"posting|voucher|bilag|f[øo]ring", re.IGNORECASE),
          "invoice": re.compile(r"invoice|faktura", re.IGNORECASE),
          "order": re.compile(r"order|ordre", re.IGNORECASE)}


def _kind(conn, metric: Any, user: dict, project_dir: Path) -> str | None:
    """The date ``metric`` goes by."""
    if metric is None or not metric.time_dimension:
        return None
    columns = [c for _, c in coverage.dated_columns(conn, metric, user, project_dir)]
    return next((kind for kind, name in _KINDS.items() if any(name.search(c) for c in columns)), None)


def _first(answer: dict, metrics: dict) -> Any:
    return metrics.get(spec_of(answer).metric)


def said(conn, project_dir: Path | None, answer: dict, metrics: dict, user: dict, locale: str) -> str | None:
    """The date the answer goes by, where another saved answer counts the same rows by another date."""
    from havn.engine.wizard.copy import t

    if project_dir is None:
        return None
    try:
        own = _kind(conn, _first(answer, metrics), user, project_dir)
        beneath = past_balances.raw_tables(project_dir, answer) if own else set()
        if not beneath:
            return None
        others = set()
        for other in answers.list_answers(project_dir):
            if other.get("slug") != answer.get("slug") and beneath & past_balances.raw_tables(project_dir, other):
                others.add(_kind(conn, _first(other, metrics), user, project_dir))
        others -= {own, None}
    except Exception:  # noqa: BLE001 - the number still shows, without a word about its date
        logger.info("The date behind %s could not be told", answer.get("slug"), exc_info=True)
        return None
    if not others:
        return None
    return t("dated.by", locale, own=t(f"dated.{own}", locale), other=t(f"dated.{min(others)}", locale))
