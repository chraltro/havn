"""The parts of a whole, and what goes from one place to another."""
from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

from havn.engine.report_charts.axes import blank_axes, key_by_value, outline, scale_key, shorten, style_axes
from havn.engine.report_charts.colors import by_value, colors_of, ink_on, mix
from havn.engine.report_charts.rows import Input
from havn.engine.report_charts.rules import (
    GRID,
    INK,
    INK_SECONDARY,
    REST_COLOR,
    SERIES_COLORS,
    SURFACE,
    TOTAL_COLOR,
    TRACK,
    CannotDraw,
)
from havn.engine.report_charts.text import percent_text, word
from havn.engine.utils import number_in


def _parts(c: Input) -> tuple[list[tuple[str, float]], int]:
    """One number per name, and the column it is from. A number below zero is no part of a whole."""
    label, value = c.one()
    held: dict[str, float] = {}
    names = c.names(label) if label != value else [c.columns[value]] * len(c.rows)
    for name, r in zip(names, c.rows):
        held[name] = held.get(name, 0.0) + (number_in(r[value]) or 0.0)
    list_ = [(t, v) for t, v in held.items() if v > 0]
    if not list_:
        raise CannotDraw
    if below := sum(1 for v in held.values() if v < 0):
        c.notes.append(word(c.locale, "left_out", count=below))
    return list_, value


def _by_value(c: Input, parts: list[tuple[str, float]]) -> dict[str, str]:
    """The colour of each part that follows its number, where somebody asked for that. The rest together has its own."""
    held = {t: v for t, v in parts if t != c.cfg.get("_rest")}
    found = by_value(c.cfg, list(held.values()))
    return {t: found[0](v) for t, v in held.items()} if found else {}


def draw_pie(hole: bool) -> Callable[[Any, Input], None]:
    def go(ax: Any, c: Input) -> None:
        parts, _ = _parts(c)
        colors = colors_of(c.cfg, [t for t, _ in parts]) if len(parts) > 1 else [colors_of(c.cfg, [parts[0][0]])[0]]
        past = 0
        if follows := _by_value(c, parts):
            given = {str(k).lower() for k in c.cfg.get("seriesColors") or {}}
            colors = [color if t.lower() in given else follows.get(t, REST_COLOR)
                      for (t, _), color in zip(parts, colors)]
        for i, color in enumerate(colors):
            # Past the colours there are, the same again and lighter. Grey is for what the rest come to.
            if color == REST_COLOR and parts[i][0] != c.cfg.get("_rest"):
                colors[i], past = mix(SERIES_COLORS[past % len(SERIES_COLORS)], SURFACE, 0.5), past + 1
        total = sum(v for _, v in parts)
        shares = [v / total for _, v in parts]
        style = c.cfg.get("dataLabelFormat")

        def said(v: float) -> str:
            share = percent_text(v / total, c.locale, shares)
            return c.value(v) if style == "value" else share if style == "percent" else f"{c.value(v)} ({share})"

        wedges, *_ = ax.pie([v for _, v in parts], colors=colors, startangle=90, counterclock=False, center=(0, 0), radius=1,
                            wedgeprops={"linewidth": 1.2 if len(parts) > 1 else 0, "edgecolor": SURFACE, "width": 0.36 if hole else 1})
        ax.set_aspect("equal", anchor="W")
        if c.cfg.get("showLegend") is not False:
            each = max(8, int(((c.size[0] - min(c.size)) * 72 - c.text * 4) / (c.text * 0.6)))
            told = [f"{shorten(t, max(6, min(34, each - len(said(v)) - 2)))}  {said(v)}" for t, v in parts]
            ax.legend(wedges, told, frameon=False, fontsize=min(c.text, c.size[1] * 72 / (len(parts) + 1) / 1.3), labelcolor=INK, loc="center left",
                      bbox_to_anchor=(1.02, 0.5), handlelength=0.9, handleheight=0.9, labelspacing=0.35, borderpad=0).set_in_layout(False)
        if c.cfg.get("showDataLabels"):
            at = 0.0
            for (_, v), color in zip(parts, colors):
                turn, at = (at + v / total / 2) * 2 * math.pi, at + v / total
                if v / total > 0.05:
                    ax.text(math.sin(turn) * (0.82 if hole else 0.68), math.cos(turn) * (0.82 if hole else 0.68), percent_text(v / total, c.locale, shares) if hole else said(v),
                            ha="center", va="center", fontsize=c.text - 0.5, color=ink_on(color))
        if hole:
            ax.text(0, 0.04, c.tick(total), ha="center", va="center", fontsize=c.text + 5, fontweight="bold", color=INK)
            ax.text(0, -0.2, word(c.locale, "total"), ha="center", va="center", fontsize=c.text, color=INK_SECONDARY)

    return go


