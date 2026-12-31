"""Places on a map, as ``frontend/src/charts/Map.tsx`` draws them on a screen."""
from __future__ import annotations

import math
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from havn.engine.report_charts.axes import key_by_value, outline, scale_key
from havn.engine.report_charts.colors import by_value, colors_of, filled, mix
from havn.engine.report_charts.points import tag
from havn.engine.report_charts.rows import Input
from havn.engine.report_charts.rules import PLACES, SERIES_COLORS, SURFACE, CannotDraw
from havn.engine.report_charts.text import SHARE, text_of, word
from havn.engine.utils import number_in
from havn.geo.drawing import Map, Mark, map_of
from havn.geo.gazetteer import AREAS, norwegian_names

LAND, BORDER = "#e9e8e4", "#fcfcfb"
#: Names on a map before there are only more of them than anybody reads, and names listed under it.
LABELS, LISTED = 40, 3
_CODE = re.compile(r"[A-Z]{2,3}|\d+(\.0)?")


@dataclass
class _Spot:
    """A circle or a coloured area, with the number of all that is in it."""

    name: str
    value: float
    mark: Mark
    many: int = 1


@dataclass
class _Asked:
    """The rows that are places: what each is called, where it is, and its number."""

    column: int
    value: int
    names: list[Any]
    values: list[float]
    points: list[Any] | None = None
    within: list[Any] | None = None
    said: dict[str, Any] = field(default_factory=dict)


def _is(what: str, name: str) -> bool:
    return bool(re.search(PLACES[what], name, re.IGNORECASE))


def columns_of_places(c: Input) -> tuple[int, int, int, int, int]:
    """The columns of the names, their numbers, how far north and east they are, and the country they are in; -1 where
    there is none."""
    lat, lon = _point(c)
    left = [col for col in c.cols if col.index not in (lat, lon)]
    texts = [col.index for col in left if not col.numeric and not col.temporal]
    chosen = bool(c.about or (c.cfg.get("columnEncoding") or {}).get("x"))
    said = [col.index for col in left if not col.temporal and _is("place", c.columns[col.index])]
    name = c.x if chosen else [*said, *texts, -1][0]
    free = [col.index for col in left if col.numeric and col.index != name]
    if not free or max(name, lat) < 0:
        raise CannotDraw
    country = next((i for i in texts if i != name and _is("country", c.columns[i])), -1)
    return name, next((i for i in free if i in c.y), free[0]), lat, lon, country


def _point(c: Input) -> tuple[int, int]:
    lat, lon = (next((i for i in c.numeric if _is(what, c.columns[i])), -1) for what in ("lat", "lon"))
    return (lat, lon) if min(lat, lon) >= 0 else (-1, -1)


def _asked(c: Input) -> _Asked:
    name, value, lat, lon, country = columns_of_places(c)
    rest = c.cfg.get("_rest")
    rows = [r for r in c.rows if number_in(r[value]) is not None and not (rest and name >= 0 and str(r[name]) == rest)]
    names, values = [r[name] if name >= 0 else None for r in rows], [number_in(r[value]) or 0.0 for r in rows]
    return _Asked(name, value, names, values,
                  [(r[lat], r[lon]) for r in rows] if lat >= 0 else None,
                  [r[country] for r in rows] if country >= 0 else None,
                  {"level": c.cfg.get("mapLevel"), "country": c.cfg.get("mapCountry"), "view": c.cfg.get("mapView")})


def _adds_up(c: Input, of: str) -> bool:
    unit = c.about[0].get("unit") if c.about else None
    return unit != "%" and not SHARE.search(of) and not _is("average", of)


def _found(c: Input, asked: _Asked) -> tuple[Map, list[_Spot]]:
    """The map, and one spot for all that lies in the same area or at the same point."""
    adds, own = _adds_up(c, c.columns[asked.value]), c.cfg.get("mapBy")
    column = c.columns[asked.column] if asked.column >= 0 else None
    # What cannot be added up has no number for an area with several of the places in it: they are shown one by one.
    for by in dict.fromkeys([own] if adds else [own, "circles"]):
        found = map_of(asked.names, points=asked.points, within=asked.within, column=column, by=by, **asked.said)
        if found is None:
            raise CannotDraw
        spots = _spots(c, asked, found, by)
        if adds or all(s.many == 1 for s in spots):
            return found, spots
    raise CannotDraw


def _spots(c: Input, asked: _Asked, found: Map, by: str | None) -> list[_Spot]:
    """The largest first."""
    held: dict[Any, _Spot] = {}
    for m in found.marks:
        there = held.get(key := m.area or (m.x, m.y, m.name))
        if there:
            there.value, there.many = there.value + asked.values[m.at], there.many + 1
            there.name = _own_name(c, m, found)
        else:
            held[key] = _Spot(_called(c, asked.names[m.at], m, found, by), asked.values[m.at], m)
    return sorted(held.values(), key=lambda s: -abs(s.value))


def _own_name(c: Input, m: Mark, found: Map) -> str:
    known = c.locale == "nb" and found.level in ("continent", "country")
    norwegian = norwegian_names().get(m.country or m.name) if known else None
    return norwegian or m.name or word(c.locale, "map_place")


def _called(c: Input, name: Any, m: Mark, found: Map, by: str | None) -> str:
    """As the data has it, and by the name of the place where that is a code."""
    said = "" if name is None else str(name)
    return _own_name(c, m, found) if by in AREAS or not said or _CODE.fullmatch(said) else said


