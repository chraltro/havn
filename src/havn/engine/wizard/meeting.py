"""The meeting report: saved answers put together for one closed period.

Every figure comes from the answer's own query, compiled again with the
period's dates and without the split by time: a sum, an average and a share
are all recomputed from the model's rows and never from other figures. An
answer that has no time in it is shown as it stands, with the date the data
was loaded. No language model takes part in a figure. One may draft the words
beside them afterwards, see :mod:`havn.engine.wizard.meeting_text`.

Which periods there are is :mod:`havn.engine.wizard.periods`' business. What is
made here is data: a chart is its form and its points, and drawing it is left
to whoever shows it.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import logging
import re
from decimal import Decimal
from pathlib import Path
from typing import Any

from havn.engine.rounding import rounded
from havn.engine.wizard import answers, as_it_stood, links, openings, report_layout, report_tiles, samples, small_groups, warehouse, whole, within
from havn.engine.wizard.figures import percent_of, say_span
from havn.engine.wizard.periods import MONTHS_IN, Period, add_months, aligned, compared_with
from havn.engine.wizard.reconcile import _fmt

logger = logging.getLogger("havn.wizard.meeting")

#: Rows of the short table or the bars under a figure, when the question named no number.
TABLE_ROWS = 10
#: Months a chart goes back, counted from the period's end.
CHART_MONTHS = 24
MAX_ANSWERS = 20
#: Rows a section keeps for a reader who asks for all of them, and for the Excel file.
EVERY_ROWS = 500
#: Rows that moved the most since an earlier period, shown also when they are not among the largest.
MOVED = 3
#: Answers already ticked on a new report.
PRESELECTED = 8


def workspace_today(config) -> _dt.date:
    """Today in the zone the workspace's schedules follow."""
    from havn.engine.schedule_time import ScheduleTimezoneError, load_zone
    from havn.engine.wizard.flows.new_question import DEFAULT_TIMEZONE, workspace_timezone

    try:
        zone = load_zone(workspace_timezone(config) or DEFAULT_TIMEZONE)
    except ScheduleTimezoneError:
        zone = None
    return _dt.datetime.now(_dt.timezone.utc).astimezone(zone).date()


# ---------------------------------------------------------------------------
# One answer in one period
# ---------------------------------------------------------------------------


def _spec(answer: dict, **changes: Any):
    from havn.engine.ai.spec import QuerySpec

    spec = QuerySpec.from_dict(answer["spec"])
    spec.limit = None
    for name, value in changes.items():
        setattr(spec, name, value)
    return spec


def _within(answer: dict, start: _dt.date | None, end: _dt.date | None) -> dict:
    """``start`` and ``end`` for a spec, never wider than the answer's own."""
    own = answer["spec"]
    starts = [str(x) for x in (own.get("start"), start) if x]
    ends = [str(x) for x in (own.get("end"), end) if x]
    return {"start": max(starts) if starts else None, "end": min(ends) if ends else None}


def _read(conn, answer: dict, spec, metrics: dict, user: dict) -> dict:
    from havn.engine.ai.spec import compile_spec

    return small_groups.hide(conn, answer, metrics, spec, answers.read_rows(conn, compile_spec(spec, metrics), user))


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float, Decimal)) and not isinstance(value, bool)


class _Unreadable(Exception):
    """The figure came back as something other than a number: a mask replaced it."""


def _total(conn, answer: dict, metrics: dict, user: dict, bounds: dict) -> Any:
    """The answer's first number with every split taken away; None when no row is in ``bounds``."""
    if bounds["start"] and bounds["end"] and bounds["start"] >= bounds["end"]:
        return None
    spec = _spec(answer, dimensions=[], grain=None, order_by=[], **bounds)
    spec.metrics = spec.metrics[:1]
    rows = _read(conn, answer, spec, metrics, user)["rows"]
    value = rows[0][-1] if rows else None
    if value is not None and not _is_number(value):
        raise _Unreadable()
    return value


def _day(value: Any) -> _dt.date:
    return value if type(value) is _dt.date else _dt.date.fromisoformat(str(value)[:10])


def _buckets(conn, answer: dict, metrics: dict, user: dict, grain: str, end: _dt.date | None) -> list[tuple[_dt.date, Any]]:
    """The first number per ``grain`` up to ``end`` if there is one, oldest first, periods without a number left out."""
    from havn.engine.ai.spec import OrderTerm

    spec = _spec(answer, dimensions=[], grain=grain, order_by=[OrderTerm(grain, "desc")], **_within(answer, None, end))
    spec.metrics = spec.metrics[:1]
    rows = _read(conn, answer, spec, metrics, user)["rows"]
    if any(r[-1] is not None and not _is_number(r[-1]) for r in rows):
        raise _Unreadable()
    return [(_day(r[0]), r[-1]) for r in reversed(rows) if r[0] is not None and r[-1] is not None]


def _held_in(conn, answer: dict, metrics: dict, user: dict, start: _dt.date, end: _dt.date) -> dict:
    """The dates a number for ``start`` up to ``end`` is made from: all of them, or for a balance the last period in them."""
    if answer.get("balance"):
        last = max((d for d, _ in _buckets(conn, answer, metrics, user, answer["spec"]["grain"], end)), default=start)
        start = max(start, last)
    return _within(answer, start, end)


def _unit(conn, answer: dict, metrics: dict, user: dict, end: _dt.date) -> str:
    """The longest stretch of time one row of the answer's model covers.

    An answer per quarter can be built from a model with one row per quarter,
    and then there is no number for a month in it.
    """
    grain = answer["spec"]["grain"]
    candidates = {"year": ("year", "quarter"), "quarter": ("quarter",), "week": ("week",)}.get(grain, ())
    if not candidates:
        return "month"
    days = [d for d, _ in _buckets(conn, answer, metrics, user, "day", end)]
    if candidates == ("week",):
        return "week" if days and len({d.weekday() for d in days}) == 1 else "month"
    return next((u for u in candidates if days and all(aligned(d, u) for d in days)), "month")


