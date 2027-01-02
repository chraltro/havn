"""What the figures behind an answer say, worked out by the server and read through the AI gate."""

from __future__ import annotations

import logging
import re
from dataclasses import replace
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from havn.engine.ai.gate import result_rows
from havn.engine.ai.spec import OrderTerm, QuerySpec, compile_spec
from havn.engine.currency import project_currency
from havn.engine.dashboards.naming import stands_at
from havn.engine.wizard.copy import pick
from havn.engine.wizard.numbers import biggest_mover, compare, figures, money, openings, shown_period, small_groups
from havn.engine.wizard.numbers.compare import after
from havn.engine.wizard.plans.plan import column_labels
from havn.engine.wizard.plans.reconcile import out_of_bounds
from havn.engine.wizard.saved import answers

logger = logging.getLogger("havn.wizard.explain")

#: Rows and periods sent one by one. What is left out is added up.
TOP = 8
#: How many are sent from the other end of the list.
ENDS = 3
MOVERS = 4
#: A change of less than this, and of less than one point of a percentage, needs no reason.
NOTABLE = Decimal("0.1")
PERIODS = 13
#: Periods that are read, for the highest, the lowest and the total.
READ_PERIODS = 24


def _number(value: Any) -> Decimal | None:
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        return None
    return value if isinstance(value, Decimal) else Decimal(str(value))


class FigureWords:
    """Figures written out for one answer, in the reader's language."""

    def __init__(self, unit: str | None, locale: str, grain: str | None) -> None:
        self.unit, self.locale, self.grain = unit, locale, grain

    def value(self, value: Any, unit: str | None = "") -> str | None:
        unit = self.unit if unit == "" else unit
        return figures.say(value, (unit or "").strip() or None, self.locale)

    def period(self, day: Any) -> str | None:
        return figures.say_period(day, self.grain, self.locale)

    def change(self, now: Decimal, then: Decimal, unit: str | None = "") -> dict:
        """The difference, and the percentage when that means something."""
        unit = self.unit if unit == "" else unit
        moved = now - then
        if unit == "%":
            return {"change": figures.say(moved, "points", self.locale, signed=True)}
        out = {"change": figures.say(moved, unit, self.locale, signed=True)}
        if (percent := figures.percent_of(moved, then)) is not None:
            out["change_percent"] = figures.say(percent, "%", self.locale, signed=True)
        return out

    def effect(self, value: Any) -> str | None:
        """What something did to the number, with its sign: in points where the number is a percentage."""
        return figures.say(value, "points" if self.unit == "%" else self.unit, self.locale, signed=True)

    @property
    def no_name(self) -> str:
        return "uten navn" if self.locale == "nb" else "no name"


_MONEY = re.compile(r"(?:kr\.?|kroner|nok|sek|dkk|eur|euro|usd|gbp|[€$£])$", re.IGNORECASE)
_DAYS = re.compile(r"\b(?:dag|dager|day|days)\b", re.IGNORECASE)


def units_to_say(answer: dict, metrics: dict, locale: str, project_dir: Path | None) -> dict[str, str | None]:
    """The unit of each number as the page has it, the way :func:`.figures.say` takes it: a blank for a plain count."""
    currency = project_currency(project_dir) if project_dir is not None else None
    return {m: None if u is None else u or " " for m, u in money.units(answer, metrics, locale, currency).items()}


def kind_of(unit: str | None, name: str) -> str:
    """Which of :data:`.figures.KINDS` a number with ``unit`` is, when it is called ``name``."""
    unit = unit or ""
    if unit in ("%", "points"):
        return "percent" if unit == "%" else "points"
    if _MONEY.match(unit):
        return "money"
    if _DAYS.search(unit) or (not unit.strip() and _DAYS.search(name)):
        return "days"
    return "count" if unit else "amount"


def _one_value(got: Any) -> Any:
    return got.rows[0][0] if got and got.rows and got.columns[0]["shown"] == "value" else None


