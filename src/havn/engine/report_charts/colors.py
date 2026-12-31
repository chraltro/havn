"""Which colour a name gets."""
from __future__ import annotations

from collections.abc import Callable
from statistics import median
from typing import Any

from havn.engine.report_charts.rules import INK, PALETTES, REST_COLOR, SERIES_COLORS, SURFACE


def mix(color: str, other: str, at: float) -> str:
    """``color`` that far on the way to ``other``."""
    def of(code: str) -> list[int]:
        return [int(code[i:i + 2], 16) for i in (1, 3, 5)]

    return "#" + "".join(f"{round(c + (t - c) * at):02x}" for c, t in zip(of(color), of(other)))


def _slots(names: list[str], settled: Any) -> list[int]:
    """Which colour in the row each name takes: its own from when the chart was saved, also when others are filtered away."""
    kept = [str(n) for n in settled or []][:len(SERIES_COLORS)] if isinstance(settled, list) else []
    out = {n: kept.index(n) for n in names if n in kept}
    new = [n for n in names if n not in out]
    away = set(range(len(kept))) if len(new) <= len(SERIES_COLORS) - len(kept) else set()
    free = (i for i in range(len(names) + len(kept)) if i not in away and i not in out.values())
    out.update(zip(new, list(free)))
    return [out[n] for n in names]


def colors_of(cfg: dict, names: list[str]) -> list[str]:
    """A colour for each name: the one the widget gives it, else the next of the palette."""
    from havn.engine.dashboards.look import on_paper

    own = {str(k).lower(): c for k, c in (cfg.get("seriesColors") or {}).items()}
    asked = cfg.get("palette")
    listed = [on_paper(c) for c in asked] if isinstance(asked, list) else []
    usual = PALETTES.get(asked, SERIES_COLORS) if isinstance(asked, str) else SERIES_COLORS
    out: list[str | None] = [on_paper(own.get(str(name).lower())) for name in names]
    left = [i for i, c in enumerate(out) if c is None]
    slot = _slots(names, cfg.get("colorNames"))
    if len(listed) == 1 and listed[0] and len(names) > 1:
        for at, i in enumerate(left):
            to = at / (len(left) - 1) * 0.9 - 0.4 if len(left) > 1 else 0
            out[i] = mix(listed[0], INK if to < 0 else SURFACE, abs(to))
        return [str(c) for c in out]
    # A colour someone gave one of them is not also what another happens to have.
    taken = {c.lower() for c in out if c}


    def next_of(at: int) -> str:
        if at >= len(listed) > 1 and all(listed):
            # Past the last of those somebody listed they come again, darker and lighter.
            into, share = ((INK, 0.38), (SURFACE, 0.4), (INK, 0.6), (SURFACE, 0.62))[(at // len(listed) - 1) % 4]
            return mix(listed[at % len(listed)], into, share)
        return (listed[at] if at < len(listed) else None) or (usual[at] if at < len(usual) else REST_COLOR)

    wanted = {i: next_of(slot[i]) for i in left}
    free = [c for c in SERIES_COLORS if c.lower() not in taken | {w.lower() for w in wanted.values()}]
    for i, color in wanted.items():
        out[i] = (free.pop(0) if free else REST_COLOR) if color != REST_COLOR and color.lower() in taken else color
    if cfg.get("_settled"):
        # Where someone chose how many to show, each of them is told apart: the same colours again, lighter and then darker.
        for past, i in enumerate(i for i in left if out[i] == REST_COLOR):
            into, at = ((SURFACE, 0.48), (INK, 0.38), (SURFACE, 0.7))[past // len(SERIES_COLORS) % 3]
            out[i] = mix(SERIES_COLORS[past % len(SERIES_COLORS)], into, at)
    return [str(c) for c in out]


def filled(cfg: dict, colors: Any, usual: float, edge: Any = "none") -> dict:
    """How circles and dots are filled: as far as somebody has chosen to see through them, which leaves the edge."""
    through = cfg.get("seeThrough")
    if not isinstance(through, (int, float)):
        return {"color": colors, "alpha": usual, "edgecolors": edge}
    share = 1 - min(100, max(0, through)) / 100
    many = [colors] if isinstance(colors, str) else colors
    return {"facecolors": [(*(int(c[i:i + 2], 16) / 255 for i in (1, 3, 5)), share) for c in many], "edgecolors": many}


#: The colour of a number, and what each colour stands for: ``(a number, whether the colour begins there)``.
Scale = tuple[Callable[[float], str], dict[str, tuple[float, bool]]]


def by_value(cfg: dict, values: list[float | None]) -> Scale | None:
    """The colours that follow the number, where somebody asked for them. Worked out as in charts/byValue.ts."""
    from havn.engine.dashboards.look import on_paper

    asked = cfg.get("valueColors") or {}
    colors = [c for c in map(on_paper, asked.get("colors") or []) if c]
    known = sorted(v for v in values if v is not None)
    if len(colors) < 2 or not known:
        return None
    if limits := sorted(asked.get("limits") or [])[:len(colors) - 1]:
        marks = {c: (limits[max(0, i - 1)], i > 0) for i, c in enumerate(colors[:len(limits) + 1])}
        return lambda v: colors[sum(v >= n for n in limits)], marks
    least, most, middle = known[0], known[-1], 0.0 if known[0] < 0 < known[-1] else median(known)

    def color(v: float) -> str:
        if least == most:
            share = 0.5
        elif v <= least or v >= most:
            share = 0.0 if v <= least else 1.0
        else:
            share = (v - least) / (middle - least) / 2 if v <= middle else 0.5 + (v - middle) / (most - middle) / 2
        at = share * (len(colors) - 1)
        first = min(len(colors) - 2, int(at))
        return mix(colors[first], colors[first + 1], at - first)

    def number(at: float) -> float:
        return least + (middle - least) * 2 * at if at <= 0.5 else middle + (most - middle) * (2 * at - 1)

    if least == most:
        return color, {color(least): (least, False)}
    return color, {c: (number(i / (len(colors) - 1)), False) for i, c in enumerate(colors)}


def ink_on(color: str) -> str:
    from havn.engine.dashboards.look import contrast

    return "#ffffff" if contrast(color, "#ffffff") > contrast(color, INK) else INK
