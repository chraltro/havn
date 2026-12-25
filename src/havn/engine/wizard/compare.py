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

The number is ``scale * sum(numerator * SUM(column)) / sum(denominator * SUM(column))``, without the
division when no part has a denominator. A part's effect is how much the number
moves when that part alone goes from the compared period to the asked one,
taken in the order of the list, with the parts before it already moved. The
effects add up to the whole change, whatever the order; how a joint effect
is shared between two parts depends on it.

This module writes SQL and does arithmetic. :mod:`answers` reads the rows as
the person looking, :mod:`reconcile` as the system.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

MAX_PARTS = 6
GRAINS = ("day", "week", "month", "quarter", "year")
DIRECTIONS = ("up", "down")
_CENT = Decimal("0.01")
_KEYS = {"period", "compared_with", "assumed", "name", "scale", "parts"}
_PART_KEYS = {"column", "label", "numerator", "denominator"}


def bucket(day: date, grain: str) -> date:
    """The first day of the period ``day`` is in, as ``date_trunc`` has it."""
    if grain == "week":
        return day - timedelta(days=day.weekday())
    if grain == "month":
        return day.replace(day=1)
    if grain == "quarter":
        return date(day.year, 3 * ((day.month - 1) // 3) + 1, 1)
    return date(day.year, 1, 1) if grain == "year" else day


def _day(raw: Any) -> date | None:
    try:
        return date.fromisoformat(str(raw)[:10])
    except ValueError:
        return None


def periods(comparison: dict, grain: str) -> tuple[date, date]:
    """The period asked about, and the one it is compared with."""
    asked = bucket(_day(comparison["period"]) or date.min, grain)
    before = _day(comparison.get("compared_with")) if comparison.get("compared_with") else asked - timedelta(days=1)
    return asked, bucket(before or date.min, grain)


def problems(comparison: Any, grain: str | None, columns: list[str]) -> list[str]:
    """Why a plan's comparison cannot be computed. ``columns`` are the gold model's, empty when unknown."""
    from havn.engine.wizard.plan import _in_words, _limit

    if comparison is None:
        return []
    if not isinstance(comparison, dict) or set(comparison) - _KEYS:
        return [f"answer.comparison must be an object with {', '.join(sorted(_KEYS))}."]
    if grain not in GRAINS:
        return ["answer.comparison needs a spec.grain of day, week, month, quarter or year."]
    out = []
    if _day(comparison.get("period")) is None or (comparison.get("compared_with") and _day(comparison["compared_with"]) is None):
        out.append("answer.comparison.period and compared_with must be dates such as 2026-10-01.")
    elif len(set(periods(comparison, grain))) < 2:
        out.append("answer.comparison.compared_with is the same period as period.")
    if comparison.get("assumed") not in (None, *DIRECTIONS):
        out.append("answer.comparison.assumed must be up, down or null.")
    if comparison.get("scale") is not None and not (_limit(comparison["scale"]) or 0) > 0:
        out.append("answer.comparison.scale must be a number above 0.")
    parts = comparison.get("parts")
    if not isinstance(parts, list) or not 1 <= len(parts) <= MAX_PARTS or not all(isinstance(p, dict) for p in parts):
        return [*out, f"answer.comparison.parts must list one to {MAX_PARTS} parts."]
    for words in (comparison.get("name"), *(p.get("label") for p in parts)):
        if not all(isinstance(w, str) and 0 < len(w.strip()) <= 60 for w in _in_words(words)):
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
    return out


def sql(answer: dict, metrics: dict) -> str:
    """The number and each part's sum in the two periods: the period, the metric, then the parts in order."""
    from havn.engine.ai.spec import QuerySpec, compile_spec
    from havn.engine.wizard.warehouse import _q

    comparison = answer["comparison"]
    spec = QuerySpec.from_dict(answer["spec"])
    metric = metrics[spec.metrics[0]]
    parts = {f"part_{i}": replace(metric, name=f"part_{i}", measure=f"SUM({_q(str(p['column']).lower())})")
             for i, p in enumerate(comparison["parts"])}
    query = QuerySpec(metrics=[metric.name, *parts], grain=spec.grain, start=spec.start, end=spec.end,
                      filters=spec.filters)
    days = ", ".join(f"DATE '{d.isoformat()}'" for d in periods(comparison, spec.grain))
    return (f"SELECT * FROM ({compile_spec(query, {metric.name: metric, **parts})}) AS q "
            f"WHERE CAST({_q(spec.grain)} AS DATE) IN ({days})")


def _number(value: Any) -> Decimal | None:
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


def effects(comparison: dict, before: list[Decimal], after: list[Decimal]) -> list[Decimal] | None:
    """What each part moved the number, in the order of the parts; None when a step on the way has no value."""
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
    out = [e.quantize(_CENT) for e in exact]
    largest = max(range(len(out)), key=lambda i: abs(out[i]))
    out[largest] += total - sum(out, Decimal(0))
    return out


def rows_by_period(answer: dict, rows: list) -> tuple[list | None, list | None]:
    """The rows :func:`sql` gave for the asked and the compared period, each ``[number, sums...]``."""
    found = {_day(r[0]): list(r[1:]) for r in rows}
    asked, before = periods(answer["comparison"], answer["spec"]["grain"])
    return found.get(asked), found.get(before)


def result(answer: dict, rows: list) -> dict:
    """What a page shows, from the rows :func:`sql` gave.

    ``missing`` when either period has no number (any more). The parts are
    left out when they do not give the number shown, which is so for someone
    who may not read all of them.
    """
    from havn.engine.wizard.reconcile import _same

    comparison = answer["comparison"]
    asked, before = periods(comparison, answer["spec"]["grain"])
    out: dict[str, Any] = {"name": comparison["name"], "period": asked, "previous_period": before,
                           "assumed": comparison.get("assumed"), "missing": True, "value": None, "previous": None,
                           "change": None, "holds": None, "parts": []}
    now, then = rows_by_period(answer, rows)
    value, previous = (_number(r[0]) if r else None for r in (now, then))
    if value is None or previous is None:
        return out
    change = value.quantize(_CENT) - previous.quantize(_CENT)
    out.update(missing=False, value=value, previous=previous, change=change)
    if out["assumed"]:
        out["holds"] = change > 0 if out["assumed"] == "up" else change < 0
    sums = [[Decimal(0) if v is None else _number(v) for v in r[1:]] for r in (then, now)]
    if any(v is None for s in sums for v in s):
        return out
    given = [formula(comparison, s) for s in sums]
    if None in given or not (_same(given[0], previous) and _same(given[1], value)):
        return out
    moved = effects(comparison, *sums)
    shown = _rounded(moved, change) if moved else [None] * len(sums[0])
    parts = [{"label": p["label"], "from": a, "to": b, "effect": e}
             for p, a, b, e in zip(comparison["parts"], *sums, shown)]
    out["parts"] = sorted(parts, key=lambda p: abs(p["effect"] or Decimal(0)), reverse=True)
    return out
