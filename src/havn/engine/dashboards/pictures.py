"""What a chart of an answer is drawn from: rows along an axis, and one or more series.

The simple view's answer page, its tiles, its front page and its reports all
draw this one shape, so that they show the same numbers::

    {"form", "x", "grain", "rows": [[along, number, ...], ...],
     "series": [{"name", "metric", "unit", "panel", "mark", "rest"}],
     "names", "shown", "ends", "order"}

Numbers in different units, or so far apart that one would lie flat, go in
panels of their own under each other. Two scales in one chart are easy to
misread, so that is only done when someone has asked for one chart: a series
with ``"axis": "right"`` is then read against a scale of its own. Where a split
has more names than colours, the first ones are shown and the rest is the
whole minus them, so that the pieces always add up to the figure above. That
takes a number that can be added up; for a share or an average the rest is
left out, and ``names`` against ``shown`` says so. How many are shown and what
becomes of the rest can both be chosen, and a chosen number is never cut.

``left`` holds what the rest is made of, ``{"names", "rows", "more"}`` with a
row per place along the axis, for the pages whose reader may open it.

Everything is read through :class:`.tiles.Reader`, so masks and row policies hold.
"""

from __future__ import annotations

import datetime as _dt
import re
from decimal import Decimal
from typing import Any

from havn.engine.dashboards import numbered
from havn.engine.dashboards.forms import SPLITS, adds_up, asked_rows, axes_of, cut, ends, metrics_of, names_of

#: Colours that are told apart at once. More names than this are only shown where someone asked for them.
COLOURS = 8
#: Names a split shows at once: as many as there are colours, else the first ``MOST`` and the rest together.
MOST = 6
#: Names along the axis of a chart that also splits them, when the question named no number.
ALONG = 12
#: A part of a stack that is less than this share of all of it is a thread nobody can follow.
THREAD = 0.05
#: Bars on an answer's own page, when the question named no number.
BARS = 10
#: Names in the rest that are listed when someone opens it, and the most numbers they may come to.
LEFT, LEFT_CELLS = 200, 4000
PANELS = 3
#: In one panel the smaller number has to be visible beside the larger.
FAR_APART = 50
#: Rows read to split an answer; more than this is no chart.
READ = 100_000

#: A name that says itself that the number is the highest, the lowest or an average.
_EXTREME = re.compile(r"eldst|nyest|høyest|lavest|størst|minst|lengst|\bmaks|oldest|newest|latest|highest|lowest|largest|smallest|longest|\bmax|\bmin|snitt|average|\bavg|\bmean|\bper\b", re.IGNORECASE)
#: Words of a number that counts something else than money. They have no unit to write after it.
_COUNTED = re.compile(r"\b(antall|number of|count|dager|days|måneder|months)\b", re.IGNORECASE)


def units_of(answer: dict, metrics: dict, locale: str) -> dict[str, str | None]:
    """What each of the answer's metrics counts: a unit, a blank for a plain count, None where nothing says it."""
    from havn.engine.wizard.copy import pick
    from havn.engine.wizard.plan import PERCENT, column_labels, unit

    from havn.engine.wizard.money import CONDITION

    named = [str(m) for m in (answer.get("spec") or {}).get("metrics") or []]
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
    from sqlglot import exp

    from havn.engine.wizard import parts

    tree = parts.expression(metric.measure) if metric is not None else None
    found = parts.aggregates(tree) if tree is not None else []
    return bool(found) and all(isinstance(a, exp.Count) for a in found) and not parts.is_ratio(tree)


def _size(values: list) -> float:
    return max((abs(float(v)) for v in values if v is not None), default=0.0)


