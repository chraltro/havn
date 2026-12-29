"""Which stretch of time an answer without a step of time is shown over.

"Hva taper vi penger på" names no time. The models hold every date, and the answer
keeps ``window`` in its file: ``now``, which is this year so far, or the last twelve
months until March is over, or what the question said (``this_year``, ``last_year``,
...). The dates are put on when the answer is read, so nothing has a year written in
and the answer is still about this year next year. Whoever reads it can choose
another time, and that is no new calculation.

:func:`settled` decides it for a new answer, and :func:`put_on` gives the answer with the
dates on its numbers and on the rows behind them.
"""

from __future__ import annotations

import logging
import re
from datetime import date
from typing import Any

logger = logging.getLogger("havn.wizard")

#: The time nobody named.
NOW = "now"
WINDOWS = (NOW, "this_year", "last12", "last12_now", "last_year", "this_month", "last_month", "all")
#: What a reader can choose, in the order it is shown.
CHOICES = ("this_year", "last12_now", "last_year", "all")

_DATED = re.compile(r"(^|_)(date|dato|day|dag|datetime|timestamp)$", re.IGNORECASE)
#: Dates of something that has not happened yet.
_AHEAD = re.compile(r"due|forfall|deliver|lever|end|slutt|expir", re.IGNORECASE)
#: Somebody's words for a time that is no date: they decide, and not the answer to nobody having said anything.
_TIME = re.compile(
    r"\b(i år|i fjor|i dag|i går|dag(?:er|en)?|uk(?:e|er|en|a)|måned\w*|kvartal\w*|år(?:et|ene|lig)?|siden|siste|sist|forrige|hittil|noen ?gang|noensinne|alltid|totalt siden"
    r"|over tid|utvikl\w*|trend\w*|this year|last|today|yesterday|days?|weeks?|months?|quarters?|years?|since|ever|so far|over time|trend\w*|historical\w*|previous)\b", re.IGNORECASE)
#: A sentence that is nothing but another time for the same answer.
_ONLY = (
    ("last_year", r"i fjor|last year|for i fjor|fjoråret"),
    ("last12_now", r"(?:de )?(?:siste|last|past)(?: the)? (?:12|tolv|twelve) (?:månedene|måneder|months?)"),
    ("this_year", r"i år|hittil i år|this year|so far this year|året"),
    ("all", r"alt|hele tiden|totalt|fra starten|siden starten|all tid|everything|all(?: of it)?|since the start|ever"),
)
_AROUND = re.compile(r"^(?:og |men |and |but )?(?:bare |kun |hva med |hvordan er det |hvordan var det |vis |for |only |just |what about |show )*|(?: da| takk| please| then)?[ .?!]*$", re.IGNORECASE)


def possible(answer: dict) -> bool:
    """Whether the numbers of an answer can be added up over any stretch of time."""
    spec = answer.get("spec") or {}
    return not (spec.get("grain") or spec.get("start") or spec.get("end") or answer.get("comparison") or answer.get("balance"))


def said_in(text: str) -> str | None:
    """The time in a sentence that only asks for the same answer over another one: "bare i år"."""
    words = _AROUND.sub("", " ".join(str(text or "").split()))
    return next((w for w, pattern in _ONLY if re.fullmatch(pattern, words, re.IGNORECASE)), None)


def settled(plan: dict, said: list[str]) -> dict:
    """``plan`` with an ``answer.window`` it can be read over, or without one.

    ``said`` is what the user wrote. A plan without a window is of what stands now, such as what customers owe, and
    stays so; what the company loses money on is always of a stretch of time.
    """
    from havn.engine.wizard import fixed_dates

    answer = plan.get("answer") or {}
    window = answer.get("window") or (NOW if answer.get("drop") else None)
    rest = {k: v for k, v in answer.items() if k != "window"}
    if window not in WINDOWS or not possible(answer) or problems({**plan, "answer": {**rest, "window": window}}):
        return {**plan, "answer": rest}
    if window == "all" and not any(_TIME.search(s) or fixed_dates.names_a_time(s) for s in said):
        window = NOW
    return {**plan, "answer": {**rest, "window": window}}


def problems(plan: dict) -> list[str]:
    """Why a plan that asks for a window cannot be read over one, for the builder to put right."""
    from havn.engine.wizard import fixed_dates

    answer, drill = plan.get("answer") or {}, plan.get("drill") or {}
    if not (answer.get("window") or answer.get("drop")) or not possible(answer):
        return []
    out = [f"{name} picks its own dates, and answer.window puts the dates on when the answer is read: let it hold every date there is"
           for name, sql in _own_sql(plan).items() if fixed_dates.years_in(sql) or fixed_dates.follows_the_newest(sql)]
    times = _time_columns(plan)
    for name, sql in {"drill.sql": drill.get("sql"), **{f"the rows behind {a.get('metric')}": a.get("sql") for a in drill.get("also") or []}}.items():
        if sql and dated_column(str(sql), times) is None:
            out.append(f"{name} has no column with the date of each row: select it, as one plain SELECT without GROUP BY")
    return out


