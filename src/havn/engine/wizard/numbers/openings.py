"""What an answer opens with: decided here once, by what was asked, for every place that shows it.

A question about who or which is answered by names with a number each, so the
names stand first and no total stands over them. :func:`opening` gives them with
the words around them::

    {"rows": [{"label": "Oslo", "value": 101482, "text": "101 482 kr"}],
     "about": None,                    what the numbers are, where the title does not say it
     "rest": "16 andre: 20 000 kr. I alt: 121 482 kr.",
     "where": "I nettbutikken siden desember 2024."}

An answer that is one number, or a number over time, has no opening of this
kind: its figure is what it opens with. Nothing here reads the warehouse.
"""

from __future__ import annotations

import re
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from havn.engine.ai.spec import QuerySpec, spec_of
from havn.engine.rounding import places, rounded, size_of
from havn.engine.wizard.copy import pick
from havn.engine.wizard.numbers import money
from havn.engine.wizard.numbers.figures import day_of, say, say_period, say_span
from havn.engine.wizard.numbers.money import CURRENCY_CODES
from havn.engine.wizard.plans.plan import column_labels, scope

#: A space no line breaks at.
SAME = "\u00a0"
#: So many names are listed when the question gives no number.
LISTED = 5
#: A stretch that began longer ago than this is told by its month, and else by its day.
_MONTHS_SAID = 62

def _order(answer: dict) -> tuple[str, bool]:
    """``(what the answer is in order by, whether from below)``, in small letters."""
    first = next(iter(QuerySpec.from_dict(answer["spec"]).order_by), None)
    return (first.field.lower(), first.direction == "asc") if first else ("", False)


def which_period(answer: dict, numbers: list[Any], whole: int) -> int | None:
    """Where in ``numbers``, newest first, the period is that "Which month had the most?" asks for, or None.

    ``whole`` is the place of the newest that is over. One that is not over can be the most already, never the least.
    """
    spec, (by, from_below) = spec_of(answer), _order(answer)
    if answer.get("opens") != "names" or not spec.grain or spec.dimensions:
        return None
    if answer.get("period") or answer.get("comparison"):
        return None
    held = [i for i, n in enumerate(numbers) if n is not None and (not from_below or i >= whole)]
    if by != spec.metrics[0].lower() or not held:
        return None
    return (min if from_below else max)(held, key=lambda i: numbers[i])


def how_many(answer: dict) -> int | None:
    """How many names the question asks for."""
    from havn.engine.dashboards.forms import asked_rows

    return asked_rows(answer)


def is_list(answer: dict, form: str) -> bool:
    """Whether the question is who or which, and not how much there is of all of them.

    The plan says so in ``answer.opens``. An answer from before that is one when it is of a number of names.
    """
    spec = spec_of(answer)
    if not spec.dimensions or answer.get("comparison"):
        return False
    if form not in ("bars", "pie", "table") or (answer.get("chart") or {}).get("bottom"):
        return False
    if _order(answer)[0] in (*spec.dimensions, spec.grain):
        # In an order of its own, such as by age or by weekday, no name comes before another.
        return False
    return answer["opens"] == "names" if answer.get("opens") else how_many(answer) is not None


def asked_first(answer: dict, got: dict) -> dict:
    """``got``, the answer's rows, with the number the question is about right after the names in a list of who or which."""
    spec = spec_of(answer)
    metrics, by = [str(m).lower() for m in spec.metrics], _order(answer)[0] if spec.metrics else ""
    names = [c.lower() for c in got["columns"]]
    if by not in metrics or by not in names or len(spec.dimensions) != 1 or not is_list(answer, "table"):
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
    """"−101 482 kr", with spaces that never break over two lines. Whole from ten kroner up, and from a thousand of anything else, as the page writes them.
    ``how`` is what the page writes its amounts in (:mod:`havn.engine.rounding`): "2 685 tusen kr"."""
    v = Decimal(str(value))
    if unit and unit.lower() in CURRENCY_CODES and (size := size_of(how, unit)) > 1:
        text = f"{rounded(v / size, places([v], unit, how)):,}"
        text = f"{text if locale == 'en' else text.replace(',', ' ').replace('.', ',')} {_SIZED[how][locale]} {unit}"
        return text.replace("-", "\u2212", 1).replace(" ", SAME)
    if abs(v) >= (10 if unit and unit.lower() in CURRENCY_CODES else 1000):
        v = v.quantize(Decimal(1), rounding=ROUND_HALF_UP)
    # Nine and a half hours are 9,5 and not 9,50.
    return re.sub(r"(?<=[.,]\d)0(?!\d)", "", say(v, unit, locale) or "").replace("-", "\u2212", 1).replace(" ", SAME)


def when(head: dict, locale: str, today: date | None = None) -> str | None:
    """Which time the names are of: "siden desember 2024", "oktober 2026", "28. desember 2026"."""
    from havn.engine.wizard.copy import t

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
            # The books of a month are done a while after it. A time somebody chose is said as it was chosen.
            if end >= today if head.get("chosen") else (today.year - end.year) * 12 + today.month - end.month <= 1:
                return t("open.since", locale, when=say_period(first, "month" if (today - first).days > _MONTHS_SAID else "day", locale))
            return say_span(first, end, locale)
    day = day_of(head.get("as_of"))
    return t("open.as_of", locale, when=say_period(day, "day", locale)) if day else None