def panels(names: list[str], values: dict[str, list], units: dict[str, str | None]) -> dict[str, int]:
    """Which panel each metric is drawn in; one that there is no room for is not in it."""
    out: dict[str, int] = {}
    held: list[tuple[str | None, float, float]] = []
    for name in names:
        size, own = _size(values[name]), units.get(name)
        for i, (their, low, high) in enumerate(held):
            low, high = (min(low, size), max(high, size)) if size else (low, high)
            if their == own and (low == 0 or high / low <= FAR_APART):
                held[i], out[name] = (their, low, high), i
                break
        else:
            if len(held) < PANELS:
                out[name] = len(held)
                held.append((own, size, size))
    return out


def order_of(reader, dim: str) -> tuple[str, str]:
    """``(order, metric)``: whether the names of ``dim`` stand by a number, lowest (``asc``) or highest first
    (``desc``), or in an order of their own, such as age bands (``own``)."""
    if sorted_by(reader, dim):
        return "own", reader.metric
    terms = reader.ordering({dim, *reader.spec.get("metrics", [])})
    if not terms:
        return "desc", reader.metric
    if terms[0].field == dim:
        return "own", reader.metric
    return ("asc" if terms[0].direction == "asc" else "desc"), terms[0].field


def sorted_by(reader, dim: str) -> str | None:
    """Another column the names of ``dim`` are to stand by: customers "sorted by city"."""
    dims = [d for d in reader.spec.get("dimensions") or [] if d != dim]
    first = next(iter(reader.ordering({dim, *dims, *reader.spec.get("metrics", [])})), None)
    return first.field if first is not None and first.field in dims else None


def figure_of(answer: dict, metrics: dict, total: int | None, drawn: dict | None = None,
              rows: int | None = None) -> dict | None:
    """What the one number above a list is of, so that it is never read as something it is not.

    ``{"kind": "all", "count", "adds"}`` for the whole list, added up (``adds``) or worked out as one, such as a margin.
    ``{"kind": "listed", "count", "value", "of"}`` when the question named how many it wants: ``value`` is those
    together, ``of`` how many there are.
    ``{"kind": "none"}`` when the names have no number together, such as the highest price of each.
    ``total`` is how many names there are, None when nobody counted, ``drawn`` the bars of the ones shown, and ``rows``
    how many of them someone chose here.
    """
    from sqlglot import exp

    from havn.engine.wizard import parts

    name = str((answer.get("spec") or {}).get("metrics", [""])[0])
    if total is not None and total < 2:
        return None
    adds = adds_up(answer, metrics, name)
    metric = metrics.get(name)
    tree = parts.expression(metric.measure) if metric is not None and not adds else None
    found = parts.aggregates(tree) if tree is not None else []
    if found and all(isinstance(a, (exp.Max, exp.Min, exp.ArgMax, exp.ArgMin, exp.AnyValue, exp.First, exp.Last)) for a in found):
        return {"kind": "none"}
    at = next((i for i, s in enumerate(drawn["series"], 1) if s["metric"] == name), None) if drawn else None
    if adds and at and drawn["form"] == "bars" and not drawn.get("rest") and (rows or asked_rows(answer)) and drawn["shown"] < drawn["names"]:
        shown = [row[at] for row in drawn["rows"] if row[at] is not None]
        if shown:
            return {"kind": "listed", "count": len(shown), "value": sum(shown[1:], shown[0]), "of": drawn["names"],
                    "order": drawn.get("order") or "desc", "ends": drawn.get("ends")}
    return {"kind": "all", "count": total, "adds": adds}


def asks_which(answer: dict) -> bool:
    """Whether the question is which of the names it is ("the best seller", "who bought the least").

    The answer is then a name: the first in the answer's order, and what stands
    large. All of them together is another number, and is said after it.
    """
    from havn.engine.ai.spec import QuerySpec

    spec = QuerySpec.from_dict(answer["spec"])
    first = next(iter(spec.order_by), None)
    if len(spec.dimensions) != 1 or first is None or first.field != spec.metrics[0]:
        return False
    return asked_rows(answer) == 1 or first.direction == "asc"


