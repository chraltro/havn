"""Which vouchers a figure in a report was made of when it was prepared, and which of them are others now.

A prepared report holds its figures, and a figure alone cannot say why the next
one differs. So the amount each voucher, invoice or order gave to a figure is
kept beside the report: its number, its day and its amount, by what the figure
is split by. Held against the same read later, that leaves the ones that came,
went or changed.

What is kept adds up to the figure, or nothing is. A rate is made of no
amounts, and a figure about people keeps its rows to itself.
"""

from __future__ import annotations

import datetime as _dt
import logging
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlglot import exp

from havn.clock import as_date
from havn.engine.ai.spec import QuerySpec, compile_spec, spec_of
from havn.engine.utils import or_without, quote_identifier
from havn.engine.wizard.flows.question.result import json_value
from havn.engine.wizard.meetings import meeting
from havn.engine.wizard.numbers import drill_down, past_balances, small_groups
from havn.engine.wizard.numbers.due_dates import DUE
from havn.engine.wizard.numbers.past_balances import parsed_sql
from havn.engine.wizard.numbers.periods import Period
from havn.engine.wizard.numbers.rows_behind import NUMBERED
from havn.engine.wizard.saved import answers

logger = logging.getLogger("havn.wizard.meeting")

#: Vouchers kept for one figure. One made of more of them is kept without.
MOST_KEPT = 20_000
#: Vouchers that are shown, those that did the most first. The page says how many there are.
MOST_SHOWN = 100
_LEAST = Decimal("0.005")


def _groups(conn, answer: dict, metrics: dict, user: dict, p: Period) -> QuerySpec:
    """The groups whose rows are asked for one by one: all that the figure is made of."""
    spec = QuerySpec.from_dict(answer["spec"])
    params = [str(x) for x in answer["drill"].get("params") or []]
    bounds = meeting._held_in(conn, answer, metrics, user, p.start, p.end) if spec.grain else {}
    return replace(spec, metrics=spec.metrics[:1], dimensions=[x for x in params if x != "period"],
                   order_by=[], limit=None, **bounds)


def _query(drill: dict, sql: str, groups: QuerySpec, metrics: dict) -> tuple[str, str] | None:
    """``(the query, the column with the number)``, or None when the rows behind the figure carry no number."""
    rows = parsed_sql(sql)
    names = list(rows.named_selects)
    numbered = next((c for c in names if NUMBERED.search(c)), None)
    if numbered is None or rows.args.get("limit"):
        return None

    def of_group(node: exp.Expression) -> exp.Expression:
        if not isinstance(node, exp.Placeholder):
            return node
        return exp.column(str(groups.grain if node.name == "period" else node.name), "k", quoted=True)

    rows = rows.transform(of_group)
    rows.set("order", None)
    dated = next((c for c in names if c.lower().endswith("date") and not DUE.search(c)), None)
    split = "".join(f"k.{quote_identifier(d)}, " for d in groups.dimensions)
    by = ", ".join(str(i + 1) for i in range(1 + len(groups.dimensions)))
    return (
        f"SELECT CAST(r.{quote_identifier(numbered)} AS VARCHAR) AS number, {split}"
        f"{f'MIN(r.{quote_identifier(dated)})' if dated else 'NULL'} AS day, "
        f"SUM(r.{quote_identifier(str(drill['measure_column']))}) AS amount "
        f"FROM ({compile_spec(groups, metrics)}) AS k "
        f"CROSS JOIN LATERAL ({rows.sql(dialect='duckdb')}) AS r GROUP BY {by}"
    ), numbered


def _adds_up(rows: list[list], value: Any) -> bool:
    total = sum((Decimal(str(r[-1])) for r in rows if r[-1] is not None), Decimal(0))
    return abs(total - Decimal(str(value))) <= Decimal("0.01")


def kept_back(conn, project_dir: Path, answer: dict, user: dict) -> bool:
    """A figure about people keeps its rows to itself."""
    return small_groups.RULE in small_groups.guard(conn, project_dir, answer, user)


