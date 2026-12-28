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

from havn.engine.wizard import answers, warehouse
from havn.engine.wizard.periods import MONTHS_IN, Period, add_months, aligned, compared_with

logger = logging.getLogger("havn.wizard.meeting")

#: Rows of the short table or the bars under a figure, when the question named no number.
TABLE_ROWS = 10
#: Months a chart goes back, counted from the period's end.
CHART_MONTHS = 24
MAX_ANSWERS = 20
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


def _read(conn, spec, metrics: dict, user: dict) -> dict:
    from havn.engine.ai.spec import compile_spec

    return answers.read_rows(conn, compile_spec(spec, metrics), user)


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
    rows = _read(conn, spec, metrics, user)["rows"]
    value = rows[0][-1] if rows else None
    if value is not None and not _is_number(value):
        raise _Unreadable()
    return value


def _day(value: Any) -> _dt.date:
    return value if type(value) is _dt.date else _dt.date.fromisoformat(str(value)[:10])


def _buckets(conn, answer: dict, metrics: dict, user: dict, grain: str, end: _dt.date) -> list[tuple[_dt.date, Any]]:
    """The first number per ``grain`` up to ``end``, oldest first, periods without a number left out."""
    from havn.engine.ai.spec import OrderTerm

    spec = _spec(answer, dimensions=[], grain=grain, order_by=[OrderTerm(grain, "desc")], **_within(answer, None, end))
    spec.metrics = spec.metrics[:1]
    rows = _read(conn, spec, metrics, user)["rows"]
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
                    # A share of zero or of a loss says nothing.
                    "percent": float(diff) / float(was) * 100 if was > 0 else None})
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


def _picture(conn, answer: dict, metrics: dict, user: dict, p: Period | None, chart: dict | None, locale: str) -> dict | None:
    """The answer's own chart when it shows more than one number over time: several of them, a split, or bars per name."""
    from havn.engine.dashboards import forms, pictures
    from havn.engine.dashboards.look import of_answer
    from havn.engine.dashboards.tiles import Reader, Unreadable
    from havn.engine.dashboards.windows import Range

    form = forms.default_form(answer, metrics)
    if form in ("figure", "table"):
        return None
    reader, r, grain = Reader(conn, answer, metrics, user, locale=locale), Range(p.start, p.end) if p else None, None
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


def _table(conn, answer: dict, metrics: dict, user: dict, project_dir: Path, bounds: dict, locale: str) -> dict | None:
    """The first rows of the answer in the period, largest first unless the answer has its own order."""
    from havn.engine.ai.spec import OrderTerm, compile_spec
    from havn.engine.dashboards.forms import cut, ends
    from havn.engine.wizard.flows.new_question import table_payload
    from havn.engine.wizard.plan import column_labels

    spec = _spec(answer, grain=None, **bounds)
    if not spec.dimensions and len(spec.metrics) < 2:
        return None
    grain = answer["spec"].get("grain")
    spec.order_by = [o for o in spec.order_by if o.field != grain] or [OrderTerm(spec.metrics[0])]
    sql = compile_spec(spec, metrics)
    got = answers.read_rows(conn, sql, user)
    got["masked"] = answers.masked_columns(conn, project_dir, sql, got["columns"], user)
    got["rows"] = cut(got["rows"], ends(answer, len(got["rows"]), "own" if spec.order_by[0].field in spec.dimensions else "desc", TABLE_ROWS))
    return table_payload(got, column_labels(answer, locale), answer.get("numbered")) if got["rows"] else None


def _stamp(value: Any) -> str | None:
    """A run log time, stored in the server's local time, with its offset."""
    if not isinstance(value, _dt.datetime):
        return None
    return (value.astimezone() if value.tzinfo is None else value).isoformat(timespec="seconds")