def nature(metric: Any, answer: dict, locale: str) -> str | None:
    """``"max"``, ``"min"`` or ``"avg"`` for a number that is the highest, the lowest or the average of its rows and not
    all of them together, where its own name does not say so."""
    from sqlglot import exp

    from havn.engine.wizard import parts

    if metric is None or _EXTREME.search(metric_label(metric.name, answer, locale)):
        return None
    tree = parts.expression(metric.measure)
    found = parts.aggregates(tree) if tree is not None else []
    for kind, word in ((exp.Max, "max"), (exp.Min, "min"), (exp.Avg, "avg")):
        if found and all(isinstance(a, kind) for a in found):
            return word
    return None


_PER_TIME = re.compile(r"\bper (dag|uke|måned|kvartal|år|day|week|month|quarter|year)\b|\b(daily|weekly|monthly|quarterly|yearly)\b|ved (måneds|kvartals|års)slutt|(month|quarter|year)[- ]end", re.IGNORECASE)
_LAST = re.compile(r"\b(arg_max|max_by|last|last_value)\s*\(", re.IGNORECASE)


def over_all(title: str, answer: dict, metrics: dict, name: str) -> str | None:
    """What one number for several months is of them, where ``title`` says "per month": their ``sum``, all of them
    taken as ``one``, such as a margin, or how things stood after the ``last``."""
    if not _PER_TIME.search(title) or name not in metrics:
        return None
    return "last" if _LAST.search(metrics[name].measure) else "sum" if adds_up(answer, metrics, name) else "one"


def stands_at(answer: dict, metric: Any, day: Any, grain: str | None) -> _dt.date | None:
    """The day after ``grain`` from ``day``, for a number that is how things stood at the end of it, such as money in the bank."""
    from havn.engine.wizard.periods import MONTHS_IN, add_months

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
    from havn.engine.wizard.plan import column_labels

    label = column_labels(answer, locale).get(str(name).lower())
    return None if not label or said_in(title, re.sub(r"\s*\([^)]*\)$", "", label)) else label


#: What a name says before the thing that is counted: "Antall stopp" after a number is "stopp".
_NUMBER_OF = re.compile(r"^(antall|number of|no\. of|count of)\s+", re.IGNORECASE)
#: Names that say no more than the number does.
_NO_THING = re.compile(r"(antall|tall|verdi|sum|total|totalt|count|number|value)", re.IGNORECASE)


def counted_word(name: str) -> str | None:
    """What is counted, to stand after the number: "stopp" for "Antall stopp"."""
    word = _NUMBER_OF.sub("", name.strip())
    return None if not word or _NO_THING.fullmatch(word) else word


def mid(name: str) -> str:
    """``name`` as it is written inside a sentence. Capitals that belong to it, as in EBITDA, stay."""
    return name if name[1:2].isupper() else name[:1].lower() + name[1:]


_AVERAGE = re.compile(r"(?:snitt|gjennomsnitt(?:lige?)?|average|avg|mean)\s+(?:av |of )?(?=\S)", re.IGNORECASE)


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
    from havn.engine.wizard import money
    from havn.engine.wizard.copy import pick
    from havn.engine.wizard.plan import column_labels, unit

    named = [str(m) for m in (answer.get("spec") or {}).get("metrics") or []]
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


def all_or_none(value: Any, answer: dict) -> str | None:
    """``"all"`` or ``"none"`` for a share that is the whole or nothing of it: 100 % looks like a number and says none."""
    from havn.engine.wizard.plan import bounds

    if value is None or [float(b) if b is not None else None for b in bounds(answer)] != [0, 100]:
        return None
    return {0: "none", 100: "all"}.get(round(float(value), 6))  # type: ignore[call-overload]


def shown_unit(reader, name: str) -> str | None:
    """What stands after a number of ``name``: what it counts, or the currency of an amount."""
    from havn.engine.wizard import money

    return money.units(reader.answer, reader.metrics, reader.locale, reader.currency).get(name)


