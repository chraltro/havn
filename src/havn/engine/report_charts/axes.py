"""Axes, labels at the marks, and the key."""
from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

from havn.engine.report_charts.colors import ink_on
from havn.engine.report_charts.rows import Input, Series
from havn.engine.report_charts.rules import GRID, INK_SECONDARY, REST_COLOR, SURFACE, CannotDraw
from havn.engine.report_charts.text import date_text, date_writer, day_in, grain_of, percent_text, word
from havn.engine.utils import number_in


def nice_steps(low: float, high: float, wanted: int = 4) -> list[float]:
    """Ticks in steps of 1, 2 or 5 times a power of ten that hold both ends."""
    if low == high:
        low, high = (0.0, 1.0) if not low else (0.0, high) if high > 0 else (low, 0.0)
    rough = (high - low) / wanted
    size = 10 ** math.floor(math.log10(rough))
    share = rough / size
    step = size * (1 if share <= 1.5 else 2 if share <= 3 else 5 if share <= 7 else 10)
    first, last = math.floor(low / step + 1e-9), math.ceil(high / step - 1e-9)
    return [float(f"{i * step:.12g}") for i in range(first, last + 1)]


def style_axes(ax: Any, c: Input, lying: bool = False) -> None:
    ax.set_facecolor(SURFACE)
    for side in ("top", "right", "left" if not lying else "bottom"):
        ax.spines[side].set_visible(False)
    for side in ("bottom", "left"):
        ax.spines[side].set_color("#b9b8b3")
    ax.tick_params(colors=INK_SECONDARY, labelsize=c.text, length=0)
    ax.set_axisbelow(True)


def outline(ax: Any, corners: list[tuple[float, float]], steps: str, **style: Any) -> None:
    """A shape through ``corners``. ``steps`` has a letter for each: M to begin, L for a line, C for a curve, Z to close."""
    from matplotlib import patches, path

    kinds = {"M": path.Path.MOVETO, "L": path.Path.LINETO, "C": path.Path.CURVE4, "Z": path.Path.CLOSEPOLY}
    if corners:
        ax.add_patch(patches.PathPatch(path.Path(corners, [kinds[s] for s in steps]), **style))


def scale_key(ax: Any, c: Input, values: list[float], shade: Callable[[float], str], at: tuple[float, float]) -> None:
    """What the ends of a scale of colours stand for, and its middle where it goes both ways from zero."""
    low, high = min(values), max(values)
    ends = dict.fromkeys([low, 0.0, high] if low < 0 < high else [low, high])
    marks = [ax.bar([0], [0], color=shade(v), label=c.tick(v)) for v in ends]
    ax.legend(handles=marks, frameon=False, fontsize=c.text, labelcolor=INK_SECONDARY, loc="upper left",
              bbox_to_anchor=at, ncol=len(marks), handlelength=1.1, handleheight=0.9, columnspacing=1.2, borderaxespad=0.1)


def key_by_value(ax: Any, c: Input, marks: dict[str, tuple[float, bool]], at: tuple[float, float]) -> None:
    """What the colours that follow the number stand for (:func:`.colors.by_value`)."""
    said, stepped = [], any(begins for _, begins in marks.values())
    for value, begins in marks.values():
        stretch = "from_value" if begins else "below_value" if stepped else None
        said.append(word(c.locale, stretch, value=c.tick(value)) if stretch else c.tick(value))
    handles = [ax.bar([0], [0], color=color, label=t) for color, t in zip(marks, said)]
    ax.legend(handles=handles, frameon=False, fontsize=c.text, labelcolor=INK_SECONDARY, loc="upper left",
              bbox_to_anchor=at, ncol=len(handles), handlelength=1.1, handleheight=0.9,
              columnspacing=1.2, borderaxespad=0.1)


def blank_axes(ax: Any) -> None:
    ax.set_axis_off()


def ends_are_set(c: Input) -> bool:
    """Whether someone chose where the value axis ends: what lies outside is cut off then, and a point on its edge is whole otherwise."""
    return c.cfg.get("yMin") is not None or c.cfg.get("yMax") is not None


