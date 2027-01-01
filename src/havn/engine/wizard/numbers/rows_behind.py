"""The rows behind one number: newest first, all of them within reach, and a balance as on a bank statement.

An answer's own query orders its rows by date from the first one, so that a
balance of two years began two years before the month that was asked about, and
the month itself was past the last row that was loaded.
"""

from __future__ import annotations

import logging
import re
from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable

import sqlglot
from sqlglot import exp

from havn.clock import as_date
from havn.engine.ai.spec import spec_of
from havn.engine.utils import error_place, quote_list
from havn.engine.wizard.numbers import ageing, breakdown, drill_down
from havn.engine.wizard.numbers.coverage import named
from havn.engine.wizard.numbers.due_dates import DUE
from havn.engine.wizard.plans.reconcile import drill_value, written_amount
from havn.engine.wizard.saved.answers import DRILL_ROW_CAP, answer_spec, answer_sql

logger = logging.getLogger("havn.wizard.behind")

#: How many rows are added up again. Past it the page says that the sum is not worked out.
MOST_ADDED = 200_000

#: The number of the voucher, bill or order a row is from.
NUMBERED = re.compile(r"^(voucher|invoice|order|document|bilag|faktura|ordre)s?_?(number|no|nr|nummer)$", re.IGNORECASE)

Read = Callable[..., dict]


def _is_date(kind: Any) -> bool:
    return str(kind).upper().startswith(("DATE", "TIMESTAMP"))


def _ordered(sql: str, got: dict) -> tuple[str, str | None]:
    """``(sql, date column)``: the newest first, and the same order every time, so that a second page goes on where the first ended."""
    kinds = {c.lower(): k for c, k in zip(got["columns"], got["column_types"])}
    try:
        tree = sqlglot.parse_one(sql, read="duckdb")
    except sqlglot.errors.SqlglotError:
        return sql, None
    order = tree.args.get("order")
    if tree.args.get("limit") or tree.args.get("offset"):
        return sql, None
    dated = [c for c in got["columns"] if _is_date(kinds[c.lower()]) and not DUE.search(c)]
    # An order nobody chose is that of the ledger.
    terms = list(order.expressions) if order else [exp.Ordered(this=exp.column(dated[0], quoted=True), nulls_first=False)] if dated else []
    first = terms[0].this if terms else None
    day = first.name if isinstance(first, exp.Column) and _is_date(kinds.get(first.name.lower())) else None
    # What has been due the longest stays on top.
    numbered = next((c for c in got["columns"] if NUMBERED.search(c)), None)
    if day and numbered and not any(isinstance(t.this, exp.Column) and t.this.name.lower() == numbered.lower() for t in terms):
        # By the first number in it: "999-2026" comes before "3202-2026", also where it is kept as text.
        at = exp.Literal.number(list(kinds).index(numbered.lower()) + 1)
        number = sqlglot.parse_one("TRY_CAST(REGEXP_EXTRACT(x, '[0-9]+') AS BIGINT)", read="duckdb").transform(
            lambda n: exp.column(numbered, quoted=True) if isinstance(n, exp.Column) else n)
        worked_out = isinstance(tree, exp.Select) and not tree.args.get("distinct") and str(kinds[numbered.lower()]).upper().startswith("VARCHAR")
        terms[1:1] = [exp.Ordered(this=by, nulls_first=False) for by in ([number, at] if worked_out else [at])]
    if day and not DUE.search(day):
        for term in terms:
            term.set("desc", not term.args.get("desc"))
            term.set("nulls_first", False)
    terms += [exp.Ordered(this=exp.Literal.number(i + 1), nulls_first=False) for i in range(len(kinds))]
    tree.set("order", exp.Order(expressions=terms))
    return tree.sql(dialect="duckdb"), day


def its_own(drill: dict) -> dict | None:
    """``drill`` without the rows that add 0 to its number, such as October's when the number is September's. None when it cannot be told."""
    if drill.get("aggregate") != "sum" or not drill.get("measure_column"):
        return None
    try:
        rows = sqlglot.parse_one(str(drill["sql"]), read="duckdb")
    except sqlglot.errors.SqlglotError:
        return None
    order = rows.args.get("order")
    named = {c.lower() for c in getattr(rows, "named_selects", [])}
    terms = [t.this for t in order.expressions] if order else []
    if rows.args.get("limit") or any(not isinstance(t, exp.Column) or t.name.lower() not in named for t in terms):
        return None
    rows.set("order", None)
    out = exp.select("*").from_(rows.subquery("behind")).where(exp.column(str(drill["measure_column"]), quoted=True).neq(0))
    if order:
        out.set("order", exp.Order(expressions=[exp.Ordered(this=exp.column(t.this.name, quoted=True), desc=t.args.get("desc"),
                                                            nulls_first=t.args.get("nulls_first")) for t in order.expressions]))
    return {**drill, "sql": out.sql(dialect="duckdb")}