def _measure(answer: dict, by: str | None, title: str | None, unit: str | None, locale: str) -> str | None:
    """What the numbers beside the names are, where the title does not say it: "12" alone may be anything."""
    from havn.engine.dashboards.naming import unsaid

    said = by and unsaid(by, answer, title or pick(answer.get("title"), locale), locale)
    return money.named(said, unit) if said else None


def _counted(answer: dict, by: str, unit: str | None, locale: str) -> str | None:
    """What a number without a unit counts, to stand after it: "27 stopp"."""
    from havn.engine.dashboards.naming import counted_word, mid

    label = None if (unit or "").strip() else column_labels(answer, locale).get(by.lower())
    word = counted_word(label) if label else None
    return mid(word) if word else None


def opening(answer: dict, columns: list[str], rows: list[list], locale: str, *, form: str, unit: str | None, at: str | None,
            by: str | None = None, about: str | None = None, adds: bool = False, whole: Any = None, names: dict | None = None,
            count: int | None = None, more: int = 0, amounts: str | None = None, title: str | None = None) -> dict | None:
    """The names the answer opens with, or None for one that opens with a number.

    ``rows`` are those of the period on the page, in the answer's order, ``by`` the metric that is asked for, and
    ``at`` what :func:`when` says. ``count`` is how many names somebody has chosen, before what the question says. ``more`` is how many names there are that may not be shown.
    ``amounts`` is what the page writes them in, such as ``"thousand"``, and ``title`` what stands over them there.
    ``total`` is what all of them come to, for a page that shows other names than ``rows``.
    """
    from havn.engine.dashboards.naming import said_in
    from havn.engine.wizard.copy import pick, t

    if not is_list(answer, form):
        return None
    place = scope(answer, locale)
    over = title if title is not None else pick(answer.get("title"), locale)
    # "Heiser i borettslag og sameier" has said "hos borettslag og sameier".
    if place and said_in(over, re.sub(r"^(i|hos|for|på|in|at|on)\s+", "", place, flags=re.IGNORECASE)):
        place = None
    # "I nettbutikken siden desember 2024" reads on, and "Utenom varekostnad, juni til november 2026" does not without a comma.
    reads_on = str(at).startswith(("siden ", "since ", "per ", "as of "))
    where = (" " if reads_on else ", ").join(filter(None, [place, at]))
    out: dict[str, Any] = {"rows": [], "about": money.named(about, unit) if about else _measure(answer, by, title, unit, locale), "rest": None, "total": None, "where": f"{where[:1].upper()}{where[1:]}." if where else None}
    lowered = [c.lower() for c in columns]
    dim = str(spec_of(answer).dimensions[0]).lower()
    if dim not in lowered or not by or by.lower() not in lowered:
        return None
    label, value = lowered.index(dim), lowered.index(by.lower())
    word = _counted(answer, by, unit, locale)
    if word and str(out["about"] or "").lower() in (word.lower(), column_labels(answer, locale).get(by.lower(), "").lower()):
        # One word stands after every number, and several stand over them once.
        out["about"] = None if " " not in word else out["about"]
    held = [r for r in rows if isinstance(r[value], (int, float, Decimal)) and not isinstance(r[value], bool)]
    if len(spec_of(answer).dimensions) > 1:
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

    def short(v: Any) -> str:
        # "2 stopp", and not "574 719 ordrebeløp i alt": several words stand over the numbers.
        return " ".join(filter(None, [amount(v, unit, locale, amounts), None if " " in (word or "") else word]))

    def row(r: list) -> dict:
        name = (names or {}).get(r[label], r[label])
        return {"label": missing if name is None else str(name), "value": float(r[value]), "text": short(r[value])}

    out["rows"] = [row(r) for r in shown]
    others = len(left) + more
    if adds and others:
        # What is taken from the whole counts the names that may not be shown as well.
        total = Decimal(str(whole)) if whole is not None else sum((Decimal(str(r[value])) for r in held), Decimal(0))
        rest = total - sum((Decimal(str(r[value])) for r in shown), Decimal(0))
        out["total"] = t("open.sum_all", locale, count=len(held) + more, total=short(total))
        out["rest"] = t("open.rest_sum", locale, count=others, rest=amount(rest, unit, locale, amounts),
                        total=short(total))
    elif adds and len(shown) > 1:
        total = sum((Decimal(str(r[value])) for r in shown), Decimal(0))
        out["rest"] = out["total"] = t("open.sum", locale, total=short(total))
    elif others:
        out["rest"] = t("open.rest", locale, count=others)
    return out


def asked_metric(answer: dict) -> str:
    """The metric the names are in order by, else the first one."""
    metrics = [str(m) for m in spec_of(answer).metrics]
    return next((m for m in metrics if m.lower() == _order(answer)[0]), metrics[0])


def text(found: dict | None) -> list[str]:
    """The opening line by line, for a file or a message."""
    if not found:
        return []
    return [x for x in (found["about"], *(f"{r['label']}: {r['text']}" for r in found["rows"]), " ".join(filter(None, [found["rest"], found["where"]]))) if x]
