"""An answer's comparison: a number in the period asked about, against another period, and what moved it.

``answer.comparison`` in a plan::

    period: "2026-10-01"            # any date in the period asked about
    compared_with: "2026-09-01"     # optional; the period before when it is left out
    assumed: down                   # what the question took for granted: up, down or null
    name: marginen                  # the number inside a sentence
    scale: 100                      # optional; 100 for a percentage
    parts:                          # columns of the metric's gold model
      - {column: revenue, label: Salgsinntekt, numerator: 1, denominator: 1}
      - {column: wages, label: Lønn, numerator: -1, denominator: 0}
    relative_to: revenue            # optional; the part the others follow, such as sales for a discount
    by: {column: product_group, label: Varegruppe}   # optional; a dimension of the metric

The number is ``scale * sum(numerator * SUM(column)) / sum(denominator * SUM(column))``, without the
division when no part has a denominator. A part's effect is how much the number
moves when that part alone goes from the compared period to the asked one,
taken in the order of the list, with the parts before it already moved. The
effects add up to the whole change, whatever the order; how a joint effect
is shared between two parts depends on it. With ``relative_to`` every part is
first divided by that one, so selling more at the same prices moves nothing.

Only equal parts of two periods are compared (:func:`window`). A year whose
last months are not over, or not in the data, is held against the same months
of the other year, and both are cut when the data begins inside one of them.
What cannot be cut is not compared: ``uneven``, without parts.

``by`` asks which group moved the number. A group's effect is what it added to
the sum above the line beyond what the old number would have given on what it
added below it. These add up to the whole change too, and have no order.

This module writes SQL and does arithmetic. :mod:`.answers` reads the rows as
the person looking, :mod:`.reconcile` as the system.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Callable

from havn.engine.ai.spec import spec_of
from havn.engine.rounding import rounded
from havn.engine.utils import quote_identifier
from havn.engine.wizard.numbers.periods import MONTHS_IN, add_months
from havn.engine.wizard.plans.plan import in_words, limit_or_none

MAX_PARTS = 6
#: Groups shown one by one; the rest are one line.
MAX_GROUPS = 6
GRAINS = ("day", "week", "month", "quarter", "year")
DIRECTIONS = ("up", "down")
_CENT = Decimal("0.01")
#: ``moves`` is not for a plan to set: see :func:`moved_on`.
_KEYS = {"period", "compared_with", "assumed", "name", "scale", "parts", "by", "relative_to", "moves"}
_PART_KEYS = {"column", "label", "numerator", "denominator"}


def bucket(day: date, grain: str, week_starts: int = 0) -> date:
    """The first day of the period ``day`` is in, as a compiled metric has it."""
    if grain == "week":
        return day - timedelta(days=(day.weekday() - week_starts) % 7)
    if grain == "month":
        return day.replace(day=1)
    if grain == "quarter":
        return date(day.year, 3 * ((day.month - 1) // 3) + 1, 1)
    return date(day.year, 1, 1) if grain == "year" else day


def day_or_none(raw: Any) -> date | None:
    try:
        return date.fromisoformat(str(raw)[:10])
    except ValueError:
        return None


def periods(comparison: dict, grain: str) -> tuple[date, date]:
    """The period asked about, and the one it is compared with."""
    starts = int(comparison.get("week_starts") or 0)
    asked = bucket(day_or_none(comparison["period"]) or date.min, grain, starts)
    before = day_or_none(comparison.get("compared_with")) if comparison.get("compared_with") else asked - timedelta(days=1)
    return asked, bucket(before or date.min, grain, starts)


Span = tuple[date, date]


#: The ``window`` of an answer per week, month or quarter whose question is about the one that is running.
RUNNING = "running"


def newest_whole(days: list[date], grain: str | None, window: str | None, today: date, *, stands: bool = False) -> int:
    """Which of ``days``, the newest first, an answer is about when it names none: the last one that is over.

    A week, a month or a quarter that is running is no fall from the one before, and is seen beside it. It is the one
    the answer is about when its ``window`` says so, when nothing stands right before it, and for a number that says
    how things ``stands``. A year that is running is the year.
    """
    if grain not in ("week", "month", "quarter") or stands or len(days) < 2 or window == RUNNING:
        return 0
    return 1 if after(days[0], grain) > today and after(days[1], grain) == days[0] else 0


def after(day: date, grain: str) -> date:
    """The first day after the period that begins on ``day``."""
    if grain in ("day", "week"):
        return day + timedelta(days=1 if grain == "day" else 7)
    return add_months(day, MONTHS_IN[grain])


@dataclass(frozen=True)
class Months:
    """The months a number has figures for, and how many of them one row of its model covers."""

    first: date
    step: int
    held: tuple[date, ...]

    def until(self, today: date) -> date:
        """The first day after the last stretch that is over and has figures."""
        running = today.replace(day=1)
        return max((end for m in self.held if (end := add_months(m, self.step)) <= running), default=self.first)

    def end(self) -> date:
        """The first day after everything there are figures for."""
        return add_months(self.held[-1], self.step)


def months(answer: dict, metrics: dict, run: Callable[[str], list]) -> Months | None:
    """The months ``answer``'s first number has figures for. ``run`` gives the rows of a query."""
    from havn.engine.ai.spec import QuerySpec, compile_spec

    spec = QuerySpec.from_dict(answer["spec"])
    rows = run(compile_spec(QuerySpec(metrics=spec.metrics[:1], grain="month", start=spec.start, end=spec.end,
                                      filters=spec.filters), metrics))
    held = sorted({d for r in rows if r[-1] is not None and (d := day_or_none(r[0]))})
    if not held:
        return None
    at = {d.month for d in held}
    # A model with a row per year or per quarter has it on the first day, and no figure for a month inside.
    step = 12 if at == {1} and len(held) > 1 else 3 if len(at) > 1 and at <= {1, 4, 7, 10} else 1
    return Months(held[0], step, tuple(held))