def _changes(conn, answer: dict, metrics: dict, user: dict, p: Period, value: Any, first: _dt.date,
             covered: _dt.date) -> list[dict]:
    """The differences from earlier periods the data holds from their first day.

    ``covered`` is where the data ends. When that is inside ``p``, the earlier
    period is cut to as many months.
    """
    out = []
    held = (covered.year - p.start.year) * 12 + covered.month - p.start.month
    for kind, other in compared_with(p).items():
        if other.start < first:
            continue
        if covered < p.end:
            if held < 1:
                continue
            other = Period("month" if held == 1 else "ytd", other.start, add_months(other.start, held))
        was = _total(conn, answer, metrics, user, _held_in(conn, answer, metrics, user, other.start, other.end))
        if was is None:
            continue
        diff = value - was
        out.append({"kind": kind, "period": other.to_dict(), "value": was, "difference": diff,
                    "percent": percent_of(diff, was, 999)})
    return out


def _chart(answer: dict, points: list[tuple[_dt.date, Any]], unit: str, p: Period) -> dict | None:
    """The numbers up to the period's end, with None where the data has no row."""
    step = MONTHS_IN[unit]
    at = max(points[0][0], add_months(p.end, -CHART_MONTHS))
    if (at.month - 1) % step:
        at = add_months(at, step - (at.month - 1) % step)
    held = dict(points)
    series = []
    while at < p.end:
        series.append([at, held.get(at)])
        at = add_months(at, step)
    if sum(v is not None for _, v in series) < 2:
        return None
    form = "line" if (answer.get("chart") or {}).get("type") == "line" else "columns"
    return {"form": form, "grain": "month" if unit == "week" else unit, "points": series}


def _picture(conn, answer: dict, metrics: dict, user: dict, p: Period | None, chart: dict | None, locale: str,
             project_dir: Path) -> dict | None:
    """The answer's own chart when it shows more than one number over time: several of them, a split, or bars per name."""
    from havn.engine.currency import project_currency
    from havn.engine.dashboards import forms, pictures
    from havn.engine.dashboards.look import of_answer
    from havn.engine.dashboards.tiles import Reader, Unreadable
    from havn.engine.dashboards.windows import Range

    form = forms.default_form(answer, metrics)
    if form in ("figure", "table"):
        return None
    reader, r, grain = Reader(conn, answer, metrics, user, locale=locale), Range(p.start, p.end) if p else None, None
    reader.currency = project_currency(project_dir)
    if pictures.along_time(reader, form):
        if chart is None or (form in ("line", "column") and len(forms.metrics_of(answer)) < 2):
            return None
        r, grain = Range(chart["points"][0][0], p.end if p else None), chart["grain"]
    try:
        drawn = pictures.picture(reader, form, r, grain, together=bool(of_answer(answer).get("oneChart")))
        # A report is handed on, and says no more names than its chart shows.
        drawn = drawn and {k: v for k, v in drawn.items() if k not in ("left", "adds", "whole")}
        return pictures.label(drawn, answer, locale)
    except Unreadable:
        return None


def _table(conn, answer: dict, metrics: dict, user: dict, project_dir: Path, bounds: dict, locale: str, at: str | None,
           changes: list[dict] | None = None) -> tuple[dict | None, dict | None]:
    """The first rows of the answer in the period, largest first unless the answer has its own order.

    Then all of them, with what each was in the periods of ``changes``: ``{"columns", "rows", "at", "split"}``, where
    ``at`` is the rows a reader sees who has not asked for all, and ``split`` how many columns name the row.
    The names the section opens with come along in ``opening``, where ``at`` is which time they are of.
    """
    from havn.engine.ai.spec import OrderTerm, compile_spec
    from havn.engine.dashboards.forms import cut, ends
    from havn.engine.wizard import money
    from havn.engine.wizard.flows.new_question import summed_columns, table_payload
    from havn.engine.wizard.plan import column_labels

    spec = _spec(answer, grain=None, **bounds)
    if not spec.dimensions and len(spec.metrics) < 2:
        return None, None
    grain = answer["spec"].get("grain")
    spec.order_by = [o for o in spec.order_by if o.field != grain] or [OrderTerm(spec.metrics[0])]
    sql = compile_spec(spec, metrics)
    got = small_groups.hide(conn, answer, metrics, spec, answers.read_rows(conn, sql, user), locale)
    got["masked"] = answers.masked_columns(conn, project_dir, sql, got["columns"], user, got["rows"])
    openings.asked_first(answer, got)
    got["whole"] = whole.shares(conn, answer, metrics, user, spec, got)
    got["by"] = whole.subtotals(answer, got)
    out = table_payload(got, column_labels(answer, locale), answer.get("numbered"), locale, summed_columns(answer, metrics),
                        money.columns(answer, metrics, locale, project_dir))
    shown = ends(answer, len(out["rows"]), "own" if spec.order_by[0].field in spec.dimensions else "desc", TABLE_ROWS)
    every = _every(conn, answer, metrics, user, out, cut(list(range(len(out["rows"]))), shown), changes or [], locale)
    if sum(shown) < len(out["rows"]):
        out["ends"] = list(shown)
    out["opening"] = None if got["truncated"] else _opening(conn, answer, metrics, user, project_dir, spec, got, at, locale)
    out["rows"] = out["rows"][:report_layout.ALL_ROWS]
    return (out, every) if out["rows"] else (None, None)


