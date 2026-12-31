"""Points, and how numbers are spread."""
from __future__ import annotations

import math
from typing import Any

from havn.engine.report_charts.axes import (
    axis_titles,
    draw_key,
    ends_are_set,
    gaps_as_nan,
    known_values,
    nice_steps,
    place_names,
    series_name,
    shorten,
    style_axes,
    title_up,
    value_axis,
)
from havn.engine.report_charts.colors import colors_of, filled, mix
from havn.engine.report_charts.rows import Input
from havn.engine.report_charts.rules import GRID, INK, SURFACE, CannotDraw
from havn.engine.report_charts.text import in_groups, word
from havn.engine.utils import number_in


def draw_histogram(ax: Any, c: Input) -> None:
    column = c.numeric[0]
    values = [v for r in c.rows if (v := number_in(r[column])) is not None]
    if not values:
        raise CannotDraw
    low, high = min(values), max(values)
    edges = [low - 0.5, low + 0.5] if low == high else nice_steps(low, high, max(5, min(24, math.ceil(math.sqrt(len(values))))))
    step = 0.5 if low == high else edges[1] - edges[0]
    count = [0] * (len(edges) - 1)
    for v in values:
        count[min(len(count) - 1, max(0, math.floor((v - edges[0]) / (edges[1] - edges[0]) + 1e-9)))] += 1
    style_axes(ax, c)
    ax.bar(range(len(count)), count, width=0.96, align="edge", color=colors_of(c.cfg, [c.columns[column]])[0], zorder=2)
    value_axis(ax, c, [float(n) for n in count], settings=False)
    ax.set_yticks([v for v in ax.get_yticks() if float(v).is_integer()], [in_groups(v, 0, c.locale) for v in ax.get_yticks() if float(v).is_integer()])
    labels = [c.tick(v, step, max(map(abs, edges))) for v in edges]
    every = max(1, math.ceil((max(len(t) for t in labels) + 2) * c.text * 0.56 / 72 * len(count) / c.size[0]))
    ax.set_xticks(range(0, len(edges), every), labels[::every])
    ax.set_xlim(-0.1, len(count) + 0.1)
    # Forty-six of what: a name each, or rows.
    names = [i for i in range(len(c.columns)) if i != column]
    each = len(names) == 1 and len({str(r[names[0]]) for r in c.rows}) == len(c.rows)
    counted = word(c.locale, "count_of", what=c.columns[names[0]]) if each else word(c.locale, "count")
    axis_titles(ax, c, counted, series_name(c, c.columns[column]))


def draw_boxes(ax: Any, c: Input) -> None:
    column = c.numeric[0]
    groups: dict[str, list[float]] = {}
    keys = c.names(c.other[0]) if c.other else [c.columns[column]] * len(c.rows)
    firsts: dict[str, list] = {}
    for key, r in zip(keys, c.rows):
        if (v := number_in(r[column])) is not None:
            groups.setdefault(key, []).append(v)
            firsts.setdefault(key, r)
    if not groups:
        raise CannotDraw
    color = colors_of(c.cfg, [c.columns[column]])[0]
    held: list[float] = []
    style_axes(ax, c)
    for i, values in enumerate(groups.values()):
        values.sort()
        q1, median, q3 = (_quantile(values, p) for p in (0.25, 0.5, 0.75))
        reach = 1.5 * (q3 - q1)
        near = [v for v in values if q1 - reach <= v <= q3 + reach]
        ax.plot([i, i], [near[0], q1], color=color, linewidth=1.4)
        ax.plot([i, i], [q3, near[-1]], color=color, linewidth=1.4)
        ax.bar([i], [q3 - q1], bottom=[q1], width=0.5, color=mix(color, SURFACE, 0.72), edgecolor=color, linewidth=1.2, zorder=2)
        ax.plot([i - 0.25, i + 0.25], [median] * 2, color=color, linewidth=2.4, zorder=3)
        far = [v for v in values if v not in near]
        ax.plot([i] * len(far), far, linestyle="", marker="o", markersize=3, color=color)
        held += values
    value_axis(ax, c, held, zero=False)
    if c.other:
        c.rows = list(firsts.values())
        place_names(ax, c, len(groups), c.other[0])
    else:
        ax.set_xticks([])
        ax.set_xlim(-1.5, 1.5)
    axis_titles(ax, c, series_name(c, c.columns[column]))


def _quantile(values: list[float], p: float) -> float:
    at = (len(values) - 1) * p
    low = math.floor(at)
    return values[low] + (values[min(low + 1, len(values) - 1)] - values[low]) * (at - low)


def draw_scatter(ax: Any, c: Input) -> None:
    if not c.cols[c.x].numeric:
        series = c.series()
        known = known_values(series)
        style_axes(ax, c)
        for s in series:
            ax.scatter(range(len(s.values)), gaps_as_nan(s.values), s=26, **filled(c.cfg, s.color, 0.75),
                       linewidths=0.6, zorder=3, clip_on=ends_are_set(c))
        value_axis(ax, c, known, zero=False)
        place_names(ax, c, len(c.rows))
        axis_titles(ax, c, title_up(c, series))
        draw_key(ax, c, series)
        return
    ys = [i for i in c.y if i != c.x and c.cols[i].numeric]
    if not ys:
        raise CannotDraw
    series = c.series(ys)
    along = [number_in(r[c.x]) for r in c.rows]
    known_values(series)
    held = []
    style_axes(ax, c)
    for s in series:
        dots = [(x, y) for x, y in zip(along, s.values) if x is not None and y is not None]
        ax.scatter([x for x, _ in dots], [y for _, y in dots], s=26, **filled(c.cfg, s.color, 0.7),
                   linewidths=0.6, zorder=3, clip_on=ends_are_set(c))
        held += dots
    _plane(ax, c, held, series[0].name)
    _left_out(c, len(c.rows) * len(series) - len(held))
    draw_key(ax, c, series)