def _year_before(day: date, grain: str) -> date | None:
    return day.replace(year=day.year - 1) if grain in ("month", "quarter") else None


def facts(conn, answer: dict, metrics: dict, user: dict, *, project_dir: Path, locale: str, stand_ins,
          today: date | None = None, until: date | None = None, about: str = "") -> tuple[dict, list[str]] | None:
    """The figures behind an answer as a model may have them, and the columns they came from.

    None when the figure itself may not be sent, or there is none. With
    ``until``, the first day after a closed period, nothing from that day on
    is in them. The lines that ``about`` names are in them wherever they stand in the list.
    """
    if until is None:
        # Whoever asks, the figures are of the time the number on the page is of.
        answer = shown_period.put_on(conn, answer, metrics, user, locale, today=today)
    found = _Facts(conn, answer, metrics, user, project_dir=project_dir, locale=locale, stand_ins=stand_ins,
                   today=until or today or date.today(), until=until)
    if not found.has_a_figure():
        return None
    return found.all(about), sorted(found.sent)


class _Facts:
    """What the figures of one answer say. ``asked`` is the period the number on the page is of."""

    def __init__(self, conn, answer: dict, metrics: dict, user: dict, *, project_dir: Path, locale: str, stand_ins,
                 today: date, until: date | None) -> None:
        self.conn, self.metrics, self.user, self.project_dir = conn, metrics, user, project_dir
        self.locale, self.stand_ins, self.today, self.until = locale, stand_ins, today, until
        self.spec = spec = QuerySpec.from_dict(answer["spec"])
        self.stops = min(str(x) for x in (spec.end, until) if x) if spec.end or until else None
        self.grain, self.first = spec.grain, spec.metrics[0]
        self.long = spec.grain in ("quarter", "year")
        self.labels = column_labels(answer, locale)
        self.units = units_to_say(answer, metrics, locale, project_dir)
        self.words = FigureWords(self.units[self.first], locale, spec.grain)
        #: The columns whose values are sent.
        self.sent: set[str] = set()
        self.guarded = small_groups.guard(conn, project_dir, answer, user)
        self.answer = compare.moved_on(self.guarded, metrics, self.run, today)

        #: The metrics that may be sent, their row for each period, and where each stands in it.
        self.seen: list[str] = []
        self.by_day: dict[date | None, Any] = {}
        self.at: dict[str, int] = {}
        self.asked: date | None = None
        self.held: Any = None

    # -- reading ------------------------------------------------------------

    def read(self, sql: str, made_from: QuerySpec | None = None, params: dict | None = None):
        """Rows for the model, through the gate."""
        got = result_rows(self.conn, sql, self.user, project_dir=self.project_dir, stand_ins=self.stand_ins, asked=True, params=params)
        if got.withheld:
            logger.info("A result is not sent to the model: %s", got.withheld)
            return None
        self.sent.update(got.sent)
        if made_from is None:
            return got
        whole = {"columns": [c["name"] for c in got.columns], "rows": got.rows}
        return replace(got, rows=small_groups.hide(self.conn, self.guarded, self.metrics, made_from, whole)["rows"])

    def run(self, sql: str) -> list:
        """Rows that only tell which months there are figures for. Nothing of them is sent."""
        return answers.read_rows(self.conn, sql, self.user)["rows"]

    def has_a_figure(self) -> bool:
        """Read the figure per period, and find the period asked about. False when there is no number to tell of."""
        named = self._period_named()
        totals = self._totals(named)
        self.seen = [m for m in self.spec.metrics if totals and totals.shown(m) == "value"]
        if not totals or not totals.rows or self.first not in self.seen:
            return False
        self.at = {c["name"].lower(): i for i, c in enumerate(totals.columns)}
        if self.grain:
            self.by_day = {day: r for r in totals.rows if (day := figures.day_of(r[0])) is not None}
        else:
            self.by_day = {None: totals.rows[0]}
        if not self.by_day:
            return False
        if self.grain:
            self.asked = self._which(named, self._newest_whole())
            if self.asked is None:
                # The number on the page is of a period without figures, and a text about another one is no answer.
                return False
        now = self.of(self.first, self.asked)
        if now is None or out_of_bounds(now, self.answer):
            return False
        if self.grain:
            self.held = compare.months({**self.answer, "spec": {**self.answer["spec"], "end": self.stops}}, self.metrics, self.run)
        return True

    def _period_named(self) -> date | None:
        """The period the answer itself names, if it does."""
        if not self.grain:
            return None
        named = figures.day_of((self.answer.get("comparison") or {}).get("period") or self.answer.get("period"))
        if named and (many := openings.stretch(self.answer)):
            named = many[1] - timedelta(days=1)
        return compare.bucket(named, self.grain, self.metrics[self.first].week_starts) if named else None

    def _totals(self, named: date | None):
        """The figure per period, with the dimensions taken away: right for an average as well as a sum."""
        grain = self.grain
        whole = replace(self.spec, dimensions=[], order_by=[OrderTerm(grain)] if grain else [],
                        end=self.stops, limit=READ_PERIODS + 1 if grain else None)
        totals = self.read(compile_spec(whole, self.metrics), whole)
        if named and totals and named not in {figures.day_of(r[0]) for r in totals.rows}:
            # It is longer ago than the newest ones that are read.
            ends = after(named, grain).isoformat()
            whole = replace(whole, end=min(ends, self.stops) if self.stops else ends)
            totals = self.read(compile_spec(whole, self.metrics), whole)
        return totals

    def _which(self, named: date | None, newest: date) -> date | None:
        """The period the page opens with. None where the one the question names has no figures."""
        days, many = sorted(self.by_day, reverse=True), openings.stretch(self.answer)
        if named and not many:
            return named if named in self.by_day else newest if self.until is not None else None
        won = openings.of_many(self.answer, days, [self.of(self.first, d) for d in days], days.index(newest))
        if won is None:
            return None if many else newest
        return days[won]

    def _newest_whole(self) -> date:
        newest = sorted(self.by_day, reverse=True)
        stands = bool(stands_at(self.answer, self.metrics[self.first], newest[0], self.grain))
        return newest[compare.newest_whole(newest, self.grain, self.answer.get("window"), self.today, stands=stands)]

    # -- one figure ---------------------------------------------------------

    def of(self, metric: str, day: date | None) -> Decimal | None:
        row = self.by_day.get(day)
        return _number(row[self.at[metric.lower()]]) if row else None

    def name(self, column: str) -> str:
        return self.labels.get(column.lower()) or column.replace("_", " ")

    def over(self, day: date) -> bool:
        """Whether the period that begins on ``day`` has ended, and all of it is in the data."""
        end = after(day, self.grain)
        return end <= self.today and not (self.long and self.held and (day < self.held.first or end > self.held.until(self.today)))

    def period(self, day: date) -> str | None:
        """The period, or the part of it there are figures for."""
        if self.long and self.held and not self.over(day):
            return figures.say_span(max(day, self.held.first), min(after(day, self.grain), self.held.end()), self.locale)
        return self.words.period(day)

    def stretch(self, start: date, end: date) -> dict[str, Decimal | None]:
        """Each metric worked out over the dates given, which is right for an average as well as a sum."""
        both = replace(self.spec, metrics=list(self.seen), dimensions=[], grain=None, order_by=[], limit=None,
                       start=start.isoformat(), end=end.isoformat())
        got = self.read(compile_spec(both, self.metrics), both)
        if not got or not got.rows or any(got.shown(m) != "value" for m in self.seen):
            return {}
        return {m: _number(got.rows[0][i]) for i, m in enumerate(self.seen)}

    # -- all of them --------------------------------------------------------

    def all(self, about: str) -> dict:
        before = max((d for d in self.by_day if d < self.asked), default=None) if self.grain else None
        running = bool(self.grain) and not self.over(self.asked)
        #: The period before, when both it and the one asked about can be told of in full.
        whole_before = before if before and not running and self.over(before) else None
        against = self._held_against(before) if self.grain else {}
        out: dict[str, Any] = {"now": [self._now(m, against, running) for m in self.seen]}
        if self.grain:
            out.update(self._over_time(before, against, running, out["now"]))
        elif day := answers.data_until(self.answer, lambda sql: _one_value(self.read(sql)), self.project_dir):
            out["as_of"] = figures.say_period(day, "day", self.locale)
        if self.spec.dimensions:
            out.update(self._breakdown(before, whole_before, about))
        if self.answer.get("comparison"):
            if moved := self._what_moved_it():
                out["what_moved_it"] = moved
        elif whole_before and small_groups.RULE not in self.answer:
            was = self.of(self.first, before)
            if was is not None:
                out.update(self._from_the_rows((self.asked, self.of(self.first, self.asked)), (before, was)))
        return out

    def _held_against(self, before: date | None) -> dict[str, tuple[str | None, dict, str | None, dict]]:
        """What the figure is held against: a label, and each metric there and, when it is not the figure itself, here."""
        out: dict[str, tuple[str | None, dict, str | None, dict]] = {}
        for key, day in (("the_period_before", before), ("the_same_period_last_year", _year_before(self.asked, self.grain))):
            if day is None or day not in self.by_day:
                continue
            part = compare.window(self.asked, day, self.grain, self.held, self.today) if self.long else None
            if part is None or (part.even and not part.cut):
                out[key] = (self.words.period(day), {m: self.of(m, day) for m in self.seen}, None, {})
            elif part.even and (key != "the_period_before" or self.grain == "year"):
                # Two months of a quarter are held against the same two a year before, not the first two of the last one.
                here = figures.say_span(*part.now, self.locale)
                out[key] = (figures.say_span(*part.then, self.locale), self.stretch(*part.then),
                            here if here != self.period(self.asked) else None, self.stretch(*part.now))
        return out

    def _now(self, metric: str, against: dict, running: bool) -> dict:
        now, unit, say = self.of(metric, self.asked), self.units[metric], self.words.value
        out: dict[str, Any] = {"name": self.name(metric), "value": say(now, unit), "kind": kind_of(unit, self.name(metric))}
        if self.grain is None and (self.answer.get("over") or {}).get("id") not in (None, "all"):
            out["period"] = self.answer["over"]["label"]
        if self.grain is None or now is None:
            return out
        out["period"] = self.period(self.asked)
        if running:
            out["not_over"] = True
        for key, (label, then, here, part) in against.items():
            was, compared = then.get(metric), part.get(metric) if part else now
            if was is None or compared is None:
                continue
            out[key] = {"period": label, "value": say(was, unit)}
            if here:
                out[key].update(compared_period=here, compared_value=say(compared, unit))
            if self.long or not running:
                # A month that is not over and cannot be cut is not compared.
                out[key].update(self.words.change(compared, was, unit))
        return out

    # -- over time ----------------------------------------------------------

    def _over_time(self, before: date | None, against: dict, running: bool, now: list[dict]) -> dict:
        words, first = self.words, self.first
        out: dict[str, Any] = {"periods": self._listed(before, against)}
        values = [(v, d) for d in self.by_day if (v := self.of(first, d)) is not None]
        if many := openings.stretch(self.answer):
            # The model may hold October only, and a day in September can have been higher.
            begins, ends = openings.whole_steps(self.answer, *many)
            values = [(v, d) for v, d in values if begins <= d < ends]
        ended = [(v, d) for v, d in values if self.over(d)]
        if len(ended) > 3:
            going = [(v, d) for v, d in values if not self.over(d)]
            out["of_all_periods"] = {"number_of_periods": len(ended), "since": words.period(min(d for _, d in ended)),
                                     **_ends(ended, words, going)}
            if self.until or many:
                out["of_all_periods"]["until"] = words.period(max(d for _, d in ended))
        this_year = [(v, d) for v, d in ended if d.year == self.asked.year and d != self.asked]
        if self.grain != "year" and len(this_year) > 3:
            out["the_other_periods_this_year"] = {"year": self.asked.year,
                                                  **_ends(this_year, words, [(self.of(first, self.asked), self.asked)])}
        if self.grain != "day" and (row := _same_way(ended, self.asked, words)):
            out["the_same_way_in_a_row"] = row
        if below := _below_zero(ended, words):
            out["below_zero_in_a_row"] = below
        # What is owed at the end of each month cannot be added up over the year.
        if not self.answer.get("balance") and not running and (so_far := self._year_so_far(now)):
            out["this_year_so_far"] = so_far
        return out

    def _listed(self, before: date | None, against: dict) -> list[dict]:
        """The figure for each of the latest periods."""
        words = self.words
        # The whole of a period that is compared in part would invite the wrong comparison.
        cut = {d for d in (before, _year_before(self.asked, self.grain)) if self.long and d in self.by_day and against
               and not any(label == words.period(d) for label, *_ in against.values())}
        latest = sorted(d for d in self.by_day if d <= self.asked)[-PERIODS:]
        return [{"period": self.period(d), "values": {self.name(m): words.value(self.of(m, d), self.units[m]) for m in self.seen}}
                for d in latest if d not in cut]

    def _year_so_far(self, now: list[dict]) -> list[dict] | None:
        """The year up to the period and the same months last year, each metric calculated over the whole stretch."""
        spec, asked, held, words = self.spec, self.asked, self.held, self.words
        if self.grain not in ("month", "quarter") or spec.start or spec.end or asked.month == 1:
            return None
        begins, end = date(asked.year, 1, 1), after(asked, self.grain)
        if held is None or held.first > begins:
            return None
        year_before = date(asked.year - 1, 1, 1), end.replace(year=end.year - 1)
        this = self.stretch(begins, end)
        # Fewer months in the data than this year has would look like a rise.
        last = self.stretch(*year_before) if held.first <= year_before[0] else {}
        out = []
        for m, one in zip(self.seen, now):
            a, b, unit = this.get(m), last.get(m), self.units[m]
            if a is None:
                continue
            line = {"name": one["name"], "period": figures.say_span(begins, end, self.locale), "value": words.value(a, unit)}
            if b is not None:
                line["same_months_last_year"] = {"period": figures.say_span(*year_before, self.locale),
                                                 "value": words.value(b, unit), **words.change(a, b, unit)}
            out.append(line)
        return out or None

    # -- what it is made of, and what moved it ------------------------------

    def _breakdown(self, before: date | None, whole_before: date | None, about: str) -> dict:
        """Who or what the figure is made of, largest first, and what moved most since the period before."""
        answer = self.answer
        if self.until and self.grain:
            begins = max(str(x) for x in (self.spec.start, before or self.asked) if x)
            answer = {**answer, "spec": {**answer["spec"], "start": begins, "end": self.stops}}
        got = self.read(answers.answer_sql(answer, self.metrics), answers.answer_spec(answer))
        if not got or got.truncated:
            return {}
        dims = [d for d in self.spec.dimensions if got.shown(d) != "hidden"]
        if got.shown(self.first) != "value" or not dims:
            return {}
        lines = _Lines(self, got, dims)
        return {**lines.told(about), **(lines.moved_since(whole_before) if whole_before else {})}

    def _from_the_rows(self, now: tuple[date, Decimal], was: tuple[date, Decimal]) -> dict:
        """What moved the number most since the period before, from the rows behind it, or that they do not show it."""
        def columns_of(sql: str, params: dict) -> list[tuple[str, str]]:
            got = answers.read_rows(self.conn, f"SELECT * FROM ({sql}) AS behind", self.user, params=params, limit=1)
            return list(zip(got["columns"], got["column_types"]))

        words, answer = self.words, self.answer
        change = words.change(now[1], was[1])
        found = biggest_mover.groups(answer, self.grain, now, was, columns_of, self.read)
        if found is None:
            moved = abs(now[1] - was[1])
            told = moved >= 1 if words.unit == "%" else moved >= NOTABLE * abs(was[1])
            return {"not_shown_why": True} if told and not self.spec.dimensions else {}
        column, groups = found
        ratio = answer["drill"].get("aggregate") == "ratio"
        return {"what_moved_it": {
            "number": self.name(self.first), "from": {"period": words.period(was[0]), "value": words.value(was[1])},
            "to": {"period": words.period(now[0]), "value": words.value(now[1])}, **change,
            "split_by": self.name(column),
            "groups": [{"name": words.no_name if g["label"] is None else str(g["label"]),
                        **({} if ratio else {"from": words.value(g["from"] or 0), "to": words.value(g["to"] or 0)}),
                        "change_it_made_in_the_number": words.effect(g["effect"])} for g in groups]}}

    def _what_moved_it(self) -> dict | None:
        """The comparison's parts and groups, when all of its columns may be sent."""
        answer, metrics, words, locale = self.answer, self.metrics, self.words, self.locale
        part = compare.window_of(answer, metrics, self.run, self.today)
        if not part.even:
            return None
        got = self.read(compare.sql(answer, metrics, part=part))
        if not got or any(c["shown"] != "value" for c in got.columns):
            return None
        found = compare.result(answer, got.rows, self._groups_compared(part), part)
        if found["missing"]:
            return None

        def when(key: str) -> str | None:
            return figures.say_span(*found["spans"][key], locale) if found["spans"] else words.period(found[key])

        out: dict[str, Any] = {
            "number": pick(found["name"], locale), "from": {"period": when("previous_period"), "value": words.value(found["previous"])},
            "to": {"period": when("period"), "value": words.value(found["value"])},
            "change": words.effect(found["change"]),
        }
        if words.unit != "%" and (percent := figures.percent_of(found["change"], found["previous"])) is not None:
            out["change_percent"] = figures.say(percent, "%", locale, signed=True)
        if found["holds"] is not None:
            out["the_question_assumed"] = {"up": "a rise", "down": "a fall"}[found["assumed"]]
            out["that_is_right"] = found["holds"]
        if found["parts"]:
            out["parts"] = [{"name": pick(p["label"], locale), "from": figures.say(p["from"], None, locale), "to": figures.say(p["to"], None, locale),
                             "change_it_made_in_the_number": words.effect(p["effect"])} for p in found["parts"]]
        if found["groups"]:
            out["split_by"] = pick(found["by"], locale)
            out["groups"] = [{"name": words.no_name if g["label"] is None else str(g["label"] or "no name"),
                              "from": words.value(g["from"]), "to": words.value(g["to"]), "change_it_made_in_the_number": words.effect(g["effect"]),
                              **({"mostly_from": pick(g["part"], locale)} if g["part"] else {})} for g in found["groups"]]
        return out

    def _groups_compared(self, part) -> list | None:
        if not self.answer["comparison"].get("by"):
            return None
        groups = self.read(compare.sql(self.answer, self.metrics, by=True, part=part))
        if not groups or groups.columns[1]["shown"] == "hidden":
            return None
        values = [c["shown"] for c in groups.columns].count("value")
        return groups.rows if values >= len(groups.columns) - 1 else None


