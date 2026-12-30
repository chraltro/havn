"""One number: the gauge, the progress bar, the bullet, the small line. And the radar."""
from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

from havn.engine.report_charts.axes import blank_axes, draw_key, gaps_as_nan, nice_steps, shorten
from havn.engine.report_charts.colors import colors_of
from havn.engine.report_charts.rows import Input, Series
from havn.engine.report_charts.rules import GRID, INK, INK_SECONDARY, TRACK, CannotDraw
from havn.engine.report_charts.text import percent_text, word
from havn.engine.rounding import rounded
from havn.engine.utils import number_in


def _first(c: Input) -> tuple[int, float, list[float]]:
    """The number a card is about: the first there is, in the first row."""
    for i in c.numeric:
        if (v := number_in(c.rows[0][i])) is not None:
            return i, v, [number_in(r[i]) or 0.0 for r in c.rows]
    raise CannotDraw


def _canvas(ax: Any, c: Input) -> tuple[float, float]:
    """A plain sheet measured in points."""
    wide, tall = c.size[0] * 72, c.size[1] * 72
    blank_axes(ax)
    ax.set_xlim(0, wide)
    ax.set_ylim(tall, 0)
    return wide, tall


def draw_gauge(ax: Any, c: Input) -> None:
    from matplotlib.patches import Wedge

    column, value, every = _first(c)
    wide, tall = _canvas(ax, c)
    most = max(abs(v) for v in every)
    low = number_in(c.cfg.get("min"))
    low = min(0.0, value) if low is None else low
    high = number_in(c.cfg.get("max"))
    high = nice_steps(low, 1 if most and most <= 1 else max(100, most))[-1] if high is None else high
    outer = max(12.0, min(wide / 2 - 4, tall - c.text * 2))
    thick, cx, cy = outer * 0.2, wide / 2, (tall + outer - c.text * 1.5) / 2
    share = max(0.0, min(1.0, (value - low) / ((high - low) or 1)))
    # The sheet counts downwards, so the upper half goes from 180 to 360 degrees.
    ax.add_patch(Wedge((cx, cy), outer, 180, 360, width=thick, color=TRACK, linewidth=0))
    if share:
        ax.add_patch(Wedge((cx, cy), outer, 180, 180 + 180 * share, width=thick, color=colors_of(c.cfg, [c.columns[column]])[0], linewidth=0))
    said = c.value(value)
    ax.text(cx, cy - 2, said, ha="center", va="bottom", fontweight="bold", fontsize=min(24, (outer - thick) * 1.7 / max(2.4, len(said) * 0.6)), color=INK)
    for x, v in ((cx - outer + thick / 2, low), (cx + outer - thick / 2, high)):
        ax.text(x, cy + 3, c.tick(v), ha="center", va="top", fontsize=c.text, color=INK_SECONDARY)


def draw_progress(ax: Any, c: Input) -> None:
    column, value, every = _first(c)
    second = next((i for i in c.numeric if i > column and number_in(c.rows[0][i])), None) if len(c.rows) == 1 else None
    goal = next((n for n in (number_in(c.cfg.get("max")), number_in(c.cfg.get("target"))) if n is not None), None)
    if goal is None:
        goal = number_in(c.rows[0][second]) if second is not None else max(every, key=abs) or 100.0
    share = value / goal if goal else 0.0
    wide, tall = _canvas(ax, c)
    y, thick = tall / 2, 10.0
    label = c.names(c.other[0])[0] if c.other else c.columns[column]
    # It is 100 % when it is there and 0 % when nothing is, and not a little before.
    said = "<" + percent_text(0.01, c.locale) if 0 < share < 0.005 else percent_text(0.99 if 0.99 < share < 1 else float(rounded(share, 2)), c.locale)
    ax.text(0, y - 6, said, ha="left", va="bottom", fontsize=20, fontweight="bold", color=INK)
    beside = f"{c.value(value)} / {c.value(goal or 0)}"
    if len(beside) * c.text * 0.56 > wide * 0.6:
        beside = f"{c.tick(value)} / {c.tick(goal or 0)}"
    ax.text(wide, y - 6, beside, ha="right", va="bottom", fontsize=c.text, color=INK_SECONDARY)
    ax.bar([0], [thick], bottom=[y], width=wide, align="edge", color=TRACK)
    ax.bar([0], [thick], bottom=[y], width=wide * max(0.0, min(1.0, share)), align="edge", color=colors_of(c.cfg, [c.columns[column]])[0])
    ax.text(0, y + thick + 5, shorten(label, int(wide / c.text / 0.54)), ha="left", va="top", fontsize=c.text, color=INK_SECONDARY)