def _metric(reader, metric: str, **more: Any) -> dict:
    return {"name": metric, "metric": metric, "unit": shown_unit(reader, metric), "panel": 0, "mark": "column", "rest": False, **more}


def _usable(reader, got: dict, names: list[str]) -> dict[str, list]:
    """The columns of ``names`` that hold numbers. A mask on the second number hides that one, not the first."""
    from havn.engine.dashboards.tiles import Unreadable, _number

    out: dict[str, list] = {}
    at = {c.lower(): i for i, c in enumerate(got["columns"])}
    for name in names:
        try:
            out[name] = [_number(row[at[name.lower()]]) for row in got["rows"]]
        except Unreadable:
            if name == reader.metric:
                raise
    return out


def along_time(reader, form: str) -> bool:
    """Whether ``form`` of the answer has time along its axis."""
    if form in ("bars", "pie") or not reader.grain:
        return False
    return not (form in SPLITS and reader.spec.get("dimensions")) or axes_of(reader.answer)[0] == reader.grain


def metric_label(name: str, answer: dict, locale: str) -> str:
    from havn.engine.wizard.plan import column_labels

    return column_labels(answer, locale).get(name.lower()) or name.replace("_", " ").capitalize()


def label(drawn: dict | None, answer: dict, locale: str) -> dict | None:
    """``drawn`` with the answer's own word on every series that is a number of its own."""
    if drawn and not drawn.get("split"):
        for s in drawn["series"]:
            s["label"] = metric_label(s["metric"], answer, locale)
    if drawn and drawn.get("sorted_by"):
        from havn.engine.wizard.plan import column_labels

        drawn["sorted_label"] = column_labels(answer, locale).get(drawn["sorted_by"], drawn["sorted_by"])
    return drawn


_REST = {"nb": "Andre", "en": "Other"}
_NONE = {"nb": "Ikke oppgitt", "en": "Not given"}


def _word(value: Any, rest: bool, locale: str) -> str:
    if value is None:
        return (_REST if rest else _NONE).get(locale, "Other")
    return str(value)


def rest_word(locale: str) -> str:
    return _word(None, True, locale)


def column_names(drawn: dict, locale: str) -> list[str]:
    """The columns of ``drawn`` as a table, for the editor and published pages."""
    return [drawn["x"], *(_word(s["name"], s["rest"], locale) for s in drawn["series"])]


def named_rows(drawn: dict, locale: str) -> list[list]:
    if drawn["grain"]:
        return drawn["rows"]
    last = len(drawn["rows"]) - 1
    return [[_word(row[0], bool(drawn.get("rest")) and i == last, locale), *row[1:]] for i, row in enumerate(drawn["rows"])]


def _filled(rows: list[list], grain: str | None) -> list[list]:
    """``rows`` with an empty one where the data has no period."""
    from havn.engine.dashboards.tiles import _day, _filled as fill

    if not grain or not rows:
        return rows
    held = {_day(row[0]): row for row in rows}
    empty = [None] * (len(rows[0]) - 1)
    return [held.get(day) or [day, *empty] for day, _ in fill([(d, None) for d in held], grain)]


def picture(reader, form: str, r=None, grain: str | None = None, rows: int | None = None, together: bool = False, *,
            series: int | None = None, along: int | None = None, rest: str | None = None) -> dict | None:
    """The chart of ``reader``'s answer as ``form`` over ``r``, with time per ``grain``; None when there is nothing to draw.

    ``rows`` is how many bars or slices to show; without it the number the question named, or :data:`BARS`. ``series``
    is how many names someone chose to have a colour each, ``along`` how many along the axis beside them, and ``rest``
    what they chose for the others (:data:`.forms.RESTS`). A reader that ``opens`` gets every name in ``all`` where the chart
    shows only some, and what else the answer says of each in ``beside``. ``together`` when someone asked for one chart, whatever its
    numbers count.
    """
    dims = reader.spec.get("dimensions") or []
    if form in ("bars", "pie"):
        return per_name(reader, form, r, rows, rest)
    if form in SPLITS and dims:
        return split(reader, form, r, grain, series, along, rest)
    if form in ("column", "line", "combo", "stacked") and reader.grain:
        return over_time(reader, form, r, grain or str(reader.grain), together)
    return None