def value_axis(ax: Any, c: Input, held: list[float], *, zero: bool = True, lying: bool = False, settings: bool = True,
            percent: bool = False, room: float = 0.0) -> None:
    """The value axis: its ends, ticks and grid, and the lines and bands someone set across it."""
    from havn.engine.dashboards.look import on_paper

    cfg = c.cfg if settings else {k: v for k, v in c.cfg.items() if k not in ("referenceLines", "referenceBands", "yMin", "yMax", "yAxisLabel")}
    lines = [(n, line) for line in cfg.get("referenceLines") or [] if (n := number_in(line.get("value"))) is not None]
    bands = [(a, b, band) for band in cfg.get("referenceBands") or []
             if (a := number_in(band.get("from"))) is not None and (b := number_in(band.get("to"))) is not None]
    reach = [*held, *(n for n, _ in lines), *(v for a, b, _ in bands for v in (a, b))] or [0.0]
    low, high = min(reach), max(reach)
    # A line that never leaves a narrow band far from zero is flat on an axis that starts there.
    flat = high - low < high * 0.25 if low > 0 else high < 0 and high - low < -low * 0.25
    if zero or not flat:
        low, high = min(0, low), max(0, high)
    ticks = [float(v) for v in ([0, 25, 50, 75, 100] if percent and low >= 0 else nice_steps(low, high))]
    step = ticks[1] - ticks[0] if len(ticks) > 1 else 0
    start, end = number_in(cfg.get("yMin")), number_in(cfg.get("yMax"))
    ends = [ticks[0] if start is None else start, ticks[-1] if end is None else end]
    if ends[0] >= ends[1]:
        ends = [ticks[0], ticks[-1]]
    elif start is not None or end is not None:
        ticks = [v for v in nice_steps(ends[0], ends[1]) if ends[0] <= v <= ends[1]]
        step = ticks[1] - ticks[0] if len(ticks) > 1 else step
    span = ends[1] - ends[0]
    axis, limits = (ax.xaxis, ax.set_xlim) if lying else (ax.yaxis, ax.set_ylim)
    log = bool(cfg.get("logScale")) and bool(held) and min(held) > 0 and not lying and not percent
    if log:
        low, high = min(held) if (start or 0) <= 0 else start, max(held) if (end or 0) <= 0 else end
        first = math.floor(math.log10(low) + 1e-9)
        last = max(first + 1, math.ceil(math.log10(high) - 1e-9))
        ticks = [m * 10.0**p for p in range(first, last) for m in ((1, 2, 5) if last - first < 3 else (1,))] + [10.0**last]
        ends, room = [ticks[0], ticks[-1]], 0
        ax.set_yscale("log")
        ax.minorticks_off()
        span = ends[1] - ends[0]
    limits(ends[0] - (room * span if min([*held, 0]) < 0 and start is None else 0), ends[1] + (room * span if end is None else 0))
    axis.set_ticks(ticks, [percent_text(v / 100, c.locale) for v in ticks] if percent else c.ticks(ticks, step))
    if cfg.get("showGridlines") is not False:
        dash = {"dashed": (0, (4, 3)), "dotted": (0, (1, 3))}.get(str(cfg.get("gridlineStyle")), "-")
        ax.grid(axis="x" if lying else "y", color=on_paper(cfg.get("gridlineColor")) or GRID, linewidth=0.8, linestyle=dash)
    if c.cfg.get("hideXLabels" if lying else "hideYLabels"):
        ax.tick_params(axis="x" if lying else "y", labelbottom=False, labelleft=False)
    if ends[0] < 0 < ends[1]:
        (ax.axvline if lying else ax.axhline)(0, color="#8a8984", linewidth=0.9, zorder=1.5)
    for a, b, band in bands:
        color = on_paper(band.get("color")) or INK_SECONDARY
        (ax.axvspan if lying else ax.axhspan)(min(a, b), max(a, b), color=color, alpha=0.18, linewidth=0, zorder=0.5)
        if band.get("label"):
            ax.annotate(str(band["label"]), (max(a, b), 1) if lying else (0.01, max(a, b)),
                        xycoords=("data", "axes fraction") if lying else ("axes fraction", "data"), xytext=(-2, -2) if lying else (0, -2),
                        textcoords="offset points", fontsize=c.text, color=INK_SECONDARY, ha="right" if lying else "left", va="top")
    for n, line in lines:
        (ax.axvline if lying else ax.axhline)(n, color=on_paper(line.get("color")) or INK_SECONDARY, linewidth=1.3, zorder=4,
                                              linestyle={"solid": "-", "dotted": ":"}.get(str(line.get("style")), "--"))
        if line.get("label"):
            ax.annotate(str(line["label"]), (n, 1) if lying else (1, n), xycoords=("data", "axes fraction") if lying else ("axes fraction", "data"),
                        xytext=(0, 2), textcoords="offset points", fontsize=c.text, color=INK_SECONDARY, ha="right", va="bottom", zorder=5)


def currency_of(c: Input) -> str | None:
    """The currency someone chose for the numbers. The ticks leave it out, so the title of the axis says it."""
    return str(c.cfg.get("currency") or "") or None if c.cfg.get("numberFormat") == "currency" else None


