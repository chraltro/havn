"""Which stretch of time an answer is shown over.

"Hvem kjøper mest av oss" names no time. The models hold every date, and the answer
keeps ``window`` in its file: ``now``, which is this year so far, or the last twelve
months until March is over, or what the question said (``this_year``, ``yesterday``,
``last_week``, ...), and then it is never read over another. The dates are put on when the answer is read, so nothing has a year written in
and the answer is still about this year next year. Whoever reads it can choose
another time, and that is no new calculation. An answer with a step of time has one
only where the question named it: "per month this year".

:func:`settled` decides it for a new answer, and :func:`put_on` gives the answer with the
dates on its numbers and on the rows behind them.
"""

from __future__ import annotations

import logging
import re
from datetime import date, timedelta
from typing import Any

import sqlglot
from sqlglot import exp

from havn.engine.ai.spec import spec_of
from havn.engine.dashboards.windows import BOOK_YEARS, DAYS, book_year, book_year_name
from havn.engine.utils import quote_identifier
from havn.engine.wizard.numbers import compare
from havn.engine.wizard.numbers.figures import day_of, say_period
from havn.engine.wizard.plans import fixed_dates
from havn.engine.wizard.plans.changes import metric_entries

logger = logging.getLogger("havn.wizard")

#: The time nobody named.
NOW = "now"
WINDOWS = (NOW, "this_year", "last12", "last12_now", "last_year", "this_month", "last_month", *DAYS, *BOOK_YEARS, "all")
#: What a reader can choose, in the order it is shown.
CHOICES = ("this_year", "last12_now", "last_year", "all")
#: The same where the financial year is not the calendar year.
_WITH_BOOKS = ("this_year", "book_year", "last12_now", "last_year", "last_book_year", "all")

#: Until this month is over, the year so far is too short to answer from.
_SHORT_YEAR = 3

_DATED = re.compile(r"(^|_)(date|dato|day|dag|datetime|timestamp)$", re.IGNORECASE)
#: Dates of something that has not happened yet.
_AHEAD = re.compile(r"due|forfall|deliver|lever|end|slutt|expir", re.IGNORECASE)
def possible(answer: dict) -> bool:
    """Whether an answer can be shown over any stretch of time: its numbers added up over it, or the steps that are in it."""
    spec = spec_of(answer)
    if spec.start or spec.end or answer.get("comparison"):
        return False
    return answer.get("window") in WINDOWS and answer["window"] not in (NOW, "all") if spec.grain else not answer.get("balance")


def named(answer: dict) -> bool:
    """Whether the question itself said which time it is about, so that no other will do."""
    return answer.get("window") not in (None, NOW, "all")


def follows(answer: dict, metrics: dict) -> bool:
    """Whether the number is added up over a stretch of time that a report for a month can take the place of."""
    spec = spec_of(answer)
    return answer.get("window") in WINDOWS and answer["window"] != "all" and not spec.grain and possible(answer) and all(
        str(m) in metrics and metrics[str(m)].time_dimension for m in spec.metrics)


def _by_step(answer: dict, drill: dict) -> bool:
    """Whether the rows behind a number are already those of its own month, or of whichever step it has."""
    return bool(spec_of(answer).grain) and "period" in {str(p).lower() for p in drill.get("params") or []}


def settled(plan: dict) -> dict:
    """``plan`` with an ``answer.window`` it can be read over, or without one.

    A plan without a window is of what stands now, such as what customers owe, and stays so.
    """
    answer = plan.get("answer") or {}
    window = answer.get("window")
    rest = {k: v for k, v in answer.items() if k != "window"}
    if window == compare.RUNNING and spec_of(answer).grain:
        return plan
    wrong = problems(plan)
    if wrong and named(answer):
        # The one who repairs the plan has to see which time it is.
        return plan
    if wrong or window not in WINDOWS or not possible(answer):
        return {**plan, "answer": rest}
    return {**plan, "answer": {**rest, "window": window}}


def problems(plan: dict) -> list[str]:
    """Why a plan that asks for a window cannot be read over one, for the builder to put right."""
    answer, drill = plan.get("answer") or {}, plan.get("drill") or {}
    window, spec = answer.get("window"), spec_of(answer)
    if window and window not in WINDOWS and not (window == compare.RUNNING and spec.grain) and not (
            spec.start or spec.end or answer.get("comparison") or answer.get("balance")):
        return [f'answer.window is "{window}", and it can be {", ".join(WINDOWS)}, or "{compare.RUNNING}" with a spec.grain. For a day or a '
                "period with a date of its own, let window be null, spec.grain that step and answer.period a date in it"]
    if not window or not possible(answer):
        return []
    steps = _by_step(answer, drill)
    out = [f"{name} picks its own dates, and answer.window puts the dates on when the answer is read: let it hold every date there is"
           for name, sql in _own_sql(plan).items() if fixed_dates.years_in(sql) or fixed_dates.picks_the_newest(sql)]
    out += [f"the metric {e.get('name')} has no time_dimension, and answer.window needs one: a DATE column of its model"
            for e in _metrics_of(plan) if not e.get("time_dimension") and str(e.get("name")) in map(str, spec.metrics)]
    times = _time_columns(plan)
    for name, sql in {"drill.sql": drill.get("sql"), **{f"the rows behind {a.get('metric')}": a.get("sql") for a in drill.get("also") or []}}.items():
        if sql and not steps and dated_column(str(sql), times) is None:
            out.append(f"{name} has no column with the date of each row: select it, as one plain SELECT without GROUP BY")
    return out


