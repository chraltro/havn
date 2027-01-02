"""The large number of a tile, what it is compared with, and what is drawn under it.

:func:`figure_of_tile` reads through a :class:`.reader.Reader` and says everything in numbers, dates and short words. What the tile is
called and how it looks is decided in :mod:`.tiles`.
"""

from __future__ import annotations

import datetime as _dt
from pathlib import Path
from typing import Any

from havn.engine.dashboards import chart_rows, naming, numbered, pictures
from havn.engine.dashboards.forms import SPLITS, adds_up, cut, default_form, drawn_metrics, ends, metrics_of, names_of
from havn.engine.dashboards.reader import TILE_ROWS, Reader, Unreadable, day_after, filled_in, those_inside
from havn.engine.dashboards.windows import (
    BOOK_YEARS,
    DAYS,
    Range,
    Window,
    applies,
    on_buckets,
    shown_in,
    widened,
    year_window,
)
from havn.engine.wizard.numbers import (
    against_budget,
    coverage,
    missing_budget,
    money,
    openings,
    own_words,
    shown_period,
    small_groups,
)
from havn.engine.wizard.numbers.coverage import named
from havn.engine.wizard.numbers.figures import percent_of
from havn.engine.wizard.numbers.periods import MONTHS_IN, add_months, aligned
from havn.engine.wizard.saved import answers

#: More points than this are read in a longer step.
MAX_POINTS = 62
#: Points before the newest one on a tile the period does not reach.
FREE_POINTS = 24
_COARSER = {"day": ("week", "month"), "week": ("month",)}


def _change(kind: str, now: Any, before: Any, r_now: Range, r_then: Range) -> dict | None:
    if now is None or before is None:
        return None
    return {"kind": kind, "difference": now - before, "previous": before,
            "percent": percent_of(now - before, before),
            "now": [r_now.start, r_now.end], "then": [r_then.start, r_then.end]}


def _newest(reader: Reader, history: list[tuple[_dt.date, Any]], grain: str, today: _dt.date) -> dict:
    """The newest number, as on the answer's own page.

    A year or a quarter that is still running is not held against a whole one: that would look like a fall.
    """
    at, value = history[-1]
    # The range goes with the figure, so that a split under it adds up to it.
    out: dict[str, Any] = {"in_period": False, "value": value, "grain": grain, "mark": at, "range": Range(at, day_after(at, grain)),
                           "from": at, "to": day_after(at, grain), "points": history[-FREE_POINTS:]}
    if len(history) > 1 and not (grain in ("quarter", "year") and out["to"] > today):
        was, before = history[-2]
        # Part of a month against a whole one would look like a fall.
        if grain == "day" or (reader.covers(Range(was, day_after(was, grain))) and reader.covers(out["range"])):
            out["change"] = _change("before", value, before, Range(at), Range(was, at))
            if grain == "month" and (ago := dict(history).get(add_months(at, -12))) is not None and reader.covers(Range(add_months(at, -12), add_months(at, -11))):
                out["year_change"] = _change("before", value, ago, Range(at), Range(add_months(at, -12), add_months(at, -11)))
    return out


def _per_year(reader: Reader, history: list[tuple[_dt.date, Any]], period: Window, today: _dt.date) -> dict:
    """One year as the figure, and every year up to it beside each other.

    A year that is still running is held against the same months of the year
    before, which takes rows shorter than a year behind the answer.
    """
    grain = reader.finest() if reader.grain in ("quarter", "year") else str(reader.grain)
    years = history if reader.grain == "year" else reader.series("year")
    if grain == "year" and period.kind not in ("this_year", "last_year", "year"):
        return {**_newest(reader, years, "year", today), "in_period": period.kind == "all"}
    rows = history if grain == reader.grain else reader.series(grain)
    days = [d for d, _ in rows]
    last = day_after(max([d for d in days if d <= today] or days), grain) - _dt.timedelta(days=1)
    year = (period.range.start.year if period.range.start and period.kind != "last12" else last.year)
    out = _in_range(reader, rows, year_window(year, today, last), grain)
    if out["points"]:
        out.update(points=[p for p in years if p[0].year <= year], mark=_dt.date(year, 1, 1), grain="year")
    return {**out, "in_period": period.kind != "last12"}