def under(conn, project_dir: Path, answer: dict, read_rows: Read, params: dict, locale: str) -> tuple[dict | None, bool]:
    """``(drill, saved)``: the answer's drill with the rows its number is added up from, where its own reads a sum somebody saved.

    ``saved`` when the own query only finds the number itself once more. The rows are used when they add up to the
    same as it does: a table that was built before the last orders came in does not say what they are.
    """
    drill = answer["drill"]
    sql, saved = drill_down.rows(conn, project_dir, drill)
    if not sql:
        return None, saved
    opened = {**drill, "sql": sql}

    def value(of: dict) -> Any:
        """What the rows add up to, over all of them."""
        total = f'SELECT SUM("{drill["measure_column"]}") AS "{drill["measure_column"]}" FROM ({of["sql"]}) AS behind'
        got = read_rows(total, limit=1, params=params or None)
        return None if got.get("masked") else drill_value(got["columns"], got["rows"], drill)

    try:
        before, after = value(drill), value(opened)
    except Exception as e:  # noqa: BLE001 - some of the tables below are not for this reader, or are gone
        logger.info("The rows under a saved table could not be read: %s", error_place(e))
        return None, saved
    if before is None or after is None or abs(Decimal(str(before)) - Decimal(str(after))) >= Decimal("0.005"):
        return None, saved
    return opened, False


#: How many groups are looked at to tell whose a number is.
GROUPS_READ = 200


def of_the_group(read_rows: Read, answer: dict, metrics: dict, got: dict) -> bool:
    """Whether the number belongs to what was pressed and is only written once more on each row behind it, such as the
    length of a city's name on every customer who lives there. The customers then say nothing about it.

    It does when no group of the answer has rows with different numbers, and one has several rows. One customer with
    two orders of the same amount does not make the largest order a number of the customer's.
    """
    drill, column = answer.get("drill") or {}, str((answer.get("drill") or {}).get("measure_column") or "")
    params = [str(p) for p in drill.get("params") or []]
    if drill.get("aggregate") not in ("avg", "median", "min", "max") or not params or not got["rows"] or got.get("masked"):
        return False
    at = next((i for i, c in enumerate(got["columns"]) if c.lower() == column.lower()), None)
    if at is None or len(got["columns"]) < 2 or got["rows"][0][at] is None or any(r[at] != got["rows"][0][at] for r in got["rows"]):
        return False
    grain = spec_of(answer).grain
    keys = {p: str(grain if p == "period" else p) for p in params}
    try:
        rows = sqlglot.parse_one(str(drill["sql"]), read="duckdb").transform(
            lambda n: exp.column(keys[n.name], "k", quoted=True) if isinstance(n, exp.Placeholder) and n.name in keys else n)
        rows.set("order", None)
        named = ", ".join(exp.column(k, quoted=True).sql(dialect="duckdb") for k in dict.fromkeys(keys.values()))
        value = exp.column(column, "r", quoted=True).sql(dialect="duckdb")
        by = ", ".join(str(i + 1) for i in range(len(set(keys.values()))))
        found = read_rows(
            f"SELECT MAX(differing) AS differing, MAX(held) AS held FROM (SELECT k.*, COUNT(DISTINCT {value}) AS differing, COUNT(*) AS held "
            f"FROM (SELECT DISTINCT {named} FROM ({answer_sql(answer, metrics)}) AS a LIMIT {GROUPS_READ}) AS k "
            f"CROSS JOIN LATERAL ({rows.sql(dialect='duckdb')}) AS r GROUP BY {by}) AS g", limit=1)
        differing, held = found["rows"][0]
    except Exception as e:  # noqa: BLE001 - the rows stand as they are
        logger.info("Whose the number is could not be told: %s", error_place(e))
        return False
    return differing == 1 and (held or 0) > 1