def series_name(c: Input, name: str) -> str:
    return f"{name} ({coin})" if (coin := currency_of(c)) else name


def counted_in(c: Input, series: list[Series]) -> str:
    """The names on one of several axes, with the currency of those that are amounts."""
    return ", ".join(s.name if s.unit == "%" else series_name(c, s.name) for s in series)


def title_up(c: Input, series: list[Series]) -> str | None:
    """What stands along the number axis: what is counted, where one series does it. A series that is a name is in the key."""
    return series_name(c, series[0].name) if len(series) == 1 and not c.cfg.get("_split") else currency_of(c)


def axis_titles(ax: Any, c: Input, up: str | None = None, along: str | None = None) -> None:
    up, along = c.cfg.get("yAxisLabel") or up, c.cfg.get("xAxisLabel") or along
    if up:
        ax.set_ylabel(str(up), fontsize=c.text, color=INK_SECONDARY)
    if along:
        ax.set_xlabel(str(along), fontsize=c.text, color=INK_SECONDARY)


def place_names(ax: Any, c: Input, n: int, column: int | None = None, extra: list[str] | None = None) -> None:
    """The names below: as many as there is room for, slanted when they are long, the year only where it is news."""
    column = c.x if column is None else column
    cells = [r[column] for r in c.rows[:n]]
    names = [*c.names(column)[:n], *(extra or [])]
    total = len(names)
    ax.set_xlim(-0.6, total - 0.4)
    if c.cfg.get("hideXLabels"):
        ax.set_xticks([])
        return
    days = [day_in(v) for v in cells]
    dated = c.cols[column].temporal and all(days) and not date_writer(c.cfg.get("dateFormat"))
    each = c.text * 0.56 / 72
    angle = c.cfg.get("labelAngle") if c.cfg.get("labelAngle") in ("level", "lean", "upright") else None
    if dated and angle in (None, "level"):
        grain = c.grain if c.grain and column == c.x else grain_of([d for d in days if d])
        every = max(1, math.ceil((9 if grain != "hour" else 15) * each * total / c.size[0]))
        shown = list(range(0, len(days), every))
        labels = [date_text(days[i], grain, c.locale, days[shown[k - 1]] if k else None) for k, i in enumerate(shown)]
        if extra:
            shown, labels = [i for i in shown if i < len(days) - every / 2] + [total - 1], [t for i, t in zip(shown, labels) if i < len(days) - every / 2] + extra
        ax.set_xticks(shown, labels)
        return
    longest = max((len(t) for t in names), default=1) * each
    if angle == "level":
        ax.set_xticks(range(total), [shorten(t, max(2, int(c.size[0] / total / each))) for t in names])
        return
    if not angle and longest * 1.1 < c.size[0] / total:
        ax.set_xticks(range(total), names)
        return
    # Slanted, so each takes the height of its text along the axis.
    every = 1 if not (c.cols[column].numeric or total * c.text * 1.5 / 72 > c.size[0]) else math.ceil(total * c.text * 1.5 / 72 / c.size[0])
    ax.set_xticks(range(0, total, every), [shorten(names[i], 18) for i in range(0, total, every)],
                  **({"rotation": 90, "ha": "center"} if angle == "upright" else {"rotation": 40, "ha": "right", "rotation_mode": "anchor"}))


def shorten(text: str, most: int) -> str:
    return text if len(text) <= most else text[: max(1, most - 1)].rstrip() + "\u2026"