def in_steps(reader: Reader, history: list[tuple[_dt.date, Any]], period: Window, step: str | None = None,
           today: _dt.date | None = None) -> dict:
    """Figure, change and points of an answer with a time in it, in ``period`` and per ``step``."""
    grain = str(reader.grain)
    step, today = step or grain, today or _dt.date.today()
    if period.kind == "custom":
        return _own_dates(reader, period, step)
    if step == "year" and period.kind not in ("month", "quarter"):
        return _per_year(reader, history, period, today)
    if step != grain and applies(period.kind, step):
        grain, history = step, reader.series(step)
    if not applies(period.kind, grain) and applies(period.kind, finer := reader.finest()):
        # Per year, from rows per month: a month of it can be read.
        grain, history = finer, reader.series(finer)
    return _in_range(reader, history, period, grain) if applies(period.kind, grain) else _newest(reader, history, grain, today)


def _in_range(reader: Reader, history: list[tuple[_dt.date, Any]], period: Window, grain: str) -> dict:
    """What ``history``, the numbers per ``grain``, says in ``period``."""
    r = shown_in(period.range, grain, reader.week_starts)
    inside = those_inside(history, r)
    out: dict[str, Any] = {
        "in_period": True, "range": r, "value": reader.total(r) if inside else None, "grain": grain, "mark": None,
        "from": inside[0][0] if inside else r.start, "to": day_after(inside[-1][0], grain) if inside else r.end}
    if inside and r.start and period.range.start and r.start > period.range.start:
        # The start of the period is in a quarter it only has a part of, which no column is drawn for.
        out["starts_late"] = Range(period.range.start, r.start)
    if period.now and period.then and inside:
        now, then, kind = period.now, period.then, period.kind
        if r.start != period.range.start:
            # Four quarters are held against the same months of the year before, as far as this one has come.
            now, kind = Range(r.start, now.end), "this_year"
            then = Range(add_months(now.start, -12), add_months(now.end, -12))
        unit, first = grain, history[0][0]
        if grain == "quarter" and (unit := reader.finest()) == "month":
            # A quarter the data begins or ends in the middle of still has whole months to hold against each other.
            first = reader.series("month")[0][0]
        now, then = on_buckets(now, unit, reader.week_starts), on_buckets(then, unit, reader.week_starts)
        # One row per year holds the whole of it, and cannot be held against a part of one.
        comparable = now.start < now.end and (unit != "year" or aligned(now.end, "year"))
        if then.start and first <= then.start and comparable and reader.covers(then):
            value = out["value"] if now == r else reader.total(now)
            out["change"] = _change(kind, value, reader.total(then), now, then)
        elif then.start and first > then.start and comparable:
            out["begins"] = first
        ago = Range(add_months(now.start, -12), add_months(now.end, -12)) if comparable and kind in ("month", "quarter") else None
        if ago and first <= ago.start and reader.covers(ago):
            out["year_change"] = _change("year", out["value"] if now == r else reader.total(now), reader.total(ago), now, ago)
    if period.kind == "month" and grain == "month" and inside:
        # One column alone shows nothing, so the year before it stands beside it.
        out["points"] = those_inside(history, Range(add_months(period.range.start, -11), period.range.end))
        out["mark"] = inside[-1][0]
    else:
        out["points"] = inside
    return _readable(reader, out, r)


def _deviates(reader: Reader, r: Range | None, value: Any, locale: str) -> bool:
    """Whether the figure is the difference from a budget the answer has beside it."""
    try:
        return bool((against_budget.against(reader.answer, reader.metrics, value, lambda name: reader.total(r, name),
                                            locale) or {}).get("deviates"))
    except Unreadable:
        return False