@dataclass(frozen=True)
class Window:
    """The part of the period asked about, and of the one it is held against, that can be compared."""

    now: Span
    then: Span
    #: Whether they are shorter than the periods they are in.
    cut: bool = False
    #: False when no part of them covers the same time.
    even: bool = True


def window(asked: date, before: date, grain: str, held: Months | None, today: date) -> Window:
    """The equal parts of the periods that begin on ``asked`` and ``before``.

    ``held`` matters for a quarter and a year only, which can be cut into
    months. A shorter period has to be over.
    """
    whole = Window((asked, after(asked, grain)), (before, after(before, grain)))
    if grain not in ("quarter", "year") or held is None:
        return whole if max(whole.now[1], whole.then[1]) <= today else replace(whole, even=False)

    def away(start: date, day: date) -> int:
        return (day.year - start.year) * 12 + day.month - start.month

    length, until = MONTHS_IN[grain], held.until(today)
    begins = max(0, away(asked, held.first), away(before, held.first))
    ends = min(length, away(asked, until), away(before, until))
    if begins >= ends:
        return replace(whole, even=False)
    if (begins, ends) == (0, length):
        return whole
    return Window(*((add_months(d, begins), add_months(d, ends)) for d in (asked, before)), cut=True)


def by_its_weeks(answer: dict, metrics: dict) -> dict:
    """``answer`` with the day its number's weeks begin on in the comparison, for :func:`.periods`."""
    spec, comparison = spec_of(answer), answer.get("comparison")
    metric = metrics.get(spec.metric)
    if not comparison or spec.grain != "week" or metric is None or not metric.week_starts:
        return answer
    return {**answer, "comparison": {**comparison, "week_starts": metric.week_starts}}


def moved_on(answer: dict, metrics: dict, run: Callable[[str], list], today: date | None = None) -> dict:
    """``answer`` with its comparison about the newest period that can be compared, where the question named none
    (``comparison.moves``). The other period is as long before it as it was when the answer was made."""
    from havn.engine.ai.spec import OrderTerm, QuerySpec, compile_spec

    answer = by_its_weeks(answer, metrics)
    comparison = answer.get("comparison") or {}
    if not comparison.get("moves"):
        return answer
    spec, today = QuerySpec.from_dict(answer["spec"]), today or date.today()
    grain = str(spec.grain)
    rows = run(compile_spec(QuerySpec(metrics=spec.metrics[:1], grain=grain, start=spec.start, end=spec.end, filters=spec.filters,
                                      order_by=[OrderTerm(grain)], limit=20), metrics))
    # A year or a quarter is compared by its months, so one of them has to be over. A shorter period has to be over itself.
    unit = "month" if grain in ("quarter", "year") else grain
    newest = next((d for r in rows if r[-1] is not None and (d := day_or_none(r[0])) and after(d, unit) <= today), None)
    if newest is None:
        return answer
    asked, before = periods(comparison, grain)
    if grain in ("day", "week"):
        then = newest - (asked - before)
    else:
        then = add_months(newest, (before.year - asked.year) * 12 + before.month - asked.month)
    return {**answer, "comparison": {**comparison, "period": newest.isoformat(), "compared_with": then.isoformat(), "moves": None}}