def over_time(reader, form: str, r, grain: str, together: bool = False) -> dict | None:
    """Every number of the answer per ``grain``."""
    from havn.engine.ai.spec import OrderTerm
    from havn.engine.dashboards.tiles import _day

    names = metrics_of(reader.answer)
    got = reader.rows(reader.sql(r, metrics=names, dimensions=[], grain=grain, order_by=[OrderTerm(grain, "desc")]))
    got["rows"] = [row for row in reversed(got["rows"]) if row[0] is not None]
    values = _usable(reader, got, names)
    drawn = panels([n for n in names if n in values and any(v is not None for v in values[n])], values, reader.units)
    if not drawn or not got["rows"]:
        return None
    if form == "stacked" and (any(min((v for v in values[n] if v is not None), default=0) < 0 for n in drawn) or set(drawn.values()) != {0}):
        # A pile only says something when all of it is one kind of amount, and nothing is taken away.
        form = "column"
    # One chart has room for two scales, one on each side.
    right = {n for n, panel in drawn.items() if panel == 1} if together else set()
    series = []
    for i, (name, panel) in enumerate(drawn.items()):
        # A share has no length of its own to stand up from zero with, beside amounts that do.
        line = form == "line" or (form == "combo" and i > 0) or (reader.units.get(name) == "%" and len(set(drawn.values())) > 1)
        # Columns of two scales beside each other would be held against each other.
        line = line or name in right
        series.append(_metric(reader, name, panel=max(panel - 1, 0) if right else panel, **({"axis": "right"} if name in right else {}),
                              mark="line" if line else "stack" if form == "stacked" else "column"))
    return {"form": form, "x": grain, "grain": grain, "series": series, "names": None, "shown": None, "order": "own",
            "rows": _filled([[_day(row[0]), *(values[n][i] for n in drawn)] for i, row in enumerate(got["rows"])], grain)}


