"""Columns, lines, areas and what is piled on top of each other."""
from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from havn.engine.report_charts.axes import (
    axis_titles,
    blank_axes,
    counted_in,
    currency_of,
    cut_rows,
    draw_key,
    gaps_as_nan,
    known_values,
    label_of,
    place_names,
    shorten,
    style_axes,
    title_up,
    value_axis,
    write_labels,
)
from havn.engine.report_charts.colors import by_value, ink_on
from havn.engine.report_charts.rows import Input, Series
from havn.engine.report_charts.rules import (
    INK,
    INK_SECONDARY,
    MOST_COLUMNS,
    SERIES_COLORS,
    SURFACE,
    TOTAL_COLOR,
    CannotDraw,
)
from havn.engine.report_charts.text import decimals, value_text, word
from havn.engine.rounding import unsaid
from havn.engine.utils import number_in


def _by_value(c: Input, names: list[str], values: list[float | None]) -> dict[int, str]:
    """The colour of each bar that follows its number, where somebody asked for that. The rest together has its own."""
    held = {i: v for i, (t, v) in enumerate(zip(names, values)) if v is not None and t != c.cfg.get("_rest")}
    found = by_value(c.cfg, list(held.values()))
    return {i: found[0](v) for i, v in held.items()} if found else {}


def _bars(ax: Any, c: Input, series: list[Series], n: int) -> None:
    from havn.engine.dashboards.look import on_paper

    whole = min(0.76, 0.16 * n)
    width = whole / len(series)
    given = {str(k).lower(): v for k, v in (c.cfg.get("seriesColors") or {}).items()} if len(series) == 1 and not c.cfg.get("_by_name") else {}
    for i, s in enumerate(series):
        # One that stands out among columns of one colour.
        follows = _by_value(c, c.names(c.x)[:n], s.values) if len(series) == 1 and not c.cfg.get("_by_name") else {}
        colors = s.color
        if given or follows:
            colors = [on_paper(given.get(t.lower())) or follows.get(i) or s.color for i, t in enumerate(c.names(c.x)[:n])]
        at = [x - whole / 2 + width * (i + 0.5) for x in range(n)]
        ax.bar(at, gaps_as_nan(s.values), width=width * (0.92 if len(series) > 1 else 1), color=colors, zorder=2)
        write_labels(ax, c, at, series, s, width, n, columns=True)


def _lines(ax: Any, c: Input, series: list[Series], n: int, area: bool = False) -> None:
    for s in series:
        values = gaps_as_nan(s.values)
        ax.plot(range(n), values, color=s.color, linewidth=2, solid_capstyle="round", zorder=3)
        if area:
            ax.fill_between(range(n), values, 0, color=s.color, alpha=0.14 if len(series) > 1 else 0.18, linewidth=0, zorder=1.8)
        # One with nothing on either side has no line to be seen by.
        alone = [i for i, v in enumerate(s.values) if v is not None and (i == 0 or s.values[i - 1] is None) and (i == n - 1 or s.values[i + 1] is None)]
        last = max((i for i, v in enumerate(s.values) if v is not None), default=None)
        dots = sorted({*alone, *([] if last is None else [last])})
        ax.plot(dots, [s.values[i] for i in dots], linestyle="", marker="o", markersize=5, color=s.color, markeredgecolor=SURFACE, zorder=3.5)
        if n <= 40:
            write_labels(ax, c, list(range(n)), series, s, 1, n)


