"""A tile on a saved answer or a metric: which time it is of, what it says, and how it looks.

:class:`AnswerTile` is made for one widget in one opening of a dashboard, and :meth:`AnswerTile.said` is everything both
views show of it.
"""

from __future__ import annotations

import datetime as _dt
from typing import TYPE_CHECKING, Any

from havn.engine import account_names
from havn.engine.ai.spec import spec_of
from havn.engine.dashboards import look, naming, pictures
from havn.engine.dashboards.figure import figure_of_tile, opening_of
from havn.engine.dashboards.forms import (
    SPLITS,
    along_of,
    asked_rows,
    chosen_rows,
    fit_form,
    fit_step,
    form_of,
    order_of,
    ordered,
    orders_for,
    rest_of,
    rows_of,
    steps_for,
    title_per,
    title_rows,
    offered,
    way_of,
    ways_for,
)
from havn.engine.dashboards.measure import measure_first
from havn.engine.dashboards.reader import Reader, day_after, guarded, number_type
from havn.engine.dashboards.widget import config_of
from havn.engine.dashboards.windows import DAYS, Range, Window
from havn.engine.wizard.copy import pick
from havn.engine.wizard.numbers import missing_budget, money, openings, past_balances, shown_period, yesterday
from havn.engine.wizard.numbers.periods import MONTHS_IN
from havn.engine.wizard.plans.fixed_dates import the_time, window_of
from havn.engine.wizard.plans.plan import column_labels
from havn.engine.wizard.saved import answers
from havn.engine.wizard.sources import who_sees

if TYPE_CHECKING:
    from havn.engine.dashboards.tiles import DashboardRun

#: Periods that end today or where the data ends: what is owed is then what is owed now.
_ROLLING_ON = ("last12", "last12_now", "this_year", "all", "today", "this_week", "last7", "this_month")


def gone(widget: dict) -> dict:
    """What a tile says when its answer or metric has been deleted."""
    return {"title": widget.get("title") or str(widget.get("source_ref") or ""), "form": None, "forms": [], "step": None,
            "steps": [], "problem": "deleted", "timed": False, "in_period": False, "value": None, "change": None}


def _as_day(value: Any) -> _dt.date | None:
    try:
        return _dt.date.fromisoformat(str(value)[:10]) if value else None
    except ValueError:
        return None


def _asked_day(answer: dict) -> Range | None:
    """The one day, week, month or year an answer was asked about by its date, or the year or month its steps are in."""
    if many := openings.stretch(answer):
        return Range(*openings.whole_steps(answer, *many))
    grain, day = str(spec_of(answer).grain), _as_day(answer.get("period"))
    return Range(day, day_after(day, grain)) if day and grain in ("day", "week", *MONTHS_IN) else None


def _day_of(got: dict) -> _dt.date | None:
    """The one day a figure is of. None for one of several."""
    if got.get("value") is None or got.get("opening") or not got.get("from") or not got.get("to"):
        return None
    return got["from"] if got["to"] - got["from"] == _dt.timedelta(days=1) else None