def unfinished(reader: Reader, at: _dt.date | None, grain: str | None, today: _dt.date) -> dict | None:
    """``{"at", "until", "day"}`` when the period that begins at ``at`` is still running: it holds the months before
    ``until``, or None there when nothing shorter is known. ``day`` is then the last one there is something in. A running period is no fall from a whole one."""
    if at is None or grain not in MONTHS_IN or grain == "week" or day_after(at, grain) <= today:
        return None
    until = None
    if grain in ("quarter", "year") and (unit := reader.finest() if reader.grain in ("quarter", "year") else "month") != grain:
        months = [d for d, _ in reader.series(unit, Range(at, day_after(at, grain)))]
        until = day_after(months[-1], unit) if months else None
        until = None if until == day_after(at, grain) else until
    return {"at": at, "until": until, "day": reader.cover.upto(at, day_after(at, grain), today) if reader.cover and not until else None}


def _readable(reader: Reader, out: dict, r: Range) -> dict:
    """``out`` with its points in a longer step when there are more than can be read."""
    for longer in _COARSER.get(out["grain"], ()):
        if len(out["points"]) <= MAX_POINTS:
            break
        out["points"], out["grain"] = reader.series(longer, r), longer
    return out


def _own_dates(reader: Reader, period: Window, grain: str) -> dict:
    """What the answer says between two dates someone chose.

    Rows with a day each are read for exactly those dates. A row per month
    cannot be cut, so the dates are then moved out to whole months, and
    ``from`` and ``to`` say which.
    """
    unit = reader.rows_per()

    def whole(r: Range) -> Range:
        return r if unit == "day" else widened(r, unit)

    r = whole(period.range)
    points = reader.series(grain, r)
    # A financial year that is half over is said to be of the months there is something in, as a calendar year is.
    said = Range() if period.id in BOOK_YEARS and points else r
    out: dict[str, Any] = {
        "in_period": True, "range": r, "value": reader.total(r) if points else None, "grain": grain, "mark": None,
        "points": points, "whole_only": unit if r != period.range else None, "from": said.start or (points[0][0] if points else None),
        "to": said.end or (day_after(points[-1][0], grain) if points else None)}
    if period.now and period.then and points:
        # A week that is not over is held against as many days of the one before. Days cut from months say nothing.
        now, then = whole(period.now), whole(period.then)
        first = reader.series(unit)
        if then.start and first and first[0][0] <= then.start and reader.covers(then) \
                and (period.id not in DAYS or unit == "day" and reader.covers(now)):
            out["change"] = _change("custom", out["value"] if now == r else reader.total(now), reader.total(then), now, then)
    return _readable(reader, out, r)


def _added_up(reader: Reader, period: Window) -> dict:
    """What an answer with no step of time in it says in ``period``: its numbers added up over those dates.

    As in :func:`_own_dates`, a row per month cannot be cut, so dates someone chose are moved out to whole
    months. The figure is held against the stretch before only where nothing had to be moved.
    """
    unit = reader.rows_per()
    step = "month" if unit == "day" else unit
    r = period.range if unit == "day" else widened(period.range, unit)
    everything = reader.series(step)
    held = those_inside(everything, r)
    first, last = (held[0][0], day_after(held[-1][0], step)) if held else (r.start, r.end)
    if period.kind == "custom" and not (held and period.id in BOOK_YEARS):
        first, last = r.start or first, r.end or last
    out: dict[str, Any] = {"in_period": True, "whole_only": unit if period.kind == "custom" and r != period.range else None, "range": r, "value": reader.total(r) if held else None, "from": first, "to": last}
    now, then = period.now, period.then
    if held and now and then and then.start and now.start < now.end and everything[0][0] <= then.start:
        cut = unit != "day" and (widened(now, unit) != now or widened(then, unit) != then)
        if not cut and reader.covers(now) and reader.covers(then):
            value = out["value"] if now == r else reader.total(now)
            out["change"] = _change(period.kind, value, reader.total(then), now, then)
    elif held and now and then and then.start and now.start < now.end:
        out["begins"] = everything[0][0]
    return out