def draw_bullet(ax: Any, c: Input) -> None:
    column, value, _ = _first(c)
    second = next((i for i in c.numeric if i > column), None)
    own = number_in(c.cfg.get("target"))
    target = own if own is not None else number_in(c.rows[0][second]) if second is not None else None
    high = number_in(c.cfg.get("max"))
    # The bar starts at zero, which is at the right end when all of it is below.
    least, most = min(0, value, target or 0) * 1.05, max(0, value, target or 0) * 1.05
    steps = nice_steps(least, most or (0 if least else 100))
    low = number_in(c.cfg.get("min"))
    low = (steps[0] if least else 0.0) if low is None else low
    high = steps[-1] if high is None else high
    wide, tall = _canvas(ax, c)
    y, thick = tall / 2, 16.0

    def x(v: float) -> float:
        return wide * max(0.0, min(1.0, (v - low) / ((high - low) or 1)))

    start = x(max(0.0, low))
    ax.text(0, y - 6, c.value(value), ha="left", va="bottom", fontsize=20, fontweight="bold", color=INK)
    ax.bar([0], [thick], bottom=[y], width=wide, align="edge", color=TRACK)
    ax.bar([min(start, x(value), wide - 1)], [thick / 2], bottom=[y + thick / 4], width=max(1, abs(x(value) - start)), align="edge", color=colors_of(c.cfg, [c.columns[column]])[0])
    if target is not None:
        ax.plot([x(target)] * 2, [y - 3, y + thick + 3], color=INK, linewidth=2)
        said = f"{word(c.locale, 'target') if own is not None or second is None else c.columns[second]} {c.value(target)}"
        half = len(said) * c.text * 0.28
        ax.text(max(half, min(wide - half, x(target))), y + thick + 5, said, ha="center", va="top", fontsize=c.text, color=INK_SECONDARY)


def draw_sparkline(ax: Any, c: Input) -> None:
    column = 1 if 1 in c.numeric else c.numeric[0]
    s = c.series([column])[0]
    known = [(i, v) for i, v in enumerate(s.values) if v is not None]
    if not known:
        raise CannotDraw
    from havn.engine.dashboards.look import on_paper

    color = on_paper(c.cfg.get("color")) or s.color
    blank_axes(ax)
    ax.plot(range(len(s.values)), gaps_as_nan(s.values), color=color, linewidth=2)
    ax.plot([known[-1][0]], [known[-1][1]], marker="o", markersize=6, color=color)
    ax.annotate(c.tick(known[-1][1]), known[-1], xytext=(8, 0), textcoords="offset points", va="center", fontsize=c.text + 1, fontweight="bold", color=INK)
    low, high = min(v for _, v in known), max(v for _, v in known)
    ax.set_xlim(-0.5, len(s.values) - 0.5)
    ax.set_ylim(low - ((high - low) or 1) * 0.15, high + ((high - low) or 1) * 0.15)


def draw_radar(ax: Any, c: Input) -> None:
    if len(c.numeric) < 3:
        raise CannotDraw
    n = len(c.numeric)
    rows = c.rows[: 5 if c.other else 1]
    names = c.names(c.other[0], rows) if c.other else [c.columns[c.numeric[0]]]
    values = [[number_in(r[i]) or 0.0 for i in c.numeric] for r in rows]
    below = sum(1 for vs in values for v in vs if v < 0)
    if below:
        c.notes.append(word(c.locale, "left_out", count=below))
    if len(rows) < len(c.rows):
        c.notes.append(word(c.locale, "more_rows", shown=len(rows), total=len(c.rows)))
    ticks = nice_steps(0, max(max(vs) for vs in values) if max(max(vs) for vs in values) > 0 else 1)
    colors = colors_of(c.cfg, names)

    def ring(share: Callable[[int], float]) -> tuple[list[float], list[float]]:
        at = [(share(i % n), i / n * 2 * math.pi) for i in range(n + 1)]
        return [r * math.sin(t) for r, t in at], [r * math.cos(t) for r, t in at]

    blank_axes(ax)
    ax.set_aspect("equal")
    for v in ticks[1:]:
        ax.plot(*ring(lambda _i, v=v: v / ticks[-1]), color=GRID, linewidth=0.8)
    for i, column in enumerate(c.numeric):
        x, y = math.sin(i / n * 2 * math.pi), math.cos(i / n * 2 * math.pi)
        ax.plot([0, x], [0, y], color=GRID, linewidth=0.8)
        ax.text(x * 1.08, y * 1.08, shorten(c.columns[column], 20), fontsize=c.text, color=INK_SECONDARY, va="bottom" if y > 0.5 else "top" if y < -0.5 else "center",
                ha="center" if abs(x) < 0.05 else "left" if x > 0 else "right")
    for vs, color in zip(values, colors):
        xs, ys = ring(lambda i, vs=vs: max(0.0, vs[i]) / ticks[-1])
        ax.fill(xs, ys, color=color, alpha=0.15, linewidth=0)
        ax.plot(xs, ys, color=color, linewidth=2)
    ax.set_xlim(-1.2, 1.2)
    ax.set_ylim(-1.2, 1.2)
    if len(rows) > 1:
        draw_key(ax, c, [Series(t, [], color) for t, color in zip(names, colors)], set(names))