def draw_treemap(ax: Any, c: Input) -> None:
    from havn.engine.dashboards.look import on_paper

    parts, value = _parts(c)
    parts.sort(key=lambda p: -p[1])
    wide, tall = c.size[0] * 72, c.size[1] * 72
    blank_axes(ax)
    ax.set_xlim(0, wide)
    ax.set_ylim(tall, 0)
    base = colors_of(c.cfg, [c.columns[value]])[0]
    several = c.cfg.get("palette") not in (None, "", "default")
    named = colors_of(c.cfg, [t for t, _ in parts]) if several else []
    follows = _by_value(c, parts)
    own = {str(k).lower(): v for k, v in (c.cfg.get("seriesColors") or {}).items()}
    for i, ((name, v), (left, top, w, h)) in enumerate(zip(parts, _squares([v for _, v in parts], wide, tall))):
        color = on_paper(own.get(name.lower())) or follows.get(name) or (named[i] if several else mix(base, SURFACE, 0.65 - 0.65 * math.sqrt(v / parts[0][1])))
        ax.bar([left + 0.7], [max(0, h - 1.4)], bottom=[top + 0.7], width=max(0, w - 1.4), align="edge", color=color)
        most = int((w - 10) / (c.text * 0.56))
        if h > c.text * 1.8 and (most > 4 or len(name) <= most):
            ax.text(left + 5, top + 4, shorten(name, most), fontsize=c.text, color=ink_on(color), va="top")
            if h > c.text * 3.2 and len(c.tick(v)) <= most:
                ax.text(left + 5, top + 5 + c.text * 1.3, c.tick(v), fontsize=c.text, fontweight="bold", color=ink_on(color), va="top")


def _squares(values: list[float], w: float, h: float) -> list[tuple[float, float, float, float]]:
    """Rectangles as near to squares as they can be, each as large as its number."""
    total = sum(values) or 1
    areas = [v / total * w * h for v in values]
    out: list[tuple[float, float, float, float]] = []
    left = top = 0.0
    i = 0

    def worst(row: list[float], side: float) -> float:
        s = sum(row)
        return max(side * side * row[0] / (s * s), s * s / (side * side * row[-1]))

    while i < len(areas):
        side = min(w, h) or 1e-9
        row = [areas[i]]
        i += 1
        while i < len(areas) and worst([*row, areas[i]], side) <= worst(row, side):
            row.append(areas[i])
            i += 1
        thick, along = sum(row) / side, 0.0
        for a in row:
            long = a / (thick or 1)
            out.append((left, top + along, thick, long) if w >= h else (left + along, top, long, thick))
            along += long
        if w >= h:
            left, w = left + thick, w - thick
        else:
            top, h = top + thick, h - thick
    return out


def draw_funnel(ax: Any, c: Input) -> None:
    from havn.engine.dashboards.look import on_paper

    parts, value = _parts(c)
    room = max(1, int(c.size[1] * 72 / (c.text * 1.5)))
    if len(parts) > room:
        c.notes.append(word(c.locale, "more_rows", shown=room, total=len(parts)))
        parts = parts[:room]
    most = max(v for _, v in parts)
    color = colors_of(c.cfg, [c.columns[value]])[0]
    own = {str(k).lower(): v for k, v in (c.cfg.get("seriesColors") or {}).items()}
    follows = _by_value(c, parts)
    style_axes(ax, c, lying=True)
    ax.spines["left"].set_visible(False)
    said = [c.value(v) for _, v in parts]
    if max(len(t) for t in said) > 14:
        said = [c.tick(v) for _, v in parts]
    for i, (name, v) in enumerate(parts):
        fill = on_paper(own.get(name.lower())) or follows.get(name) or color
        ax.barh([i], [v / most], left=[-v / most / 2], height=0.72, color=fill, zorder=2)
        if i < len(parts) - 1:
            after = parts[i + 1][1] / most / 2
            ax.fill([-v / most / 2, v / most / 2, after, -after], [i + 0.36, i + 0.36, i + 0.64, i + 0.64], color=TRACK, linewidth=0, zorder=1.5)
        fits = len(said[i]) * c.text * 0.6 / 72 < v / most * c.size[0] * 0.8
        ax.text(0 if fits else v / most / 2 + 0.02, i, said[i], ha="center" if fits else "left", va="center", fontsize=c.text, fontweight="bold",
                color=ink_on(fill) if fits else INK, zorder=5)
    of_first = [v / parts[0][1] for _, v in parts]
    shares = [percent_text(v, c.locale, of_first) for v in of_first]
    beside = min(0.45, max(map(len, shares)) * c.text * 0.58 / 72 / c.size[0] + 0.03)
    for i, t in enumerate(shares):
        ax.annotate(t, (1, i), xycoords=("axes fraction", "data"), ha="right", va="center", fontsize=c.text, color=INK_SECONDARY)
    ax.set_xlim(-0.5, -0.5 + 1 / (1 - max(0.2, beside)))
    ax.set_ylim(len(parts) - 0.5, -0.5)
    ax.set_xticks([])
    ax.set_yticks(range(len(parts)), [shorten(t, c.beside) for t, _ in parts])