def _span(out: dict) -> Range | None:
    """The dates the points of a tile cover, which are more than the figure's when a year stands beside a month."""
    points = out["points"]
    return Range(points[0][0], day_after(points[-1][0], str(out["grain"]))) if points else None


def _taken(reader: Reader, name: str) -> str | None:
    """What the number of all the names together is: their sum, the highest or lowest of them, or a share of them all as one."""
    if not reader.spec.dimensions:
        return None
    measure = str(getattr(reader.metrics.get(name), "measure", "") or "").strip().upper()
    if measure.startswith(("MAX(", "MIN(")) and measure.count("(") == measure.count(")") and measure.endswith(")"):
        return "highest" if measure.startswith("MAX") else "lowest"
    return "all" if adds_up(reader.answer, reader.metrics, name) else "one"


def beside(reader: Reader, r: Range | None) -> list[dict]:
    """The answer's other numbers over the same dates as its figure."""
    out = []
    for name in reader.spec.metrics[1:]:
        try:
            value = reader.total(r, name)
        except Unreadable:
            continue
        if value is not None:
            out.append({"metric": name, "unit": chart_rows.shown_unit(reader, name), "of": _taken(reader, name),
                        **missing_budget.beside(reader, name, r, value)})
    return out


def _counted(reader: Reader, r: Range | None, out: dict, project_dir: Path, locale: str) -> str | None:
    """The names in a difference on the tile that have only one of its two numbers (:func:`.against_budget.counted`)."""
    shown = [reader.metrics.get(n) for n in (reader.metric, *(a["metric"] for a in out["also"]))]
    held = against_budget.sides(reader.answer,
                                reader.metrics) if any(m is not None and m.apart for m in shown) else None
    if held is None or not reader.spec.dimensions:
        return None
    sql = reader.sql(r, metrics=list(held), grain=None, order_by=[])
    got = reader.rows(sql)
    if got["truncated"] or got.get("few") or answers.masked_columns(reader.conn, project_dir, sql, got["columns"], reader.user):
        return None
    return against_budget.counted(reader.answer, reader.metrics, got["columns"], got["rows"], locale)


def _nothing(reader: Reader) -> str:
    """Why there is no number: too few people, or no rows."""
    return "few" if reader.few else "empty"


def _over_time(reader: Reader, history: list, period: Window, step: str | None, today: _dt.date, page: Window | None,
               last: bool, locale: str) -> tuple[dict, Range | None, Range | None]:
    """The figure of an answer with a step of time, the dates it is of, and the longer ones its points are of."""
    out = _newest(reader, history, str(reader.grain), today) if last else in_steps(reader, history, period, step, today)
    around, newest = None, out["points"][-1][0] if out["points"] else None
    out["unfinished"] = unfinished(reader, newest, out["grain"], today)
    if (until := (out["unfinished"] or {}).get("until")) and out.get("to") == day_after(newest, str(out["grain"])):
        # The figure is of the months there are, not of the ones to come.
        out["to"] = until
    r = out.pop("range", None)
    if page and r is not None and (around := _around(r, page, str(out["grain"]), reader.week_starts)) != r:
        points = those_inside(reader.series(str(out["grain"]), around), around)
        if len(points) > len(out["points"]):
            out.update(points=points, mark=out["mark"] or max((d for d, _ in points if d < r.end), default=None))
    if late := out.pop("starts_late", None):
        out["left_out"] = _left_out(late, str(out["grain"]), locale)
    return out, r, around


