"""A control for each period an answer shows, and not only for all of them together.

A total over two years agrees also when a voucher stands in the wrong month,
and the person reads October. So the control's own query is run once more with
its rows divided by their date, and each period is held against the answer's.

The control does not say which date belongs to its rows. Every date in the
table is tried (or the date of the order, for the lines of one). Which one it
is shows by the periods agreeing. When few of them do, the dates are about
something else, such as last year's numbers under this year's months, and
nothing is said of single periods.
"""

from __future__ import annotations

import logging
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Callable

import sqlglot
from sqlglot import exp

from havn.engine.semantic import compile_metric
from havn.engine.utils import error_place
from havn.engine.wizard.numbers.coverage import named
from havn.engine.wizard.warehouse import columns_of

logger = logging.getLogger("havn.wizard")

#: As many periods as a check holds the numbers of.
MOST = 800
#: As many as are put together from their parts, one query for each.
MOST_MADE = 60
#: The share of the periods that have to agree before the others are called wrong.
MOSTLY = 0.75


def _day(value: Any) -> str | None:
    if isinstance(value, datetime):
        value = value.date()
    return value.isoformat() if isinstance(value, date) else None


def _dates(conn, table) -> list[str]:
    return [name for name, kind in columns_of(conn, table.db, table.name) if kind.upper().startswith(("DATE", "TIMESTAMP"))]


def _looked_up_dates(conn, tree: exp.Select, name: str) -> list[exp.Expression]:
    """The dates in what ``tree`` looks up for each of its rows: an order line has none, and its order has."""
    from havn.engine.wizard.plans.plan_check import of_one_row

    found: dict[str, exp.Expression] = {}
    for sub in tree.find_all(exp.Subquery):
        other = of_one_row(sub.this)
        where = sub.this.args.get("where") if other is not None and not sub.this.args.get("limit") else None
        keyed = where is not None and where.find(exp.Query) is None and any(
            c.table == name for c in where.find_all(exp.Column))
        for column in _dates(conn, other) if keyed and other.db else []:
            one = sub.copy()
            one.this.set("expressions", [exp.column(column, other.alias_or_name, quoted=True)])
            found.setdefault(one.sql(dialect="duckdb"), one)
    return list(found.values())


def _divided(conn, sql: str, grain: str) -> list[str]:
    """``sql``, one number from one table, as one number per ``grain``: a query for each date its rows can have."""
    tree = sqlglot.parse_one(sql, read="duckdb")
    source = tree.args.get("from_") or tree.args.get("from") if isinstance(tree, exp.Select) else None
    if (source is None or not isinstance(source.this, exp.Table) or len(tree.expressions) != 1
            or any(tree.args.get(a) for a in ("joins", "group", "with_", "with", "having", "distinct", "limit", "qualify"))):
        return []
    table = source.this
    if not table.db:
        return []
    name = table.alias_or_name
    found = [exp.column(c, name, quoted=True) for c in _dates(conn, table)]
    if not found and (where := tree.args.get("where")) is not None:
        for part in where.this.flatten() if isinstance(where.this, exp.And) else [where.this]:
            inner = part.args.get("query") if isinstance(part, exp.In) else None
            inner = inner.this if isinstance(inner, exp.Subquery) else inner
            of = (inner.args.get("from_") or inner.args.get("from")) if isinstance(inner, exp.Select) else None
            if (not isinstance(part.this, exp.Column) or of is None or not isinstance(of.this, exp.Table) or not of.this.db
                    or inner.args.get("joins") or len(inner.expressions) != 1 or not isinstance(inner.expressions[0], exp.Column)):
                continue
            other = exp.table_(of.this.name, db=of.this.db, quoted=True, alias="dated")
            same = exp.EQ(this=exp.column(inner.expressions[0].name, "dated", quoted=True), expression=exp.column(part.this.name, name, quoted=True))
            found += [exp.select(exp.func("MIN", exp.column(c, "dated", quoted=True))).from_(other).where(same).subquery() for c in _dates(conn, of.this)]
    found = found or _looked_up_dates(conn, tree, name)
    out = []
    for dated in found[:4]:
        one = tree.copy()
        bucket = exp.cast(exp.func("DATE_TRUNC", exp.Literal.string(grain), exp.cast(dated.copy(), "DATE")), "DATE")
        one.set("expressions", [exp.alias_(bucket, "period"), *one.expressions])
        out.append(one.group_by(exp.Literal.number(1)).sql(dialect="duckdb"))
    return out