def _flow(c: Input) -> tuple[int, int, int]:
    """The column that counts, and the two before it that say what."""
    if len(c.columns) < 3 or not c.numeric:
        raise CannotDraw
    value = 2 if 2 in c.numeric else c.numeric[-1]
    from_, to = [i for i in range(len(c.columns)) if i != value][:2]
    for i in (from_, to):
        if c.cols[i].numeric and any(not (number_in(r[i]) or 0.0).is_integer() for r in c.rows):
            raise CannotDraw
    return from_, to, value


def _grid(c: Input) -> tuple[list[str], list[str], dict[tuple[str, str], float], str]:
    """What stands down and across, the number of each pair, and the name of what is counted."""
    if c.about:
        # An answer has a column for each name.
        rows, across = [c.columns[i] for i in c.y], c.names(c.x)
        held = {(name, x): v for i, name in zip(c.y, rows) for x, r in zip(across, c.rows)
                if (v := number_in(r[i])) is not None}
        return rows, across, held, str(c.cfg.get("_measure") or "")
    up, over, value = _flow(c)
    rows, across = list(dict.fromkeys(c.names(up))), list(dict.fromkeys(c.names(over)))
    held = {(y, x): v for y, x, r in zip(c.names(up), c.names(over), c.rows) if (v := number_in(r[value])) is not None}
    return rows, across, held, c.columns[value]


def draw_heatmap(ax: Any, c: Input) -> None:
    rows, across, held, counted = _grid(c)
    if not held:
        raise CannotDraw
    low, high = min(held.values()), max(held.values())
    both, far = low < 0 < high, max(abs(low), abs(high))
    base = colors_of(c.cfg, [counted])[0]
    h, w = c.size[1] * 72 / len(rows), c.size[0] * 72 / len(across)
    written = h > c.text * 1.5 and max(len(c.tick(v)) for v in held.values()) * c.text * 0.56 + 5 < w
    ax.set_facecolor(SURFACE)
    for side in ax.spines.values():
        side.set_visible(False)

    follows = by_value(c.cfg, list(held.values()))

    def shade(v: float) -> str:
        if follows:
            return follows[0](v)
        share = abs(v) / far if both else 1 if high == low else (v - low) / (high - low)
        return mix(SERIES_COLORS[1] if both and v < 0 else base, SURFACE, 0.88 - 0.88 * share)

    if not written and c.cfg.get("showLegend") is not False:
        # Where the numbers have no room, the ends of the scale say what a shade is.
        if follows:
            key_by_value(ax, c, follows[1], (-0.02, -0.02))
        else:
            scale_key(ax, c, [low, high], shade, (-0.02, -0.02))
    for y, name in enumerate(rows):
        for x, beside in enumerate(across):
            v = held.get((name, beside))
            color = SURFACE if v is None else shade(v)
            ax.bar([x], [0.92], bottom=[y - 0.46], width=0.94, color=color, edgecolor=GRID if v is None else color, linewidth=0.6)
            if written and v is not None:
                ax.text(x, y, c.tick(v), ha="center", va="center", fontsize=c.text - 0.5, color=ink_on(color))
    ax.tick_params(colors=INK_SECONDARY, labelsize=c.text, length=0, top=False, labeltop=True, labelbottom=False)
    each = max(1, math.ceil(min(12, max(len(t) for t in across) + 1) * c.text * 0.58 / w))
    ax.set_xticks(range(0, len(across), each), [shorten(t, 12 if each > 1 else max(3, int(w / (c.text * 0.56)))) for t in across[::each]])
    down = max(1, math.ceil(c.text * 1.15 / h))
    ax.set_yticks(range(0, len(rows), down), [shorten(t, c.beside) for t in rows[::down]])
    ax.set_xlim(-0.5, len(across) - 0.5)
    ax.set_ylim(len(rows) - 0.5, -0.5)