def _own_sql(plan: dict) -> dict[str, str]:
    from havn.engine.wizard.plans.plan import model_name, sql_body

    drill = plan.get("drill") or {}
    out = {name: sql_body(str(f.get("content") or "")) for f in plan.get("files") or []
           if isinstance(f, dict) and (name := model_name(str(f.get("path") or "")))}
    out.update({f"the rows behind {a.get('metric')}": str(a["sql"]) for a in drill.get("also") or [] if a.get("sql")})
    return {**out, "drill.sql": str(drill.get("sql") or "")}


def _metrics_of(plan: dict) -> list[dict]:
    return [e for f in plan.get("files") or [] if isinstance(f, dict) for e in metric_entries(f)]


def _time_columns(plan: dict) -> list[str]:
    """The time columns of the metrics in the plan's files."""
    return [str(e["time_dimension"]) for e in _metrics_of(plan) if e.get("time_dimension")]


def dated_column(sql: str, times: list[str]) -> str | None:
    """The column of the rows behind a number that says when each of them was."""
    names = _columns(sql)
    lowered = {n.lower(): n for n in names}
    dated = [n for n in names if _DATED.search(n) and not _AHEAD.search(n)]
    return next((lowered[t.lower()] for t in times if t.lower() in lowered and lowered[t.lower()] in dated), None) or next(iter(dated), None) or next(
        (lowered[t.lower()] for t in times if t.lower() in lowered), None)


def _tree(sql: str) -> Any:
    try:
        tree = sqlglot.parse_one(sql, read="duckdb")
    except sqlglot.errors.SqlglotError:
        return None
    if not isinstance(tree, exp.Select) or any(tree.args.get(k) for k in ("group", "distinct", "having", "qualify", "limit")):
        return None
    return tree


def _columns(sql: str) -> list[str]:
    tree = _tree(sql)
    return [e.alias_or_name for e in tree.expressions if e.alias_or_name] if tree is not None else []


def _cut(sql: str, times: list[str], start: date | None, end: date | None) -> str:
    """The rows behind a number, between the two dates."""
    column = dated_column(sql, times)
    tree = _tree(sql) if column else None
    if tree is None:
        raise ValueError("the rows have no date")
    of = next(e for e in tree.expressions if e.alias_or_name == column).unalias().sql(dialect="duckdb")
    conditions = [f"CAST({of} AS DATE) >= DATE '{start}'" if start else "", f"CAST({of} AS DATE) < DATE '{end}'" if end else ""]
    return tree.where(*filter(None, conditions), dialect="duckdb").sql(dialect="duckdb")


def since(today: date) -> date:
    """The first day of what a question without a time is about: this year, or twelve whole months until March is over."""
    first = today.replace(day=1)
    return first.replace(year=today.year - 1) if today.month <= _SHORT_YEAR else first.replace(month=1)


def period_id(window: str, today: date) -> str:
    """The period of :mod:`havn.engine.dashboards.windows` that ``window`` is on the day ``today``."""
    if window == NOW:
        return "this_year" if since(today) == today.replace(month=1, day=1) else "last12_now"
    return "last12_now" if window == "last12" else window


def of_steps(answer: dict, today: date, last: date | None, year_starts: int = 1) -> str | None:
    """The period of a card for "per month this year", as :func:`put_on` has it on the answer's own page. None for any other."""
    if not spec_of(answer).grain or answer.get("window") not in WINDOWS or not possible(answer) or last is None:
        return None
    period, over = period_id(str(answer["window"]), today), today.year - last.year
    if period == "book_year" and last < date(book_year(today, year_starts), year_starts, 1):
        return None
    if not over or period not in ("this_year", "last_year"):
        return period
    if over == 1 and today.month <= 3:
        # The new year has begun, and nothing of it is here yet.
        return period if period == "last_year" else None
    return str(last.year - (period == "last_year"))


def put_on(conn, answer: dict, metrics: dict, user: dict, locale: str, *, today: date | None = None, chosen: str | None = None) -> dict:
    """``answer`` with the dates it is read over on its numbers and on the rows behind them, and ``over`` saying which::

        {"id": "this_year", "label": "I år", "choices": [{"id": "last_year", "label": "I fjor"}, ...]}

    One without a ``window``, or without dates to go by, comes back as it was. One that could not be read over the time
    the question named says that it is of all dates.
    """
    if answer.get("window") not in WINDOWS or not possible(answer) or answer.get("over"):
        return answer
    try:
        return _put_on(conn, answer, metrics, user, locale, today or date.today(), chosen)
    except Exception:  # noqa: BLE001 - the answer of all dates is right too, and says which they are
        logger.warning("Answer %s could not be shown over %s", answer.get("slug"), chosen or answer["window"], exc_info=True)
        from havn.engine.wizard.copy import t

        return {**answer, "over": {"id": "all", "label": t("over.every", locale), "choices": []}} if chosen or named(answer) else answer