def _opening(conn, answer: dict, metrics: dict, user: dict, project_dir: Path, spec: Any, got: dict, at: str | None, locale: str) -> dict | None:
    """What the section opens with (:mod:`openings`), over the same dates as its rows."""
    from havn.engine.currency import project_currency
    from havn.engine.dashboards import forms, numbered, pictures
    from havn.engine.wizard import money

    form = forms.default_form(answer, metrics)
    names, dims = [c.lower() for c in got["columns"]], [d.lower() for d in spec.dimensions]
    if not openings.is_list(answer, form) or set(dims) & {m.lower() for m in got["masked"]} or not set(dims) <= set(names):
        return None

    few = set(got.get("few") or [])
    rows = [r for i, r in enumerate(got["rows"]) if i not in few]
    by = openings.asked_metric(answer)
    try:
        return openings.opening(
            answer, got["columns"], rows, locale, form=form, at=at, by=by, adds=forms.adds_up(answer, metrics, by), more=len(few),
            unit=money.units(answer, metrics, locale, project_currency(project_dir)).get(by),
            about=None if by == spec.metrics[0] else pictures.group_label(by, answer, metrics, locale),
            names=numbered.names([r[names.index(dims[0])] for r in rows], spec.dimensions[0] in (answer.get("numbered") or []), locale, spec.dimensions[0]))
    except Exception:  # noqa: BLE001 - the figure and the rows still show; the reason is logged for the engineer
        logger.warning("What section %s opens with could not be told", answer.get("slug"), exc_info=True)
        return None


def _same_number(a: Any, b: Any) -> bool:
    """Whether two amounts are the same to the øre. Nothing is the same as 0 here."""
    return all(v is None or _is_number(v) for v in (a, b)) and abs(float(a or 0) - float(b or 0)) < 0.005


def _every(conn, answer: dict, metrics: dict, user: dict, table: dict, at: list[int], changes: list[dict], locale: str) -> dict:
    """All rows of ``table``, each with its number in the earlier periods the figure is compared with."""
    from havn.engine.wizard.flows.new_question import _json_value
    from havn.engine.wizard.plan import column_labels

    columns, rows = list(table["columns"]), [list(r) for r in table["rows"]]
    split = len(answer["spec"].get("dimensions") or [])
    keys = [tuple(r[:split]) for r in rows]
    moved: dict[int, float] = {}
    # Two rows under the same stars cannot be told apart, and then there is nothing to hold them against.
    for change in changes if split and len(set(keys)) == len(keys) and not table["truncated"] else []:
        was = Period(change["period"]["kind"], _day(change["period"]["start"]), _day(change["period"]["end"]))
        spec = _spec(answer, grain=None, order_by=[], **_held_in(conn, answer, metrics, user, was.start, was.end))
        spec.metrics = spec.metrics[:1]
        got = _read(conn, answer, spec, metrics, user)
        before = {tuple(_json_value(v) for v in r[:split]): _json_value(r[split]) for r in got["rows"]}
        # An answer about each month beside the one before has these numbers in a column of its own.
        own = [i for i in range(split + 1, len(table["columns"])) if all(_same_number(r[i], before.get(k)) for k, r in zip(keys, rows))]
        if own and all(_same_number(before[k], None) for k in before if k not in keys):
            continue
        for key in (k for k in before if k not in keys):
            keys.append(key)
            rows.append([*key, *[None] * (len(columns) - split)])
        name = say_span(was.start, was.end, locale)
        if len(answer["spec"]["metrics"]) > 1:
            first = str(answer["spec"]["metrics"][0])
            name = f"{column_labels(answer, locale).get(first.lower()) or first}, {name}"
        columns.append({"name": f"was_{change['kind']}", "type": table["columns"][split]["type"], "label": name[:1].upper() + name[1:],
                        **({"adds": True} if table["columns"][split].get("adds") and not got.get("few") else {})})
        for i, (key, row) in enumerate(zip(keys, rows)):
            row.append(before.get(key))
            pair = [v for v in (row[split], row[-1]) if v is not None]
            if change is changes[0] and pair and all(_is_number(v) for v in pair):
                moved[i] = abs((row[split] or 0) - (row[-1] or 0))
    if len(at) >= min(TABLE_ROWS, len(table["rows"])):
        at = sorted({*at, *sorted((i for i, m in moved.items() if m), key=lambda i: -moved[i])[:MOVED]})
    return {"columns": columns, "rows": rows[:EVERY_ROWS], "at": [i for i in at if i < EVERY_ROWS], "split": split}


def _against_budget(conn, answer: dict, metrics: dict, user: dict, bounds: dict, value: Any, locale: str) -> dict | None:
    """The answer's own budget for the same dates (:func:`budgeted.against`)."""
    from havn.engine.wizard import budgeted

    def one(name: str) -> dict:
        return {**answer, "spec": {**answer["spec"], "metrics": [name], "order_by": []}}

    def same_months(planned: str) -> bool:
        ours, theirs = ({d for d, _ in _buckets(conn, {**a, "spec": {**a["spec"], **bounds}}, metrics, user, answer["spec"]["grain"], None)}
                        for a in (answer, one(planned)))
        return ours == theirs

    return budgeted.against(answer, metrics, value, lambda name: _total(conn, one(name), metrics, user, bounds), locale, same_months)


def _stamp(value: Any) -> str | None:
    """A run log time, stored in the server's local time, with its offset."""
    if not isinstance(value, _dt.datetime):
        return None
    return (value.astimezone() if value.tzinfo is None else value).isoformat(timespec="seconds")


def _loads(conn, project_dir: Path, answer: dict) -> list[tuple[Any, Any, str | None]]:
    """:func:`warehouse.last_sync` of every source behind ``answer``."""
    from havn.engine.ingest_sources import project_sources

    sources = {str(s).lower() for s in answer.get("sources") or []}
    return [warehouse.last_sync(conn, str(entry.get("script") or ""))
            for entry in project_sources(project_dir).values()
            if any(f"landing.{t}".lower() in sources for t in entry.get("tables") or [])]


def loaded_at(conn, project_dir: Path, answer: dict) -> Any:
    """When the data behind ``answer`` was loaded; with several sources, the one loaded longest ago."""
    times = [loaded for loaded, _, _ in _loads(conn, project_dir, answer)]
    return min(times) if times and None not in times else None