def window_of(answer: dict, metrics: dict, run: Callable[[str], list], today: date | None = None) -> Window:
    """:func:`window` for ``answer.comparison``."""
    grain = spec_of(answer).grain
    asked, before = periods(answer["comparison"], grain)
    held = months(answer, metrics, run) if grain in ("quarter", "year") else None
    return window(asked, before, grain, held, today or date.today())


def read(answer: dict, metrics: dict, run: Callable[[str], list], today: date | None = None) -> dict:
    """:func:`result` of ``answer.comparison``, from the rows ``run`` gives."""
    answer = moved_on(answer, metrics, run, today)
    part = window_of(answer, metrics, run, today)
    by_group = run(sql(answer, metrics, by=True, part=part)) if answer["comparison"].get("by") else None
    return result(answer, run(sql(answer, metrics, part=part)), by_group, part)


def problems(comparison: Any, grain: str | None, columns: list[str], dimensions: list[str] | None = None) -> list[str]:
    """Why a plan's comparison cannot be computed. ``columns`` are the gold model's, empty when unknown."""
    if comparison is None:
        return []
    if not isinstance(comparison, dict) or set(comparison) - _KEYS:
        return [f"answer.comparison must be an object with {', '.join(sorted(_KEYS))}."]
    if grain not in GRAINS:
        return ["answer.comparison needs a spec.grain of day, week, month, quarter or year."]
    out = []
    if day_or_none(comparison.get("period")) is None or (comparison.get("compared_with") and day_or_none(comparison["compared_with"]) is None):
        out.append("answer.comparison.period and compared_with must be dates such as 2026-10-01.")
    elif len(set(periods(comparison, grain))) < 2:
        out.append("answer.comparison.compared_with is the same period as period.")
    if comparison.get("assumed") not in (None, *DIRECTIONS):
        out.append("answer.comparison.assumed must be up, down or null.")
    if comparison.get("scale") is not None and not (limit_or_none(comparison["scale"]) or 0) > 0:
        out.append("answer.comparison.scale must be a number above 0.")
    parts = comparison.get("parts")
    if not isinstance(parts, list) or not 1 <= len(parts) <= MAX_PARTS or not all(isinstance(p, dict) for p in parts):
        return [*out, f"answer.comparison.parts must list one to {MAX_PARTS} parts."]
    for words in (comparison.get("name"), *(p.get("label") for p in parts)):
        if not all(isinstance(w, str) and 0 < len(w.strip()) <= 60 for w in in_words(words)):
            out.append("answer.comparison.name and every part's label must be a few words.")
            break
    for p in parts:
        column = str(p.get("column") or "")
        if not column or (columns and "*" not in columns and column.lower() not in columns):
            out.append(f"answer.comparison names the column {column or '(empty)'}, which the metric's gold model does not have.")
        signs = [p.get("numerator") or 0, p.get("denominator") or 0]
        if set(p) - _PART_KEYS or any(s not in (-1, 0, 1) for s in signs) or not any(signs):
            out.append(f"part {column}: numerator and denominator must be -1, 0 or 1, and one of them not 0.")
    if not any(p.get("numerator") for p in parts):
        out.append("answer.comparison needs a part with a numerator.")
    if base := comparison.get("relative_to"):
        if str(base).lower() not in {str(p.get("column")).lower() for p in parts} or not any(p.get("denominator") for p in parts):
            out.append("answer.comparison.relative_to must be the column of a part, and the number a sum divided by a sum.")
    if (by := comparison.get("by")) is not None:
        words = in_words(by.get("label")) if isinstance(by, dict) else []
        if not isinstance(by, dict) or set(by) != {"column", "label"} or not words or not all(
                isinstance(w, str) and 0 < len(w.strip()) <= 60 for w in words):
            out.append("answer.comparison.by must be {column, label}.")
        elif str(by["column"]).lower() not in {str(d).lower() for d in dimensions or []}:
            out.append(f"answer.comparison.by names {by['column']}, which is not one of the first metric's dimensions.")
    return out


