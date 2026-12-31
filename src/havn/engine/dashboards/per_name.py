"""A chart of an answer per name: bars, or the parts of a pie."""

from __future__ import annotations

from typing import Any

from havn.engine.ai.spec import OrderTerm
from havn.engine.dashboards import numbered
from havn.engine.dashboards.chart_rows import (
    COLOURS,
    EVERY,
    MOST,
    PIECES,
    left_over,
    made_of,
    order_of,
    panels,
    series_of,
    sorted_by,
    usable,
)
from havn.engine.dashboards.forms import adds_up, asked_rows, cut, ends, metrics_of, names_of
from havn.engine.wizard.plans.parts import is_difference
from havn.engine.wizard.saved import answers

#: Bars on an answer's own page, when the question named no number.
BARS = 10


def _told_of(reader, r, dim: str) -> dict:
    """What else the answer says of each name in words, such as the address of a lift: ``{name: "Storgata 5, Bergen"}``.

    Empty unless each name has one of it, and nothing where a column of it is hidden.
    """
    others = [str(d) for d in reader.spec.dimensions if str(d) != dim]
    if not others:
        return {}
    sql = reader.sql(r, metrics=[reader.metric], dimensions=[dim, *others], grain=None, order_by=[])
    got = reader.rows(sql)
    columns, rows = [c.lower() for c in got["columns"]], got["rows"]
    if got["truncated"] or got.get("few") or len({row[0] for row in rows}) < len(rows) or answers.masked_columns(
            reader.conn, reader.opens, sql, got["columns"], reader.user):
        return {}
    words = [i for o in others if (i := columns.index(o.lower())) and str(got["column_types"][i]).upper().startswith("VARCHAR")
             and not all(str(row[i] or "").strip().isdigit() for row in rows)]
    return {row[0]: ", ".join(str(row[i]).strip() for i in words if str(row[i] or "").strip()) for row in rows} if words else {}


def per_name(reader, form: str, r, rows: int | None = None, rest: str | None = None,
             steps: bool = False) -> dict | None:
    """Every number of the answer per name, in the answer's own order or largest first. With ``steps`` they are ups and
    downs on the way to a sum, and those that are not shown can be one step together whatever they come to."""
    dim = names_of(reader.answer)
    return _PerName(reader, r, dim, form == "pie", rows, rest, steps).drawn() if dim is not None else None