def built_at(conn, answer: dict) -> Any:
    stamps = [s for s in (warehouse.last_built(conn, m) for m in answer.get("models") or []) if s is not None]
    return max(stamps) if stamps else None


def current_checks(conn, project_dir: Path, answer: dict, metrics: dict) -> dict:
    """The answer's stored checks, made again when its models were built after them."""
    from havn.engine.wizard.parts import sources_now
    from havn.engine.wizard.reconcile import reconcile

    stored = answers.load_checks(project_dir, answer["slug"])
    built = answers.built_at(conn, list(answer.get("models") or []))
    if stored.get("checked_at") and stored.get("built_at") == built:
        return stored
    checks = reconcile(conn, answers.as_plan(answer), metrics, seed=str(answer.get("session_id") or answer["slug"]),
                       sources=sources_now(conn, project_dir))
    return answers.save_checks(project_dir, answer["slug"], checks, built=built)


def _standing(conn, project_dir: Path, answer: dict, metrics: dict, user: dict, locale: str, last: _dt.date | None = None,
              p: Period | None = None) -> dict:
    """The numbers of an answer without a period, with the day or the dates they are of; ``last`` is the day a report takes
    them at, and ``p`` the period of the report for one that is added up over it."""
    if p:
        own, stands, about = _within(answer, p.start, p.end), {"as_of": None}, p
    else:
        own, stands = _within(answer, None, None), answers.standing(conn, project_dir, answer, user, metrics=metrics)
        about = stands["about"] and Period(stands["about"][0].replace("year", "ytd"), stands["about"][1],
                                           add_months(stands["about"][1], MONTHS_IN[stands["about"][0]]))
    table, every = _table(conn, answer, metrics, user, project_dir, own, locale,
                          say_span(p.start, p.end, locale) if p else openings.when({"as_of": last} if last else stands, locale))
    return {"kind": "as_of", "as_of": stands["as_of"], "held": stands.get("held"), "held_before": stands.get("held_before"), "period": about.to_dict() if about else None,
            "value": _total(conn, answer, metrics, user, own),
            "picture": _picture(conn, answer, metrics, user, p, None, locale, project_dir), "table": table, "every": every}


def _figures(conn, project_dir: Path, answer: dict, metrics: dict, user: dict, p: Period, locale: str,
             loaded: Any) -> dict:
    """What the section says in numbers, or ``problem`` for why it cannot."""
    from havn.engine.dashboards import pictures
    from havn.engine.dashboards.forms import adds_up
    from havn.engine.wizard import budgeted

    answer = small_groups.guard(conn, project_dir, answer, user)
    if not answer["spec"].get("grain"):
        if within.follows(answer, metrics):
            return _standing(conn, project_dir, answer, metrics, user, locale, p=p)
        if last := stands_then(conn, project_dir, answer, p):
            with as_it_stood.on(project_dir, last):
                return {**_standing(conn, project_dir, answer, metrics, user, locale, last), "as_of": last, "period_end": True}
        return _standing(conn, project_dir, answer, metrics, user, locale)
    unit = _unit(conn, answer, metrics, user, p.end)
    out: dict[str, Any] = {"kind": "period", "by_week": unit == "week"}
    if unit != "week" and not (aligned(p.start, unit) and aligned(p.end, unit)):
        return {**out, "problem": "coarser", "grain": unit}
    step = "month" if unit == "week" else unit
    points = _buckets(conn, answer, metrics, user, step, None)
    if later := [d for d, _ in points if d >= p.end]:
        out["later"] = [later[0], add_months(later[-1], MONTHS_IN[step])]
        points = [x for x in points if x[0] < p.end]
    bounds = _held_in(conn, answer, metrics, user, p.start, p.end)
    out["value"] = _total(conn, answer, metrics, user, bounds)
    if points:
        covered = add_months(points[-1][0], MONTHS_IN[unit])
        out["data_until"] = add_months(covered, -1) if covered < p.end else None
        out["chart"] = _chart(answer, points, unit, p)
    if out["value"] is None:
        return out
    metric = metrics.get(str((answer["spec"].get("metrics") or [""])[0]))
    out["stands"] = pictures.stands_at(answer, metric, add_months(min(p.end, covered), -1), "month")
    out["budget"] = _against_budget(conn, answer, metrics, user, bounds, out["value"], locale)
    # How far one month was from its budget says nothing of how far another is.
    out["changes"] = [] if (out["budget"] or {}).get("deviates") else _changes(
        conn, answer, metrics, user, p, out["value"], points[0][0].replace(day=1), covered)
    out["picture"] = _picture(conn, answer, metrics, user, p, out.get("chart"), locale, project_dir)
    out["sums"] = [] if small_groups.RULE in answer else [str(m) for m in answer["spec"].get("metrics") or [] if adds_up(answer, metrics, str(m))]
    out["table"], out["every"] = _table(conn, answer, metrics, user, project_dir, bounds, locale, say_span(p.start, p.end, locale), out["changes"])
    if out["budget"] and out["table"] and not out["table"]["truncated"] and not any(c.get("hidden") for c in out["table"]["columns"]):
        if said := budgeted.counted(answer, metrics, [c["name"] for c in out["table"]["columns"]], out["table"]["rows"], locale):
            out["budget"]["note"] = said
    if isinstance(loaded, _dt.datetime):
        out["loaded_early"] = loaded.date() < p.end
    return out


