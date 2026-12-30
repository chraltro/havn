"""What the numbers and names of an answer are called where they are shown: over a figure, in a key, along an axis."""

from __future__ import annotations

import datetime as _dt
import re
from typing import Any

from sqlglot import exp

from havn.engine.ai.spec import spec_of
from havn.engine.dashboards.forms import adds_up
from havn.engine.wizard.copy import pick
from havn.engine.wizard.numbers import money
from havn.engine.wizard.numbers.money import CONDITION
from havn.engine.wizard.numbers.periods import MONTHS_IN, add_months
from havn.engine.wizard.plans import parts
from havn.engine.wizard.plans.plan import PERCENT, column_labels, unit

_PER_TIME = re.compile(r"\bper (dag|uke|måned|kvartal|år|day|week|month|quarter|year)\b|\b(daily|weekly|monthly|quarterly|yearly)\b|ved (måneds|kvartals|års)slutt|(month|quarter|year)[- ]end", re.IGNORECASE)
_LAST = re.compile(r"\b(arg_max|max_by|last|last_value)\s*\(", re.IGNORECASE)
#: What a name says before the thing that is counted: "Antall stopp" after a number is "stopp".
_NUMBER_OF = re.compile(r"^(antall|number of|no\. of|count of)\s+", re.IGNORECASE)
#: Names that say no more than the number does.
_NO_THING = re.compile(r"(antall|tall|verdi|sum|total|totalt|count|number|value)", re.IGNORECASE)
_AVERAGE = re.compile(r"(?:snitt|gjennomsnitt(?:lige?)?|average|avg|mean)\s+(?:av |of )?(?=\S)", re.IGNORECASE)
_REST = {"nb": "Andre", "en": "Other"}
_NONE = {"nb": "Ikke oppgitt", "en": "Not given"}

#: A name that says itself that the number is the highest, the lowest or an average.
_EXTREME = re.compile(r"eldst|nyest|høyest|lavest|størst|minst|lengst|\bmaks|oldest|newest|latest|highest|lowest|largest|smallest|longest|\bmax|\bmin|snitt|average|\bavg|\bmean|\bper\b", re.IGNORECASE)
#: Words of a number that counts something else than money. They have no unit to write after it.
_COUNTED = re.compile(r"\b(antall|number of|count|dager|days|måneder|months)\b", re.IGNORECASE)


def units_of(answer: dict, metrics: dict, locale: str) -> dict[str, str | None]:
    """What each of the answer's metrics counts: a unit, a blank for a plain count, None where nothing says it."""
    named = spec_of(answer).metrics
    given, labels, out = answer.get("units") or {}, column_labels(answer, locale), {}
    for i, name in enumerate(named):
        own = str(pick(given.get(name), locale) or "").strip() if isinstance(given, dict) else ""
        if not own and i == 0:
            own = unit(answer, locale) or ""
        if not own and PERCENT.search(f"{name} {labels.get(name.lower(), '')}"):
            own = "%"
        if not own and (_is_count(metrics.get(name)) or _COUNTED.search(CONDITION.sub(" ", labels.get(name.lower(), "")))):
            own = " "
        out[name] = own or None
    return out


def _is_count(metric: Any) -> bool:
    tree = parts.expression(metric.measure) if metric is not None else None
    found = parts.aggregates(tree) if tree is not None else []
    return bool(found) and all(isinstance(a, exp.Count) for a in found) and not parts.is_ratio(tree)


def nature(metric: Any, answer: dict, locale: str) -> str | None:
    """``"max"``, ``"min"`` or ``"avg"`` for a number that is the highest, the lowest or the average of its rows and not
    all of them together, where its own name does not say so."""
    if metric is None or _EXTREME.search(metric_label(metric.name, answer, locale)):
        return None
    tree = parts.expression(metric.measure)
    found = parts.aggregates(tree) if tree is not None else []
    for kind, word in ((exp.Max, "max"), (exp.Min, "min"), (exp.Avg, "avg")):
        if found and all(isinstance(a, kind) for a in found):
            return word
    return None


def over_all(title: str, answer: dict, metrics: dict, name: str) -> str | None:
    """What one number for several months is of them, where ``title`` says "per month": their ``sum``, all of them
    taken as ``one``, such as a margin, or how things stood after the ``last``."""
    if not _PER_TIME.search(title) or name not in metrics:
        return None
    return "last" if _LAST.search(metrics[name].measure) else "sum" if adds_up(answer, metrics, name) else "one"


