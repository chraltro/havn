"""What the numbers and names of an answer are called where they are shown: over a figure, in a key, along an axis."""

from __future__ import annotations

import datetime as _dt
import re
from decimal import Decimal
from typing import Any

from sqlglot import exp

from havn.engine.ai.spec import spec_of
from havn.engine.dashboards.forms import adds_up
from havn.engine.wizard.copy import pick, t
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
_NONE = {"nb": "tom", "en": "empty"}

#: A name that says itself that the number is the highest, the lowest or an average.
_EXTREME = re.compile(r"eldst|nyest|høyest|lavest|størst|minst|lengst|\bmaks|oldest|newest|latest|highest|lowest|largest|smallest|longest|\bmax|\bmin|snitt|average|\bavg|\bmean|\bper\b", re.IGNORECASE)
#: Words of a number that counts something else than money. They have no unit to write after it.
_COUNTED = re.compile(r"\b(antall|number of|count|dager|days|måneder|months)\b", re.IGNORECASE)


#: How the description of a metric begins when it adds up what a model below has counted.
_SAYS_IT_COUNTS = re.compile(r"\s*(?:the\s+)?(?:antall(?:et)?|hvor mange|number of|count of|how many)\b", re.IGNORECASE)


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
    if metric is not None and _SAYS_IT_COUNTS.match(metric.description or ""):
        return True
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
    """What is counted, to stand after the number: "stopp" for "Antall stopp". An amount of money counts nothing."""
    word = _NUMBER_OF.sub("", name.strip())
    if not word or _NO_THING.fullmatch(word) or word == name.strip() and money.amount_column(word, None):
        return None
    return word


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
        twice = name.casefold() == str(counts).strip().casefold()
        return None if twice or said_in(title, name) else mid(on_average(name, locale))
    if money.amount_column(name, None):
        # A title that names several numbers does not say which one this is.
        return None if len(named) == 1 and said_in(title, name) else mid(name)
    word = counted_word(name)
    return mid(word) if word else None


def metric_label(name: str, answer: dict, locale: str) -> str:
    return column_labels(answer, locale).get(name.lower()) or name.replace("_", " ").capitalize()


def label(drawn: dict | None, answer: dict, locale: str) -> dict | None:
    """``drawn`` with the answer's own word on every series that is a number of its own."""
    if drawn and not drawn.get("split"):
        for s in [*drawn["series"], *drawn.get("gaps", [])]:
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


#: "The 10 largest of 46", as the simple view says it (``chart.*`` in ``frontend/src/simple/strings.ts``).
_SOME = {
    "nb": {"desc": ("den største", "de {n} største"), "asc": ("den laveste", "de {n} laveste"),
           "least": ("den minste", "de {n} minste"),
           "own": ("den første", "de {n} første"),
           "last": ("den siste", "de {n} siste"), "and": "{first} og {last}", "of": "{which} av {total}.",
           "picked": "{n} av {total} vises.", "rest": "Resten er lagt sammen som Andre."},
    "en": {"desc": ("the largest", "the {n} largest"), "asc": ("the lowest", "the {n} lowest"),
           "least": ("the smallest", "the {n} smallest"),
           "own": ("the first", "the first {n}"),
           "last": ("the last", "the last {n}"), "and": "{first} and {last}", "of": "{which} of {total}.",
           "picked": "{n} of {total} are shown.", "rest": "The rest are added together as Other."},
}
_OTHER_END = {"desc": "least", "asc": "desc", "own": "last"}


def _top(words: dict, order: str | None, shown: int, total: int, ends: list | None = None) -> str:
    """"The 10 largest of 46.", or the first and the last of them where a list has both ends."""
    order = order or "desc"

    def some(way: str, n: int) -> str:
        return words[way][n != 1].format(n=n)

    which = some(order, shown)
    if ends and order != "last":
        which = words["and"].format(first=some("least" if order == "asc" else order, ends[0]), last=some(_OTHER_END[order], ends[1]))
    said = words["of"].format(which=which, total=total)
    return said[0].upper() + said[1:]


def _counts(got: dict) -> dict:
    """How many names there are and how many of them ``got`` has, as a chart says it."""
    if got.get("picture") or got["form"] != "bars":
        return got.get("picture") or {}
    return {"names": got.get("bar_count"), "shown": len(got.get("bars") or []),
            "order": got.get("bar_order"), "ends": got.get("bar_ends")}


def _has_rest(drawn: dict) -> bool:
    return bool(drawn.get("rest") or any(s.get("rest") for s in drawn.get("series") or []))


def not_as_asked(got: dict, locale: str) -> str | None:
    """Why the chart is another than the one somebody chose, where some of its numbers are below zero or none of its
    names is a place."""
    drawn = got.get("picture") or {}
    if drawn.get("not_as") == "map":
        return t("form.nowhere", locale)
    asked = drawn.get("not_as") or (got["form"] if got["form"] != drawn.get("form") else None)
    numbers = (v for row in drawn.get("rows") or [] for v in row[1:])
    if not asked or not any(isinstance(v, (int, float, Decimal)) and v < 0 for v in numbers):
        return None
    return t("form.above_zero", locale, form=t(f"form.{asked}", locale))


def left_out(got: dict, locale: str) -> str | None:
    """Which of the names a chart has, where it does not have them all, and why it is another chart than the one asked for."""
    words, table = _SOME.get(locale, _SOME["en"]), got.get("table") or {}
    if got["form"] == "table":
        shown, total = len(table.get("rows") or []), table.get("row_count") or 0
        return words["picked"].format(n=shown, total=total) if shown < total else None
    drawn, said = _counts(got), [why] if (why := not_as_asked(got, locale)) else []
    said += [t("form.gaps", locale, name=g["label"]) for g in drawn.get("gaps", [])]
    names, shown, along, places = (drawn.get(k) or 0 for k in ("names", "shown", "along", "along_shown"))
    if names > shown > 0:
        ends = None if drawn.get("split") else drawn.get("ends")
        said.append(_top(words, drawn.get("split_order") or drawn.get("order"), shown, names, ends))
        said += [words["rest"]] if _has_rest(drawn) else []
    if along > places > 0:
        said.append(words["picked"].format(n=places, total=along) if drawn.get("picked")
                    else _top(words, drawn.get("order"), places, along, drawn.get("ends")))
    return " ".join(said) or None


def column_names(drawn: dict, locale: str) -> list[str]:
    """The columns of ``drawn`` as a table, for the editor and published pages."""
    return [drawn["x"], *(word_for(s["name"], s["rest"], locale) for s in drawn["series"])]


def named_rows(drawn: dict, locale: str) -> list[list]:
    """The rows of ``drawn`` with the names as text. One that is missing stays so: the chart has a word for it, and a press
    on it asks for the rows without a name."""
    if drawn["grain"]:
        return drawn["rows"]
    rows = [[None if row[0] is None else str(row[0]), *row[1:]] for row in drawn["rows"]]
    if rows and drawn.get("rest"):
        rows[-1][0] = rest_word(locale)
    return rows
