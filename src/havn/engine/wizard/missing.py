"""A budget nobody has made is not a budget of 0.

A model that joins sales with a budget often fills the months only one of
them has with 0, and a chart then lets the budget fall to nothing. So a
planned amount of 0 is shown as missing, whatever wrote it, and two numbers
beside each other are of the same months. :func:`problems` asks the builder
to leave such a month empty in the first place.
"""

from __future__ import annotations

import datetime as _dt
import re
from decimal import Decimal
from typing import Any

_PLANNED = re.compile(r"bud(sj|g)ett?|prognose|forecast|prosjeksjon|m[åa]ltall|\btargets?\b", re.IGNORECASE)
#: What is held against a plan can be 0 and mean it: the budget was met to the krone.
_AGAINST = re.compile(r"avvik|differ|diff\b|variance|\bmot\b|\bvs\b|against|over|under|minus|less|andel|share|prosent|percent|%|oppn|reach|igjen|left|remaining",
                      re.IGNORECASE)


def _planned_names(answer: dict, metrics: dict) -> set[str]:
    """The answer's metrics that are a planned amount, lower case."""
    out = set()
    for name in (answer.get("spec") or {}).get("metrics") or []:
        labels = [(texts or {}).get(name) for texts in (answer.get("labels") or {}).values() if isinstance(texts, dict)]
        said = [str(x) for x in labels if x] or [str(getattr(metrics.get(name), "measure", "") or name).replace("_", " ")]
        if any(_PLANNED.search(s) for s in said) and not any(_AGAINST.search(s) for s in said):
            out.add(str(name).lower())
    return out


def _nought(value: Any) -> bool:
    return value is not None and not isinstance(value, (bool, str)) and value == 0


def blank(answer: dict, metrics: dict, got: dict) -> dict:
    """``got`` with nothing where a planned amount is 0, or where a share is of an amount below zero."""
    got = _no_share_of_a_loss(answer, metrics, got)
    planned = _planned_names(answer, metrics)
    at = [i for i, c in enumerate(got["columns"]) if str(c).lower() in planned]
    if not at or not any(_nought(row[i]) for row in got["rows"] for i in at):
        return got
    return {**got, "rows": [[None if i in at and _nought(v) else v for i, v in enumerate(row)] for row in got["rows"]]}


def _no_share_of_a_loss(answer: dict, metrics: dict, got: dict) -> dict:
    """A credit note with no cost is no sale with a margin of 100. What it is a share of is another of the answer's numbers.

    A ledger can hold all its income below zero, so it is the sign the sum has not that is left out.
    """
    from havn.engine.wizard.parts import expression, share_of

    columns = [str(c).lower() for c in got["columns"]]
    known = [m for n in (answer.get("spec") or {}).get("metrics") or [] if (m := metrics.get(str(n))) and str(n).lower() in columns]
    pairs = []
    for m in known:
        of = expression(share_of(m.measure) or "")
        if of is not None:
            pairs += [(columns.index(m.name.lower()), columns.index(o.name.lower())) for o in known
                      if o.model == m.model and expression(o.measure) == of][:1]
    rows = got["rows"]
    for share, whole in pairs:
        amounts = [v for row in rows if isinstance(v := row[whole], (int, float, Decimal))]
        way = sum(amounts) if amounts else 0
        rows = [[None if i == share and isinstance(row[whole], (int, float, Decimal)) and row[whole] * way < 0 else v
                 for i, v in enumerate(row)] for row in rows]
    return {**got, "rows": rows} if pairs else got