def _loads(conn, project_dir: Path, answer: dict) -> list[tuple[Any, Any, str | None]]:
    """:func:`warehouse.last_sync` of every source behind ``answer``."""
    from havn.engine.wizard.flows.new_source import connections

    sources = {str(s).lower() for s in answer.get("sources") or []}
    return [warehouse.last_sync(conn, str(entry.get("script") or ""))
            for entry in connections(project_dir).values()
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


def _figures(conn, project_dir: Path, answer: dict, metrics: dict, user: dict, p: Period, locale: str,
             loaded: Any) -> dict:
    """What the section says in numbers, or ``problem`` for why it cannot."""
    if not answer["spec"].get("grain"):
        own = _within(answer, None, None)
        return {"kind": "as_of", "as_of": answers.as_of(conn, answer, user), "value": _total(conn, answer, metrics, user, own),
                "picture": _picture(conn, answer, metrics, user, None, None, locale),
                "table": _table(conn, answer, metrics, user, project_dir, own, locale)}
    unit = _unit(conn, answer, metrics, user, p.end)
    out: dict[str, Any] = {"kind": "period", "by_week": unit == "week"}
    if unit != "week" and not (aligned(p.start, unit) and aligned(p.end, unit)):
        return {**out, "problem": "coarser", "grain": unit}
    points = _buckets(conn, answer, metrics, user, "month" if unit == "week" else unit, p.end)
    bounds = _held_in(conn, answer, metrics, user, p.start, p.end)
    out["value"] = _total(conn, answer, metrics, user, bounds)
    if points:
        covered = add_months(points[-1][0], MONTHS_IN[unit])
        out["data_until"] = add_months(covered, -1) if covered < p.end else None
        out["chart"] = _chart(answer, points, unit, p)
    if out["value"] is None:
        return out
    out["changes"] = _changes(conn, answer, metrics, user, p, out["value"], points[0][0].replace(day=1), covered)
    out["picture"] = _picture(conn, answer, metrics, user, p, out.get("chart"), locale)
    out["table"] = _table(conn, answer, metrics, user, project_dir, bounds, locale)
    if isinstance(loaded, _dt.datetime):
        out["loaded_early"] = loaded.date() < p.end
    return out


def section(conn, project_dir: Path, answer: dict, metrics: dict, user: dict, p: Period, locale: str) -> dict:
    """One answer in period ``p``, read as ``user``."""
    from havn.engine.dashboards.look import of_answer
    from havn.engine.masking_rewriter import MaskedColumnAccessError
    from havn.engine.wizard.copy import pick
    from havn.engine.wizard.flows.new_question import _json_value, _plain
    from havn.engine.wizard.plan import column_labels, unit

    loaded = loaded_at(conn, project_dir, answer)
    metric = str((answer["spec"].get("metrics") or [""])[0])
    out: dict[str, Any] = {
        "slug": answer["slug"], "title": pick(answer.get("title"), locale), "metric": metric,
        "label": column_labels(answer, locale).get(metric.lower()), "unit": unit(answer, locale),
        "kind": "period" if answer["spec"].get("grain") else "as_of",
        "value": None, "changes": [], "chart": None, "picture": None, "look": of_answer(answer) or None, "table": None, "problem": None,
        "data_until": None, "as_of": None,
        "loaded_early": False, "by_week": False, "limited": False, "checks": [], "checked_at": None,
        "loaded_at": _stamp(loaded), "built_at": _stamp(built_at(conn, answer)),
        "relations": sorted(answers.relations_behind(answer)),
    }
    try:
        out.update(_figures(conn, project_dir, answer, metrics, user, p, locale, loaded))
        out["limited"] = answers.is_limited(conn, project_dir, out["relations"], user)
    except (MaskedColumnAccessError, _Unreadable):
        out.update(problem="hidden", limited=True)
    except Exception:  # noqa: BLE001 - the rest of the report still shows; the reason is logged for the engineer
        logger.warning("Answer %s cannot be shown in a report", answer["slug"], exc_info=True)
        out["problem"] = "failed"
    if out["problem"] is None:
        try:
            stored = current_checks(conn, project_dir, answer, metrics)
            out["checks"] = answers.shown_checks(conn, project_dir, stored.get("checks") or [], answer, user, locale)
            out["checked_at"] = stored.get("checked_at")
        except Exception:  # noqa: BLE001 - no checks are shown, and the report says that it was not checked
            logger.warning("Answer %s could not be checked for a report", answer["slug"], exc_info=True)
    if out["chart"]:
        out["chart"]["points"] = [[_json_value(d), _json_value(v)] for d, v in out["chart"]["points"]]
    out["picture"] = _plain(out["picture"])
    for change in out["changes"]:
        change.update({k: _json_value(change[k]) for k in ("value", "difference")})
    return {**out, "value": _json_value(out["value"]), "data_until": _json_value(out["data_until"]),
            "as_of": _json_value(out["as_of"])}


# ---------------------------------------------------------------------------
# The whole report
# ---------------------------------------------------------------------------


def report_period(report: dict) -> Period:
    return Period(report["period_kind"], report["period_start"], report["period_end"])


def content(conn, project_dir: Path, report: dict, metrics: dict, user: dict, locale: str) -> dict:
    """The report as it stands now: the words of ``report`` and figures read as ``user``."""
    p = report_period(report)
    comments = report.get("comments") or {}
    sections = []
    for slug in report["answers"]:
        try:
            got = section(conn, project_dir, answers.load_answer(project_dir, slug), metrics, user, p, locale)
        except KeyError:
            got = {"slug": slug, "title": slug, "problem": "deleted", "relations": [], "checks": [], "limited": False}
        got["comment"] = comments.get(slug) or ""
        sections.append(got)
    return {"title": report["title"], "company": report["company"], "period": p.to_dict(),
            "summary": report.get("summary") or "", "locale": locale, "sections": sections,
            "refresh_failed": refresh_failed(conn, project_dir, report)}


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
    kept = [{**{k: s.get(k) for k in keys}, "checks": [(c["id"], c["status"]) for c in s["checks"]]}
            for s in shown["sections"]]
    return hashlib.sha256(json.dumps([shown["period"], kept], sort_keys=True, default=str).encode()).hexdigest()[:32]


def newer_data(conn, project_dir: Path, report: dict) -> bool:
    """Whether a model behind a ready report was built after it was prepared."""
    prepared = _dt.datetime.fromisoformat(report["prepared_at"])
    for slug in report["answers"]:
        try:
            built = built_at(conn, answers.load_answer(project_dir, slug))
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
            if not (own and s.get("limited")) and answers.is_limited(conn, project_dir, s.get("relations") or [], user)}