def sql(answer: dict, metrics: dict, *, by: bool = False, part: Window | None = None) -> str:
    """The number and each part's sum in the two periods: the period, the metric, then the parts in order.

    ``by`` gives a row per period and group, with the group after the period.
    ``part`` is what of the periods is compared, when that is not all of them.
    """
    from havn.engine.ai.spec import QuerySpec, compile_spec

    comparison = answer["comparison"]
    spec = QuerySpec.from_dict(answer["spec"])
    metric = metrics[spec.metrics[0]]
    parts = {f"part_{i}": replace(metric, name=f"part_{i}", measure=f"SUM({quote_identifier(str(p['column']).lower())})")
             for i, p in enumerate(comparison["parts"])}
    query = QuerySpec(metrics=[metric.name, *parts], grain=spec.grain,
                      dimensions=[str(comparison["by"]["column"])] if by else [],
                      start=spec.start, end=spec.end,
                      filters=spec.filters)
    both = {metric.name: metric, **parts}
    if part is not None and part.cut:
        def within(span: Span) -> str:
            start = max(str(x) for x in (spec.start, span[0]) if x)
            end = min(str(x) for x in (spec.end, span[1]) if x)
            return f"SELECT * FROM ({compile_spec(replace(query, start=start, end=end), both)}) AS q"

        return f"{within(part.now)} UNION ALL {within(part.then)}"
    days = ", ".join(f"DATE '{d.isoformat()}'" for d in periods(comparison, spec.grain))
    return (f"SELECT * FROM ({compile_spec(query, both)}) AS q "
            f"WHERE CAST({quote_identifier(spec.grain)} AS DATE) IN ({days})")


def decimal_or_none(value: Any) -> Decimal | None:
    return value if isinstance(value, Decimal) else Decimal(str(value)) if isinstance(value, (int, float)) else None


def formula(comparison: dict, sums: list[Decimal]) -> Decimal | None:
    """The number the parts give; None when what stands below the line adds up to zero."""
    parts = comparison["parts"]
    above = sum((Decimal(p.get("numerator") or 0) * v for p, v in zip(parts, sums)), Decimal(0))
    if any(p.get("denominator") for p in parts):
        below = sum((Decimal(p.get("denominator") or 0) * v for p, v in zip(parts, sums)), Decimal(0))
        if not below:
            return None
        above = above / below
    return Decimal(str(comparison.get("scale") or 1)) * above


def is_average(comparison: dict) -> bool:
    """Whether the number is so much for each of something, such as hours for each visit, and no percentage."""
    return any(p.get("denominator") for p in comparison["parts"]) and Decimal(str(comparison.get("scale") or 1)) == 1


def effects(comparison: dict, before: list[Decimal], after: list[Decimal]) -> list[Decimal] | None:
    """What each part moved the number, in the order of the parts; None when a step on the way has no value."""
    if base := comparison.get("relative_to"):
        at = next(i for i, p in enumerate(comparison["parts"]) if str(p["column"]).lower() == str(base).lower())
        if not before[at] or not after[at]:
            return None
        before, after = ([v / s[at] for v in s] for s in (before, after))
    now, out = list(before), []
    value = formula(comparison, now)
    for i, new in enumerate(after):
        now[i] = new
        moved = formula(comparison, now)
        if value is None or moved is None:
            return None
        out.append(moved - value)
        value = moved
    return out


def _rounded(exact: list[Decimal], total: Decimal) -> list[Decimal]:
    """``exact`` to two decimals, with what rounding leaves over on the largest, so they add up to ``total``."""
    out = [rounded(e, 2) for e in exact]
    largest = max(range(len(out)), key=lambda i: abs(out[i]))
    out[largest] += total - sum(out, Decimal(0))
    return out


def rows_by_period(answer: dict, rows: list) -> tuple[list | None, list | None]:
    """The rows :func:`sql` gave for the asked and the compared period, each ``[number, sums...]``."""
    found = {day_or_none(r[0]): list(r[1:]) for r in rows}
    asked, before = periods(answer["comparison"], spec_of(answer).grain)
    return found.get(asked), found.get(before)


