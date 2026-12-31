"""From the rows of a widget to what its chart is drawn from."""
from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import cached_property
from typing import Any

from havn.engine.dashboards.widget import config_of
from havn.engine.report_charts.colors import colors_of
from havn.engine.report_charts.rules import (
    AS_THEY_ARE,
    BY_NAME,
    COUNTED,
    KINDS,
    MOST_PARTS,
    OF_ONE,
    OLDER,
    PILED,
    REST_COLOR,
    SERIES_COLORS,
    UNITS,
    WHOLE,
    CannotDraw,
)
from havn.engine.report_charts.text import (
    COLOR,
    SHARE,
    axis_text,
    date_text,
    date_writer,
    day_in,
    divided_by,
    format_number,
    grain_of,
    is_pattern,
    readable,
    rule_color,
    text_of,
    value_text,
    word,
    write_pattern,
)
from havn.engine.rounding import places, unsaid
from havn.engine.utils import number_in


def kpi_of(w: dict, locale: str = "en") -> dict | None:
    """The number a card shows, what it is held against and how far it is from it, as its card on the dashboard."""
    columns, rows = [str(c) for c in w.get("columns") or []], w.get("rows") or []
    if not columns or not rows:
        return None
    cfg, row, tile = config_of(w), rows[0], w.get("tile") or {}
    answer = "form" in tile
    asked = cfg.get("value_column")
    # Left alone, a card is about the first number there is, and not the date before it, also when the number is missing.
    missing = row.index(None) if None in row and day_in(row[0]) else 0
    about = columns.index(asked) if asked in columns else next((i for i, v in enumerate(row) if number_in(v) is not None), missing)
    against = cfg.get("comparison_column") if cfg.get("comparison_column") in columns else None
    if cfg.get("noComparison"):
        against = None
    elif against is None and not cfg.get("comparison_column") and not answer:
        against = next((columns[i] for i in range(about + 1, len(columns)) if number_in(row[i]) is not None), None)
    value, before = row[about], row[columns.index(against)] if against else None
    now, then = number_in(value), number_in(before)
    style, digits = cfg.get("kpiValueFormat"), cfg.get("kpiDecimals")

    def said(v: Any) -> str:
        if v is None:
            return "\u2013"
        if number_in(v) is None and (day := day_in(v)):
            return date_text(day, "hour" if day.hour or day.minute else "day", locale)
        if answer and not style and digits is None and not cfg.get("displayUnits") and number_in(v) is not None:
            unit = tile.get("unit")
            return value_text(number_in(v) or 0.0, locale) + (("" if unit == "%" and locale == "en" else "\u00a0") + unit if unit else "")
        return format_number(v, style or "auto", digits, cfg.get("currency"), locale, cfg.get("displayUnits"))

    names = (cfg.get("_visual") or {}).get("columnDisplayNames") or {}
    points = change = None
    if now is not None and then is not None:
        change = (now - then) / abs(then) * 100 if then else None
        if style == "percent":
            points = 100 * (now - then)
        elif "%" in (tile.get("unit"), str(cfg.get("suffix") or "").strip()):
            points = now - then
        elif SHARE.search(f"{columns[about]} {names.get(columns[about]) or ''}"):
            # 0.4 can be 40 % or 0.4 %. Nothing is said of how far it moved when the numbers do not show which.
            points = now - then if max(abs(now), abs(then)) > 1 else None
            change = change if points is not None else None
    return {
        "label": w.get("title") or names.get(columns[about]) or readable(columns[about]),
        "column": columns[about],
        "value": value,
        "display": f"{cfg.get('prefix') or ''}{said(value)}{cfg.get('suffix') or ''}",
        "color": rule_color(cfg.get("kpiConditionalRules"), value) or (cfg.get("kpiColor") if COLOR.fullmatch(str(cfg.get("kpiColor"))) else None),
        "subtitle": cfg.get("kpiSubtitle") or None,
        "comparison_column": (names.get(against) or readable(against)) if against else None,
        "comparison": before,
        "delta_pct": change,
        # How far a percentage moved: 40.7 % to 34.5 % is 6.2 points down, and not 15 %.
        "delta_points": points,
    }