def public_section(s: dict, *, hide: bool = False) -> dict:
    """A section as a reader gets it: without the names of the tables behind it and the names in its words."""
    if hide:
        return {"slug": s["slug"], "title": s["title"], "problem": "withheld", "checks": [], "comment": "",
                "limited": False}
    return {k: v for k, v in s.items() if k not in ("relations", "named")}


def name_pattern(names) -> re.Pattern[str]:
    """Finds each of ``names`` as whole words, the longest first."""
    return re.compile("|".join(rf"(?<!\w){re.escape(n)}(?!\w)" for n in sorted(names, key=len, reverse=True)) or r"(?!)")


def for_link(conn, project_dir: Path, content: dict, metrics: dict) -> dict:
    """The words and the public sections of a prepared report as whoever has a link gets them.

    A name masked in a section's table is masked in the words too, and a
    summary written from a section the reader does not get goes with it.
    """
    sections = [masked_for_link(conn, project_dir, s, metrics) for s in content["sections"]]
    names: set[str] = set()
    for was, s in zip(content["sections"], sections):
        table = s.get("table") or {"columns": []}
        for i, c in enumerate(table["columns"]):
            if c.get("hidden"):
                names |= {r[i] for r in was["table"]["rows"] if isinstance(r[i], str)}
        for column, found in (was.get("named") or {}).items():
            if s["problem"] == "withheld" or any(c["name"] == column and c.get("hidden") for c in table["columns"]):
                names |= set(found)
    said = name_pattern({n for n in names if n.strip()})
    gone = {s["slug"] for s in sections if s["problem"] == "withheld"}
    return {"summary": "" if gone & set(content.get("summary_from") or []) else said.sub("***", content["summary"]),
            "sections": [public_section({**s, "comment": said.sub("***", s["comment"])}) for s in sections]}


def masked_for_link(conn, project_dir: Path, s: dict, metrics: dict) -> dict:
    """A section as whoever has a link to the report gets it: with every mask that a viewer without a name has.

    The figures were read by whoever prepared the report, who may be exempt
    from a mask, and the simple view shows people the columns a language model
    may not see. A chart by a masked name goes, since all its bars would have
    the same one. A number calculated from a masked column takes the section
    with it.
    """
    import sqlglot
    from sqlglot import exp

    if "relations" not in s:
        return s
    relations = {str(r).lower() for r in s["relations"]}
    masks = answers.policies_for(conn, project_dir, {"username": "link", "role": "viewer"}).masks
    masked = {(r, c) for r, c in ((f"{p['schema_name']}.{p['table_name']}".lower(), p["column_name"].lower()) for p in masks)
              if r in relations}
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
    at = {i for i, c in enumerate(table["columns"]) if c["name"].lower() in names}
    if not at:
        return s
    # The colours a chart was asked for are kept by the names they are for.
    return {**s, "picture": None, "look": None, "table": {**table,
                           "columns": [{**c, "hidden": True} if i in at else c for i, c in enumerate(table["columns"])],
                           "rows": [["***" if i in at and v is not None else v for i, v in enumerate(r)] for r in table["rows"]]}}


def offered_answers(project_dir: Path, locale: str) -> list[dict]:
    """The saved answers in the order a new report has them, with the ones already ticked.

    Totals per period come first, then the ones split by something, then the
    ones that stand as of a date. An answer whose checks failed is offered
    without a tick.
    """
    from havn.engine.wizard.copy import pick

    out = []
    for a in answers.list_answers(project_dir):
        spec = a.get("spec") or {}
        stored = answers.load_checks(project_dir, a["slug"]).get("checks") or []
        out.append({"slug": a["slug"], "title": pick(a.get("title"), locale),
                    "kind": "period" if spec.get("grain") else "as_of", "split": bool(spec.get("dimensions")),
                    "failed": any(c.get("status") == "fail" for c in stored)})
    out.sort(key=lambda a: (a["kind"] == "as_of", a["split"]))
    for a in out:
        a["selected"] = not a["failed"] and sum(x.get("selected", False) for x in out) < PRESELECTED
    return out