def stands_at(answer: dict, metric: Any, day: Any, grain: str | None) -> _dt.date | None:
    """The day after ``grain`` from ``day``, for a number that is how things stood at the end of it, such as money in the bank."""
    if metric is None or grain not in MONTHS_IN or not day or not (answer.get("balance") or _LAST.search(metric.measure)):
        return None
    return add_months(_dt.date.fromisoformat(str(day)[:10]), MONTHS_IN[grain])


def group_label(name: str, answer: dict, metrics: dict, locale: str) -> str:
    """What a number is called where it stands for a whole group: one that is no sum says so."""
    from havn.engine.wizard.copy import t

    label, kind = metric_label(name, answer, locale), nature(metrics.get(name), answer, locale)
    return t(f"figure.{kind}", locale, label=label) if kind else label


def said_in(title: Any, name: str) -> bool:
    """Whether a title has the name in it: "Tap" is not said by "taper penger", and "omsetning" is by "omsetningen"."""
    return bool(name) and re.search(rf"(?<!\w){re.escape(name)}(en|et|er|n|a|s|r)?(?!\w)", str(title or ""), re.IGNORECASE) is not None


def unsaid(name: str, answer: dict, title: Any, locale: str) -> str | None:
    """What the answer calls a number, where the title over it does not say it."""
    label = column_labels(answer, locale).get(str(name).lower())
    return None if not label or said_in(title, re.sub(r"\s*\([^)]*\)$", "", label)) else label


def counted_word(name: str) -> str | None:
    """What is counted, to stand after the number: "stopp" for "Antall stopp"."""
    word = _NUMBER_OF.sub("", name.strip())
    return None if not word or _NO_THING.fullmatch(word) else word


def mid(name: str) -> str:
    """``name`` as it is written inside a sentence. Capitals that belong to it, as in EBITDA, stay."""
    return name if name[1:2].isupper() else name[:1].lower() + name[1:]


def on_average(name: str, locale: str) -> str:
    """"Snitt ventetid" as it is said after a number: "1,23 timer ventetid i snitt"."""
    found = _AVERAGE.match(name)
    if not found:
        return name
    rest = name[found.end():]
    return f"{rest[0].upper()}{rest[1:]} {'on average' if locale == 'en' else 'i snitt'}"


def called(answer: dict, locale: str, metrics: dict | None = None, *, counts: str | None = None, title: str | None = None) -> str | None:
    """What the first metric's number is, for the words after it, so that no number stands alone.

    ``counts`` is the unit after it. A number without one has what it counts there, "1 420 driftsstanser".
    One with a unit has its name, "4,2 timer snitt ventetid", unless the title says it. The highest,
    the lowest or the average of its rows says so. ``title`` is what stands over it, where that is not the answer's own.
    """
    named = spec_of(answer).metrics
    if not named:
        return None
    counts = counts or unit(answer, locale)
    if metrics and nature(metrics.get(named[0]), answer, locale):
        return mid(money.named(group_label(named[0], answer, metrics, locale), counts))
    title = str(title or pick(answer.get("title"), locale) or "")
    label = column_labels(answer, locale).get(named[0].lower()) or (metric_label(named[0], answer, locale) if len(named) > 1 else None)
    if not label:
        return None
    name = money.named(label, counts)
    if (counts or "").strip():
        return None if said_in(title, name) else mid(on_average(name, locale))
    word = counted_word(name)
    return mid(word) if word else None


def metric_label(name: str, answer: dict, locale: str) -> str:
    return column_labels(answer, locale).get(name.lower()) or name.replace("_", " ").capitalize()


def label(drawn: dict | None, answer: dict, locale: str) -> dict | None:
    """``drawn`` with the answer's own word on every series that is a number of its own."""
    if drawn and not drawn.get("split"):
        for s in drawn["series"]:
            s["label"] = metric_label(s["metric"], answer, locale)
    if drawn and drawn.get("sorted_by"):
        drawn["sorted_label"] = column_labels(answer, locale).get(drawn["sorted_by"], drawn["sorted_by"])
    return drawn


def word_for(value: Any, rest: bool, locale: str) -> str:
    if value is None:
        return (_REST if rest else _NONE).get(locale, "Other")
    return str(value)


def rest_word(locale: str) -> str:
    return word_for(None, True, locale)


def column_names(drawn: dict, locale: str) -> list[str]:
    """The columns of ``drawn`` as a table, for the editor and published pages."""
    return [drawn["x"], *(word_for(s["name"], s["rest"], locale) for s in drawn["series"])]


def named_rows(drawn: dict, locale: str) -> list[list]:
    if drawn["grain"]:
        return drawn["rows"]
    last = len(drawn["rows"]) - 1
    return [[word_for(row[0], bool(drawn.get("rest")) and i == last, locale), *row[1:]] for i, row in enumerate(drawn["rows"])]