@dataclass
class Column:
    index: int
    numeric: bool
    temporal: bool


def columns_of(columns: list[str], rows: list[list], read_as: dict | None = None) -> list[Column]:
    """What each column holds, from the first hundred rows, or what somebody has said it is."""
    out = []
    for i in range(len(columns)):
        known = [r[i] for r in rows[:100] if r[i] is not None and r[i] != ""]
        most = len(known) * 0.7
        dates, numbers = sum(day_in(v) is not None for v in known), sum(number_in(v) is not None for v in known)
        said = (read_as or {}).get(columns[i])
        temporal = dates > (0 if said == "temporal" else most) and said not in ("category", "numeric")
        numeric = not temporal and numbers > (0 if said == "numeric" else most) and said != "category"
        out.append(Column(i, numeric, temporal))
    return out


def plotted(cols: list[Column]) -> tuple[int, list[int]]:
    """The column along the axis and the ones drawn over it."""
    numeric = [c.index for c in cols if c.numeric]
    along = next((c.index for c in cols if c.temporal), next((c.index for c in cols if not c.numeric), None))
    if along is not None and numeric:
        return along, numeric[:4]
    if len(numeric) >= 2:
        return numeric[0], numeric[1:5]
    return 0, numeric[:1]


def place_of(columns: list[str], name: str | None) -> int:
    """Where a named column stands. The query builder names a date column after how it is grouped: event_date_month."""
    if not name:
        return -1
    return next((i for i, c in enumerate(columns) if c == name), next((i for i, c in enumerate(columns) if c.startswith(f"{name}_")), -1))


def chosen_places(kind: str, columns: list[str], cols: list[Column], encoding: dict | None) -> tuple[int, list[int]] | None:
    """The columns somebody has put on the axes of a chart without a series per name, or None where nobody has."""
    x, y, size = (place_of(columns, (encoding or {}).get(role)) for role in ("x", "y", "size"))
    if kind == "bubble" and max(x, y, size) >= 0:
        left = [c.index for c in cols if c.numeric and c.index not in (x, y, size)]
        along, up, area = (i if i >= 0 else left.pop(0) if left else -1 for i in (x, y, size))
        return (along, [up, area]) if min(along, up, area) >= 0 else None
    if x < 0 and y < 0:
        return None
    usual = plotted(cols)
    along = x if x >= 0 else usual[0]
    over = [y] if y >= 0 else [i for i in usual[1] if i != along]
    return (along, over) if over and along not in over else None


def split_by(kind: str, columns: list[str], rows: list[list], encoding: dict | None, read_as: dict | None = None, known: list | None = None) -> dict | None:
    """The encoding with the column that names a series filled in, where the rows can only be read that way. The names in
    ``known`` have been series here before, so a filter that leaves one of them does not make it something else."""
    given = None if kind in AS_THEY_ARE else encoding or None
    if (given or {}).get("color") or kind not in BY_NAME or len(columns) < 3:
        return given
    cols, given_ = columns_of(columns, rows, read_as), given or {}
    x = place_of(columns, given_["x"]) if given_.get("x") else plotted(cols)[0]
    numbers = [c.index for c in cols if c.numeric and c.index != x]
    y = place_of(columns, given_["y"]) if given_.get("y") else numbers[0] if len(numbers) == 1 else -1
    names = [c.index for c in cols if not c.numeric and c.index not in (x, y)]
    if x < 0 or y < 0 or len(names) != 1 or cols[x].numeric:
        return given
    pairs = {(str(r[x]), str(r[names[0]] or "")) for r in rows}
    before = bool(known) and all(str(r[names[0]] or "") in (known or []) for r in rows)
    if (len({str(r[x]) for r in rows}) == len(rows) and not before) or len(pairs) < len(rows):
        return given
    return {**given_, "x": columns[x], "y": columns[y], "color": columns[names[0]]}