class AnswerTile:
    def __init__(self, run: DashboardRun, widget: dict, answer: dict) -> None:
        self.run, self.widget, self.config = run, widget, config_of(widget)
        self.spec = spec_of(answer)
        self.form = fit_form(answer, form_of(widget, timed=bool(self.spec.grain)), run.metrics)
        # An order chosen on the tile is the answer read in that order: its own file is left as it is.
        self.orders = orders_for(answer, self.form)
        self.order = order_of(widget) if self.orders else None
        self.asked, self.answer = answer, ordered(answer, self.order)
        self.rows = rows_of(widget, self.answer)
        self.step = fit_step(self.answer, self.config.get("step"))
        self.name = widget.get("title") or pick(answer.get("title"), run.locale) or ""
        self.history, self.problem = run.history(widget)
        self._choose_time()
        self.unit = money.units(self.answer, run.metrics, run.locale, run.currency).get(self.spec.metric)
        self.got: dict[str, Any] = {}

    def _choose_time(self) -> None:
        """Whether the tile is of the page's time, of the time its name says, or of the one it was asked about."""
        run, answer, name = self.run, self.answer, self.name
        _, dates, self.missed = run.filters_for(answer, self.widget)
        # A question about one day, month or year is about that one, as on its own page, until somebody picks another time here.
        self.dates = dates or (None if run.picked_period or answer.get("balance") else _asked_day(answer))
        newest = run.newest(self.history or [])
        named = None if self.dates else window_of(name, run.today, newest)
        # The answer knows the time its name says better than the name does.
        kept = bool(named) and shown_period.named(answer) and shown_period.possible(answer) and not self.spec.grain
        if kept:
            named = None
        elif named and not self.spec.grain and the_time(name) and the_time(name)[0] == "day":
            # What stands on a day is everything up to it, and not the rows of that day.
            named = "all"
        # "Per month this year" is of this year wherever it stands, until somebody picks another time here.
        self.steps = None if named or self.dates or run.picked_period else shown_period.of_steps(answer, run.today,
                                                                                                 newest)
        self.named = named or self.steps
        elsewhere = run.picked_period or self.named or self.dates
        # An answer without a step of time is of the time it was asked about until somebody picks another here. One that
        # was asked about no time is of the page's.
        self.its_own = kept or (answer.get("window") not in (None, "all")
                                and not (elsewhere or self.spec.grain or answer.get("balance")))
        if self.its_own:
            self.asked = shown_period.put_on(run.conn, self.asked, run.metrics, run.user, run.locale, today=run.today)
            self.answer = ordered(self.asked, self.order)
        # One per day is read for the day that was last, here as on its own page.
        self.last = not elsewhere and self.spec.grain == self.step == "day" and self.form != "table"
        self.period = (Window("custom", self.dates) if self.dates
                       else run.window("all" if self.its_own else self.named) if self.named or self.its_own else run.period)

    def _stood_on(self, reader: Reader) -> tuple[bool, _dt.date | None]:
        """Whether the page is set to a time that is over, and the day what is owed is then read for."""
        page = self.run.period
        over = page.id not in _ROLLING_ON and page.range.end and page.range.end <= self.run.today
        chosen = bool(over and not self.dates and not self.named)
        # What is owed at the end of October, on a page that is set to October.
        if chosen and not self.spec.grain and not reader.dated and past_balances.follows(self.run.conn, self.run.project_dir, self.answer):
            return chosen, page.range.end - _dt.timedelta(days=1)
        return chosen, None

    def _other_chart(self) -> str | None:
        """The chart somebody picked in place of the usual one for the form, such as a treemap for bars."""
        way = way_of(self.form, self.widget.get("chart_type"))
        return way if way != self.form else None

    def _try(self, read: Any, day: _dt.date | None = None) -> tuple[Any, str | None]:
        return guarded(self.run.name_of(self.widget), read, day, self.run.project_dir)

    def _read(self) -> None:
        """The figure and what is drawn, with what the time it is of adds to them."""
        run, widget, config = self.run, self.widget, self.config
        reader = run.reader(self.answer, widget)
        which = None
        if pictures.asks_which(self.asked):
            which = reader if self.asked is self.answer else run.reader(self.asked, widget)
        chosen, day = self._stood_on(reader)
        read, self.problem = self._try(lambda: figure_of_tile(
            reader, self.form, self.history, self.period, run.project_dir, run.locale, self.step, run.today, self.rows,
            bool(config.get("oneChart")),
            {"series": chosen_rows(widget), "along": along_of(widget), "rest": rest_of(widget),
             "way": self._other_chart()},
            which=which, page=run.period if self.named and self.named != "all" and not self.steps and self.spec.grain else None,
            last=self.last, summed=config if config.get("showSummary") else None, config=widget.get("config")), day)
        self.got = read or {}
        if self.got:
            self._say_when(chosen, day)
        if self.got and self.problem is None:
            self._say_opening(reader, day)
        if self.got and self.got.get("value") is None and (by := run.shut(self.answer)):
            self.problem, self.got = "hidden", {"hidden_by": by["by"], "problem": "hidden"}
        self._beside_yesterday()
        if self.got.get("picture") and not run.opens_rest:
            self.got["picture"].pop("left", None)
        self._label()

    def _say_when(self, chosen: bool, day: _dt.date | None) -> None:
        """Which time the figure is of, when that is another than the page's."""
        got, run, answer = self.got, self.run, self.answer
        if self.last:
            got["fixed"] = True
        if self.its_own and (answer.get("over") or {}).get("id") in DAYS:
            # The rows are held in months, and the number is of a day or a week.
            own = answer["spec"]
            got.update({"from": _dt.date.fromisoformat(own["start"]), "to": _dt.date.fromisoformat(own["end"])}, so_far=None)
        if (self.named or self.its_own) and got.get("in_period") and self.period.range != run.period.range:
            # Its name says which time it is of, and that is not the one chosen for the page.
            got.update(in_period=False, fixed=True)
        if got.get("from") and got.get("to") and day_after(got["from"], str(got.get("grain") or self.spec.grain or "month")) < got["to"]:
            got["over"] = naming.over_all(self.name, answer, run.metrics, self.spec.metric)
        if not self.spec.grain and (self.named == "all" or not got.get("from")):
            with past_balances.on(run.project_dir, day):
                got.update(answers.standing(run.conn, run.project_dir, answer, run.user, self.name, run.metrics))
            if day:
                got.update(as_of=day, followed=True)
            elif chosen and not got.get("about"):
                got["apart"] = True

    def _say_opening(self, reader: Reader, day: _dt.date | None) -> None:
        amounts = self.config.get("amounts") or self.run.usual_amounts(self.widget, self.got, self.unit)
        with past_balances.on(self.run.project_dir, day):
            self.got["opening"], _ = self._try(lambda: opening_of(
                reader, self.asked, self.form, self.got, self.run.project_dir, chosen_rows(self.widget), amounts, self.name,
                chosen=self.period.kind != "all"))
        if self.got["opening"]:
            self.got["lead"] = None

    def _beside_yesterday(self) -> None:
        """What is usual on such a day, and how much the day has left."""
        run, day = self.run, _day_of(self.got) if self.step == "day" and self.unit != "%" else None
        if day:
            self.got["than_usual"] = yesterday.usual(self.history or [], day, self.unit, run.locale)
            self.got["left"] = yesterday.left(run.conn, run.user, day, self.got.get("value"), self.unit, run.locale) if self.unit else None

    def _called(self, metric: str) -> str:
        return naming.group_label(metric, self.answer, self.run.metrics, self.run.locale)

    def _label(self) -> None:
        """Names on the chart, on the other numbers beside the figure, and on the figure itself."""
        got = self.got
        naming.label(got.get("picture"), self.answer, self.run.locale)
        for other in got.get("also") or []:
            other["label"] = money.named(self._called(other["metric"]), other["unit"])
            if "own" in other:
                other["when"] = missing_budget.when_text(other["when"], str(self.spec.grain), self.run.locale)
                other["first"] = money.named(self._called(self.spec.metric), self.unit)
        if not self.spec.dimensions and self.form != "table":
            got.update(measure_first(got, self._called(self.spec.metric), self.unit))

    def _title(self) -> str:
        """The tile's own title, or the answer's as it reads with the step and the number of names chosen here."""
        if self.widget.get("title"):
            return self.widget["title"]
        title = title_per(pick(self.answer.get("title"), self.run.locale) or "", self.spec.grain, self.step, self.run.locale)
        # Beside a split the number a question names is of the names along the axis.
        crossed = self.form in SPLITS and bool(self.spec.dimensions) and not (self.got.get("picture") or {}).get("grain")
        return title_rows(title, asked_rows(self.answer), along_of(self.widget) if crossed else self.rows)

    def _look(self) -> tuple[dict, str | None, str | None]:
        """How the tile is drawn, and the way of writing amounts chosen on it and the usual one."""
        settings = look.of_config(self.widget.get("config"))
        if settings.get("seriesColors"):
            settings["seriesColors"] = account_names.colours_for(settings["seriesColors"], self.run.shown_names(self.got))
        own, usual = settings.get("amounts"), self.run.usual_amounts(self.widget, self.got, self.unit)
        if usual and not own:
            settings["amounts"] = usual
        return money.look(settings, self.answer, self.run.metrics, self.run.locale), own, usual

    def said(self) -> dict:
        """Everything the tile says, with ``problem`` when it has no numbers."""
        run, widget, answer = self.run, self.widget, self.answer
        if self.problem is None:
            self._read()
        drawn, own_amounts, usual_amounts = self._look()
        title = self._title()
        empty = (self.got.get("problem") or self.problem) == "empty"
        return {
            "title": title,
            "form": self.form,
            "forms": offered(ways_for(answer, run.metrics), answer, self._other_chart() or self.form,
                             self.got.get("picture")),
            "rows": self.rows,
            "chosen": {"rows": chosen_rows(widget), "along": along_of(widget), "rest": rest_of(widget),
                       **({"amounts": own_amounts} if own_amounts else {})},
            "usual_amounts": usual_amounts,
            "step": self.step,
            "steps": steps_for(answer),
            "order": self.order,
            "orders": self.orders,
            "metric": self.spec.metric,
            "label": column_labels(answer, run.locale).get(self.spec.metric.lower()),
            "unit": self.unit,
            "type": number_type([self.got.get("value"), *(v for _, v in self.got.get("points") or []),
                                 *(v for _, v in self.got.get("bars") or [])]),
            "called": naming.called(answer, run.locale, run.metrics, counts=self.unit, title=title),
            "among": answers.among(run.project_dir, {**answer, "title": title}, run.locale),
            "timed": bool(self.spec.grain),
            "time": (answer.get("over") or {}).get("label"),
            "in_period": False,
            "value": None,
            "change": None,
            "unfiltered": self.missed,
            "why": run.why_not(widget, self.missed),
            "problem": self.problem,
            "yours": self._try(lambda: who_sees.said(run.conn, run.project_dir, answer, run.user, run.locale, empty))[0],
            "look": drawn,
            **self.got,
        }