def _read(conn, project_dir: Path, answer: dict, value: Any, p: Period, metrics: dict, user: dict) -> dict | None:
    then = None if spec_of(answer).grain else meeting.stands_then(conn, project_dir, answer, p)
    answer = meeting.over_the_period(answer, metrics, p, "en") or answer
    drill = answer["drill"]
    with past_balances.on(project_dir, then):
        groups = _groups(conn, answer, metrics, user, p)
        under, _ = drill_down.rows(conn, project_dir, drill)
        made = _query(drill, under or str(drill["sql"]), groups, metrics)
        if made is None:
            return None
        rows = answers.read_rows(conn, made[0], user, limit=MOST_KEPT + 1)["rows"]
        if value is None:
            value = meeting._total(conn, answer, metrics, user, {"start": groups.start, "end": groups.end}) or 0
    # A number that is stars finds no voucher.
    if len(rows) > MOST_KEPT or any(str(r[0]).startswith("***") for r in rows) or not _adds_up(rows, value):
        return None
    return {"by": made[1], "split": groups.dimensions, "rows": [[json_value(v) for v in r] for r in rows if r[-1]]}


def read(conn, project_dir: Path, answer: dict, section: dict, p: Period, metrics: dict, user: dict, *,
         today: bool = False) -> dict | None:
    """``{"by", "split", "rows"}`` of the figure in ``section``, each row ``[number, *split, day, amount]``.

    ``today`` reads what the figure would be made of now. None when the figure is not a sum over rows with a number of
    their own, or its rows do not add up to it.
    """
    drill = answer.get("drill") or {}
    if section.get("problem") or not isinstance(section.get("value"), (int, float)):
        return None
    if drill.get("aggregate") != "sum" or not drill.get("sql") or not drill.get("measure_column"):
        return None
    if kept_back(conn, project_dir, answer, user):
        return None
    of = meeting.period_of(section, p)
    value = None if today else section["value"]
    return or_without(None, lambda: _read(conn, project_dir, answer, value, of, metrics, user),
                      logger, "What a figure in a report is made of was not kept")


def of_report(conn, project_dir: Path, report: dict, sections: list[dict], metrics: dict, user: dict, *,
              today: bool = False) -> dict[str, dict]:
    """:func:`read` for each of ``sections`` that has an answer and vouchers behind it."""
    out, p = {}, meeting.report_period(report)
    for s in sections:
        try:
            answer = answers.load_answer(project_dir, s["slug"])
        except (KeyError, ValueError):  # a tile of a dashboard, or an answer that is gone
            continue
        if found := read(conn, project_dir, answer, s, p, metrics, user, today=today):
            out[s["slug"]] = found
    return out


def apart(was: dict, now: dict) -> dict[str, Any] | None:
    """What is not the same in two readings of one figure, the largest difference first.

    ``rows`` are ``[number, *split, day, before, after, change]`` with None for what was not there. ``rest`` is what the
    rows without a number of their own changed, such as what a balance was when the period began. None when the two
    are not split alike, and cannot be held against each other.
    """
    if was["by"] != now["by"] or was["split"] != now["split"]:
        return None
    before, after = ({tuple(r[:-2]): (r[-2], Decimal(str(r[-1]))) for r in x["rows"]} for x in (was, now))
    rest, rows = Decimal(0), []
    for key in {**before, **after}:
        (then, old), (day, new) = before.get(key, (None, None)), after.get(key, (None, None))
        by = (new or Decimal(0)) - (old or Decimal(0))
        if abs(by) < _LEAST:
            continue
        if key[0] is None:
            rest += by
        else:
            rows.append([*key, _date(day or then), old, new, by])
    rows.sort(key=lambda r: (-abs(r[-1]), str(r[0])))
    return {"by": was["by"], "split": was["split"], "count": len(rows), "rows": rows[:MOST_SHOWN], "rest": rest}


def _date(value: Any) -> _dt.date | None:
    return as_date(value) if value else None