def draw_plain(kind: str) -> Callable[[Any, Input], None]:
    def go(ax: Any, c: Input) -> None:
        series = c.series()
        if c.about and (len({s.panel for s in series}) > 1 or any(s.right for s in series)):
            _panels(ax, c, series, kind if kind in ("line", "area") else None)
            return
        if kind == "line" and _to_the_right(c, series, series):
            known_values(series)
            _panels(ax, c, series, kind)
            return
        known = known_values(series)
        line = kind != "bar" or (bool(c.grain) and len(c.rows) > MOST_COLUMNS)
        n = len(c.rows) if line else cut_rows(c, series, max(1, MOST_COLUMNS // max(1, len(series) // 2)))
        style_axes(ax, c)
        (_lines(ax, c, series, n, kind == "area") if line else _bars(ax, c, series, n))
        value_axis(ax, c, known, zero=kind != "line" or bool(c.grain), room=0.12 if c.cfg.get("showDataLabels") else 0.04)
        place_names(ax, c, n)
        axis_titles(ax, c, title_up(c, series))
        draw_key(ax, c, series, {s.name for s in series} if line else None)

    return go


def draw_stacks(kind: str) -> Callable[[Any, Input], None]:
    def go(ax: Any, c: Input) -> None:
        series = c.series()
        known_values(series)
        whole = kind == "stacked100"
        area = kind == "stacked_area" and len(c.rows) > 1
        area = area or (bool(c.grain) and len(c.rows) > MOST_COLUMNS)
        n = len(c.rows) if area else cut_rows(c, series, MOST_COLUMNS)
        sums = [sum(abs(s.values[i] or 0) for s in series) for i in range(n)]
        up, down = [0.0] * n, [0.0] * n
        held = [0.0]
        style_axes(ax, c)
        for s in series:
            size = [((s.values[i] or 0) / sums[i] * 100 if sums[i] else 0.0) if whole else s.values[i] or 0.0 for i in range(n)]
            base = [down[i] if v < 0 else up[i] for i, v in enumerate(size)]
            top = [b + v for b, v in zip(base, size)]
            if area:
                ax.fill_between(range(n), base, top, color=s.color, linewidth=0.8, edgecolor=SURFACE, zorder=2)
            else:
                thick = min(0.72, 0.16 * n)
                ax.bar(range(n), size, bottom=base, width=thick, color=s.color, edgecolor=SURFACE, linewidth=0.8, zorder=2)
                if c.cfg.get("showDataLabels") and c.labelled(s):
                    _inside(ax, c, series, s, size, base, top, thick, n, whole)
            for i, v in enumerate(size):
                if v < 0:
                    down[i] = top[i]
                else:
                    up[i] = top[i]
            held += [min(top), max(top)]
        totals = kind == "stacked" and not area and len(series) > 1 and bool(c.cfg.get("stackTotals"))
        if totals:
            for i in range(n):
                if up[i] and not down[i]:
                    ax.annotate(c.tick(up[i]), (i, up[i]), xytext=(0, 3), textcoords="offset points", fontsize=c.text, color=INK, ha="center", va="bottom", zorder=6)
        value_axis(ax, c, held, percent=whole, room=0.08 if totals else 0.0)
        place_names(ax, c, n)
        axis_titles(ax, c, title_up(c, series))
        draw_key(ax, c, series)

    return go


def _inside(ax: Any, c: Input, series: list[Series], s: Series, size: list[float], base: list[float], top: list[float], thick: float, n: int, whole: bool) -> None:
    """The number of a piece in its middle, where the piece is large enough."""
    reach = 100 if whole else max(1e-12, max(abs(v) for v in top))
    for i, v in enumerate(size):
        said = label_of(c, series, s, i, c.tick) or ""
        if abs(v) / reach * c.size[1] * 72 > c.text * 1.4 and len(said) * c.text * 0.52 / 72 < c.size[0] / n * thick:
            ax.text(i, (base[i] + top[i]) / 2, said, ha="center", va="center", fontsize=c.text - 0.5, color=ink_on(s.color), zorder=5)


def _panels(ax: Any, c: Input, series: list[Series], only: str | None = None, areas: bool = False) -> None:
    """Numbers of different kinds, in a panel each above the other, or against a scale of their own on the right."""
    numbers = sorted({s.panel for s in series})
    n = len(c.rows)
    for s in series:
        s.line = True if only else s.line or n > MOST_COLUMNS
    if len(numbers) == 1:
        rooms, boxes = [1], [ax]
    else:
        blank_axes(ax)
        rooms = [3, *[2] * (len(numbers) - 1)]
        gap = 0.3 / c.size[1]
        free, top, boxes = 1 - gap * (len(numbers) - 1), 1.0, []
        for r in rooms:
            tall = free * r / sum(rooms)
            boxes.append(ax.inset_axes([0, top - tall, 1, tall]))
            top -= tall + gap
    for at, (panel, box) in enumerate(zip(numbers, boxes)):
        mine = [s for s in series if s.panel == panel]
        right = [s for s in mine if s.right] if any(not s.right for s in mine) else []
        own = [s for s in mine if s not in right]
        bars, lines = [s for s in own if not s.line], [s for s in own if s.line]
        style_axes(box, c)
        if bars:
            _bars(box, c, bars, n)
        if lines:
            _lines(box, c, lines, n, only == "area")
        held = [v for s in own for v in s.values if v is not None] or [0.0]
        value_axis(box, c, held, settings=at == 0, room=0.06)
        if right:
            beside = box.twinx()
            style_axes(beside, c)
            _lines(beside, c, right, n)
            value_axis(beside, c, [v for s in right for v in s.values if v is not None] or [0.0], settings=False)
            beside.grid(visible=False)
            for side in beside.spines.values():
                side.set_visible(False)
            beside.set_ylabel(counted_in(c, right), fontsize=c.text, color=INK_SECONDARY)
        if at == 0 and len(numbers) == 1 and not right and (alone := c.cfg.get("yAxisLabel") or currency_of(c)):
            box.set_ylabel(str(alone), fontsize=c.text, color=INK_SECONDARY)
        if len(numbers) > 1 or right:
            box.set_ylabel(counted_in(c, own) if not (at == 0 and c.cfg.get("yAxisLabel")) else str(c.cfg["yAxisLabel"]), fontsize=c.text, color=INK_SECONDARY)
        if at == len(numbers) - 1:
            place_names(box, c, n)
        else:
            box.set_xlim(-0.6, n - 0.4)
            box.set_xticks([])
    if c.cfg.get("xAxisLabel"):
        boxes[-1].set_xlabel(str(c.cfg["xAxisLabel"]), fontsize=c.text, color=INK_SECONDARY)
    draw_key(boxes[0], c, series, {s.name for s in series if s.line})


def _to_the_right(c: Input, series: list[Series], lines: list[Series]) -> bool:
    """Gives the lines someone has asked for a scale of their own on the right, if there is anything left to read on the left."""
    asked = [s for s in lines if not c.about and s.name in (c.cfg.get("rightColumns") or [])]
    if not asked or len(asked) == len(series):
        return False
    for s in series:
        s.right = s in asked
        s.unit = "%" if "%" in s.name else s.unit
    return True


def draw_combo(ax: Any, c: Input) -> None:
    numeric = [i for i in c.numeric if i != c.x]
    if len(numeric) < 2:
        raise CannotDraw
    series = c.series(numeric)
    known_values(series)
    asked = [s for s in series if s.name in (c.cfg.get("comboBarColumns") or [])]
    bars = asked if asked and len(asked) < len(series) else series[:1]

    def size(of: list[Series]) -> float:
        return max((abs(v) for s in of for v in s.values if v is not None), default=0)

    lines = [s for s in series if s not in bars]
    small, big = sorted((size(bars), size(lines)))
    n = cut_rows(c, series, MOST_COLUMNS)
    c.rows = c.rows[:n]
    for s in series:
        s.line = s in lines
        s.panel = int(s in lines and big > small * 4)
    if _to_the_right(c, series, lines):
        for s in series:
            s.panel = 0
    _panels(ax, c, series)


def draw_lying(ax: Any, c: Input) -> None:
    series, beside = c.series(), []
    # A percentage has no length next to an amount: the amounts are the bars, and the rest stands after them in grey.
    if len({s.panel for s in series}) > 1 or any(s.right for s in series):
        # Five more numbers after every name are a table, which the answer has.
        series, beside = series[:1], series[1:2] if len(series) > 5 else series[1:]
        said = word(c.locale, "beside", first=c.columns[c.y[0]], others=", ".join(s.name for s in beside))
        ax.set_title(said, fontsize=c.text, color=INK_SECONDARY, loc="left", pad=4)
    known_values(series)
    n = cut_rows(c, series, max(3, int(c.size[1] * 72 / (c.text * 1.45 * max(1, len(series) * 0.6)))))
    known = known_values(series)
    names = c.names(c.x)[:n]
    one = len(series) == 1
    # One number per name is written at its bar, and then there is no need for an axis.
    bare = one and c.cfg.get("showDataLabels") is not False
    style_axes(ax, c, lying=True)
    whole = 0.68 if one else 0.8
    thick = whole / len(series)
    own = {str(k).lower(): v for k, v in (c.cfg.get("seriesColors") or {}).items()}
    from havn.engine.dashboards.look import on_paper

    for i, s in enumerate(series):
        follows = _by_value(c, names, s.values) if one else {}
        colors = s.color
        if one:
            colors = [on_paper(own.get(t.lower())) or follows.get(i) or s.color for i, t in enumerate(names)]
        ax.barh([y - whole / 2 + thick * (i + 0.5) for y in range(n)], [v or 0 for v in s.values], height=thick * (1 if one else 0.9), color=colors, zorder=2)
    if bare:
        plain = c.cfg.get("numberFormat") in (None, "", "auto") and c.cfg.get("decimalPrecision") is None
        unit = unsaid(series[0].unit)
        digits = decimals(series[0].values, unit)
        said = ["\u2013" if v is None else value_text(v, c.locale, unit, digits) if plain else (c.value_of(series[0]) if unit else c.value)(v) for v in series[0].values]
        if max(len(t) for t in said) > 12:
            said = ["\u2013" if v is None else c.tick(v) for v in series[0].values]
        for y, (v, t) in enumerate(zip(series[0].values, said)):
            below = (v or 0) < 0
            ax.annotate(t, (v or 0, y), xytext=(-4 if below else 4, 0), textcoords="offset points", ha="right" if below else "left", va="center",
                        fontsize=c.text, color=INK)
        def part(texts: list[str]) -> float:
            """How much of the width the longest of ``texts`` takes."""
            return max(map(len, texts), default=0) * c.text * 0.58 / 72 / c.size[0] + 0.02

        # The lines and bands someone set are on the chart too, past the longest bar as well.
        marks = [number_in(line.get("value")) for line in c.cfg.get("referenceLines") or []]
        marks += [number_in(band.get(end)) for band in c.cfg.get("referenceBands") or [] for end in ("from", "to")]
        reached = [*known, *(v for v in marks if v is not None)]
        low, high = min([0, *reached]), max([0, *reached])
        before = part([t for t, v in zip(said, series[0].values) if (v or 0) < 0]) if low < 0 else 0
        after = part([t for t, v in zip(said, series[0].values) if (v or 0) >= 0]) if high > 0 or low == 0 else 0
        if beside:
            each = [[None if v is None else c.value_of(s, decimals(s.values, s.unit))(v) for v in s.values[:n]] for s in beside]
            greys = [", ".join(t for t in row if t) for row in zip(*each)]
            for y, t in enumerate(greys):
                ax.annotate(t, (1, y), xycoords=("axes fraction", "data"), ha="right", va="center", fontsize=c.text, color=INK_SECONDARY)
            after += part(greys)
        value_axis(ax, c, known, lying=True)
        # The numbers stand past the ends of the bars, which are as long as leaves room for them.
        per = (high - low or 1) / max(0.2, 1 - before - after)
        ax.set_xlim(low - before * per, high + after * per)
        ax.grid(visible=False)
        ax.set_xticks([])
    else:
        value_axis(ax, c, known, lying=True)
    ax.set_yticks(range(n), [shorten(t, c.beside) for t in names])
    ax.set_ylim(n - 0.4, -0.6)
    if min(known) < 0:
        ax.spines["left"].set_visible(False)
        ax.axvline(0, color="#8a8984", linewidth=0.9)
    axis_titles(ax, c, None, None if bare else currency_of(c))
    draw_key(ax, c, series)


_TOTAL = re.compile(r"^(total|totalt|sum|i alt|result|resultat)\b", re.IGNORECASE)


def draw_waterfall(ax: Any, c: Input) -> None:
    from havn.engine.dashboards.look import on_paper

    label, value = c.one()
    own = [number_in(r[value]) or 0.0 for r in c.rows]
    names = c.names(label)
    marked = {str(b) for b in c.cfg.get("totalBars") or []}
    total = [len(own) > 1 and (str(r[label]) in marked or (i in (0, len(own) - 1) and bool(_TOTAL.match(names[i].strip()))))
             for i, r in enumerate(c.rows)]
    last, before = own[-1], 0.0
    for v, stands in zip(own[:-1], total):
        before = v if stands else before + v
    summed = len(own) > 1 and (total[-1] or abs(last - before) <= abs(before) * 0.005)
    values = own if summed else [*own, before + last]
    extra = [] if summed else [word(c.locale, "total")]
    n, at, steps = len(values), 0.0, []
    stands = [i == n - 1 or total[i] for i in range(n)]
    for i, v in enumerate(values):
        steps.append((0.0, v) if stands[i] else (at, at + v))
        at = steps[-1][1]
    chosen, listed = c.cfg.get("stepColors") or {}, c.cfg.get("palette")
    first = [on_paper(x) for x in listed[:2]] if isinstance(listed, list) else []
    up, down = (on_paper(chosen.get(k)) or (first[i] if i < len(first) else None) or SERIES_COLORS[i] for i, k in enumerate(("up", "down")))
    colors = [on_paper(chosen.get("total")) or TOTAL_COLOR if stands[i] else down if v < 0 else up for i, v in enumerate(values)]
    given = {str(k).lower(): v for k, v in (c.cfg.get("seriesColors") or {}).items()}
    colors = [on_paper(given.get(t.lower())) or color for t, color in zip([*names, *extra], colors)]
    style_axes(ax, c)
    ax.bar(range(n), [b - a for a, b in steps], bottom=[a for a, _ in steps], width=0.7, color=colors, zorder=2)
    for i in range(n - 1):
        ax.plot([i - 0.35, i + 1.35], [steps[i][1]] * 2, color="#8a8984", linewidth=0.7, zorder=1.7)
    said = [("+" if not stands[i] and v > 0 else "") + c.value(v) for i, v in enumerate(values)]
    if max(len(t) for t in said) * c.text * 0.56 / 72 > c.size[0] / n:
        said = [("+" if not stands[i] and v > 0 else "") + c.tick(v) for i, v in enumerate(values)]
    if max(len(t) for t in said) * c.text * 0.56 / 72 < c.size[0] / n:
        for i, t in enumerate(said):
            ax.annotate(t, (i, max(steps[i])), xytext=(0, 2), textcoords="offset points", ha="center", va="bottom", fontsize=c.text, color=INK, zorder=6)
    value_axis(ax, c, [v for s in steps for v in s], room=0.08)
    place_names(ax, c, len(names), label, extra)
    axis_titles(ax, c)
