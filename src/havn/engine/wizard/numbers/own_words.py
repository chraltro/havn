"""A number of a ready question that is told in a sentence, and not drawn or listed by its name.

"Lasts for months: 3.1" says little, and a line of it has a hole in every month the balance rose. The ready question
has the sentence instead: "At the pace of the last six months, this lasts about 3 months." It is looked up when the
answer is shown, so an answer that was saved before the sentence was written has it too.
"""

from __future__ import annotations

import logging
from decimal import Decimal
from pathlib import Path
from typing import Any

import duckdb

from havn.engine.masking_rewriter import MaskedColumnAccessError
from havn.engine.query_governor import QueryTimeoutError
from havn.engine.utils import error_place
from havn.engine.wizard import library
from havn.engine.wizard.copy import pick
from havn.engine.wizard.numbers import figures, money

logger = logging.getLogger("havn.wizard.own_words")

_ORIGIN = "playbook:"
#: A table somebody has changed, a column that is hidden, and a read that took too long.
_UNREADABLE = (duckdb.Error, MaskedColumnAccessError, PermissionError, QueryTimeoutError, RuntimeError, ValueError)


def _sentences(answer: dict) -> list[dict]:
    """The sentences of the ready question ``answer`` is of.

    There are none where it was changed, or where its tables have other names.
    """
    origin = str(answer.get("origin") or "")
    ready = library.playbook(origin.removeprefix(_ORIGIN)) if origin.startswith(_ORIGIN) else None
    if ready is None or not ready.sentences:
        return []
    return ready.sentences if ready.models() <= {str(m).lower() for m in answer.get("models") or []} else []


def told(answer: dict) -> set[str]:
    """The numbers of ``answer`` that have a sentence of their own."""
    return {str(s["metric"]) for s in _sentences(answer) if s.get("metric")}


def tell(conn, head: dict, answer: dict, metrics: dict, user: dict, locale: str, project_dir: Path | None,
         period: Any) -> None:
    """Put the sentences about ``period`` in ``head["told"]``, and take the numbers they tell out of ``head["also"]``.

    Where the rows cannot be read, the number stands by its name as before.
    """
    from havn.engine.wizard.saved import answers

    lines, done, page = [], set(), None
    for s in _sentences(answer) if period and head.get("value") is not None else []:
        try:
            rows = answers.read_rows(conn, str(s["sql"]), user, params={"period": str(period)[:10]})["rows"]
        except _UNREADABLE as e:
            logger.info("A sentence of %s could not be made: %s", answer.get("slug"), error_place(e))
            continue
        done.add(s.get("metric"))
        which, value = rows[0] if rows else (None, None)
        text = (s["texts"] or {}).get(which)
        if not text or not isinstance(value, (int, float, Decimal, type(None))):
            continue
        unit = money.first(answer, metrics, locale, project_dir) if s.get("amount") else None
        said = figures.say(value, unit, locale)
        lines.append(pick(text, locale).replace("{value}", said or ""))
        page = page or s.get("page")
    head["told"] = {"lines": lines, "page": page} if lines else None
    head["also"] = [a for a in head.get("also") or [] if a["metric"] not in done]