def read(read_rows: Read, answer: dict, params: dict, locale: str, *, skip: int = 0,
         today: Callable[[], date | None] | None = None) -> dict:
    """The rows as :func:`.answers.read_rows` gives them, with ``row_count`` of them all, ``value``, ``opening``, ``ages``
    and the ``parts`` the number is put together from.

    ``today`` gives the day the answer stands at, which the age of unpaid bills is counted to.
    """
    drill = answer["drill"]
    given: dict[str, Any] = {"params": params or None}
    got = read_rows(str(drill["sql"]), limit=DRILL_ROW_CAP, **given)
    sql, day = _ordered(str(drill["sql"]), got)
    if got["truncated"] or day or skip:
        got = read_rows(f"{sql} OFFSET {skip}" if skip and sql != drill["sql"] else sql, limit=DRILL_ROW_CAP, **given)
    whole = not skip and not got["truncated"]
    if not whole:
        got["row_count"] = read_rows(f"SELECT COUNT(*) AS n FROM ({drill['sql']}) AS behind", limit=1, **given)["rows"][0][0]
    got["skipped"], got["value"], got["opening"], got["ages"], got["parts"] = skip, None, None, None, []
    if skip:
        return got

    names = {c.lower(): c for c in got["columns"]}
    needs = [str(drill.get("measure_column") or ""), *([str(drill.get("denominator_column") or "")] if drill.get("aggregate") == "ratio" else [])]
    if drill.get("aggregate") in (None, "none") or not all(n.lower() in names for n in needs) or got["row_count"] > MOST_ADDED:
        return got
    due = ageing.due_column(got["columns"], got["column_types"], drill) if today else None
    # A share is not the sum of anything, and neither is a number with rows left out of it.
    summed, masked = drill.get("aggregate") == "sum" and not got.get("few"), list(got.get("masked") or [])
    offered = breakdown.candidates(got["columns"], got["column_types"], needs[0], masked) if summed else []
    kinds = breakdown.kinds(got["columns"], got["column_types"], got["rows"], masked) if summed else []
    every = got
    if not whole:
        wanted = dict.fromkeys(names[n.lower()] for n in [*needs, *([day] if day else []), *([due] if due else []), *offered,
                                                          *kinds, *(["account_name"] if summed and "account_name" in names else [])])
        columns = quote_list(wanted)
        every = read_rows(f"SELECT {columns} FROM ({drill['sql']}) AS behind", limit=MOST_ADDED, **given)
    # Summed in Decimal, like the checks.
    got["value"] = drill_value(every["columns"], every["rows"], drill)
    if due and (until := today()):
        at = [[c.lower() for c in every["columns"]].index(c.lower()) for c in (due, needs[0])]
        got["ages"] = ageing.text([tuple(r[i] for i in at) for r in every["rows"]], until, locale)
    if summed and not (answer.get("answer") or answer).get("balance"):
        got["parts"] = breakdown.by_columns(every["columns"], every["rows"], needs[0], offered) or breakdown.by_name(
            every["columns"], every["rows"], needs[0], masked) or breakdown.by_kind(
            every["columns"], every["rows"], needs[0], kinds)
    if (answer.get("answer") or answer).get("balance") and drill.get("aggregate") == "sum" and day and params.get("period"):
        got["opening"] = _opening(every, answer, day, params["period"], locale)
    return got


def beside(fetch: Callable[[str], dict], answer: dict, metrics: dict, metric: str, params: dict, value: Any) -> dict:
    """``{"parts"}`` of the number ``metric`` of ``params``, read from the table it is added up in.

    The rows behind a result may be its orders with the result alone. What each part came to is then in the metric's own
    table. Empty where that table gives another number than ``value``.
    """

    from havn.engine.ai.spec import DimensionFilter, compile_spec

    spec, m = answer_spec(answer), metrics.get(metric)
    period = params.get("period")
    names = [p for p in params if p != "period"]
    if m is None or value is None or not names or not set(names) <= set(m.dimensions) or (period and not spec.grain):
        return {}
    head = fetch(f"SELECT * FROM {m.model} LIMIT 0")
    kinds = [str(k).upper() for k in head["column_types"]]
    amounts = [c for c, k in zip(head["columns"], kinds) if k.startswith(("DECIMAL", "DOUBLE"))]
    if len(amounts) > breakdown.MOST_COLUMNS:
        amounts = []
    named = {f"beside_{i}": c for i, c in enumerate(amounts)}
    grain = spec.grain if period else "month" if m.time_dimension else None
    known = {**metrics, **{n: replace(m, name=n, measure=f'SUM("{c}")', unit="", label="") for n, c in named.items()}}
    asked = replace(spec, metrics=[*named, metric], dimensions=names, grain=grain, order_by=[], limit=None,
                    filters=[*spec.filters, *(DimensionFilter(n, "=", params[n]) for n in names)])
    got = fetch(compile_spec(asked, known))
    at = {c.lower(): i for i, c in enumerate(got["columns"])}
    rows = [r for r in got["rows"] if not period or str(r[at[spec.grain]])[:10] == str(period)[:10]]
    if not rows or abs(sum(Decimal(str(r[at[metric.lower()]] or 0)) for r in rows) - Decimal(str(value))) > Decimal("0.01"):
        return {}

    columns = [*named.values(), metric]
    parts = breakdown.by_columns(columns, [[r[at[n]] for n in named] + [r[at[metric.lower()]]] for r in rows], metric, amounts)
    return {"parts": parts}


def _opening(every: dict, answer: dict, day: str, period: Any, locale: str) -> dict | None:
    """What a balance was when the period began, and what the period did to it."""
    from havn.engine.wizard.copy import t

    start = as_date(period)
    at = [c.lower() for c in every["columns"]].index(day.lower())
    before = [r for r in every["rows"] if r[at] is not None and as_date(r[at]) < start]
    within = [r for r in every["rows"] if r[at] is None or as_date(r[at]) >= start]
    if not before:
        return None
    grain = spec_of(answer.get("answer") or answer).grain
    was, change = (drill_value(every["columns"], rows, answer["drill"]) or Decimal(0) for rows in (before, within))
    return {"rows": len(within),
            "text": t("drill.opening", locale, period=named(start, grain, locale), before=written_amount(was, locale),
                      rows=len(within), change=written_amount(change, locale), after=written_amount(was + change,
                                                                                                    locale))}
