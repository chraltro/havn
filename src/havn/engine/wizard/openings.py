"""What an answer opens with: decided here once, by what was asked, for every place that shows it.

"Hva taper vi penger på" and "hvem skylder oss penger" are answered by names
with a number each, so the names stand first and no total stands over them.
:func:`opening` gives them with the words around them::

    {"rows": [{"label": "Drill 18 V", "value": -101482, "text": "−101 482 kr",
               "detail": {"lines": ["549 solgt. ..."], "price": {...}}}],   what a press on it opens, or null
     "about": None,                    what the numbers are, where the title does not say it
     "rest": "16 andre går i pluss.",  the names that are not listed
     "where": "I nettbutikken siden desember 2024.",
     "first": None,                    yes or no, when that is what was asked
     "asked": None, "ask": None,       what it answers, in the words it was asked in and in ours
     "said": "Bør dere slutte med dem? Ikke nå. ...",
     "why": ["549 Drill 18 V er solgt. ..."]}   what stands behind one line that opens

An answer that is one number, or a number over time, has no opening of this
kind: its figure is what it opens with.

Nothing here reads the warehouse. :class:`Behind` is given what reads more of the
answer's own numbers over the same dates.
"""

from __future__ import annotations

import logging
import re
from dataclasses import replace
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Callable

from havn.engine.rounding import places, rounded, size_of
from havn.engine.wizard.money import _CODES

logger = logging.getLogger("havn.wizard")

#: A space no line breaks at.
SAME = "\u00a0"
#: So many names are listed when the question gives no number.
LISTED = 5
#: A stretch that began longer ago than this is told by its month, and else by its day.
_MONTHS_SAID = 62
#: The number read for each name beside the answer's own, and the columns it is added up from.
UNITS = "opening_units"
#: What a table calls how many were sold, and what they were sold for.
UNIT_COLUMNS = ("quantity", "units", "qty", "units_sold", "quantity_sold", "antall", "antall_solgt")
SOLD_FOR = ("sales", "revenue", "line_amount", "sales_amount", "net_sales", "turnover", "salg", "omsetning")

_HOW_MUCH = re.compile(r"\b(hvor (?:mye|mange|stor|stort|høy|høyt)|how (?:much|many|large|big|high)|totalt?|til sammen|in total|altogether)\b", re.IGNORECASE)
_WHO = re.compile(r"\b(hvem|vem|hvilken|hvilket|hvilke|who|whom|which)\b", re.IGNORECASE)
_MOST = re.compile(r"\b(mest|minst|flest|færrest|best\w*|verst\w*|dårligst\w*|størst\w*|høyest\w*|lavest\w*|topp|most|least|fewest|worst|largest"
                   r"|biggest|highest|lowest|smallest|top)\b", re.IGNORECASE)
_ONE = re.compile(r"\b(hvilken|hvilket|which one|den (?:\w+ )?som|er det en)\b", re.IGNORECASE)
_STOP = re.compile(r"\b(slutt\w*|kutt\w*|fjern\w*|drop+\w*|stopp?\w*|ta(?:r|tt)? (?:ut|bort)|discontinue|stop|cut|get rid)\b", re.IGNORECASE)
_COUNT = r"\b(?:hvilke|which|what|de|the|topp|top)\s+(\d{1,2}|[a-zæøå]+)\b"


def question(answer: dict) -> str:
    from havn.engine.wizard.copy import pick

    return str(answer.get("question") or answer.get("goal") or pick(answer.get("title"), "nb") or "")


def _order(answer: dict) -> tuple[str, bool]:
    """``(what the answer is in order by, whether from below)``, in small letters."""
    from havn.engine.ai.spec import QuerySpec

    first = next(iter(QuerySpec.from_dict(answer["spec"]).order_by), None)
    return (first.field.lower(), first.direction == "asc") if first else ("", False)