def _bars(reader: Reader, parts: list, rows: int | None, locale: str) -> tuple[dict, dict]:
    """The bars of an answer split by name, and what its names are written as."""
    dim = reader.spec.dimensions[0]
    order = chart_rows.order_of(reader, dim)[0]
    shown_as = numbered.names([k for k, _ in parts], dim in (reader.answer.get("numbered") or []), locale, dim)
    shown = ends(reader.answer, len(parts), order, TILE_ROWS, rows)
    adds = adds_up(reader.answer, reader.metrics, reader.metric) and all(v >= 0 for _, v in parts)
    return {"adds": adds, "whole": sum(v for _, v in parts) if adds and parts else None,
            "bars": [(shown_as.get(k, k), v) for k, v in cut(parts, shown)], "bar_count": len(parts), "bar_order": order,
            "bar_ends": list(shown) if shown[1] else None}, shown_as


def _needs_picture(reader: Reader, form: str, chosen: dict) -> bool:
    """Whether the form is drawn from more than the points and the bars."""
    if form in ("line", "column"):
        return len(drawn_metrics(reader.answer)) > 1
    if form in ("pie", "combo", *SPLITS) or (len(metrics_of(reader.answer)) > 1 and form == "bars"):
        return True
    if form != "bars":
        return False
    chosen_so = chosen.get("rest") == "together" or bool(chosen.get("way"))
    return chosen_so or bool(chart_rows.sorted_by(reader, names_of(reader.answer)))


def _figure_of(reader: Reader, form: str, out: dict, rows: int | None) -> Any:
    """What the large number over a list of names is of."""
    several = len(reader.spec.dimensions) > 1
    listed = out.get("picture") or {"form": form, "rows": out["bars"], "names": out["bar_count"], "shown": len(out["bars"]),
                                    "order": out["bar_order"], "ends": out["bar_ends"], "series": [{"metric": reader.metric}]}
    return pictures.figure_of(reader.answer, reader.metrics, None if several else out["bar_count"] + reader.unshown,
                              None if form == "table" else listed, rows)


def _lead(reader: Reader, r: Range | None, first: tuple, shown_as: dict, project_dir: Path) -> dict | None:
    """The first name and its number, for a question about which one it is. None when the name is hidden."""
    name, value = first
    label = shown_as.get(name, name)
    sql = reader.sql(r, metrics=[reader.metric], grain=None, order_by=[])
    if label is None or answers.masked_columns(reader.conn, project_dir, sql, list(reader.spec.dimensions), reader.user):
        return None
    return {"label": str(label), "value": value}