def _made_of(names: list, rows: list[list]) -> dict | None:
    """What the rest is made of, the largest first: a name for each column of ``rows``."""
    if not names:
        return None
    size = [sum(abs(float(row[i])) for row in rows if row[i] is not None) for i in range(len(names))]
    most = max(1, min(LEFT, LEFT_CELLS // max(1, len(rows))))
    listed = sorted(range(len(names)), key=lambda i: -size[i])[:most]
    return {"names": [names[i] for i in listed], "rows": [[row[i] for i in listed] for row in rows],
            "more": len(names) - len(listed)}


#: So many names are sent along for a page that can show all of them.
EVERY = 1000


def _every(reader, rows: list, shown: int) -> list | None:
    """All of ``rows``, for a page that opens them, where the chart has only ``shown`` of them."""
    return [list(row) for row in rows[:EVERY]] if reader.opens and shown < len(rows) else None


def _told_of(reader, r, dim: str) -> dict:
    """What else the answer says of each name in words, such as the address of a lift: ``{name: "Storgata 5, Bergen"}``.

    Empty unless each name has one of it, and nothing where a column of it is hidden.
    """
    from havn.engine.wizard import answers

    others = [str(d) for d in reader.spec.get("dimensions") or [] if str(d) != dim]
    if not others:
        return {}
    sql = reader.sql(r, metrics=[reader.metric], dimensions=[dim, *others], grain=None, order_by=[])
    got = reader.rows(sql)
    columns, rows = [c.lower() for c in got["columns"]], got["rows"]
    if got["truncated"] or got.get("few") or len({row[0] for row in rows}) < len(rows) or answers.masked_columns(
            reader.conn, reader.opens, sql, got["columns"], reader.user):
        return {}
    words = [i for o in others if (i := columns.index(o.lower())) and str(got["column_types"][i]).upper().startswith("VARCHAR")
             and not all(str(row[i] or "").strip().isdigit() for row in rows)]
    return {row[0]: ", ".join(str(row[i]).strip() for i in words if str(row[i] or "").strip()) for row in rows} if words else {}


def per_name(reader, form: str, r, rows: int | None = None, rest: str | None = None) -> dict | None:
    """Every number of the answer per name, in the answer's own order or largest first."""
    dim = names_of(reader.answer)
    if dim is None:
        return None
    from havn.engine.ai.spec import OrderTerm

    names = metrics_of(reader.answer)
    if form == "pie" and adds_up(reader.answer, reader.metrics, reader.metric):
        # A pie has room for one number, and it is the one that stands over it.
        names = [reader.metric, *(n for n in names if n != reader.metric)]
    order, by = order_of(reader, dim)
    beside = sorted_by(reader, dim)
    got = None
    if beside:
        got = reader.rows(reader.sql(r, metrics=names, dimensions=[dim, beside], grain=None,
                                     order_by=[*reader.ordering({beside, *names}), OrderTerm(dim, "asc")]))
        if len({row[0] for row in got["rows"]}) < len(got["rows"]):
            # A name that is there under two of them has no one place in that order.
            got, beside, order = None, None, "desc"
    got = got or reader.rows(reader.sql(r, metrics=names, dimensions=[dim], grain=None,
                                        order_by=reader.ordering({dim, *names}) or [OrderTerm(names[0])]))
    values = _usable(reader, got, names)
    kept = [i for i, v in enumerate(values[names[0]]) if v is not None]
    if not kept:
        return None
    labels = [row[0] for row in got["rows"]]
    told = _told_of(reader, r, dim) if reader.opens and not beside else {}
    shown_as = numbered.names(labels, dim in (reader.answer.get("numbered") or []), reader.locale, dim)
    more = {"beside": {str(shown_as.get(v, v)): told[v] for v in labels if told.get(v)}} if told else {}
    labels = [shown_as.get(v, v) for v in labels]
    asked = rows or asked_rows(reader.answer)
    first = values[names[0]]
    adds = adds_up(reader.answer, reader.metrics, names[0]) and all(first[i] >= 0 for i in kept)
    base = {"x": dim, "grain": None, "order": order, "by": by, "names": len(kept), "adds": adds,
            "whole": sum(first[i] for i in kept) if adds else None}
    if form == "pie":
        parts = [(labels[i], first[i]) for i in kept]
        if adds and any(v > 0 for _, v in parts):
            most = asked if asked else len(parts) if len(parts) <= COLOURS else MOST
            shown, others = parts[:most], parts[most:] if rest != "out" else []
            out = [[k, v] for k, v in shown]
            if others:
                out.append([None, _left(sum(v for _, v in parts), [v for _, v in shown])])
            return {**base, "form": "pie", "shown": len(shown), "rest": bool(others), "rows": out,
                    "left": _made_of([k for k, _ in others], [[v for _, v in others]]),
                    "whole": base["whole"] if rest != "out" else sum(v for _, v in shown),
                    **more, **({"all": out_of} if (out_of := _every(reader, parts, len(shown))) else {}),
                    "series": [_metric(reader, names[0], mark="slice")]}
    if beside:
        at = [c.lower() for c in got["columns"]].index(beside.lower())
        # The order can only be followed when what it is by can be read.
        labels = [v if row[at] is None else f"{v}, {row[at]}" for v, row in zip(labels, got["rows"])]
    first_last = ends(reader.answer, len(kept), order, BARS, rows)
    every, kept = kept, cut(kept, first_last)
    # The bars are of the number they stand in order by.
    names.sort(key=lambda n: order != "own" and n != by)
    drawn = panels([n for n in names if n in values], values, reader.units)
    # Together the others are one more bar, and only of a number that can be added up.
    others = [i for i in every if i not in set(kept)] if rest == "together" and adds else []
    sums = [sum(v for i in others if (v := values[n][i]) is not None)
            if adds_up(reader.answer, reader.metrics, n) else None for n in drawn] if others else []
    if sums and sums[0] is None:
        others = []
    left = _made_of([labels[i] for i in others], [[values[next(iter(drawn))][i] for i in others]]) if others else None
    return {**base, "form": "bars", "shown": len(kept), "rest": bool(others), "ends": list(first_last) if first_last[1] else None,
            "left": left, **more,
            **({"all": out_of} if (out_of := _every(reader, [[labels[i], *(values[n][i] for n in drawn)] for i in every], len(kept))) else {}),
            **({"sorted_by": beside} if beside else {}),
            "series": [_metric(reader, n, panel=p) for n, p in drawn.items()],
            "rows": [[labels[i], *(values[n][i] for n in drawn)] for i in kept] + ([[None, *sums]] if others else [])}


def _left(whole: Any, shown: list) -> Any:
    """``whole`` less what is shown, with the noise a float subtraction leaves taken off."""
    left = whole - sum((v for v in shown if v is not None), type(whole)(0))
    return left if isinstance(left, Decimal) or abs(left) > abs(whole) * 1e-9 else 0


def split(reader, form: str, r, grain: str | None, most: int | None = None, places: int | None = None,
          others: str | None = None) -> dict | None:
    """The answer's first number along time or one dimension, with a series per name of another.

    ``most`` series and ``places`` along the axis where someone chose how many, and ``others`` what becomes of the rest.
    """
    from havn.engine.ai.spec import OrderTerm
    from havn.engine.dashboards.tiles import _day, _number

    along, by = axes_of(reader.answer)
    own = reader.spec.get("grain")
    if along is None or by is None:
        return None
    timed, over = along == own, by == own
    metric = metrics_of(reader.answer)[0]
    adds = adds_up(reader.answer, reader.metrics, metric)
    grain = (grain or own) if timed or over else None
    x, s = (grain if timed else along), (grain if over else by)
    dims = [d for d in (None if timed else along, None if over else by) if d]

    def read(dimensions: list[str], per: str | None, order: list) -> list[list]:
        got = reader.rows(reader.sql(r, metrics=[metric], dimensions=dimensions, grain=per, order_by=order), limit=READ)
        if got["truncated"]:
            raise OverflowError("too many rows to split")
        at = {c.lower(): i for i, c in enumerate(got["columns"])}
        keys = [at[k.lower()] for k in (x, s) if k.lower() in at]
        day = at.get(str(per).lower())
        return [[*(_day(row[i]) if i == day and row[i] is not None else row[i] for i in keys),
                 _number(row[at[metric.lower()]])] for row in got["rows"]]

    def ranked(dim: str) -> tuple[list, str]:
        order, _ = order_of(reader, dim)
        terms = reader.ordering({dim, metric}) or [OrderTerm(metric)]
        return [k for k, v in read([dim], None, terms) if v is not None], order

    # What stands along the axis.
    count, first_last, picked = None, (0, 0), False
    if timed:
        keys = sorted({k for k, _ in read([], grain, []) if k is not None})
        order = "own"
    else:
        every, order = ranked(along)
        count = len(every)
        first_last = ends(reader.answer, count, order, ALONG, places)
        keys = cut(every, first_last)
    # Its series.
    if over:
        names = sorted({k for k, _ in read([], grain, []) if k is not None})
        total, names, held = len(names), names[-(most or COLOURS):], "own"
    else:
        names, held = ranked(by)
        total, asked = len(names), asked_rows(reader.answer) if timed else None
        chosen = most or asked
        most = most or (min(asked, COLOURS) if asked else total if total <= COLOURS else MOST)
        if held == "own" and total > most:
            big = {k for k, _ in sorted(read([by], None, []), key=lambda p: -(p[1] or 0))[:most]}
            names = [k for k in names if k in big]
        names = names[:most]
        if form in ("stacked", "stacked100") and adds and held == "desc" and not chosen and others != "out":
            sizes = {k: abs(v) for k, v in read([by], None, []) if v is not None}
            thick = [n for n in names if sizes.get(n, 0) >= THREAD * float(sum(sizes.values()))]
            # Two threads are still told apart, and one colour is no split.
            if len(thick) > 1 and len(names) - len(thick) > 2:
                names = thick
    cells: dict[tuple, Any] = {}
    for k, name, v in read(dims, grain, []):
        if (k, name) in cells:
            # Two names a mask made alike cannot be told apart, so there is nothing to split by.
            return None
        cells[k, name] = v
    if not timed and len(keys) < count:
        # A group with a colour in the key and no bar in the chart is a promise not kept.
        seen = {n for k, n in cells if k in set(keys)}
        lost = [k for k in every if any((k, n) in cells for n in names if n not in seen)]
        if lost and len(lost) <= ALONG and not places:
            wanted = {*keys, *lost}
            keys, first_last, picked = [k for k in every if k in wanted], (0, 0), True
    rest = adds and not over and total > len(names) and others != "out"
    whole = dict(read([d for d in dims if d != by], grain if timed else None, [])) if rest else {}
    along_as = {} if timed else numbered.names(every, along in (reader.answer.get("numbered") or []), reader.locale, along)
    names_as = {} if over else numbered.names({n for _, n in cells}, by in (reader.answer.get("numbered") or []), reader.locale, by)
    rows = []
    for k in keys:
        row = [cells.get((k, n)) for n in names]
        rows.append([along_as.get(k, k), *row, *([_left(whole[k], row) if whole.get(k) is not None else None] if rest else [])])
    if not rows or not names:
        return None
    rows = _filled(rows, grain if timed else None)
    left = None
    if rest:
        shown = set(names)
        gone = list(dict.fromkeys(n for _, n in cells if n not in shown))
        at = [row[0] for row in rows] if timed else keys
        left = _made_of([names_as.get(n, n) for n in gone], [[cells.get((k, n)) for n in gone] for k in at])
    if form == "stacked100" and any(v is not None and v < 0 for row in rows for v in row[1:]):
        form = "stacked"
    mark = "line" if form == "lines" else "column" if form == "grouped" else "stack"
    series = [_metric(reader, metric, name=names_as.get(n, n), mark=mark) for n in names]
    if rest:
        series.append(_metric(reader, metric, name=None, mark=mark, rest=True))
    # Bars of the names themselves, where there are more of them than colours, or more than there is room for along the axis.
    cut_off = by if not over and total > len(names) else along if not timed and len(keys) < (count or 0) else None
    named = names_as if cut_off == by else along_as
    sizes = sorted(((k, v) for k, v in read([cut_off], None, []) if v is not None), key=lambda p: -p[1]) if cut_off and reader.opens else []
    out_of = _every(reader, [[named.get(k, k), v] for k, v in sizes], 0) if len(sizes) > 1 else None
    return {**({"all": out_of} if out_of else {}), "form": form, "x": x, "grain": grain if timed else None, "split": by, "split_grain": grain if over else None,
            "rows": rows, "series": series, "left": left, "adds": adds, "names": total, "shown": len(names), "order": order,
            "split_order": "last" if over else "asc" if held == "asc" else "desc", "along": count, "along_shown": None if timed else len(keys),
            "ends": list(first_last) if first_last[1] else None, "picked": picked and len(keys) < (count or 0)}