def how_many(answer: dict) -> int | None:
    """How many names the question asks for: "hvilke 3 varer", "de tre største", "topp 5"."""
    from havn.engine.dashboards.forms import asked_rows
    from havn.engine.wizard.figures import _NUMERALS

    said = question(answer)
    for word in re.findall(_COUNT, said, re.IGNORECASE):
        number = int(word) if word.isdigit() else next((n[word.lower()] for n in _NUMERALS.values() if word.lower() in n), None)
        if number and number <= 50:
            return number
    asked = asked_rows(answer)
    # A question of who does it the most, that does not say how many, is answered by some of them.
    return None if asked == 1 and _WHO.search(said) and not _ONE.search(said) else asked


def is_list(answer: dict, form: str) -> bool:
    """Whether the question is who or which, and not how much there is of all of them."""
    spec = answer.get("spec") or {}
    if not spec.get("dimensions") or answer.get("comparison"):
        return False
    if isinstance(answer.get("drop"), dict):
        return len(spec["dimensions"]) == 1
    if form not in ("bars", "pie", "table") or (answer.get("chart") or {}).get("bottom"):
        return False
    said, (by, lowest) = question(answer), _order(answer)
    if by in (*spec["dimensions"], spec.get("grain")):
        # In an order of its own, such as by age or by weekday, no name comes before another.
        return False
    if _WHO.search(said) or lowest or how_many(answer):
        return True
    return bool(_MOST.search(said)) and not _HOW_MUCH.search(said)


def asked_first(answer: dict, got: dict) -> dict:
    """``got``, the answer's rows, with the number the question is about right after the names in a list of who or which."""
    spec = answer.get("spec") or {}
    metrics, by = [str(m).lower() for m in spec.get("metrics") or []], _order(answer)[0] if spec.get("metrics") else ""
    names = [c.lower() for c in got["columns"]]
    if by not in metrics or by not in names or len(spec.get("dimensions") or []) != 1 or not is_list(answer, "table"):
        return got
    first, at = min((i for i, n in enumerate(names) if n in metrics), default=0), names.index(by)
    if at <= first:
        return got
    places = [i for i in range(len(names)) if i != at]
    places.insert(first, at)
    for key in ("columns", "column_types"):
        if key in got:
            got[key] = [got[key][i] for i in places]
    got["rows"] = [[r[i] for i in places] for r in got["rows"]]
    return got


#: "tusen kr" where the page has its amounts in thousands.
_SIZED: dict[str | None, dict[str, str]] = {"thousand": {"nb": "tusen", "en": "thousand"}, "million": {"nb": "mill.", "en": "million"}}


def amount(value: Any, unit: str | None, locale: str, how: str | None = None) -> str:
    """"−101 482 kr", with spaces that never break over two lines. Whole from ten kroner up, and from a hundred of anything else.
    ``how`` is what the page writes its amounts in (:mod:`havn.engine.rounding`): "2 685 tusen kr"."""
    from havn.engine.wizard.figures import say

    v = Decimal(str(value))
    if unit and unit.lower() in _CODES and (size := size_of(how, unit)) > 1:
        text = f"{rounded(v / size, places([v], unit, how)):,}"
        text = f"{text if locale == 'en' else text.replace(',', ' ').replace('.', ',')} {_SIZED[how][locale]} {unit}"
        return text.replace("-", "\u2212", 1).replace(" ", SAME)
    if abs(v) >= (10 if unit and unit.lower() in _CODES else 100):
        v = v.quantize(Decimal(1), rounding=ROUND_HALF_UP)
    # Nine and a half hours are 9,5 and not 9,50.
    return re.sub(r"(?<=[.,]\d)0(?!\d)", "", say(v, unit, locale) or "").replace("-", "\u2212", 1).replace(" ", SAME)