def beside(reader, name: str, r, value: Any) -> dict:
    """What stands beside the figure of ``reader`` for its other metric ``name``, whose total over ``r`` is ``value``.

    ``{"value"}``, and where one of them has periods without the other ``when``, the ``(first, last)`` period both have
    or None when they are not in a row, and ``own``, the figure over those periods.
    """
    from havn.engine.ai.spec import OrderTerm
    from havn.engine.dashboards.tiles import _day, _next
    from havn.engine.dashboards.windows import Range

    grain = reader.grain
    if not grain or grain == "day" or reader.answer.get("balance"):
        return {"value": value}
    rows = reader.rows(reader.sql(r, metrics=[reader.metric, name], dimensions=[], grain=grain, order_by=[OrderTerm(grain)]))["rows"]
    own = [_day(row[0]) for row in rows if row[0] is not None and row[1] is not None]
    others = {_day(row[0]) for row in rows if row[0] is not None and row[2] is not None}
    both = sorted(d for d in own if d in others)
    if not both or len(both) == len(own) == len(others):
        return {"value": value}
    if any(_next(a, grain) != b for a, b in zip(both, both[1:])):
        # Sums can be added over any months. A share cannot, and then nothing is held against it.
        from havn.engine.dashboards.forms import adds_up

        if not all(adds_up(reader.answer, reader.metrics, n) for n in (reader.metric, name)):
            return {"value": value}
        kept = [row for row in rows if row[0] is not None and _day(row[0]) in set(both)]
        return {"value": sum(row[2] for row in kept), **({"when": None, "own": sum(row[1] for row in kept)} if len(both) < len(own) else {})}
    span = Range(both[0], _next(both[-1], grain))
    out = {"value": reader.total(span, name)}
    if len(both) < len(own):
        out.update(when=(both[0], both[-1]), own=reader.total(span))
    return out


def fills_with_nought(sql: str) -> list[str]:
    """The planned amounts ``sql`` writes 0 for where a join found none."""
    import sqlglot
    from sqlglot import exp

    if not _PLANNED.search(sql):
        return []
    try:
        tree = sqlglot.parse_one(sql, read="duckdb")
    except sqlglot.errors.SqlglotError:
        return []
    found: list[str] = []
    for select in tree.find_all(exp.Select):
        joins = select.args.get("joins") or []
        if not any(str(j.side or "").upper() in ("LEFT", "RIGHT", "FULL") for j in joins):
            continue
        tables = [select.args.get("from") or select.args.get("from_"), *joins]
        planned = {t.alias_or_name.lower() for part in tables if part is not None for t in part.find_all(exp.Table)
                   if _PLANNED.search(t.name) or _PLANNED.search(t.alias or "")}
        for node in (c for e in select.expressions for c in e.find_all(exp.Coalesce)):
            last = node.expressions[-1] if node.expressions else None
            if not (isinstance(last, exp.Literal) and not last.is_string and float(last.name) == 0):
                continue
            for column in node.this.find_all(exp.Column):
                if (_PLANNED.search(column.name) or column.table.lower() in planned) and column.name not in found:
                    found.append(column.name)
    return found


def problems(plan: dict, queries: dict[str, str]) -> list[str]:
    """Where a plan writes 0 for a budget there is none of, for the builder to put right."""
    from havn.engine.wizard.fixed_dates import _parts

    own, below, _ = _parts(plan, queries)
    found = [f"{name} ({', '.join(filled)})" for name, sql in {**own, **below}.items() if (filled := fills_with_nought(sql))]
    if not found:
        return []
    return [f"{'; '.join(found)} writes 0 where there is no budget. A missing budget is not 0: leave it NULL, without COALESCE, and let "
            "no check require a number there. The actual amount may be 0 in a month that has other sales"]


def when_text(when: tuple[_dt.date, _dt.date] | None, grain: str, locale: str) -> str:
    """"januar til november 2026", or the words for months that are not in a row."""
    from havn.engine.wizard.copy import t
    from havn.engine.wizard.coverage import named

    if when is None:
        return t("beside.where_there_is", locale)
    first, last = named(when[0], grain, locale), named(when[1], grain, locale)
    if when[0] == when[1]:
        return first
    if when[0].year == when[1].year and grain != "year":
        first = first.removesuffix(f" {when[0].year}")
    return t("covers.span", locale, first=first, last=last)