class _Lines:
    """The lines of an answer split by something, for the period asked about."""

    def __init__(self, of: _Facts, got, dims: list[str]) -> None:
        self.facts, self.words, self.spec, self.got, self.dims = of, of.words, of.spec, got, dims
        self.at = {c["name"].lower(): i for i, c in enumerate(got.columns)}
        self.now = self._on(of.asked)
        self.value = {k: self._first(r) for k, r in self.now.items()}
        self.total = of.of(of.first, of.asked)
        # Parts of a whole only when they add up to it: an average has none.
        self.adds_up = (bool(self.value) and self.total is not None and self.total > 0
                        and abs(sum(self.value.values()) - self.total) <= Decimal("0.01")
                        and all(v >= 0 for v in self.value.values()) and len(dims) == len(self.spec.dimensions))
        first = next(iter(self.spec.order_by), None)
        self.lowest_first = bool(first and first.field == of.first and first.direction == "asc")
        self.order = sorted(self.value, key=lambda k: self.value[k], reverse=not self.lowest_first)
        self.others = [m for m in self.spec.metrics[1:] if got.shown(m) == "value"]

    def _first(self, row) -> Decimal | None:
        return _number(row[self.at[self.facts.first.lower()]])

    def _rows(self, day: date | None) -> list:
        return [r for r in self.got.rows if self.spec.grain is None or figures.day_of(r[self.at[self.spec.grain]]) == day]

    def _on(self, day: date | None) -> dict[tuple, list]:
        return {tuple(r[self.at[d.lower()]] for d in self.dims): r for r in self._rows(day) if self._first(r) is not None}

    def _name(self, key: tuple) -> str:
        def say(value: Any) -> str:
            if value is None:
                return self.words.no_name
            return str(figures.say_period(value, "day", self.words.locale) if isinstance(value, (date, datetime)) else value)

        return ", ".join(say(k) for k in key)

    def _line(self, k: tuple) -> dict:
        row: dict[str, Any] = {"name": self._name(k), "value": self.words.value(self.value[k])}
        for m in self.others:
            other = self.now[k][self.at[m.lower()]]
            if _number(other) is not None:
                row.setdefault("also", {})[self.facts.name(m)] = self.words.value(other, self.facts.units[m])
        if self.adds_up:
            row["share_of_all"] = self.words.value(100 * self.value[k] / self.total, "%")
        return row

    def _together(self, some: list[tuple]) -> dict:
        came_to = sum(self.value[k] for k in some)
        return {"number_of_lines": len(some), "value": self.words.value(came_to),
                "share_of_all": self.words.value(100 * came_to / self.total, "%")}

    def told(self, about: str) -> dict:
        """The largest, some from the other end, and the rest added up. What ``about`` names is there wherever it stands."""
        order, rest = self.order, self.order[TOP:]
        # A line about too few persons has no number here, and is there all the same.
        held_back = sum(1 for r in self._rows(self.facts.asked) if r[self.at[self.facts.first.lower()]] is None) \
            if small_groups.RULE in self.facts.answer else 0
        # What has no customer is a line of the answer, and none of its customers.
        without = [k for k in order if k == (None,)]
        out: dict[str, Any] = {"split_by": ", ".join(self.facts.name(d) for d in self.dims),
                               "order": "smallest first" if self.lowest_first else "largest first",
                               "number_of_lines": len(self.value) + held_back - len(without),
                               "lines": [self._line(k) for k in order[:TOP]]}
        if without:
            out["one_more_line"] = {**self._line(without[0]),
                                    "about": "what belongs to no name; never count it as one of them"}
        if held_back:
            out["lines_not_shown"] = held_back
        if last := rest[-ENDS:]:
            out["last_lines"] = [self._line(k) for k in reversed(last)]
        if about and (between := rest[:-ENDS]):
            said = mentioned(about, [self._name(k) for k in between])
            if asked_for := [{**self._line(k), "place": TOP + i} for i, k in enumerate(between, 1) if self._name(k) in said][:TOP]:
                out["lines_asked_for"] = asked_for
        if rest and self.adds_up:
            out["the_other_lines"] = self._together(rest)
        if self.adds_up and len(order) > 3 and not self.lowest_first:
            out["the_three_largest_together"] = self._together(order[:3])
            out["all_the_others_after_those_three"] = self._together(order[3:])
        return out

    def moved_since(self, before: date) -> dict:
        if not self.adds_up:
            return {}
        zero, words = Decimal(0), self.words
        was = {k: self._first(r) for k, r in self._on(before).items()}
        change = {k: self.value.get(k, zero) - was.get(k, zero) for k in set(self.value) | set(was)}
        return {"moved_most_since_the_period_before": [
            {"name": self._name(k), "from": words.value(was.get(k, zero)), "to": words.value(self.value.get(k, zero)),
             "change": figures.say(change[k], words.unit, words.locale, signed=True)}
            for k in sorted(change, key=lambda k: -abs(change[k]))[:MOVERS] if change[k]]}