def draw_sankey(ax: Any, c: Input) -> None:
    from_, to, value = _flow(c)
    links = [(a, b, v) for a, b, r in zip(c.names(from_), c.names(to), c.rows) if (v := number_in(r[value]) or 0) > 0]
    if not links:
        raise CannotDraw
    depth = {n: 0 for a, b, _ in links for n in (a, b)}
    circle = True
    for _ in range(len(depth) + 1):
        moved = False
        for a, b, _v in links:
            if depth[b] <= depth[a]:
                depth[b], moved = depth[a] + 1, True
        if not moved:
            circle = False
            break
    # Going round in a circle has no first step, so each name stands on both sides.
    ends = [((0, a), (1, b), v) if circle else ((depth[a], a), (depth[b], b), v) for a, b, v in links]
    out: dict[tuple, float] = {}
    into: dict[tuple, float] = {}
    for a, b, v in ends:
        out[a], into[b] = out.get(a, 0) + v, into.get(b, 0) + v
    size = {n: max(out.get(n, 0), into.get(n, 0)) for a, b, _ in ends for n in (a, b)}
    last = max(d for d, _ in size)
    layers = [[n for n in size if n[0] == d] for d in range(last + 1)]
    wide, tall = c.size[0] * 72, c.size[1] * 72
    gap = min(9, tall / (3 * max(len(layer) for layer in layers)))
    scale = min((tall - gap * (len(layer) - 1)) / sum(size[n] for n in layer) for layer in layers if layer)
    each = c.text * 0.56

    def room(layer: list) -> float:
        return min(max(len(n[1]) for n in layer) * each, wide * 0.26) + 8

    left, right, thick = room(layers[0]), room(layers[-1]), 8
    top: dict[tuple, float] = {}
    xs = {d: left + (wide - left - right - thick) * d / (last or 1) for d in range(last + 1)}
    for layer in layers:
        y = (tall - sum(size[n] for n in layer) * scale - gap * (len(layer) - 1)) / 2
        for n in layer:
            top[n], y = y, y + size[n] * scale + gap
    starts = list(dict.fromkeys(a[1] for a, _, _ in ends))
    colors = dict(zip(starts, colors_of(c.cfg, starts)))
    blank_axes(ax)
    ax.set_xlim(0, wide)
    ax.set_ylim(tall, 0)
    used_out: dict[tuple, float] = {}
    y1: dict[int, float] = {}
    for i in sorted(range(len(ends)), key=lambda i: top[ends[i][1]]):
        a, _, v = ends[i]
        y1[i] = top[a] + used_out.get(a, 0)
        used_out[a] = used_out.get(a, 0) + v * scale
    used_in: dict[tuple, float] = {}
    for i in sorted(range(len(ends)), key=lambda i: top[ends[i][0]]):
        a, b, v = ends[i]
        y2, h = top[b] + used_in.get(b, 0), v * scale
        used_in[b] = used_in.get(b, 0) + h
        x1, x2 = xs[a[0]] + thick, xs[b[0]]
        mid = (x1 + x2) / 2
        points = [(x1, y1[i]), (mid, y1[i]), (mid, y2), (x2, y2), (x2, y2 + h), (mid, y2 + h), (mid, y1[i] + h), (x1, y1[i] + h), (x1, y1[i])]
        outline(ax, points, "MCCCLCCCZ", facecolor=colors[a[1]], alpha=0.35, linewidth=0)
    for layer in layers:
        written: list[float] = []
        for n in sorted(layer, key=lambda n: -size[n]):
            d, name = n
            tall_ = max(0.8, size[n] * scale)
            ax.bar([xs[d]], [tall_], bottom=[top[n]], width=thick, align="edge", color=colors.get(name, TOTAL_COLOR) if n in out else TOTAL_COLOR)
            middle = top[n] + tall_ / 2
            if any(abs(middle - m) < c.text * 1.15 for m in written):
                continue
            written.append(middle)
            most = int(((left if not d else right if d == last else wide) - 6) / each)
            ax.text(xs[d] - 4 if not d else xs[d] + thick + 4, middle, shorten(name, most), ha="left" if d else "right", va="center", fontsize=c.text, color=INK)