def _put_on(conn, answer: dict, metrics: dict, user: dict, locale: str, today: date, chosen: str | None) -> dict:
    from havn.engine.dashboards.windows import Range, resolve
    from havn.engine.wizard.copy import t
    from havn.engine.wizard.saved.answers import read_rows

    of = [metrics[str(m)] for m in spec_of(answer).metrics if str(m) in metrics]
    if not of or not all(m.time_dimension for m in of):
        return answer
    times = [str(of[0].time_dimension)]
    day = quote_identifier(times[0])
    row = read_rows(conn, f"SELECT MIN({day}), MAX({day}) FROM {of[0].model}", user)["rows"][0]
    first, last = day_of(row[0]), day_of(row[1])
    if first is None or last is None:
        return answer
    # Data that ends in an earlier year is told of as it was then.
    now = today if last.year >= today.year or today.month <= 3 and last.year == today.year - 1 else last

    def label(period: str) -> str:
        if period == "all":
            return t("over.all", locale, when=say_period(first, "month", locale))
        if now is not today and period in ("this_year", "last_year"):
            return str(now.year - (period == "last_year"))
        if period in BOOK_YEARS:
            return t("over.book_year", locale, year=book_year_name(ids[period].start.year, starts))
        if period in DAYS:
            begins, ends = ids[period].start, ids[period].end - timedelta(days=1)
            days = say_period(ends, "day", locale)
            return t(f"over.{period}", locale, when=days if begins == ends else t("over.days", locale, first=say_period(begins, "day", locale), last=days))
        return t(f"over.{period}", locale)

    # A day or a week is counted from today, however old the data is.
    starts = of[0].year_starts
    ids = {i: resolve(i, today if i in DAYS else now, last, of[0].week_starts, starts).range
           for i in dict.fromkeys([*(CHOICES if starts == 1 else _WITH_BOOKS), period_id(answer["window"], now)])}
    here = [i for i, r in ids.items() if (r.start is None or r.start <= last) and (r.end is None or r.end > first)
            and (i == "all" or r.start and r.start > first)]
    period = period_id(chosen if chosen in ids else answer["window"], now)
    if period not in here:
        if chosen in ids or not named(answer):
            period = "all"
        else:
            # There may be nothing in it, and then that is the answer.
            here.append(period)
    r = ids[period]
    choices = [{"id": i, "label": label(i)} for i in here]
    over = {"id": period, "label": label(period), "choices": choices if len(choices) > 1 else []}
    if period == "all":
        return {**answer, "over": over}
    if period in ("today", "yesterday") and r.start > last:
        # The day has nothing, or is not loaded yet. The newest one is shown under its own date, with that said.
        over.update(label=t("over.newest_day", locale, when=say_period(last, "day", locale)), nothing=t("over.not_that_day", locale, day=label(period)[:1].lower() + label(period)[1:]))
        r = Range(last, last + timedelta(days=1))
    elif named(answer) and not _any(conn, of[0], r, user):
        over["nothing"] = " ".join([t("over.nothing", locale), *([t("over.newest", locale, when=say_period(last, "day", locale))] if r.start > last else [])])
    return _dated(answer, times, r.start, r.end if r.end and (r.end <= last or period in DAYS) else None, over)


def _dated(answer: dict, times: list[str], start: date, end: date | None, over: dict) -> dict:
    drill = answer.get("drill") or {}
    if drill.get("sql") and not _by_step(answer, drill):
        drill = {**drill, "sql": _cut(str(drill["sql"]), times, start, end),
                 **({"also": [{**a, "sql": _cut(str(a["sql"]), times, start, end)} if a.get("sql") else a for a in drill["also"]]} if drill.get("also") else {})}
    spec = {**answer["spec"], "start": str(start), "end": str(end) if end else None}
    return {**answer, "spec": spec, "over": over, **({"drill": drill} if answer.get("drill") else {})}


def between(answer: dict, metrics: dict, start: date, end: date, label: str) -> dict:
    """``answer``, one that :func:`follows` a report's period, over just those days. ValueError when the rows behind it have no date."""
    times = [str(metrics[str(m)].time_dimension) for m in spec_of(answer).metrics]
    return _dated(answer, times[:1], start, end, {"id": "report", "label": label, "choices": []})


def _any(conn, metric: Any, r: Any, user: dict) -> bool:
    from havn.engine.wizard.saved.answers import read_rows

    day = f'CAST("{metric.time_dimension}" AS DATE)'
    times = " AND ".join(filter(None, [f"{day} >= DATE '{r.start}'" if r.start else "", f"{day} < DATE '{r.end}'" if r.end else ""]))
    return bool(read_rows(conn, f"SELECT 1 FROM {metric.model} WHERE {times} LIMIT 1", user)["rows"])


def beside(answer: dict) -> bool:
    """Whether the stretch of time stands beside the name, so that nothing under it has to say it again."""
    return bool(answer.get("over"))