def _ends(found: list[tuple[Decimal, date]], words: FigureWords, others: list[tuple[Decimal, date]]) -> dict:
    """The highest and the lowest of ``found``. ``others`` are on the page too: one of them that is further out is named."""
    def end(value: Decimal, beyond: list[date]) -> dict:
        days = [d for v, d in found if v == value]
        # One of several equal months is not "the highest".
        return {"value": words.value(value), **({"period": words.period(days[0])} if len(days) == 1 else {"in_number_of_periods": len(days)}),
                **({"not_counting": words.period(max(beyond))} if beyond else {})}

    high, low = max(found)[0], min(found)[0]
    return {"highest": end(high, [d for v, d in others if v > high]), "lowest": end(low, [d for v, d in others if v < low])}


def _same_way(found: list[tuple[Decimal, date]], asked: date, words: FigureWords) -> dict | None:
    """How many periods in a row up to the one asked about the number has risen or fallen, when it is more than one."""
    row = [x for x in sorted(found, key=lambda x: x[1]) if x[1] <= asked]
    if not row or row[-1][1] != asked:
        return None
    first = len(row) - 1
    up = first and row[first][0] > row[first - 1][0]
    while first and row[first][0] != row[first - 1][0] and (row[first][0] > row[first - 1][0]) == up:
        first -= 1
    many = len(row) - 1 - first
    if many < 2:
        return None
    (was, start), (now, _) = row[first], row[-1]
    return {"number_of_periods": many, "way": "rose" if up else "fell", "from": words.period(start), "to": words.period(asked),
            "value": words.value(was), **words.change(now, was)}