def _own_sql(plan: dict) -> dict[str, str]:
    from havn.engine.wizard.plan import model_name, sql_body

    drill = plan.get("drill") or {}
    out = {name: sql_body(str(f.get("content") or "")) for f in plan.get("files") or []
           if isinstance(f, dict) and (name := model_name(str(f.get("path") or "")))}
    out.update({f"the rows behind {a.get('metric')}": str(a["sql"]) for a in drill.get("also") or [] if a.get("sql")})
    return {**out, "drill.sql": str(drill.get("sql") or "")}


def _time_columns(plan: dict) -> list[str]:
    """The time columns of the metrics in the plan's files."""
    from havn.engine.wizard.changes import _metric_entries

    return [str(e["time_dimension"]) for f in plan.get("files") or [] if isinstance(f, dict) for e in _metric_entries(f) if e.get("time_dimension")]


def dated_column(sql: str, times: list[str]) -> str | None:
    """The column of the rows behind a number that says when each of them was."""
    names = _columns(sql)
    lowered = {n.lower(): n for n in names}
    dated = [n for n in names if _DATED.search(n) and not _AHEAD.search(n)]
    return next((lowered[t.lower()] for t in times if t.lower() in lowered and lowered[t.lower()] in dated), None) or next(iter(dated), None) or next(
        (lowered[t.lower()] for t in times if t.lower() in lowered), None)


def _tree(sql: str) -> Any:
    import sqlglot
    from sqlglot import exp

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


def period_id(window: str, today: date) -> str:
    """The period of :mod:`havn.engine.dashboards.windows` that ``window`` is on the day ``today``."""
    from havn.engine.wizard.pricing import since

    if window == NOW:
        return "this_year" if since(today) == today.replace(month=1, day=1) else "last12_now"
    return "last12_now" if window == "last12" else window


def put_on(conn, answer: dict, metrics: dict, user: dict, locale: str, *, today: date | None = None, chosen: str | None = None) -> dict:
    """``answer`` with the dates it is read over on its numbers and on the rows behind them, and ``over`` saying which::

        {"id": "this_year", "label": "I år", "choices": [{"id": "last_year", "label": "I fjor"}, ...]}

    One without a ``window``, or without dates to go by, comes back as it was.
    """
    if answer.get("window") not in WINDOWS or not possible(answer) or answer.get("over"):
        return answer
    try:
        return _put_on(conn, answer, metrics, user, locale, today or date.today(), chosen)
    except Exception:  # noqa: BLE001 - the answer of all dates is right too, and says which they are
        logger.warning("Answer %s could not be shown over %s", answer.get("slug"), chosen or answer["window"], exc_info=True)
        return answer


def _put_on(conn, answer: dict, metrics: dict, user: dict, locale: str, today: date, chosen: str | None) -> dict:
    from havn.engine.dashboards.windows import resolve
    from havn.engine.wizard.answers import read_rows
    from havn.engine.wizard.copy import t
    from havn.engine.wizard.figures import day_of, say_period

    named = [metrics[str(m)] for m in answer["spec"]["metrics"] if str(m) in metrics]
    if not named or not all(m.time_dimension for m in named):
        return answer
    times = [str(named[0].time_dimension)]
    row = read_rows(conn, f'SELECT MIN("{times[0]}"), MAX("{times[0]}") FROM {named[0].model}', user)["rows"][0]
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
        return t(f"over.{period}", locale)

    ids = {i: resolve(i, now, last).range for i in dict.fromkeys([*CHOICES, period_id(answer["window"], now)])}
    here = [i for i, r in ids.items() if (r.start is None or r.start <= last) and (r.end is None or r.end > first)
            and (i == "all" or r.start and r.start > first)]
    period = period_id(chosen if chosen in ids else answer["window"], now)
    if period not in here:
        period = "all"
    r = ids[period]
    choices = [{"id": i, "label": label(i)} for i in here]
    over = {"id": period, "label": label(period), "choices": choices if len(choices) > 1 else []}
    if period == "all":
        return {**answer, "over": over}
    start, end = r.start, r.end if r.end and r.end <= last else None
    drill = answer.get("drill") or {}
    if drill.get("sql"):
        drill = {**drill, "sql": _cut(str(drill["sql"]), times, start, end),
                 **({"also": [{**a, "sql": _cut(str(a["sql"]), times, start, end)} if a.get("sql") else a for a in drill["also"]]} if drill.get("also") else {})}
    spec = {**answer["spec"], "start": str(start), "end": str(end) if end else None}
    return {**answer, "spec": spec, "over": over, **({"drill": drill} if answer.get("drill") else {})}


def beside(answer: dict) -> bool:
    """Whether the stretch of time stands beside the name, so that nothing under it has to say it again."""
    return bool(answer.get("over"))