def figure_of_tile(reader: Reader, form: str, history: list | None, period: Window, project_dir: Path, locale: str,
                   step: str | None = None, today: _dt.date | None = None, rows: int | None = None, together: bool = False,
                   chosen: dict | None = None, which: Reader | None = None, page: Window | None = None, last: bool = False,
                   summed: dict | None = None, config: dict | None = None) -> dict:
    """The figure of a tile and what is drawn. ``which`` reads the answer in its own order, when it asks which one it is.
    ``page`` is set when ``period`` is not the page's own but the one the tile's name says: only the figure is of it, and
    the rows and points are the page's. With ``last`` the figure is of the newest day, whatever ``period`` is. ``summed``
    is the settings of a table with a line of totals."""
    r = around = None
    today, chosen = today or _dt.date.today(), chosen or {}
    if history is not None:
        if not history:
            return {"problem": "empty"}
        out, r, around = _over_time(reader, history, period, step, today, page, last, locale)
        if r is not None and out["value"] is None and not out["points"]:
            return {**out, "problem": _nothing(reader)}
    elif reader.dated:
        out = _added_up(reader, period)
        r = out.pop("range")
        if out["value"] is None:
            return {**out, "problem": _nothing(reader)}
    else:
        out = {"in_period": False, "value": reader.total()}
    if _deviates(reader, r, out["value"], locale):
        # How far one month was from its budget says nothing of how far another is.
        out.update(change=None, year_change=None, begins=None, deviates=True)
    # Two dates somebody chose say themselves how far they go, until they are moved out to a whole month.
    if out.get("from") and out.get("to") and (period.kind != "custom" or out.get("whole_only")) and out.get("grain") != "day":
        out["so_far"] = coverage.so_far(reader.cover, out["from"], out["to"], today)
    # Points and bars come along whatever the form is, so that switching shows at once.
    out["points"] = filled_in(out.pop("points", []), str(out.get("grain")))
    parts, shown_as, split = [], {}, bool(reader.spec.dimensions)
    if split:
        parts = reader.parts(r)
        bars, shown_as = _bars(reader, parts, rows, locale)
        out.update(bars)
    out["also"] = beside(reader, r)
    # A sentence is of the last month of the figure, as its number is.
    end = r.end if r else None
    newest = next((d for d, v in reversed(out["points"]) if v is not None and (end is None or d < end)), None)
    own_words.tell(reader.conn, out, reader.answer, reader.metrics, reader.user, locale, project_dir,
                   newest if out.get("grain") == reader.grain else None)
    out["share"] = pictures.all_or_none(out["value"], reader.answer)
    if _needs_picture(reader, form, chosen):
        # Along time a chart covers what its points do; per name it is what the figure is of.
        along = pictures.along_time(reader, form)
        out["picture"] = pictures.picture(reader, form, _span(out) if along else r, str(out["grain"]) if along else reader.grain, rows,
                                          together, **chosen)
        if out["picture"] and pictures.no_place_in(out["picture"], chosen.get("way")):
            out["picture"]["not_as"] = chosen["way"]
    # Year by year is every year, not the rows of the one the figure is for.
    yearly = form == "table" and out.get("grain") == "year"
    if form == "table":
        shown = str(out["grain"]) if yearly or (step and step != reader.grain and not split) else None
        out["table"] = reader.table(None if yearly else around or r, project_dir, locale, shown, rows, config, summed)
    elif out["value"] is None:
        out["problem"] = _nothing(reader)
    if form in answers.LISTS and split and out["value"] is not None and not yearly:
        out["of"] = _figure_of(reader, form, out, rows)
    if out.get("bars") and out["value"] is not None and not yearly and which:
        # Another order of the rows is no other question.
        if lead := _lead(reader, r, (parts if which is reader else which.parts(r))[0], shown_as, project_dir):
            out["lead"] = lead
            if form == "figure":
                out["of"] = pictures.figure_of(reader.answer, reader.metrics, out["bar_count"] + reader.unshown)
    said = [_covers(reader, form, out, locale, today)]
    if form != "table":
        said += [_counted(reader, r, out, project_dir, locale), small_groups.note(reader.answer, locale) if reader.few else None]
    out["covers"] = " ".join(filter(None, said)) or None
    return out


def opening_of(reader: Reader, asked: dict, form: str, tile: dict, project_dir: Path, rows: int | None, amounts: str | None = None, title: str | None = None, chosen: bool = False) -> dict | None:
    """The names the tile opens with, worked out for its own dates (:mod:`havn.engine.wizard.numbers.openings`).

    ``asked`` is the answer in its own order: another order of the rows is no other question. ``rows`` is how many
    somebody has chosen here, and ``amounts`` what the tile writes its amounts in.
    ``chosen``: its dates are a period, and not everything there is.
    """
    if tile.get("value") is None or not openings.is_list(asked, default_form(asked, reader.metrics) if form == "figure" else form):
        return None
    dim, locale = reader.spec.dimensions[0], reader.locale
    r = Range(tile["from"], tile["to"]) if tile.get("from") and tile.get("to") else None
    sql = reader.sql(r, grain=None, order_by=[])
    if answers.masked_columns(reader.conn, project_dir, sql, [dim], reader.user):
        return None
    got = reader.rows(sql)
    if got["truncated"]:
        return None
    names, few = [c.lower() for c in got["columns"]], set(got.get("few") or [])
    shown = [row for i, row in enumerate(got["rows"]) if i not in few]
    first, by = reader.spec.metrics[0], openings.asked_metric(asked)

    return openings.opening(
        asked, got["columns"], shown, locale, count=rows, form="table" if form == "figure" else form, at=None if shown_period.beside(asked) else openings.when({"held": [r.start, r.end - _dt.timedelta(days=1) if chosen else r.end], "chosen": chosen} if r else tile, locale), by=by,
        unit=money.units(asked, reader.metrics, locale, reader.currency).get(by),
        about=None if by == first and not naming.nature(reader.metrics.get(by), asked, locale) else naming.group_label(by, asked, reader.metrics, locale),
        adds=adds_up(asked, reader.metrics, by), whole=tile["value"] if by == first else None, more=len(few), amounts=amounts, title=title,
        names=numbered.names([row[names.index(dim.lower())] for row in shown], dim in (asked.get("numbered") or []), locale, dim))