def pivot(columns: list[str], rows: list[list], encoding: dict | None) -> tuple[list[str], list[list]] | None:
    """One column per value of the ``color`` column, or None when the encoding does not fit the result."""
    if not (encoding or {}).get("color"):
        return None
    color = place_of(columns, encoding["color"])
    if color < 0:
        return None
    x = place_of(columns, encoding["x"]) if encoding.get("x") else next((i for i in range(len(columns)) if i != color), -1)
    y = place_of(columns, encoding["y"]) if encoding.get("y") else next((i for i in range(len(columns)) if i not in (color, x)), -1)
    if x < 0 or y < 0:
        return None
    sizes: dict[str, float] = {}
    found: dict[str, tuple[Any, dict[str, Any]]] = {}
    for r in rows:
        name = "" if r[color] is None else str(r[color])
        sizes[name] = sizes.get(name, 0) + abs(number_in(r[y]) or 0)
        found.setdefault(str(r[x]), (r[x], {}))[1][name] = r[y]
    names = sorted(sizes, key=lambda n: [int(p) if p.isdigit() else p.lower() for p in re.split(r"(\d+)", n)])
    if len(names) > len(SERIES_COLORS):
        names.sort(key=lambda n: -sizes[n])
    places = list(found.values())
    if all(day_in(at) for at, _ in places):
        order = [str(at) for at, _ in places]
        if order not in (sorted(order), sorted(order, reverse=True)):
            places.sort(key=lambda p: str(p[0]))
    return [columns[x], *names], [[at, *(values.get(n) for n in names)] for at, values in places]


def _largest(sizes: list[float], most: int) -> list[int]:
    """The places of the ``most`` largest, in the order they stand."""
    return sorted(sorted(range(len(sizes)), key=lambda i: -sizes[i])[:most])


def folded(kind: str, columns: list[str], rows: list[list], split: bool, cfg: dict, locale: str) -> tuple[list[str], list[list], str | None]:
    """The rows with as many names as someone has chosen, and the word for the piece the others are added together in.

    As frontend/src/charts/fold.ts does it on a screen. With ``split`` every column after the first is a name.
    """
    def chosen(key: str) -> int | None:
        v = cfg.get(key)
        return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0 else None

    def size(cells: list) -> float:
        return sum(abs(number_in(v) or 0.0) for v in cells)

    def total(cells: list) -> float | None:
        known = [n for v in cells if (n := number_in(v)) is not None]
        return sum(known) if known else None

    places = chosen("along")
    most = chosen("rows") or (MOST_PARTS if kind in ("pie", "donut") and not split and len(rows) > MOST_PARTS + 1 else None)
    if not (most or places) or kind not in COUNTED or not rows:
        return columns, rows, None
    other, rest, word_ = word(locale, "other"), cfg.get("rest"), None
    cols = columns_of(columns, rows, (cfg.get("_visual") or {}).get("readAs"))
    x, drawn = (0, list(range(1, len(columns)))) if split else plotted(cols)
    if split and most and len(drawn) > most:
        kept = [drawn[i] for i in _largest([size([r[c] for r in rows]) for c in drawn], most)]
        gone = [c for c in drawn if c not in kept]
        together = rest == "together" if rest else kind in PILED
        columns = [columns[0], *(columns[c] for c in kept), *([other] if together else [])]
        rows = [[r[0], *(r[c] for c in kept), *([total([r[c] for c in gone])] if together else [])] for r in rows]
        drawn, word_ = list(range(1, len(columns))), other if together else None
    along = places if split else most
    if not along or cols[x].numeric or cols[x].temporal or len(rows) <= along:
        return columns, rows, word_
    by = drawn if split else drawn[:1]
    kept = list(range(along)) if kind == "funnel" else _largest([size([r[c] for c in by]) for r in rows], along)
    shown = [rows[i] for i in kept]
    if split or kind == "funnel" or not (rest == "together" if rest else kind in WHOLE):
        return columns, shown, word_
    gone = [r for i, r in enumerate(rows) if i not in set(kept)]
    return columns, [*shown, [other if c == x else total([r[c] for r in gone]) if c in drawn else None for c in range(len(columns))]], other