def _checked_then(conn, project_dir: Path, answer: dict, metrics: dict, user: dict, day: _dt.date, locale: str) -> dict:
    """The checks of a number taken at the end of an earlier day: the answer's own controls, read as things stood then, and
    what the customers owe against their account in the ledger."""
    from havn.engine.wizard import hidden
    from havn.engine.wizard.copy import pick, t
    from havn.engine.wizard.figures import say_period

    out, when = [], say_period(day, "day", locale)

    def add(cid: str, label: str, left: Any, right: Any) -> None:
        left, right = rounded(left or 0, 2), rounded(right or 0, 2)
        same = abs(left - right) <= Decimal("0.01")
        shown = {"value": _fmt(right, locale)} if same else {"left": _fmt(left, locale), "right": _fmt(right, locale), "difference": _fmt(left - right, locale)}
        out.append({"id": cid, "label": f"{label} ({when})", "status": "pass" if same else "fail",
                    "detail": t("check.control_pass" if same else "check.warn_both", locale, **shown)})

    with as_it_stood.on(project_dir, day):
        for control in answer.get("controls") or []:
            name = str(control.get("metric") or answer["spec"]["metrics"][0])
            if control.get("of") or name not in answer["spec"]["metrics"]:
                continue
            one = {**answer, "spec": {**answer["spec"], "metrics": [name], "order_by": []}}
            got = answers.read_rows(conn, str(control["sql"]), user)["rows"]
            add(f"control_{control.get('id')}", pick(control.get("label"), locale) or str(control.get("id")),
                _total(conn, one, metrics, user, _within(answer, None, None)), got[0][0] if got else None)
        if as_it_stood.owes(project_dir, answer):
            left, right = as_it_stood.owed(conn, day)
            add("ledger_owed", t("check.ledger_owed", locale), left, right)
    if answers.is_limited(conn, project_dir, answers.relations_behind(answer), user) or hidden.of_answer(conn, project_dir, answer, {}):
        out = [{k: c[k] for k in ("id", "label", "status")} for c in out]
    return {"checks": out, "checked_at": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")}


def stands_then(conn, project_dir: Path, answer: dict, p: Period) -> _dt.date | None:
    """The last day of ``p``, for an answer about a moment that a report takes then, else None."""
    last = p.end - _dt.timedelta(days=1)
    # A period that is not over has no end to stand at yet.
    return last if last < workspace_today(None) and as_it_stood.follows(conn, project_dir, answer) else None


def over_the_period(answer: dict, metrics: dict, p: Period, locale: str) -> dict | None:
    """``answer`` with the rows behind it cut to the report's period, for a number added up over it, else None."""
    if not within.follows(answer, metrics):
        return None
    p = _named(answer) or p
    return within.between(answer, metrics, p.start, p.end, say_span(p.start, p.end, locale))


def opens(answer: dict, section: dict, p: Period) -> dict | None:
    """What a reader who presses a number in the section is shown the rows of, see ``ReportSection.drill`` on the page."""
    drill, grain = answer.get("drill") or {}, answer["spec"].get("grain")
    if not drill.get("sql") or section.get("problem") or section["kind"] == "tile":
        return None
    p, params = period_of(section, p), [str(x) for x in drill.get("params") or []]

    def begins(start: _dt.date, end: _dt.date) -> str | None:
        """The first day of the one step of the answer from ``start`` to ``end``: its rows are asked for a step at a time."""
        return start.isoformat() if grain in ("month", "quarter", "year") and aligned(start, grain) and add_months(start, MONTHS_IN[grain]) == end else None

    was = {f"was_{c['kind']}": begins(_day(c["period"]["start"]), _day(c["period"]["end"])) for c in section.get("changes") or []}
    return {"params": params, "opens": answers.opens(answer), "period": begins(p.start, p.end),
            "was": {name: day for name, day in was.items() if day and "period" in params}}


def _named(answer: dict) -> Period | None:
    """The month, quarter or year the answer's own title names: its number is of that one in every report."""
    from havn.engine.wizard.copy import pick
    from havn.engine.wizard.fixed_dates import the_time

    found = the_time(pick(answer.get("title"), "nb")) if answer["spec"].get("grain") else None
    return Period(found[0].replace("year", "ytd"), *found[1:]) if found and found[0] != "day" else None


def period_of(section: dict, p: Period) -> Period:
    """The period a section is about: its own where its title names one, else the report's."""
    own = section.get("period")
    return Period(own["kind"], _day(own["start"]), _day(own["end"])) if own else p


def section(conn, project_dir: Path, answer: dict, metrics: dict, user: dict, p: Period, locale: str) -> dict:
    """One answer in period ``p``, read as ``user``."""
    from havn.engine.dashboards import pictures
    from havn.engine.dashboards.look import of_answer
    from havn.engine.masking_rewriter import MaskedColumnAccessError
    from havn.engine.wizard.copy import pick
    from havn.engine.wizard import money
    from havn.engine.wizard.fixed_dates import without_another_time
    from havn.engine.wizard.plan import caveat_now, column_labels, scope, summary_of

    loaded, own = loaded_at(conn, project_dir, answer), _named(answer)
    p, own = own or p, own if own and own != p else None
    metric = str((answer["spec"].get("metrics") or [""])[0])
    counts = money.first(answer, metrics, locale, project_dir)
    out: dict[str, Any] = {
        "slug": answer["slug"], "title": pick(answer.get("title"), locale), "metric": metric,
        "label": column_labels(answer, locale).get(metric.lower()), "unit": counts,
        "caveat": caveat_now(conn, answer, metrics, user, locale, p.start, p.end), "about": report_layout.in_short(without_another_time(summary_of(answer, locale), answer, p.start, p.end)),
        "asks_which": pictures.asks_which(answer), "called": pictures.called(answer, locale, metrics, counts=counts),
        "among": scope(answer, locale),
        "kind": "period" if answer["spec"].get("grain") else "as_of",
        "value": None, "changes": [], "chart": None, "picture": None, "look": money.look(of_answer(answer), answer, metrics, locale), "table": None, "problem": None,
        "every": None, "budget": None, "by_model": answer.get("origin") == "model",
        "data_until": None, "as_of": None, "stands": None, "held": None, "held_before": None, "period": own.to_dict() if own else None,
        "loaded_early": False, "later": None, "by_week": False, "limited": False, "checks": [], "checked_at": None,
        "loaded_at": _stamp(loaded), "built_at": _stamp(built_at(conn, answer)),
        "relations": sorted(answers.relations_behind(answer)),
    }
    try:
        out.update(_figures(conn, project_dir, answer, metrics, user, p, locale, loaded))
        if out["table"] and (opening := out["table"].pop("opening", None)):
            out.update(opening=opening, asks_which=False)
        out["limited"] = answers.is_limited(conn, project_dir, out["relations"], user)
    except (MaskedColumnAccessError, _Unreadable):
        out.update(problem="hidden", limited=True)
    except Exception:  # noqa: BLE001 - the rest of the report still shows; the reason is logged for the engineer
        logger.warning("Answer %s cannot be shown in a report", answer["slug"], exc_info=True)
        out["problem"] = "failed"
    if out["problem"] is None:
        try:
            if out.get("period_end"):
                out.update(_checked_then(conn, project_dir, answer, metrics, user, out["as_of"], locale))
                return _finished(out)
            stored = current_checks(conn, project_dir, answer, metrics)
            out["checks"] = answers.shown_checks(conn, project_dir, stored.get("checks") or [], answer, user, locale,
                                                 p.start if out["kind"] == "period" else None)
            out["checked_at"] = stored.get("checked_at")
        except Exception:  # noqa: BLE001 - no checks are shown, and the report says that it was not checked
            logger.warning("Answer %s could not be checked for a report", answer["slug"], exc_info=True)
    return _finished(out)


def _finished(out: dict) -> dict:
    """A section with plain values in it, as it is stored and sent."""
    from havn.engine.wizard.flows.new_question import _json_value, _plain

    if out["chart"]:
        out["chart"]["points"] = [[_json_value(d), _json_value(v)] for d, v in out["chart"]["points"]]
    out["picture"] = _plain(out["picture"])
    for change in out["changes"]:
        change.update({k: _json_value(change[k]) for k in ("value", "difference")})
    return {**out, "value": _json_value(out["value"]), "data_until": _json_value(out["data_until"]),
            "as_of": _json_value(out["as_of"]), "stands": _json_value(out["stands"]), **{k: out[k] and [_json_value(d) for d in out[k]] for k in ("held", "held_before")}}


# ---------------------------------------------------------------------------
# The whole report
# ---------------------------------------------------------------------------


def report_period(report: dict) -> Period:
    return Period(report["period_kind"], report["period_start"], report["period_end"])


def _same_words(conn, project_dir: Path, sections: list[dict], metrics: dict, user: dict, p: Period, locale: str) -> None:
    """Puts what is not the same number as one with its name further up beside what the section leaves out."""
    from havn.engine.wizard import definitions

    shown = []
    for s in (s for s in sections if s.get("problem") is None and not report_tiles.is_tile(s["slug"])):
        own = period_of(s, p)
        shown.append({"answer": answers.load_answer(project_dir, s["slug"]), "start": own.start, "end": own.end})
    try:
        said = definitions.in_report(conn, project_dir, shown, metrics, user, locale)
    except Exception:  # noqa: BLE001 - the figures are what the report is for
        logger.warning("The numbers with one name were not compared", exc_info=True)
        return
    for s in sections:
        if more := said.get(s["slug"]):
            s["caveat"] = " ".join(filter(None, [s.get("caveat"), more]))


def content(conn, project_dir: Path, report: dict, metrics: dict, user: dict, locale: str) -> dict:
    """The report as it stands now: the words of ``report`` and figures read as ``user``."""
    p = report_period(report)
    comments = report.get("comments") or {}
    sections, later, made_of = [], [], []
    for slug in report["answers"]:
        try:
            if report_tiles.is_tile(slug):
                got = report_tiles.section(conn, project_dir, slug, user, p, locale)
            else:
                made_of.append(answers.load_answer(project_dir, slug))
                got = section(conn, project_dir, made_of[-1], metrics, user, p, locale)
        except KeyError:
            got = {"slug": slug, "title": slug, "problem": "deleted", "relations": [], "checks": [], "limited": False}
        got["comment"] = comments.get(slug) or ""
        after = got.pop("later", None)
        if after and not got.get("period"):
            later.append(after)
        sections.append(got)
    _same_words(conn, project_dir, sections, metrics, user, p, locale)
    return {"title": report["title"], "company": report["company"], "period": p.to_dict(),
            "summary": report.get("summary") or "", "locale": locale, "sections": sections,
            "later": _later(later),
            "samples": samples.behind(project_dir, made_of, locale),
            "refresh_failed": refresh_failed(conn, project_dir, report)}


def _later(found: list[list[_dt.date]]) -> dict | None:
    """The months after the report's period that the data has numbers for, from the first to the last."""
    if not found:
        return None
    start, end = min(x[0] for x in found), max(x[1] for x in found)
    return {"start": start.isoformat(), "end": end.isoformat()}


def refresh_failed(conn, project_dir: Path, report: dict) -> dict | None:
    """The scheduled load that did not finish, until the sources have loaded and the models are built after it."""
    if report.get("refresh_status") in (None, "success"):
        return None
    at = _dt.datetime.fromisoformat(report["refresh_at"])
    loads, builds = [], []
    for slug in report["answers"]:
        try:
            a = answers.load_answer(project_dir, slug)
        except KeyError:
            continue
        loads += _loads(conn, project_dir, a)
        builds.append(built_at(conn, a))
    if (builds and None not in builds and min(b.astimezone() for b in builds) > at
            and all(status == "success" for _, _, status in loads)):
        return None
    known = [loaded for loaded, _, _ in loads if loaded is not None]
    return {"at": report["refresh_at"], "loaded_at": _stamp(min(known)) if known else None}


def digest(shown: dict) -> str:
    """A name for the figures in ``shown``: the same as long as no number, row or check changes."""
    keys = ("slug", "value", "changes", "chart", "picture", "table", "problem", "limited")
    kept = [{**{k: s.get(k) for k in keys}, **({"tile": s["tile"]} if s.get("tile") else {}), "checks": [(c["id"], c["status"]) for c in s["checks"]]}
            for s in shown["sections"]]
    return hashlib.sha256(json.dumps([shown["period"], kept], sort_keys=True, default=str).encode()).hexdigest()[:32]


def revised(versions: list[dict], version: int | None = None) -> dict | None:
    """Which version of a report it is and when the first was prepared, for one that was prepared more than once."""
    number = version or max((v["version"] for v in versions), default=1)
    return {"number": number, "first": min(versions, key=lambda v: v["version"])["prepared_at"]} if number > 1 and versions else None


#: Of a tile or a page, what is a number on it.
_NUMBERS = ("value", "bars", "points", "rows", "result")


def _plainly(value: Any) -> Any:
    """``value`` to compare with one that has been stored. The last digits of a sum can differ from one reading to the next."""
    if isinstance(value, dict):
        return {k: _plainly(value[k]) for k in _NUMBERS if value.get(k) is not None}
    if isinstance(value, (list, tuple)):
        return [_plainly(v) for v in value]
    return float(f"{value:.9g}") if _is_number(value) else None if value is None else str(value)


def same_figures(was: Any, now: Any) -> bool:
    """Whether two readings of a tile, or of the figure and rows of an answer, have the same numbers. The rows may stand in another order."""
    was, now = _plainly(was), _plainly(now)
    if isinstance(was, dict) and isinstance(now, dict):
        if ("***" in repr(was)) != ("***" in repr(now)):
            # The names have been hidden or shown in between, which is no change of the numbers.
            return was.get("value") == now.get("value")
        for x in (was, now):
            for k in ("rows", "bars"):
                x[k] = sorted(x.get(k) or [], key=repr)
    return was == now


def _numbers_of(section: dict) -> dict:
    return section["tile"] if section.get("tile") else {"value": section.get("value"), "rows": (section.get("table") or {}).get("rows")}


def moved_since(conn, project_dir: Path, report: dict, metrics: dict) -> bool:
    """Whether a ready report would have other numbers if it was prepared now, read as whoever prepared it.

    Without that account there is only the time the models were built to go by.
    """
    from havn.engine.governance.viewer import on_page
    from havn.engine.wizard.meeting_schedule import account

    user = account(conn, report["prepared_by"])
    if user is None:
        return newer_data(conn, project_dir, report)
    user = on_page(user)
    was = {s["slug"]: s for s in report["content"]["sections"] if s.get("problem") is None}
    now = own_part(conn, project_dir, report, set(was), metrics, user, report["content"]["locale"])
    laid = report_layout.laid_out({**report["content"], "sections": list(now.values())}, report["choices"], draft=False)["sections"]
    return any(not same_figures(_numbers_of(was[s["slug"]]), _numbers_of(s)) for s in laid)


def newer_data(conn, project_dir: Path, report: dict) -> bool:
    """Whether a model behind a ready report was built after it was prepared."""
    prepared = _dt.datetime.fromisoformat(report["prepared_at"])
    for slug in report["answers"]:
        try:
            built = built_at(conn, {"models": report_tiles.relations(conn, project_dir, slug)} if report_tiles.is_tile(slug)
                             else answers.load_answer(project_dir, slug))
        except KeyError:
            continue
        if built is not None and built.astimezone() > prepared:
            return True
    return False


def withheld(conn, project_dir: Path, report: dict, user: dict) -> set[str]:
    """The answers in a ready report that ``user`` may not read in full.

    Its figures were read by whoever prepared it. Someone a policy limits on
    the tables behind an answer would otherwise see through it here.
    """
    own = report.get("prepared_by") == user.get("username")
    return {s["slug"] for s in report["content"]["sections"]
            if not (own and s.get("limited"))
            and (answers.is_limited(conn, project_dir, s.get("relations") or [], user) or "*" in (s.get("relations") or []) and not own)}


def own_part(conn, project_dir: Path, report: dict, slugs: set[str], metrics: dict, user: dict, locale: str) -> dict[str, dict]:
    """``{slug: section}`` for those of ``slugs`` that ``user`` has a figure of, read now over the rows they may see.

    The words people wrote come from the whole figures, and are left out.
    """
    p, out = report_period(report), {}
    for slug in slugs:
        try:
            got = (report_tiles.section(conn, project_dir, slug, user, p, locale) if report_tiles.is_tile(slug)
                   else section(conn, project_dir, answers.load_answer(project_dir, slug), metrics, user, p, locale))
        except KeyError:
            continue
        got.pop("later", None)
        if got.get("problem") is None and (got.get("value") is not None or got.get("tile")):
            out[slug] = {**got, "comment": "", "yours": True, "limited": False}
    return out


def public_section(s: dict, *, hide: bool = False) -> dict:
    """A section as a reader gets it: without the names of the tables behind it and the names in its words."""
    if hide:
        return {"slug": s["slug"], "title": s["title"], "problem": "withheld", "checks": [], "comment": "",
                "limited": False}
    gone = ("relations", "named", "columns_read", "every", "table_off", "columns_off", "sums", "cut_short", *(("table",) if s.get("table_off") else ()))
    out = {k: v for k, v in s.items() if k not in gone}
    if out.get("table") and s.get("columns_off"):
        kept = [i for i, c in enumerate(out["table"]["columns"]) if c["name"] not in s["columns_off"]]
        out["table"] = {**out["table"], "columns": [out["table"]["columns"][i] for i in kept], "rows": [[r[i] for i in kept] for r in out["table"]["rows"]]}
    if s.get("figure_off") and not s.get("changes") and not s.get("budget"):
        out["value"] = None
    return out


def name_pattern(names) -> re.Pattern[str]:
    """Finds each of ``names`` as whole words, the longest first."""
    return re.compile("|".join(rf"(?<!\w){re.escape(n)}(?!\w)" for n in sorted(names, key=len, reverse=True)) or r"(?!)")


def for_link(conn, project_dir: Path, content: dict, metrics: dict, names_shown: bool | None = None) -> dict:
    """The words and the public sections of a prepared report as whoever has a link gets them.

    ``names_shown`` is the sender's choice, None for a link made before there
    was one. Then a name masked in a section's table is masked in the words
    people wrote too. Otherwise their words stand, and ``hidden`` says which
    names were taken out of the figures, for the sender. A summary written from
    a section the reader does not get goes with it.
    """
    sections = [report_layout.numbered(masked_for_link(conn, project_dir, s, metrics, bool(names_shown)), content["locale"])
                for s in content["sections"]]
    names: set[str] = set()
    for was, s in zip(content["sections"], sections):
        table = s.get("table") or {"columns": []}
        for i, c in enumerate(table["columns"]):
            if c.get("hidden"):
                names |= {r[i] for r in was["table"]["rows"] if isinstance(r[i], str)}
        for column, found in (was.get("named") or {}).items():
            if s["problem"] == "withheld" or any(c["name"] == column and c.get("hidden") for c in table["columns"]):
                names |= set(found)
    names = {n for n in names if n.strip() and not n.startswith("***")}
    said = name_pattern(names)
    words = said if names_shown is None else name_pattern(())
    gone = {s["slug"] for s in sections if s["problem"] == "withheld"}
    return {"summary": "" if gone & set(content.get("summary_from") or []) else words.sub("***", content["summary"]),
            "hidden": sorted(names),
            "sections": [public_section({**s, "comment": words.sub("***", s["comment"]),
                                         **({"about": words.sub("***", s["about"])} if s.get("about") else {}),
                                         **({"notes": [words.sub("***", n) for n in s["notes"]]} if s.get("notes") else {}),
                                         **({"caveat": said.sub("***", s["caveat"])} if s.get("caveat") else {})}) for s in sections]}


def masked_for_link(conn, project_dir: Path, s: dict, metrics: dict, names_shown: bool = False) -> dict:
    """A section as whoever has a link to the report gets it: with every mask that a viewer without a name has,
    or with ``names_shown`` only those such a viewer has on a page of the simple view.

    The figures were read by whoever prepared the report, who may be exempt
    from a mask, and the simple view shows people the columns a language model
    may not see. A chart by a masked name goes, since all its bars would have
    the same one. A number calculated from a masked column takes the section
    with it.
    """
    import sqlglot
    from sqlglot import exp

    from havn.engine.ai.gate import give_away

    if "relations" not in s:
        return s
    relations = {str(r).lower() for r in s["relations"]}
    masks = answers.policies_for(conn, project_dir, links.reader(names_shown)).masks
    masked = {(r, c) for r, c in ((f"{p['schema_name']}.{p['table_name']}".lower(), p["column_name"].lower()) for p in masks)
              if r in relations}
    if s.get("tile"):
        # What a query of its own does with a hidden column cannot be told from here.
        read = set(s["columns_read"])
        return public_section(s, hide=True) if "*" in relations or masked and ("*" in read or {c for _, c in masked} & read) else s
    if not masked:
        return s
    metric = metrics.get(s.get("metric") or "")
    if s.get("value") is not None:
        if metric is None:
            return public_section(s, hide=True)
        read = {c.name.lower() for c in sqlglot.parse_one(metric.measure, read="duckdb").find_all(exp.Column)}
        if any((metric.model.lower(), c) in masked for c in read):
            return public_section(s, hide=True)
    table = s.get("table")
    if not table:
        return s
    names = {c for _, c in masked}
    starred = {c["name"] for c in table["columns"] if c["name"].lower() in names}
    if not starred:
        return s
    starred |= give_away([c["name"] for c in table["columns"]], starred)
    at = {i for i, c in enumerate(table["columns"]) if c["name"] in starred}
    # The colours a chart was asked for are kept by the names they are for.
    return {**s, "picture": None, "look": None, **{k: None for k in ("said", "opening") if s.get(k)}, "table": {**table,
                           "columns": [{**c, "hidden": True} if i in at else c for i, c in enumerate(table["columns"])],
                           "rows": [["***" if i in at and v is not None else v for i, v in enumerate(r)] for r in table["rows"]]}}


def offered_answers(project_dir: Path, locale: str, conn=None) -> list[dict]:
    """The saved answers in the order a new report has them, with the ones already ticked.

    Totals per period come first, then the ones split by something, then the
    ones that stand as of a date. An answer whose checks failed is offered
    without a tick. ``stands`` is ``end`` for one without a period that is
    taken at the end of the report's, ``own`` for one whose name has a day and
    ``period`` for one that is added up over the report's period.
    """
    from havn.engine.semantic import load_metrics
    from havn.engine.wizard import fixed_dates
    from havn.engine.wizard.copy import pick

    metrics = load_metrics(project_dir)[0]

    def stands(a: dict) -> str:
        if within.follows(a, metrics):
            return "period"
        if fixed_dates.names_a_time(*fixed_dates.asked_in(a)):
            return "own"
        return "end" if conn is not None and as_it_stood.follows(conn, project_dir, a) else "now"

    out = []
    for a in answers.list_answers(project_dir):
        spec = a.get("spec") or {}
        stored = answers.load_checks(project_dir, a["slug"]).get("checks") or []
        out.append({"slug": a["slug"], "title": pick(a.get("title"), locale),
                    "kind": "period" if spec.get("grain") else "as_of", "split": bool(spec.get("dimensions")),
                    **({} if spec.get("grain") else {"stands": stands(a)}),
                    "failed": any(c.get("status") == "fail" for c in stored)})
    out.sort(key=lambda a: (a["kind"] == "as_of", a["split"]))
    for a in out:
        a["selected"] = not a["failed"] and sum(x.get("selected", False) for x in out) < PRESELECTED
    return out
