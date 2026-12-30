"""A chart with a series per name: along time, or along the names of another column."""

from __future__ import annotations

from typing import Any

from havn.engine.ai.spec import OrderTerm
from havn.engine.dashboards import numbered
from havn.engine.dashboards.chart_rows import (
    COLOURS,
    EVERY,
    MOST,
    PIECES,
    READ,
    every_place,
    left_over,
    made_of,
    order_of,
    series_of,
)
from havn.engine.dashboards.forms import adds_up, asked_rows, axes_of, cut, ends, metrics_of
from havn.engine.dashboards.reader import plain_number, to_day

#: Names along the axis of a chart that also splits them, when the question named no number.
ALONG = 12
#: A part of a stack that is less than this share of all of it is a thread nobody can follow.
THREAD = 0.05


def split(reader, form: str, r, grain: str | None, most: int | None = None, places: int | None = None,
          others: str | None = None) -> dict | None:
    """The answer's first number along time or one dimension, with a series per name of another.

    ``most`` series and ``places`` along the axis where someone chose how many, and ``others`` what becomes of the rest.
    """
    along, by = axes_of(reader.answer)
    if along is None or by is None:
        return None
    return _Split(reader, form, r, grain, along, by, most, places, others).drawn()


class _Split:
    def __init__(self, reader, form: str, r, grain: str | None, along: str, by: str, most: int | None, places: int | None,
                 others: str | None) -> None:
        own = reader.spec.grain
        self.reader, self.form, self.r, self.along, self.by = reader, form, r, along, by
        self.most, self.places, self.leaves_out = most, places, others == "out"
        #: Whether time stands along the axis, and whether the series are periods.
        self.timed, self.over = along == own, by == own
        self.known: dict[str, dict] = {}
        self.metric = metrics_of(reader.answer)[0]
        self.adds = adds_up(reader.answer, reader.metrics, self.metric)
        self.grain = (grain or own) if self.timed or self.over else None
        self.x, self.series = (self.grain if self.timed else along), (self.grain if self.over else by)

    def _read(self, dimensions: list[str], per: str | None = None, order: list | None = None) -> list[list]:
        """Rows of the axis, the series and the number, those of the first two that were asked for."""
        reader = self.reader
        sql = reader.sql(self.r, metrics=[self.metric], dimensions=dimensions, grain=per, order_by=order or [])
        # The chart of every name asks for the same rows once more.
        got = self.known[sql] = self.known.get(sql) or reader.rows(sql, limit=READ)
        if got["truncated"]:
            raise OverflowError("too many rows to split")
        at = {c.lower(): i for i, c in enumerate(got["columns"])}
        keys = [at[k.lower()] for k in (self.x, self.series) if k.lower() in at]
        day = at.get(str(per).lower())
        return [[*(to_day(row[i]) if i == day and row[i] is not None else row[i] for i in keys),
                 plain_number(row[at[self.metric.lower()]])] for row in got["rows"]]

    def _periods(self) -> list:
        return sorted({k for k, _ in self._read([], self.grain) if k is not None})

    def _ranked(self, dim: str) -> tuple[list, str]:
        """The names of ``dim`` in the answer's own order or largest first, and which of them it is."""
        terms = self.reader.ordering({dim, self.metric}) or [OrderTerm(self.metric)]
        return [k for k, v in self._read([dim], None, terms) if v is not None], order_of(self.reader, dim)[0]

    def _sizes(self, dim: str) -> dict:
        return {k: v for k, v in self._read([dim]) if v is not None}

    def _names_as(self, dim: str, names: Any) -> dict:
        return numbered.names(names, dim in (self.reader.answer.get("numbered") or []), self.reader.locale, dim)

    def _choose_places(self) -> None:
        """What stands along the axis: ``every`` place there is, and ``keys``, the ones that are shown."""
        self.ends, self.picked = (0, 0), False
        if self.timed:
            self.keys = self.every = self._periods()
            self.order = "own"
        else:
            self.every, self.order = self._ranked(self.along)
            self.ends = ends(self.reader.answer, len(self.every), self.order, ALONG, self.places)
            self.keys = cut(self.every, self.ends)

    def _choose_series(self) -> None:
        """The names that get a colour, how many there are in all, and the order they are held in."""
        if self.over:
            names = self._periods()
            self.total, self.names, self.held = len(names), names[-(self.most or COLOURS):], "own"
            return
        names, self.held = self._ranked(self.by)
        self.total, asked = len(names), asked_rows(self.reader.answer) if self.timed else None
        most = self.most or (min(asked, COLOURS) if asked else self.total if self.total <= COLOURS else MOST)
        if self.held == "own" and self.total > most:
            big = {k for k, _ in sorted(self._read([self.by]), key=lambda p: -(p[1] or 0))[:most]}
            names = [k for k in names if k in big]
        self.names = names[:most]
        if self.form in ("stacked", "stacked100") and self.adds and self.held == "desc" and not (self.most or asked) and not self.leaves_out:
            self.names = self._without_threads(self.names)

    def _without_threads(self, names: list) -> list:
        sizes = {k: abs(v) for k, v in self._sizes(self.by).items()}
        thick = [n for n in names if sizes.get(n, 0) >= THREAD * float(sum(sizes.values()))]
        # Two threads are still told apart, and one colour is no split.
        return thick if len(thick) > 1 and len(names) - len(thick) > 2 else names

    def _cells(self) -> dict[tuple, Any] | None:
        cells: dict[tuple, Any] = {}
        for k, name, v in self._read([d for d in self._dimensions() if d], self.grain):
            if (k, name) in cells:
                # Two names a mask made alike cannot be told apart, so there is nothing to split by.
                return None
            cells[k, name] = v
        return cells

    def _dimensions(self) -> list[str | None]:
        return [None if self.timed else self.along, None if self.over else self.by]

    def _bring_back_lost(self, cells: dict) -> None:
        """A group with a colour in the key and no bar in the chart is a promise not kept."""
        if self.timed or self.places or len(self.keys) == len(self.every):
            return
        shown = set(self.keys)
        seen = {n for k, n in cells if k in shown}
        lost = [k for k in self.every if any((k, n) in cells for n in self.names if n not in seen)]
        if lost and len(lost) <= ALONG:
            wanted = {*shown, *lost}
            self.keys, self.ends, self.picked = [k for k in self.every if k in wanted], (0, 0), True

    def _rows(self, cells: dict, rest: bool, along_as: dict) -> list[list]:
        """A row per place along the axis: its name, the number of each series, and what the others come to."""
        whole = dict(self._read([] if self.timed else [self.along], self.grain if self.timed else None)) if rest else {}
        rows = []
        for k in self.keys:
            row = [cells.get((k, n)) for n in self.names]
            others = [left_over(whole[k], row) if whole.get(k) is not None else None] if rest else []
            rows.append([along_as.get(k, k), *row, *others])
        return every_place(rows, self.grain if self.timed else None)

    def _rest(self, cells: dict, places: list, names_as: dict) -> dict | None:
        """What the names without a colour are, for each place along the axis."""
        shown = set(self.names)
        gone = list(dict.fromkeys(n for _, n in cells if n not in shown))
        return made_of([names_as.get(n, n) for n in gone], [[cells.get((k, n)) for n in gone] for k in places])

    def _every(self) -> dict | None:
        """The same chart with every name, for someone who asks for all of them.

        Bars of the names where they are too many to tell apart.
        """
        places = 0 if self.timed else len(self.every)
        names = 0 if self.over else self.total
        if max(names, places) <= PIECES:
            self.most, self.places, self.leaves_out = names or self.most, places or None, True
            return self._drawn()
        cut = self.by if names > len(self.names) else self.along
        sizes = sorted(self._sizes(cut).items(), key=lambda p: -p[1])[:EVERY]
        named = self._names_as(cut, [k for k, _ in sizes])
        return {"form": "bars", "x": cut, "grain": None, "rows": [[named.get(k, k), v] for k, v in sizes],
                "series": [series_of(self.reader, self.metric)], "adds": self.adds,
                "names": max(names, places), "shown": len(sizes), "order": "desc"}

    def drawn(self) -> dict | None:
        out = self._drawn()
        cut = (not self.over and self.total > len(self.names)) or (not self.timed and len(self.keys) < len(self.every))
        if out and self.reader.opens and cut:
            out["all"] = self._every()
        return out

    def _drawn(self) -> dict | None:
        self._choose_places()
        self._choose_series()
        cells = self._cells()
        if cells is None:
            return None
        self._bring_back_lost(cells)
        rest = self.adds and not self.over and self.total > len(self.names) and not self.leaves_out
        along_as = {} if self.timed else self._names_as(self.along, self.every)
        names_as = {} if self.over else self._names_as(self.by, {n for _, n in cells})
        rows = self._rows(cells, rest, along_as)
        if not rows or not self.names:
            return None
        below = any(v is not None and v < 0 for row in rows for v in row[1:])
        form = "stacked" if self.form == "stacked100" and below else self.form
        mark = {"lines": "line", "grouped": "column"}.get(form, "stack")
        series = [series_of(self.reader, self.metric, name=names_as.get(n, n), mark=mark) for n in self.names]
        if rest:
            series.append(series_of(self.reader, self.metric, name=None, mark=mark, rest=True))
        count = None if self.timed else len(self.every)
        return {
            "form": form,
            "x": self.x,
            "grain": self.grain if self.timed else None,
            "split": self.by,
            "split_grain": self.grain if self.over else None,
            "rows": rows,
            "series": series,
            "left": self._rest(cells, [row[0] for row in rows] if self.timed else self.keys, names_as) if rest else None,
            "adds": self.adds,
            "names": self.total,
            "shown": len(self.names),
            "order": self.order,
            "split_order": "last" if self.over else "asc" if self.held == "asc" else "desc",
            "along": count,
            "along_shown": None if self.timed else len(self.keys),
            "ends": list(self.ends) if self.ends[1] else None,
            "picked": self.picked and len(self.keys) < (count or 0),
        }