def _around(r: Range, page: Window, grain: str, week_starts: int) -> Range:
    """The page's period where it holds ``r``, else the year up to the end of ``r``."""
    whole = shown_in(page.range, grain, week_starts)
    if (whole.start is None or (r.start and whole.start <= r.start)) and (whole.end is None or (r.end and r.end <= whole.end)):
        return whole
    return Range(min(r.start, add_months(r.end, -12)), r.end) if r.start and r.end else r


def _left_out(late: Range, grain: str, locale: str) -> str:
    """Which months or days of the period the figure is without: "Desember 2025 er ikke med, fordi ..."."""
    from havn.engine.wizard.copy import t

    day = _dt.timedelta(days=1)
    unit, ends = ("day", late.end - day) if grain == "week" else ("month", add_months(late.end, -1))
    first, last = named(late.start, unit, locale), named(ends, unit, locale)
    months = first if first == last else t("covers.span", locale, first=first, last=last)
    said = t("covers.before", locale, months=months,
             period=named(late.end - 7 * day if grain == "week" else late.start, grain, locale))
    return said[:1].upper() + said[1:]


def _covers(reader: Reader, form: str, out: dict, locale: str, today: _dt.date) -> str | None:
    """Which of the periods on the tile the data only has a part of. Takes what is compared with such a one off it."""
    grain = out.get("grain")
    if reader.cover is None or not grain or not reader.grain:
        return None
    shown = [d for d, _ in out["points"]]
    if not (form in ("line", "column", "table") or pictures.along_time(reader, form)):
        # Of one figure, or names beside each other, the dates are the figure's own.
        shown = [d for d in shown if out["from"] <= d < out["to"]] if out.get("from") and out.get("to") else []
        shown = shown[:1] + shown[-1:]
    held = coverage.held_back(reader, reader.cover, str(grain), reader.spec.metrics)
    left_out: set[_dt.date] = set()
    drawn, table = out.get("picture"), out.get("table")
    if drawn and drawn["grain"] and not drawn.get("split"):
        left_out |= coverage.blank(drawn["rows"], [drawn["x"], *(s["metric"] for s in drawn["series"])], 0, held)
    if table:
        names = [c["name"] for c in table["columns"]]
        at = next((i for i, n in enumerate(names) if n.lower() == str(grain)), None)
        if at is not None:
            left_out |= coverage.blank(table["rows"], names, at, held)
    # The figure is of one period when the numbers beside it are too.
    if held and out.get("from") and out.get("to") == day_after(out["from"], str(grain)):
        gone = {n for n, days in held.items() if out["from"] in days}
        left_out |= {out["from"]} if any(a["metric"] in gone for a in out["also"]) else set()
        out["also"] = [a for a in out["also"] if a["metric"] not in gone]
    return coverage.note(reader.cover, shown, str(grain), locale, left_out, today)