def _share(spots: list[_Spot]) -> Any:
    """How far a number is along the scale of colours. One that towers over the others does not leave them all pale."""
    sizes = sorted(abs(s.value) for s in spots)
    least = 0.0 if min(s.value for s in spots) < 0 < max(s.value for s in spots) else sizes[0]
    most = sizes[-1]
    root = 2 if most > 6 * (sizes[len(sizes) // 2] or most) else 1
    return lambda v: 1.0 if most == least else ((abs(v) - least) / (most - least)) ** (1 / root)


def draw_places(ax: Any, c: Input) -> None:
    asked = _asked(c)
    found, spots = _found(c, asked)
    if not spots:
        raise CannotDraw
    per = _frame(ax, c, found, 1.0 if spots[0].mark.area else 1.08)
    _land(ax, found.land, facecolor=LAND, edgecolor=BORDER, linewidth=0.5, zorder=1)
    _land(ax, found.lines, facecolor="none", edgecolor=BORDER, linewidth=0.4, zorder=2)
    base = colors_of(c.cfg, [c.columns[asked.value]])[0]
    own = {str(k).lower(): v for k, v in (c.cfg.get("seriesColors") or {}).items()}
    if follows := by_value(c.cfg, [s.value for s in spots]):
        own = {**{s.name.lower(): follows[0](s.value) for s in spots}, **own}
    _areas(ax, c, [s for s in spots if s.mark.area], base, own, per, keyed=not follows)
    _circles(ax, c, [s for s in spots if not s.mark.area], base, own)
    if follows and c.cfg.get("showLegend") is not False:
        key_by_value(ax, c, follows[1], (0, -0.01))
    _notes(c, asked, found)


def _frame(ax: Any, c: Input, found: Map, air: float) -> float:
    """All of the map in the middle of the plot, with land to the sides where there is room. How many of its units
    there are in a point."""
    wide, tall = (inches * 72 for inches in c.size)
    per = max(found.width / wide, found.height / tall) * air
    ax.set_xlim(found.width / 2 - per * wide / 2, found.width / 2 + per * wide / 2)
    ax.set_ylim(found.height / 2 + per * tall / 2, found.height / 2 - per * tall / 2)
    ax.set_axis_off()
    return per


def _areas(ax: Any, c: Input, spots: list[_Spot], base: str, own: dict[str, str], per: float, *, keyed: bool) -> None:
    if not spots:
        return
    share = _share(spots)

    def shade(v: float) -> str:
        return mix(SERIES_COLORS[1] if v < 0 else base, SURFACE, 0.8 - 0.8 * share(v))

    # The Nordics lie on top of Europe.
    for s in sorted(spots, key=lambda s: -_wide(s.mark)):
        color = own.get(s.name.lower()) or shade(s.value)
        _land(ax, s.mark.rings, facecolor=color, edgecolor=BORDER, linewidth=0.5, zorder=3)
    if keyed and len({s.value for s in spots}) > 1 and c.cfg.get("showLegend") is not False:
        scale_key(ax, c, [s.value for s in spots], shade, (0, -0.01))
    # A name that is much wider than its area could be of any of them.
    named = [(s, said) for s, said in _names(c, spots) if _wide(s.mark) / per > len(said) * c.text * 0.3]
    tag(ax, c, [(s.mark.x, s.mark.y, 0.0, said) for s, said in named], inside=True)


def _circles(ax: Any, c: Input, spots: list[_Spot], base: str, own: dict[str, str]) -> None:
    if not spots:
        return
    most, largest = abs(spots[0].value) or 1.0, max(5.0, min(16.0, min(c.size) * 72 / 11))
    alike = len({s.value for s in spots}) == 1
    sizes = [4.0 if alike else 2 + (largest - 2) * math.sqrt(abs(s.value) / most) for s in spots]
    colors = [own.get(s.name.lower()) or (SERIES_COLORS[1] if s.value < 0 else base) for s in spots]
    ax.scatter([s.mark.x for s in spots], [s.mark.y for s in spots], s=[math.pi * r ** 2 for r in sizes],
               **filled(c.cfg, colors, 0.75, SURFACE), linewidths=0.6, zorder=4)
    tag(ax, c, [(s.mark.x, s.mark.y, r, said) for (s, said), r in zip(_names(c, spots), sizes)])


def _names(c: Input, spots: list[_Spot]) -> list[tuple[_Spot, str]]:
    """What is written on the map, for the largest."""
    if c.cfg.get("mapNames") is False:
        return []
    return [(s, f"{s.name} {c.tick(s.value)}" if c.cfg.get("showDataLabels") else s.name) for s in spots[:LABELS]]


def _wide(m: Mark) -> float:
    xs = [x for r in m.rings for x in r[::2]]
    return max(xs) - min(xs) if xs else 0.0


def _land(ax: Any, rings: Sequence[Sequence[float]], **style: Any) -> None:
    corners = [p for r in rings for p in (*zip(r[::2], r[1::2]), (r[0], r[1]))]
    outline(ax, corners, "".join("M" + "L" * (len(r) // 2 - 1) + "Z" for r in rings), joinstyle="round", **style)


def _notes(c: Input, asked: _Asked, found: Map) -> None:
    # A row that does not say where it is.
    nowhere = [v for n, v in zip(asked.names, asked.values) if n in (None, "")] if asked.points is None else []
    gone = [(word(c.locale, "none"), sum(nowhere))] if nowhere else []
    gone += [(text_of(asked.names[i], c.locale), asked.values[i]) for i in found.unknown]
    said = [f"{name} ({c.value(value)})" for name, value in gone]
    if len(said) > LISTED + 1:
        said = [*said[:LISTED], word(c.locale, "others", count=len(said) - LISTED)]
    if said:
        c.notes.append(word(c.locale, "map_without", names=", ".join(said)))
    c.notes.append(f"{found.credit}.")