class _PerName:
    def __init__(self, reader, r, dim: str, pie: bool, rows: int | None, rest: str | None, steps: bool) -> None:
        self.reader, self.r, self.dim, self.pie, self.asked, self.others_as = reader, r, dim, pie, rows, rest
        self.steps = steps
        self.names = metrics_of(reader.answer)
        if (reader.answer.get("chart") or {}).get("y") in (self.names[0], self.names[:1]) and is_difference(
                getattr(reader.metrics.get(self.names[0]), "measure", "")):
            # What it is a difference between is so much longer that it could not be seen. The table has both.
            self.names = self.names[:1]
        if pie and self._adds(reader.metric):
            # A pie has room for one number, and it is the one that stands over it.
            self.names = [reader.metric, *(n for n in self.names if n != reader.metric)]
        self.order, self.by = order_of(reader, dim)

    def _adds(self, name: str) -> bool:
        return adds_up(self.reader.answer, self.reader.metrics, name)

    def _read(self) -> None:
        """The rows, and the column their names stand by where it is not a number."""
        reader, names = self.reader, self.names
        self.beside = sorted_by(reader, self.dim)
        if self.beside:
            order = [*reader.ordering({self.beside, *names}), OrderTerm(self.dim, "asc")]
            self.got = reader.rows(reader.sql(self.r, metrics=names, dimensions=[self.dim, self.beside], grain=None, order_by=order))
            if len({row[0] for row in self.got["rows"]}) == len(self.got["rows"]):
                return
            # A name that is there under two of them has no one place in that order.
            self.beside, self.order = None, "desc"
        order = reader.ordering({self.dim, *names}) or [OrderTerm(names[0])]
        self.got = reader.rows(reader.sql(self.r, metrics=names, dimensions=[self.dim], grain=None, order_by=order))
        dated = reader.types.get(self.dim.lower(), "").upper().startswith(("DATE", "TIMESTAMP"))
        if dated and not reader.ordering({self.dim, *names}):
            # Days and months stand by the calendar, the newest first, and not by their size.
            self.got["rows"].sort(key=lambda row: (row[0] is not None, row[0]), reverse=True)
            self.order = "own"

    def _label(self) -> None:
        """What each row is called, and what else is known of a name for someone who opens it."""
        reader, names = self.reader, [row[0] for row in self.got["rows"]]
        shown_as = numbered.names(names, self.dim in (reader.answer.get("numbered") or []), reader.locale, self.dim)
        told = _told_of(reader, self.r, self.dim) if reader.opens and not self.beside else {}
        self.more = {"beside": {str(shown_as.get(v, v)): told[v] for v in names if told.get(v)}} if told else {}
        self.labels = [shown_as.get(v, v) for v in names]

    def drawn(self) -> dict | None:
        self._read()
        self.values = usable(self.reader, self.got, self.names)
        first = self.values[self.names[0]]
        self.kept = [i for i, v in enumerate(first) if v is not None]
        if not self.kept:
            return None
        self._label()
        self.adds = self._adds(self.names[0]) and all(first[i] >= 0 for i in self.kept)
        base = {"x": self.dim, "grain": None, "order": self.order, "by": self.by, "names": len(self.kept), "adds": self.adds,
                "whole": sum(first[i] for i in self.kept) if self.adds else None}
        self.pie = self.pie and self.adds and any(first[i] > 0 for i in self.kept)
        out = {**base, **(self._slices() if self.pie else self._bars())}
        if self.reader.opens and out["shown"] < len(self.kept):
            out["all"] = {**base, **self._every()}
        return out

    def _every(self) -> dict:
        """The same with every name, for someone who asks for all of them."""
        self.asked, self.others_as = min(len(self.kept), EVERY), "out"
        return self._slices() if self.pie and len(self.kept) <= PIECES else self._bars()

    def _slices(self) -> dict:
        first, out = self.values[self.names[0]], self.others_as == "out"
        parts = [(self.labels[i], first[i]) for i in self.kept]
        most = self.asked or asked_rows(self.reader.answer) or (len(parts) if len(parts) <= COLOURS else MOST)
        shown, others = parts[:most], [] if out else parts[most:]
        rows = [[k, v] for k, v in shown]
        if others:
            rows.append([None, left_over(sum(v for _, v in parts), [v for _, v in shown])])
        return {
            "form": "pie",
            "shown": len(shown),
            "rest": bool(others),
            "rows": rows,
            "left": made_of([k for k, _ in others], [[v for _, v in others]]),
            "whole": sum(v for _, v in (shown if out else parts)),
            **self.more,
            "series": [series_of(self.reader, self.names[0], mark="slice")],
        }

    def _say_what_they_stand_by(self) -> None:
        """The order can only be followed when what it is by can be read."""
        at = [c.lower() for c in self.got["columns"]].index(self.beside.lower())
        self.labels = [v if row[at] is None else f"{v}, {row[at]}" for v, row in zip(self.labels, self.got["rows"])]

    def _sums(self, others: list[int], drawn: dict[str, int]) -> list:
        """What the others come to together, for each number that can be added up."""
        return [sum(v for i in others if (v := self.values[n][i]) is not None) if self._adds(n) else None for n in drawn]

    def _bars(self) -> dict:
        reader, values = self.reader, self.values
        if self.beside:
            self._say_what_they_stand_by()
        first_last = ends(reader.answer, len(self.kept), self.order, BARS, self.asked)
        shown = cut(self.kept, first_last)
        # The bars are of the number they stand in order by.
        names = sorted(self.names, key=lambda n: self.order != "own" and n != self.by)
        drawn = panels([n for n in names if n in values], values, reader.units)
        # Together the others are one more bar, and only of a number that can be added up.
        added = self.others_as == "together" and (self._adds(self.names[0]) if self.steps else self.adds)
        others = [i for i in self.kept if i not in set(shown)] if added else []
        sums = self._sums(others, drawn) if others else []
        if sums and sums[0] is None:
            others = []

        def rows(which: list[int]) -> list[list[Any]]:
            return [[self.labels[i], *(values[n][i] for n in drawn)] for i in which]

        left = [values[next(iter(drawn))][i] for i in others]
        return {
            "form": "bars",
            "shown": len(shown),
            "rest": bool(others),
            "ends": list(first_last) if first_last[1] else None,
            "left": made_of([self.labels[i] for i in others], [left]) if others else None,
            **self.more,
            **({"sorted_by": self.beside} if self.beside else {}),
            "series": [series_of(reader, n, panel=p) for n, p in drawn.items()],
            "rows": rows(shown) + ([[None, *sums]] if others else []),
        }