def when(head: dict, locale: str, today: date | None = None) -> str | None:
    """Which time the names are of: "siden desember 2024", "oktober 2026", "28. desember 2026"."""
    from havn.engine.wizard.copy import t
    from havn.engine.wizard.figures import day_of, say_period, say_span

    today = today or date.today()
    if head.get("period") and head.get("grain"):
        return say_period(head["period"], head["grain"], locale)
    if head.get("about"):
        return say_period(head["about"][1], head["about"][0], locale)
    span = head.get("held") or head.get("span")
    if span:
        first, end = day_of(span[0]), day_of(span[1])
        if first and end:
            if before := head.get("held_before"):
                # A growth is between two stretches of time, and is not one of them.
                return t("open.against", locale, when=say_span(first, end, locale), before=say_span(day_of(before[0]), day_of(before[1]), locale))
            # The books of a month are done a while after it.
            if (today.year - end.year) * 12 + today.month - end.month <= 1:
                return t("open.since", locale, when=say_period(first, "month" if (today - first).days > _MONTHS_SAID else "day", locale))
            return say_span(first, end, locale)
    day = day_of(head.get("as_of"))
    return t("open.as_of", locale, when=say_period(day, "day", locale)) if day else None


class Behind:
    """What is read beside the rows of an answer about losses, over the same dates and with the reader's own access.

    ``fetch`` reads a query, and ``read`` the answer with other metrics, given all the metrics, the names of the ones to
    read, a grain or None, and ``whole`` for all the dates there are. Both give ``{"columns", "rows"}``.
    """

    def __init__(self, answer: dict, metrics: dict, fetch: Callable[[str], dict], read: Callable[..., dict], today: date | None = None):
        self.answer, self.metrics, self.fetch, self.read, self.today = answer, metrics, fetch, read, today or date.today()

    def _units(self) -> str | None:
        """The column of the answer's model that says how many were sold."""
        saves = self.metrics.get(self.answer["drop"]["saves"])
        has = {c.lower(): c for c in self.fetch(f"SELECT * FROM {saves.model} LIMIT 0")["columns"]} if saves else {}
        return next((has[c] for c in UNIT_COLUMNS if c in has), None)

    def sold(self) -> dict[Any, Any]:
        """``{name in the data: how many were sold}``; empty where the model does not have it, or the reader may not see it."""
        try:
            column = self._units()
            if not column:
                return {}
            saves = self.metrics[self.answer["drop"]["saves"]]
            got = self.read({**self.metrics, UNITS: replace(saves, name=UNITS, measure=f'SUM("{column}")', unit="", label="")}, [UNITS], None)
            at = {c.lower(): i for i, c in enumerate(got["columns"])}
            return {r[at[str(self.answer["spec"]["dimensions"][0]).lower()]]: r[at[UNITS]] for r in got["rows"]}
        except Exception:  # noqa: BLE001 - the list stands without them
            logger.debug("How many were sold is not known for answer %s", self.answer.get("slug"), exc_info=True)
            return {}

    def prices(self, keys: list[Any], freight: bool) -> dict[Any, Any]:
        """:func:`pricing.prices` for the products ``keys``; empty where it cannot be told."""
        from havn.engine.wizard import pricing

        try:
            return pricing.prices(self.fetch, self.read, self.answer, self.metrics, keys, freight=freight, units=self._units(), today=self.today)
        except Exception:  # noqa: BLE001 - somebody who may not read the books gets the list without it
            logger.debug("What price would do is not known for answer %s", self.answer.get("slug"), exc_info=True)
            return {}