def _numbers(rows: list) -> dict[str, Decimal]:
    return {day: Decimal(str(v)) for d, v in rows if (day := _day(d)) and v is not None}


def of_control(conn, sql: str, metric: Any, grain: str | None, same: Callable[[Any, Any], bool]) -> dict | None:
    """``{"grain", "values", "differs"}`` when most periods of ``metric`` agree with ``sql`` divided by date, else None.

    ``values`` has the answer's number of each period, and ``differs`` the two numbers of those that do not agree.
    """
    from havn.engine.wizard.plans.reconcile import values

    if not grain or not getattr(metric, "time_dimension", None):
        return None
    try:
        mine = _numbers(values(conn, compile_metric(metric, grain=grain)))
        if len(mine) < 2 or len(mine) > MOST:
            return None
        best: dict[str, tuple] | None = None
        for query in _divided(conn, sql, grain):
            theirs = _numbers(values(conn, query))
            apart = {d: (mine.get(d), theirs.get(d)) for d in sorted({*mine, *theirs}) if not same(mine.get(d), theirs.get(d))}
            if best is None or len(apart) < len(best):
                best = apart
    except Exception as e:  # noqa: BLE001 - the total is checked as before; the reason is logged for the engineer
        logger.info("A control could not be divided into periods: %s", error_place(e))
        return None
    if best is None or len(best) > (1 - MOSTLY) * len(mine):
        return None
    return {"grain": grain, "values": {d: str(v) for d, v in sorted(mine.items())},
            "differs": {d: [None if v is None else str(v) for v in pair] for d, pair in best.items()}}


def from_parts(by: list[dict | None], work: Callable[[list[Decimal | None]], Any]) -> dict | None:
    """The periods of a number put together from controls that each have theirs: ``work`` gives one from the parts."""
    if not by or any(b is None or b["differs"] for b in by) or len(by[0]["values"]) > MOST_MADE:
        return None
    days = sorted(set().union(*(b["values"] for b in by)))
    values = {d: work([Decimal(b["values"][d]) if d in b["values"] else None for b in by]) for d in days}
    return {"grain": by[0]["grain"], "values": {d: str(v) for d, v in values.items() if v is not None}, "differs": {}}


def said(by: dict, day: str | None, locale: str, tail: str | None = None) -> str:
    """The check in words, with the period on the page first."""
    from havn.engine.wizard.copy import t
    from havn.engine.wizard.plans.reconcile import written_amount

    grain, values, differs = by["grain"], by["values"], by["differs"]
    days = sorted({*values, *differs})

    def name(d: str) -> str:
        text = named(date.fromisoformat(d), grain, locale)
        return text[:1].upper() + text[1:]

    def number(v: str | None) -> str:
        return written_amount(Decimal(v), locale) if v is not None else t("check.nothing", locale)

    unit, count = t(f"check.unit.{grain}", locale), len(days)
    if differs:
        first = [day] if day in differs else sorted(differs, key=lambda d: abs(Decimal(differs[d][0] or 0) - Decimal(differs[d][1] or 0)))[-1:]
        return t("check.period_differs", locale, count=len(differs), all=count, unit=unit, period=name(first[0]),
                 left=number(differs[first[0]][0]), right=number(differs[first[0]][1]))
    span = t("covers.span", locale, first=name(days[0]).lower() if locale == "nb" else name(days[0]),
             last=name(days[-1]).lower() if locale == "nb" else name(days[-1]))
    each = t("check.each_period", locale, all=count, unit=unit, span=span)
    out = [t("check.period_pass", locale, period=name(day), value=number(values[day]))] if day in values else []
    return " ".join([*out, each, *([tail[:1].upper() + tail[1:] + "."] if tail else [])])