def draw_key(ax: Any, c: Input, series: list[Series], lines: set[str] | None = None) -> None:
    """The key to the colours, above the plot and to the left."""
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch

    if len(series) < (1 if c.cfg.get("_split") else 2) or c.cfg.get("showLegend") is False:
        return
    drawn = lines or set()
    named = [s for s in series if s.color != REST_COLOR]
    rest = [s for s in series if s.color == REST_COLOR]
    if len(rest) > 1 and not c.cfg.get("_rest"):
        rest = [Series(word(c.locale, "other"), [])]
    marks = [Line2D([], [], color=s.color, linewidth=2.5, label=shorten(s.name, 28)) if s.name in drawn else Patch(color=s.color, label=shorten(s.name, 28)) for s in [*named, *rest]]
    per = max(1, int(c.size[0] / (max(len(shorten(s.name, 28)) for s in [*named, *rest]) * c.text * 0.56 / 72 + 0.45)))
    at = c.cfg.get("legendPosition")
    if at in ("left", "right"):
        if c.kind in ("stacked", "stacked100", "stacked_area"):
            # The names stand as the pieces do.
            marks.reverse()
        # Past the numbers on the axis, which are as wide as they are.
        ax.legend(handles=marks, frameon=False, fontsize=c.text, labelcolor=INK_SECONDARY, loc="center left" if at == "right" else "center right",
                  bbox_to_anchor=(1.02, 0.5) if at == "right" else (-(6 * c.text * 0.56 / 72 + 0.1) / c.size[0], 0.5), handlelength=1.1, handleheight=0.9, borderaxespad=0.1)
        return
    if at == "bottom":
        foot = (c.text * (3.6 if c.cfg.get("xAxisLabel") else 2.2) / 72) / c.size[1]
        ax.legend(handles=marks, frameon=False, fontsize=c.text, labelcolor=INK_SECONDARY, loc="upper left", bbox_to_anchor=(-0.02, -foot),
                  ncol=min(per, len(marks)), handlelength=1.1, handleheight=0.9, columnspacing=1.2, borderaxespad=0.1)
        return
    ax.legend(handles=marks, frameon=False, fontsize=c.text, labelcolor=INK_SECONDARY, loc="lower left", bbox_to_anchor=(-0.02, 1.0),
              ncol=min(per, len(marks)), handlelength=1.1, handleheight=0.9, columnspacing=1.2, borderaxespad=0.1)


def known_values(series: list[Series]) -> list[float]:
    known = [v for s in series for v in s.values if v is not None]
    if not known:
        raise CannotDraw
    return known


def gaps_as_nan(values: list[float | None]) -> list[float]:
    return [math.nan if v is None else v for v in values]


def cut_rows(c: Input, series: list[Series], most: int) -> int:
    n = len(c.rows)
    if n <= most:
        return n
    c.notes.append(word(c.locale, "more_rows", shown=most, total=n))
    for s in series:
        s.values = s.values[:most]
    return most


def label_of(c: Input, series: list[Series], s: Series, i: int, said: Callable[[float], str]) -> str | None:
    """What is written at mark ``i``. A percentage is of the marks at the same place, or of all marks where there is one at each."""
    v = s.values[i]
    if v is None:
        return None
    style = c.cfg.get("dataLabelFormat")
    if style not in ("percent", "both") or s.unit == "%":
        return said(v)
    whole = sum(abs(o.values[i] or 0) for o in series) if len(series) > 1 else sum(abs(o or 0) for o in s.values)
    part = percent_text(abs(v) / whole, c.locale) if whole else ""
    return part if style == "percent" else f"{said(v)} ({part})"


def write_labels(ax: Any, c: Input, places: list[float], series: list[Series], s: Series, width: float, n: int, columns: bool = False) -> None:
    """The numbers over the marks, or inside columns wide enough for them: across where they fit, else upright."""
    if not c.cfg.get("showDataLabels") or not c.labelled(s):
        return
    values = s.values
    said = [label_of(c, series, s, i, c.value_of(s)) for i in range(len(values))]
    longest = max((len(t) for t in said if t), default=1)
    if longest > 7:
        said = [label_of(c, series, s, i, c.tick) for i in range(len(values))]
        longest = max((len(t) for t in said if t), default=1)
    room = c.size[0] / n * width
    upright = longest * c.text * 0.52 / 72 > room
    size = min(c.text, room * 72 / 1.1) if upright else c.text
    if size < 5:
        return
    place = c.cfg.get("dataLabelPosition")
    if place in ("center", "below") and (not columns or room * 72 >= size):
        deep = (longest * size * 0.55 if upright else size) * 1.4 / (c.size[1] * 72)
        far = max((abs(v) for v in values if v is not None), default=0) or 1
        for x, v, t in zip(places, values, said):
            if t is not None and v is not None:
                fits = columns and abs(v) / far > deep
                ax.annotate(t, (x, v / 2 if place == "center" and columns else v), xytext=(0, 0 if place == "center" else -3 if v >= 0 else 3), textcoords="offset points",
                            fontsize=size - 0.5, color=ink_on(s.color) if fits else INK_SECONDARY, ha="center",
                            va="center" if place == "center" else "top" if v >= 0 else "bottom", rotation=90 if upright else 0, zorder=6)
        return
    for x, v, t in zip(places, values, said):
        if t is not None and v is not None:
            ax.annotate(t, (x, v), xytext=(0, 3 if v >= 0 else -3), textcoords="offset points", fontsize=size - 0.5, color=INK_SECONDARY,
                        ha="center", va="bottom" if v >= 0 else "top", rotation=90 if upright else 0, zorder=6)