def opening(answer: dict, columns: list[str], rows: list[list], locale: str, *, form: str, unit: str | None, at: str | None,
            by: str | None = None, about: str | None = None, adds: bool = False, whole: Any = None, names: dict | None = None,
            count: int | None = None, behind: Behind | None = None, more: int = 0, amounts: str | None = None) -> dict | None:
    """The names the answer opens with, or None for one that opens with a number.

    ``rows`` are those of the period on the page, in the answer's order, ``by`` the metric that is asked for, and
    ``at`` what :func:`when` says. ``count`` is how many names somebody has chosen, before what the question says. ``more`` is how many names there are that may not be shown.
    ``amounts`` is what the page writes them in, such as ``"thousand"``.
    """
    from havn.engine.wizard import dropping
    from havn.engine.wizard.copy import t
    from havn.engine.wizard.plan import scope

    if not is_list(answer, form):
        return None
    place = scope(answer, locale)
    # "I nettbutikken siden desember 2024" reads on, and "Utenom varekostnad, juni til november 2026" does not without a comma.
    reads_on = str(at).startswith(("siden ", "since ", "per ", "as of "))
    where = (" " if reads_on else ", ").join(filter(None, [place, at]))
    out: dict[str, Any] = {"rows": [], "about": about, "rest": None, "where": f"{where[:1].upper()}{where[1:]}." if where else None,
                           "first": None, "said": None, "why": []}
    if isinstance(answer.get("drop"), dict):
        told = dropping.told(
            answer, columns, rows, names or {}, locale, count=count or how_many(answer), most=LISTED, unit=unit, behind=behind,
            stop=bool(_STOP.search(question(answer))))
        if not told:
            return None
        where = ", ".join(filter(None, [where, told.pop("counted", None)]))
        return {**out, **told, "about": None, "where": f"{where[:1].upper()}{where[1:]}." if where else None}
    lowered = [c.lower() for c in columns]
    dim = str(answer["spec"]["dimensions"][0]).lower()
    if dim not in lowered or not by or by.lower() not in lowered:
        return None
    label, value = lowered.index(dim), lowered.index(by.lower())
    held = [r for r in rows if isinstance(r[value], (int, float, Decimal)) and not isinstance(r[value], bool)]
    if len(answer["spec"]["dimensions"]) > 1:
        if not adds or more:
            return None
        # Whoever has several lines, one for each reason, is one name here.
        whole_of: dict[Any, Any] = {}
        for r in held:
            whole_of[r[label]] = whole_of.get(r[label], 0) + r[value]
        held, label, value = [[k, v] for k, v in whole_of.items()], 0, 1
    lowest = _order(answer)[1]
    # Whoever owes nothing is not among those who owe the most.
    listed = held if lowest else [r for r in held if r[value]] or held
    if not listed:
        return None
    listed = sorted(listed, key=lambda r: r[value], reverse=not lowest)
    asked, count = count or how_many(answer), count or how_many(answer) or LISTED
    if not asked and len(listed) == LISTED + 1:
        count += 1
    shown, left = listed[:count], listed[count:]
    missing = t("open.nameless", locale)

    def row(r: list) -> dict:
        name = (names or {}).get(r[label], r[label])
        return {"label": missing if name is None else str(name), "value": float(r[value]), "text": amount(r[value], unit, locale, amounts), "detail": None}

    out["rows"] = [row(r) for r in shown]
    others = len(left) + more
    if adds and others:
        # What is taken from the whole counts the names that may not be shown as well.
        total = Decimal(str(whole)) if whole is not None else sum((Decimal(str(r[value])) for r in held), Decimal(0))
        rest = total - sum((Decimal(str(r[value])) for r in shown), Decimal(0))
        out["rest"] = t("open.rest_sum", locale, count=others, rest=amount(rest, unit, locale, amounts), total=amount(total, unit, locale, amounts))
    elif adds and len(shown) > 1:
        total = sum((Decimal(str(r[value])) for r in shown), Decimal(0))
        out["rest"] = t("open.sum", locale, total=amount(total, unit, locale, amounts))
    elif others:
        out["rest"] = t("open.rest", locale, count=others)
    return out


def asked_metric(answer: dict) -> str:
    """The metric the names are in order by, else the first one."""
    metrics = [str(m) for m in answer["spec"]["metrics"]]
    return next((m for m in metrics if m.lower() == _order(answer)[0]), metrics[0])


def text(found: dict | None) -> list[str]:
    """The opening line by line, for a file or a message."""
    if not found:
        return []
    return [x for x in (found["first"], found["about"], *(". ".join(filter(None, [f"{r['label']}: {r['text']}", ((r.get("detail") or {}).get("price") or {}).get("said")])) for r in found["rows"]),
                        " ".join(filter(None, [found["rest"], found["where"]])), found["said"]) if x]