def groups(comparison: dict, asked: date, before: date, rows: list, sums: list[list[Decimal]], change: Decimal) -> list[dict]:
    """What each group moved the number, largest first, from the rows ``sql(by=True)`` gave.

    ``sums`` are the parts' sums in the two periods for everything. Empty when
    the groups do not add up to them, or two have the same name, which is so
    for someone who may not read the column.
    """
    parts = comparison["parts"]
    zero = [Decimal(0)] * len(parts)
    found: dict[Any, dict[date, list[Decimal]]] = {}
    for r in rows:
        day, values = day_or_none(r[0]), [Decimal(0) if v is None else decimal_or_none(v) for v in r[3:]]
        mine = found.setdefault(r[1], {})
        if day is None or day in mine or None in values:
            return []
        mine[day] = values
    for day, total in ((before, sums[0]), (asked, sums[1])):
        for i, whole in enumerate(total):
            if abs(sum((g.get(day, zero)[i] for g in found.values()), Decimal(0)) - whole) > _CENT:
                return []

    def line(values: list[Decimal], key: str) -> Decimal:
        return sum((Decimal(p.get(key) or 0) * v for p, v in zip(parts, values)), Decimal(0))

    ratio = any(p.get("denominator") for p in parts)
    scale = Decimal(str(comparison.get("scale") or 1))
    old = line(sums[0], "numerator") / line(sums[0], "denominator") if ratio else Decimal(0)
    below = line(sums[1], "denominator") if ratio else Decimal(1)
    exact = []
    for g in found.values():
        a, b = g.get(before, zero), g.get(asked, zero)
        moved = line(b, "numerator") - line(a, "numerator") - old * (line(b, "denominator") - line(a, "denominator"))
        exact.append(scale * moved / below)
    out = []
    for (label, g), effect in zip(found.items(), _rounded(exact, change) if exact else []):
        a, b = g.get(before), g.get(asked)
        was, now = (formula(comparison, v) if v else None for v in (a, b))
        out.append({"label": label, "from": was, "to": now, "effect": effect, "part": None})
        moved = effects(comparison, a, b) if was is not None and now is not None else None
        if moved and now != was:
            most = max(range(len(moved)), key=lambda i: moved[i] if now > was else -moved[i])
            out[-1]["part"] = parts[most]["label"]
    return sorted(out, key=lambda g: abs(g["effect"]), reverse=True)


def result(answer: dict, rows: list, by_group: list | None = None, part: Window | None = None) -> dict:
    """What a page shows, from the rows :func:`sql` gave, and those it gave with ``by``.

    ``missing`` when either period has no number (any more). The parts are
    left out when they do not give the number shown, which is so for someone
    who may not read all of them. ``spans`` are the dates that are compared
    when they are not the whole periods, and ``uneven`` says that nothing is.
    """
    from havn.engine.wizard.plans.reconcile import same_amount

    comparison = answer["comparison"]
    asked, before = periods(comparison, spec_of(answer).grain)
    out: dict[str, Any] = {"name": comparison["name"], "period": asked, "previous_period": before,
                           "assumed": comparison.get("assumed"), "missing": True, "value": None, "previous": None,
                           "change": None, "holds": None, "parts": [], "by": None, "groups": [], "rest": None,
                           "relative_to": None, "uneven": False,
                           "spans": {"period": list(part.now), "previous_period": list(part.then)} if part and part.cut else None}
    now, then = rows_by_period(answer, rows)
    value, previous = (decimal_or_none(r[0]) if r else None for r in (now, then))
    if value is None or previous is None:
        return out
    if part is not None and not part.even:
        return {**out, "missing": False, "uneven": True, "value": value}
    change = rounded(value - previous, 2)
    out.update(missing=False, value=value, previous=previous, change=change)
    if out["assumed"]:
        out["holds"] = change > 0 if out["assumed"] == "up" else change < 0
    sums = [[Decimal(0) if v is None else decimal_or_none(v) for v in r[1:]] for r in (then, now)]
    if any(v is None for s in sums for v in s):
        return out
    given = [formula(comparison, s) for s in sums]
    if None in given or not (same_amount(given[0], previous) and same_amount(given[1], value)):
        return out
    moved = effects(comparison, *sums)
    shown = _rounded(moved, change) if moved else [None] * len(sums[0])
    parts = [{"label": p["label"], "from": a, "to": b, "effect": e}
             for p, a, b, e in zip(comparison["parts"], *sums, shown)]
    # A part that is nothing in both periods, such as a sheet for other months, tells nothing.
    parts = [p for p in parts if p["from"] or p["to"] or p["effect"]] or parts
    average = is_average(comparison)
    if average:
        # How many there were says nothing a reader can use of why the average of them moved.
        parts = []
    out["parts"] = sorted(parts, key=lambda p: abs(p["effect"] or Decimal(0)), reverse=True)
    out["relative_to"] = None if average else next((p["label"] for p in comparison["parts"]
                               if str(p["column"]).lower() == str(comparison.get("relative_to")).lower()), None)
    if by_group is not None:
        found = groups(comparison, asked, before, by_group, sums, change)
        found = [g for g in found if g["from"] or g["to"] or g["effect"]] or found
        if average:
            found = [{**g, "part": None} for g in found]
        out.update(by=comparison["by"]["label"], groups=found[:MAX_GROUPS])
        if rest := found[MAX_GROUPS:]:
            out["rest"] = {"count": len(rest), "effect": sum((g["effect"] for g in rest), Decimal(0))}
    return out