def _below_zero(found: list[tuple[Decimal, date]], words: FigureWords) -> dict | None:
    """The stretch of periods under zero up to the last one that has ended, when it is more than one."""
    row: list[date] = []
    for v, d in sorted(found, key=lambda x: x[1], reverse=True):
        if v >= 0:
            break
        row.append(d)
    return {"number_of_periods": len(row), "from": words.period(row[-1]), "to": words.period(row[0])} if len(row) > 1 else None


#: A word and a name are the same thing in another form: "butikkene" is a shop.
_ENDINGS = ("", "s", "e", "r", "n", "t", "er", "en", "et", "a", "ene", "ne", "ers", "ens", "enes", "es")
_WORD = re.compile(r"[^\W\d_]{4,}", re.UNICODE)


def mentioned(text: str, names: list[str]) -> list[str]:
    """Which of ``names`` the sentence is about, as they stand in the answer."""
    folded = text.casefold()
    whole = [n for n in names if len(n) > 2 and re.search(rf"(?<!\w){re.escape(n.casefold())}(?!\w)", folded)]
    if whole:
        return whole
    said = _WORD.findall(folded)

    def alike(name: str) -> int:
        words = _WORD.findall(name.casefold())
        return sum(any(s.startswith(w) and s[len(w):] in _ENDINGS or w.startswith(s) and w[len(s):] in _ENDINGS for s in said) for w in words)

    hits = {n: alike(n) for n in names}
    best = max(hits.values(), default=0)
    return [n for n in names if best and hits[n] == best]