def _left_out(c: Input, count: int) -> None:
    if count:
        c.notes.append(word(c.locale, "no_place", count=count))


def _plane(ax: Any, c: Input, dots: list[tuple[float, float]], up: str, column: int | None = None) -> None:
    if not dots:
        raise CannotDraw
    value_axis(ax, c, [y for _, y in dots], zero=False, room=0.04)
    low, high = min(x for x, _ in dots), max(x for x, _ in dots)
    if not (high - low < high * 0.25 if low > 0 else high < 0 and high - low < -low * 0.25):
        low, high = min(0, low), max(0, high)
    ticks = nice_steps(low, high, 5)
    pad = (ticks[-1] - ticks[0]) * 0.03
    ax.set_xlim(ticks[0] - pad, ticks[-1] + pad)
    ax.set_xticks([] if c.cfg.get("hideXLabels") else ticks, [] if c.cfg.get("hideXLabels") else [c.tick(v, ticks[1] - ticks[0], max(map(abs, ticks))) for v in ticks])
    if c.cfg.get("showGridlines") is not False:
        ax.grid(axis="x", color=GRID, linewidth=0.8)
    axis_titles(ax, c, up and series_name(c, up), series_name(c, c.columns[c.x if column is None else column]))


def draw_bubble(ax: Any, c: Input) -> None:
    from havn.engine.dashboards.look import on_paper

    if len(c.numeric) < 3:
        if len(c.numeric) < 2:
            raise CannotDraw
        c.x, c.y = c.numeric[0], [c.numeric[1]]
        draw_scatter(ax, c)
        return
    xi, yi, si = (c.x, *c.y) if len(c.y) == 2 and len({c.x, *c.y} & set(c.numeric)) == 3 else c.numeric[:3]
    label = c.other[0] if c.other else c.numeric[3] if len(c.numeric) > 3 else None
    names = c.names(label) if label is not None else [""] * len(c.rows)
    own = {str(k).lower(): v for k, v in (c.cfg.get("seriesColors") or {}).items()}
    color = colors_of(c.cfg, [c.columns[yi]])[0]
    dots = [(x, y, abs(number_in(r[si]) or 0), on_paper(own.get(t.lower())) or color, t) for r, t in zip(c.rows, names)
            if (x := number_in(r[xi])) is not None and (y := number_in(r[yi])) is not None]
    # The largest first, so a small one is not hidden behind it.
    dots.sort(key=lambda d: -d[2])
    most = dots[0][2] if dots else 1
    style_axes(ax, c)
    ax.scatter([d[0] for d in dots], [d[1] for d in dots], s=[12 + 500 * d[2] / (most or 1) for d in dots],
               **filled(c.cfg, [d[3] for d in dots], 0.55), linewidths=0.6, zorder=3)
    _plane(ax, c, [(d[0], d[1]) for d in dots], c.columns[yi], xi)
    _left_out(c, len(c.rows) - len(dots))
    if label is not None and len(dots) <= 15:
        tag(ax, c, [(d[0], d[1], ((12 + 500 * d[2] / (most or 1)) / math.pi) ** 0.5, shorten(d[4], 18)) for d in dots])


def tag(ax: Any, c: Input, dots: list[tuple[float, float, float, str]], inside: bool = False) -> None:
    """Names beside ``(x, y, radius in points, name)``, the first ones first. One with no free side goes without, as on
    the page.
    ``inside`` writes them in the middle of what they name, with a rim that keeps them apart from its colour."""
    from matplotlib.patheffects import withStroke

    size = c.text - 1
    (left, right), (low, high) = ax.get_xlim(), ax.get_ylim()
    # In points, and somewhat less than now: the numbers along the axes take their part later.
    room = ax.get_window_extent()
    wide, tall = (0.88 * 72 * pixels / ax.figure.dpi for pixels in (room.width, room.height))
    taken: list[tuple[float, float, float, float]] = []
    for x, y, r, name in dots:
        px, py = wide * (x - left) / ((right - left) or 1), tall * (y - low) / ((high - low) or 1)
        long, half, away = 0.56 * size * len(name), 0.65 * size, r + 3
        sides = ((away, 0, "left"), (-away, 0, "right"), (0, r + 2 + half, "center"), (0, -r - 2 - half, "center"))
        for dx, dy, ha in ((0, 0, "center"),) if inside else sides:
            start = px + dx - {"left": 0, "right": long, "center": long / 2}[ha]
            box = (start, py + dy - half, start + long, py + dy + half)
            if box[0] < 0 or box[2] > wide or box[1] < 0 or box[3] > tall:
                continue
            if any(box[0] < b[2] and box[2] > b[0] and box[1] < b[3] and box[3] > b[1] for b in taken):
                continue
            taken.append(box)
            ax.annotate(name, (x, y), xytext=(dx, dy), textcoords="offset points", ha=ha, va="center", fontsize=size,
                        color=INK, zorder=5, path_effects=[withStroke(linewidth=2, foreground=SURFACE)])
            break
