"""What the page says about the order of a list, and of its columns.

The words of a plan were written before the server had its say about either,
and a user can press another order. So a sentence of theirs about it is left
out, and the order the list has is said in one line.
"""

from __future__ import annotations

import re
from typing import Any

_ORDER = re.compile(
    r"\b(sorter\w*|øverst|rangert\w*|sorted|ranked|at the top|on top|"
    r"(?:listen|tabellen|lista) (?:begynner|starter|åpner|viser først)|(?:the )?(?:list|table) (?:starts|begins|opens)|(?:er|kommer|står) først|comes? first|"
    r"(?:første|andre|siste) (?:tall|kolonne|beløp)\w*|(?:de )?(?:to|tre) siste|egen kolonne|egne kolonner|"
    r"(?:first|second|last) (?:number|column|amount|two|three)s?|columns? of (?:its|their) own|own columns?)\b", re.IGNORECASE)
_SENTENCE = re.compile(r"[^.!?]+(?:[.!?](?=\S)[^.!?]*)*[.!?]?\s*")


def without(text: str | None) -> str:
    """``text`` without its sentences about the order of the list or of the columns."""
    return "".join(s for s in _SENTENCE.findall(str(text or "")) if not _ORDER.search(s)).strip()


def said(spec: dict, labels: dict[str, str], locale: str) -> str | None:
    """"Listen begynner med det laveste: igjen etter felles kostnader.", for a list ordered by one of its numbers."""
    from havn.engine.wizard.copy import t

    metrics = {str(m).lower() for m in spec.get("metrics") or []}
    first = next(iter(spec.get("order_by") or []), None)
    if not spec.get("dimensions") or spec.get("grain") or not first:
        return None
    field, _, way = (str(first.get("field")), "", "desc" if first.get("desc") else "asc") if isinstance(first, dict) else str(first).partition(" ")
    name = labels.get(field.lower())
    if field.lower() not in metrics or not name:
        return None
    return t("order.highest" if way.strip().lower() == "desc" else "order.lowest", locale, name=name[:1].lower() + name[1:] if name[1:2].islower() else name)


def steps(given: Any, answer: dict, locale: str) -> list[str]:
    """The steps of a plan for the page, with the order the list has last."""
    from havn.engine.wizard.plan import column_labels

    kept = [s for s in (without(x) for x in given or []) if s]
    order = said(answer.get("spec") or {}, column_labels(answer, locale), locale)
    return [*kept, *([order] if order and kept else [])]
