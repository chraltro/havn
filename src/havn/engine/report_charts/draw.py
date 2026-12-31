"""A chart drawn into its room on the page."""
from __future__ import annotations

import textwrap
from collections.abc import Callable
from dataclasses import replace
from typing import Any

from havn.engine.report_charts.axes import currency_of, shorten
from havn.engine.report_charts.cards import draw_bullet, draw_gauge, draw_progress, draw_radar, draw_sparkline
from havn.engine.report_charts.columns import draw_combo, draw_lying, draw_plain, draw_stacks, draw_waterfall
from havn.engine.report_charts.places import columns_of_places, draw_places
from havn.engine.report_charts.points import draw_boxes, draw_bubble, draw_histogram, draw_scatter
from havn.engine.report_charts.rows import Input, read
from havn.engine.report_charts.rules import INK_SECONDARY, OLDER, TITLED, CannotDraw
from havn.engine.report_charts.shares import draw_funnel, draw_heatmap, draw_pie, draw_sankey, draw_treemap


def measure_of(c: Input, w: dict) -> str | None:
    """What the numbers of a chart are, where neither its title nor an axis says it. Of several, the key says it."""
    from havn.engine.dashboards.naming import said_in

    tile, cfg = w.get("tile") or {}, c.cfg
    lying = c.kind in ("hbar", "waterfall")
    if cfg.get("yAxisLabel") or (lying and cfg.get("xAxisLabel")):
        return None
    if cfg.get("_measure") or tile.get("split"):
        name = cfg.get("_measure") or tile.get("label")
    elif c.kind in TITLED or (lying or c.kind == "radar") and len(c.y) > 1:
        return None
    else:
        at = next((i for i in c.y if c.cols[i].numeric and (i != c.x or len(c.columns) == 1)), None)
        name = c.columns[at] if at is not None else None
    if not name:
        return None
    unit = currency_of(c) or tile.get("unit")
    bare = str(name).removesuffix(f"({unit})").strip() if unit else str(name)
    counted = unit if unit and unit != "%" and not said_in(bare, unit) else None
    said = currency_of(c) or not counted or said_in(w.get("title"), counted)
    if said_in(w.get("title"), bare) and said:
        return None
    return f"{bare} ({counted})" if counted else bare


def draw(fig: Any, w: dict, room: tuple[float, float, float, float], locale: str = "en") -> bool:
    """Draw a chart widget with its labels, key and notes inside ``room``: left, bottom, width and height as parts of
    ``fig``. False when its rows hold too little, and nothing is drawn then."""
    found = read(w, locale)
    if found is None:
        return False
    if found.kind == "map":
        try:
            found.y = [columns_of_places(found)[1]]
        except CannotDraw:
            return False
    from matplotlib.backends.backend_agg import FigureCanvasAgg

    measure = FigureCanvasAgg(fig).get_renderer()
    wide, tall = fig.get_size_inches()
    left, bottom, width, height = room
    if said := measure_of(found, w):
        height -= (found.text + 5) / 72 / tall
    # Which of the names it has, said under it as on the screen.
    left_out = [str(top)] if (top := (w.get("tile") or {}).get("top")) else []
    # How much the labels take is known once they stand there, so the first is drawn to measure and the second to keep.
    inner = [left + width * 0.1, bottom + height * 0.16, width * 0.85, height * 0.72]
    for last in (False, False, True):
        given = replace(found, rows=list(found.rows), cfg=dict(found.cfg), notes=[*left_out], size=(inner[2] * wide, inner[3] * tall), full=width * wide)
        before = list(fig.axes)
        ax = fig.add_axes(tuple(inner))
        try:
            DRAW[given.kind](ax, given)
        except CannotDraw:
            for new in [a for a in fig.axes if a not in before]:
                fig.delaxes(new)
            return False
        under = textwrap.wrap(" ".join(given.notes), max(20, int(width * wide * 72 / given.text / 0.5)))
        if under:
            ax.annotate("\n".join(under), (left * wide * 72, bottom * tall * 72 + 1), xycoords="figure points", fontsize=given.text - 1,
                        color=INK_SECONDARY, va="bottom", annotation_clip=False).set_in_layout(False)
        if last:
            break
        mine = [a for a in fig.axes if a not in before]
        literal(fig)
        boxes = [b.transformed(fig.transFigure.inverted()) for a in mine if (b := a.get_tightbbox(measure)) is not None]
        foot = (len(under) * given.text * 1.2 + 5) / 72 / tall if under else 0
        over = (left - min(b.x0 for b in boxes), bottom + foot - min(b.y0 for b in boxes),
                max(b.x1 for b in boxes) - left - width, max(b.y1 for b in boxes) - bottom - height)
        x0, y0 = inner[0] + over[0], inner[1] + over[1]
        x1, y1 = inner[0] + inner[2] - over[2], inner[1] + inner[3] - over[3]
        # A chart with labels longer than its room keeps a third of it for what they are about.
        if x1 - x0 < width / 3:
            x0 = x1 - width / 3
        if y1 - y0 < height / 3:
            y0 = y1 - height / 3
        inner = [x0, y0, x1 - x0, y1 - y0]
        for new in mine:
            fig.delaxes(new)
    if said:
        fig.text(left, bottom + height + (found.text + 4) / 72 / tall, shorten(said, int(width * wide * 72 / found.text / 0.54)), fontsize=found.text, color=INK_SECONDARY, va="top")
    literal(fig)
    return True


def literal(fig: Any) -> None:
    """Text is what it says: "$5 / $10" is two amounts and not a formula."""
    from matplotlib.text import Text

    for text in fig.findobj(Text):
        text.set_parse_math(False)


def rows_tall(w: dict) -> int:
    """Rows a chart draws under each other, for a picture that can be as tall as it needs."""
    kind = OLDER.get(str(w.get("chart_type") or ""), str(w.get("chart_type") or ""))
    return len(w.get("rows") or []) if kind in ("hbar", "funnel") else 0


DRAW: dict[str, Callable[[Any, Input], None]] = {
    "bar": draw_plain("bar"), "grouped": draw_plain("bar"), "line": draw_plain("line"), "area": draw_plain("area"),
    "stacked": draw_stacks("stacked"), "stacked100": draw_stacks("stacked100"), "stacked_area": draw_stacks("stacked_area"),
    "hbar": draw_lying, "combo": draw_combo, "waterfall": draw_waterfall, "histogram": draw_histogram, "boxplot": draw_boxes,
    "scatter": draw_scatter, "bubble": draw_bubble, "pie": draw_pie(False), "donut": draw_pie(True), "treemap": draw_treemap,
    "heatmap": draw_heatmap, "funnel": draw_funnel, "sankey": draw_sankey, "gauge": draw_gauge, "progress": draw_progress,
    "bullet": draw_bullet, "sparkline": draw_sparkline, "radar": draw_radar, "map": draw_places,
}