def without_order(names: list[str], rest: str | None = None) -> list[str]:
    """Groups that carry a number to be sorted by ("1 Not yet due", "2 1–30 days") without it, as ``withoutOrder`` in charts/columns.ts."""
    found = {n: re.match(r"(\d{1,2})[.):]?\s+(\S.*)$", n) for n in names if n != rest}
    numbers = sorted(int(m[1]) for m in found.values() if m)
    if len(numbers) < max(3, len(found)) or numbers[0] > 1 or numbers != list(range(numbers[0], numbers[0] + len(numbers))):
        return names
    if len({m[2] for m in found.values() if m}) < len(found):
        return names
    return [m[2] if (m := found.get(n)) else n for n in names]


@dataclass
class Series:
    name: str
    values: list[float | None]
    color: str = REST_COLOR
    panel: int = 0
    line: bool = False
    right: bool = False
    unit: str | None = None


@dataclass
class Input:
    """A widget's result with its settings, ready to draw."""

    kind: str
    columns: list[str]
    rows: list[list]
    cols: list[Column]
    x: int
    y: list[int]
    cfg: dict
    locale: str
    #: Of an answer: which of its series share a panel, are lines, or have a scale of their own.
    about: list[dict] = field(default_factory=list)
    #: Inches the plot has, and the width of the plot with its labels.
    size: tuple[float, float] = (6.0, 2.6)
    full: float = 6.4
    grain: str | None = None
    notes: list[str] = field(default_factory=list)

    def value(self, v: float) -> str:
        style = self.cfg.get("numberFormat")
        digits = self.cfg.get("decimalPrecision")
        if style in (None, "", "auto") and digits is None and not self.units:
            return value_text(v, self.locale, None, self.together)
        return format_number(v, "plain" if style in (None, "", "auto") else style, digits, self.cfg.get("currency"), self.locale, self.units)

    @cached_property
    def together(self) -> int | None:
        """The decimals of all the numbers, where they are of one thing. Several can be of different things."""
        if len(self.y) != 1:
            return None
        unit = self.about[0].get("unit") if self.about else None
        return places([number_in(r[self.y[0]]) for r in self.rows], unsaid(unit))

    @property
    def units(self) -> str | None:
        """What one of the numbers stands for, where they are written in thousands or more."""
        units, style = self.cfg.get("displayUnits"), self.cfg.get("numberFormat")
        return units if units in UNITS and style != "percent" and not is_pattern(style) else None

    def value_of(self, s: Series, digits: int | None = None) -> Callable[[float], str]:
        """How a number of ``s`` is written: a percentage stays one, whatever is chosen for the amounts beside it."""
        chosen = self.cfg.get("decimalPrecision")
        if s.unit == "%" or (s.unit and self.cfg.get("numberFormat") in (None, "", "auto") and not self.units):
            return lambda v: value_text(v, self.locale, s.unit, digits if chosen is None else int(chosen))
        return self.value

    def tick(self, v: float, step: float = 0, top: float = 0) -> str:
        style = self.cfg.get("numberFormat")
        if self.units:
            size = UNITS[self.units]["size"]
            return axis_text(v / size, step / size, self.locale, True)
        if style in (None, "", "auto", "currency", "compact"):
            return axis_text(v, step, self.locale, top=top)
        return self.value(v)

    def ticks(self, values: list[float], step: float) -> list[str]:
        """The numbers of the value axis, in the format it may have of its own. Of two that read the same, the nearest one is written."""
        own = self.cfg.get("axisFormat")
        own = own if is_pattern(own) else None
        top = max(map(abs, values), default=0)
        log = self.cfg.get("logScale")
        said = [write_pattern(v, own, self.locale) if own else self.tick(v, v if log else step, v if log else top) for v in values]
        size = 1.0
        if style := own or (str(self.cfg["numberFormat"]) if is_pattern(self.cfg.get("numberFormat")) else None):
            size = divided_by(style)
        elif self.units:
            size = UNITS[self.units]["size"]
        off = [abs(v / size - round(v / size)) for v in values]
        return ["" if any(o == t and (off[j], j) < (off[i], i) for j, o in enumerate(said) if j != i) else t for i, t in enumerate(said)]

    def labelled(self, s: Series) -> bool:
        """Whether the numbers of ``s`` are written on it: all of them, or those somebody has picked."""
        return not self.cfg.get("labelSeries") or s.name in self.cfg["labelSeries"]

    @property
    def text(self) -> float:
        """Points of the text of a chart."""
        size = self.cfg.get("textSize")
        if isinstance(size, (int, float)) and not isinstance(size, bool) and size > 0:
            return float(min(size, 40))
        return {"small": 7.0, "large": 9.5, "huge": 12.0}.get(size or "", 8.0)

    @property
    def beside(self) -> int:
        """Letters there is room for in a name to the left of the plot: a third of the width."""
        return max(8, int(self.full * 0.34 * 72 / (self.text * 0.56)))

    @property
    def numeric(self) -> list[int]:
        return [c.index for c in self.cols if c.numeric]

    @property
    def other(self) -> list[int]:
        return [c.index for c in self.cols if not c.numeric]

    def names(self, column: int, rows: list[list] | None = None) -> list[str]:
        """The cells of a column in full."""
        cells = [r[column] for r in (self.rows if rows is None else rows)]
        days = [day_in(v) for v in cells]
        if self.cols[column].temporal:
            saved = date_writer(self.cfg.get("dateFormat"))
            grain = self.grain if self.grain and column == self.x else grain_of([d for d in days if d])
            return [(saved(d, self.locale) if saved else date_text(d, grain, self.locale)) if d else str(v if v is not None else word(self.locale, "none"))
                    for d, v in zip(days, cells)]
        said = [text_of(v, self.locale) for v in cells if v is not None and v != ""]
        shown = without_order(said, self.cfg.get("_rest"))
        return [word(self.locale, "none") if v is None or v == "" else shown.pop(0) for v in cells]

    def series(self, columns: list[int] | None = None) -> list[Series]:
        columns = self.y if columns is None else columns
        colors = colors_of(self.cfg, [self.columns[i] for i in columns])
        out = []
        for i, color in zip(columns, colors):
            about = next((s for s in self.about if s.get("name") == self.columns[i]), {})
            own = {str(k).lower() for k in (self.cfg.get("seriesColors") or {})}
            out.append(Series(self.columns[i], [number_in(r[i]) for r in self.rows],
                              REST_COLOR if about.get("rest") and self.columns[i].lower() not in own else color,
                              int(about.get("panel") or 0), about.get("mark") in ("line", "area"), about.get("axis") == "right", about.get("unit")))
        return out

    def one(self) -> tuple[int, int]:
        """The column of names and the column of numbers, for a chart of one number per name."""
        if not self.numeric:
            raise CannotDraw
        y = next((i for i in self.y if i != self.x), self.numeric[0])
        return self.x, y


def read(w: dict, locale: str = "en") -> Input | None:
    """What a chart widget is drawn from, or None when it has no rows with a number."""
    columns, rows = [str(c) for c in w.get("columns") or []], [list(r) for r in w.get("rows") or []]
    if not columns or not rows:
        return None
    cfg = dict(config_of(w))
    tile = w.get("tile") or {}
    # Said in the box at a mark, and not drawn. Paper has no such box.
    tips = {str(c) for c in cfg.get("tipColumns") or []}
    kept = [i for i, c in enumerate(columns) if c not in tips]
    if 1 < len(kept) < len(columns):
        columns, rows = [columns[i] for i in kept], [[r[i] for i in kept] for r in rows]
    kind = str(w.get("chart_type") or "bar").lower()
    kind = OLDER.get(kind, kind)
    kind = kind if kind in KINDS else "bar"
    about = [dict(s) for s in tile.get("series") or []]
    if about and kind in OF_ONE and (len({s.get("panel") for s in about}) > 1 or any(s.get("axis") for s in about)):
        columns, rows, about = columns[:2], [r[:2] for r in rows], about[:1]
    read_as = (cfg.get("_visual") or {}).get("readAs")
    if tile.get("label") and len(columns) > 1 and kind in ("histogram", "boxplot"):
        # How the numbers of an answer are spread, also where the names they stand by are numbers, such as a grade.
        read_as = {columns[0]: "category", **(read_as or {})}
    by = None if about else split_by(kind, columns, rows, cfg.get("columnEncoding"), read_as, cfg.get("colorNames"))
    turned = pivot(columns, rows, by)
    counted, words = None, {}
    if turned:
        color = place_of(columns, (by or {}).get("color"))
        words = {str(r[color]): text_of(r[color], locale) for r in rows if isinstance(r[color], bool)}
        counted = (by or {}).get("y") or next((c for c in columns if c not in ((by or {}).get("x"), (by or {}).get("color"))), None)
        columns, rows = turned
    rest = tile.get("rest")
    if not about:
        columns, rows, rest = folded(kind, columns, rows, bool(turned), cfg, locale)
    if cfg.get("nullHandling") == "zero":
        rows = [[0 if v is None else v for v in r] for r in rows]
    visual = cfg.get("_visual") or {}
    given = {**(tile.get("labels") or {}), **(visual.get("columnDisplayNames") or {})}
    names = [given.get(c) or (words.get(c, c) if about or (turned and i) else readable(c)) for i, c in enumerate(columns)]
    # Colours and columns are saved under the names the query gives.
    called = {c.lower(): n for c, n in zip(columns, names)}
    cfg["seriesColors"] = {called.get(str(k).lower(), k): v for k, v in (cfg.get("seriesColors") or {}).items()}
    if rest:
        own = {str(k).lower(): v for k, v in cfg["seriesColors"].items()}
        cfg["seriesColors"][rest] = next((own[k] for k in (rest.lower(), "other", "andre") if own.get(k)), REST_COLOR)
    # The series are names here, so none of them says what the numbers are.
    cfg["_measure"] = (given.get(counted) or readable(counted)) if counted else None
    cfg["_rest"] = rest
    cfg["_by_name"] = bool(turned)
    cfg["_split"] = bool(turned or tile.get("split"))
    cfg["_settled"] = bool((tile.get("chosen") or {}).get("rows") or (not about and cfg.get("rows")))
    for key in ("comboBarColumns", "rightColumns", "labelSeries"):
        cfg[key] = [called.get(str(c).lower(), c) for c in cfg.get(key) or []]
    for s in about:
        s["name"] = called.get(str(s.get("name")).lower(), s.get("name"))
    cols = columns_of(columns, rows, read_as)
    if not any(c.numeric for c in cols):
        return None
    for c in cols:
        known = [] if c.numeric or c.temporal else [v for r in rows if (v := r[c.index]) is not None and v != ""]
        own = {str(k).lower(): v for k, v in cfg["seriesColors"].items()}
        shown = without_order([text_of(v, locale) for v in known], rest)
        cfg["seriesColors"].update({n: own[str(v).lower()] for n, v in zip(shown, known) if n != v and str(v).lower() in own})
    x, y = (0, list(range(1, len(columns)))) if about or turned else chosen_places(kind, columns, cols, cfg.get("columnEncoding")) or plotted(cols)
    if not y or (len(columns) < 2 and kind not in ("histogram", "gauge", "progress", "bullet", "boxplot")):
        return None
    if kind == "scatter" and not (turned or about):
        y = y[:1]
    # The numbers can be per month while the chart has one bar for each name.
    grain = tile.get("grain") if cols[x].temporal else None
    return Input(kind, names, rows, cols, x, y, cfg, locale if locale in ("nb", "en") else "en", about, grain=grain)
