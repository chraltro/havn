"""A map worked out: which piece of the world it shows, and the outlines and points on it.

The map is flat when it leaves here. A piece of the world is seen from straight above its middle, with every area as
large as it is (Lambert's azimuthal equal-area projection), and the whole world at once is drawn as Equal Earth. Both
keep the size of the areas true, so that a coloured country is never larger than it should be.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field, replace

from havn.geo.gazetteer import AREAS, Place, areas, around, frame, large, locate, plain

#: Units across the longest side of what the map is of.
SIDE = 1000.0
#: How much is drawn around it, in shares of a side: a map in a wide frame has land beside it too.
ROOM = 1.6
#: The least a map is of, in shares of the radius of the earth: a town with what is around it.
LEAST = 0.02
#: How somebody asks for all of it.
_ALL = ("world", "whole world", "the world", "verden", "hele verden")

Flat = list[float]
Project = Callable[[float, float], tuple[float, float]]


@dataclass
class Mark:
    """Where the row ``at`` is on the map. ``rings`` is its outline where it is drawn as an area."""

    at: int
    name: str
    country: str
    x: float
    y: float
    area: str | None = None
    rings: list[Flat] = field(default_factory=list)


@dataclass
class Map:
    """``width`` and ``height`` of what it is of; there is more drawn around that.

    ``land`` and ``lines`` stand behind the marks, and ``unknown`` are the rows that are no place.
    """

    width: float
    height: float
    land: list[Flat]
    lines: list[Flat]
    marks: list[Mark]
    unknown: list[int]
    level: str
    credit: str


def _above(lon0: float, lat0: float) -> Project:
    sin0, cos0 = math.sin(math.radians(lat0)), math.cos(math.radians(lat0))

    def go(lon: float, lat: float) -> tuple[float, float]:
        a, b = math.radians(lon - lon0), math.radians(lat)
        sin, cos, cosa = math.sin(b), math.cos(b), math.cos(a)
        # What is behind the horizon lies far outside the map, and is kept there.
        k = math.sqrt(2 / max(0.35, 1 + sin0 * sin + cos0 * cos * cosa))
        return k * cos * math.sin(a), -k * (cos0 * sin - sin0 * cos * cosa)

    return go


def _whole(lon: float, lat: float) -> tuple[float, float]:
    """Equal Earth, by Šavrič, Patterson and Jenny."""
    t = math.asin(math.sqrt(3) / 2 * math.sin(math.radians(lat)))
    t2 = t * t
    t6 = t2 * t2 * t2
    down = math.sqrt(3) * (9 * 0.003796 * t6 * t2 + 7 * 0.000893 * t6 - 3 * 0.081106 * t2 + 1.340264)
    return 2 * math.radians(lon) * math.cos(t) / down, -t * (1.340264 - 0.081106 * t2 + t6 * (0.000893 + 0.003796 * t2))


def _points(rings: Sequence[Sequence[int]]) -> list[tuple[float, float]]:
    return [(r[i] / 1000, r[i + 1] / 1000) for r in rings for i in range(0, len(r), 2)]


def _edges(west: float, south: float, east: float, north: float) -> list[tuple[float, float]]:
    steps = [i / 8 for i in range(9)]
    return [p for s in steps for p in ((west + (east - west) * s, south), (west + (east - west) * s, north),
                                       (west, south + (north - south) * s), (east, south + (north - south) * s))]


def _cut(ring: Flat, box: tuple[float, float, float, float]) -> Flat:
    """The part of an outline inside ``box`` (Sutherland and Hodgman)."""
    for axis, limit, keep_below in ((0, box[0], False), (0, box[2], True), (1, box[1], False), (1, box[3], True)):
        values = ring[axis::2]
        if not values:
            return []
        if (max(values) <= limit) if keep_below else (min(values) >= limit):
            continue
        out: Flat = []
        px, py = ring[-2], ring[-1]
        was = ((px, py)[axis] <= limit) == keep_below
        for i in range(0, len(ring), 2):
            x, y = ring[i], ring[i + 1]
            now = ((x, y)[axis] <= limit) == keep_below
            if now != was:
                a, b = (px, py)[axis], (x, y)[axis]
                part = (limit - a) / (b - a) if b != a else 0.0
                out += [px + (x - px) * part, py + (y - py) * part]
            if now:
                out += [x, y]
            px, py, was = x, y, now
        ring = out
    return ring


def _thin(ring: Flat, least: float) -> Flat:
    """An outline without the steps that are too short to be seen."""
    out = ring[:2]
    for i in range(2, len(ring), 2):
        if abs(ring[i] - out[-2]) + abs(ring[i + 1] - out[-1]) >= least:
            out += [ring[i], ring[i + 1]]
    return out


class _Sheet:
    """The piece of the world a map is of, and how to get onto it."""

    def __init__(self, seen: list[tuple[float, float]], whole: bool) -> None:
        lons, lats = [p[0] for p in seen], [p[1] for p in seen]
        self.whole = whole or max(lons) - min(lons) > 100 or max(lats) - min(lats) > 85
        if self.whole:
            self.project: Project = _whole
            seen = _WORLD
        else:
            self.project = _above((min(lons) + max(lons)) / 2, (min(lats) + max(lats)) / 2)
        flat = [self.project(*p) for p in seen]
        left, right = min(x for x, _ in flat), max(x for x, _ in flat)
        top, bottom = min(y for _, y in flat), max(y for _, y in flat)
        wide, tall = max(right - left, LEAST), max(bottom - top, LEAST)
        # Air around the outermost, and no map narrower than half its height.
        air = max(wide, tall) * (0.02 if self.whole else 0.05)
        wide, tall = max(wide + 2 * air, tall * 0.5), max(tall + 2 * air, wide * 0.4)
        self.scale = SIDE / max(wide, tall)
        self.left, self.top = (left + right) / 2 - wide / 2, (top + bottom) / 2 - tall / 2
        self.width, self.height = wide * self.scale, tall * self.scale
        beside = SIDE * ROOM
        self.box = (-beside, -beside, self.width + beside, self.height + beside)

    def at(self, lon: float, lat: float) -> tuple[float, float]:
        x, y = self.project(lon, lat)
        return (x - self.left) * self.scale, (y - self.top) * self.scale

    def shape(self, rings: Sequence[Sequence[int]], least: float = 2.2) -> list[Flat]:
        """The outlines on the map, without those outside it or too small to be seen. The largest always stays."""
        out: list[Flat] = []
        largest: tuple[float, Flat] = (0.0, [])
        for ring in rings:
            flat = [v for i in range(0, len(ring), 2) for v in self.at(ring[i] / 1000, ring[i + 1] / 1000)]
            xs, ys = flat[::2], flat[1::2]
            size = max(max(xs) - min(xs), max(ys) - min(ys))
            left, top, right, bottom = self.box
            if max(xs) < left or min(xs) > right or max(ys) < top or min(ys) > bottom or size > SIDE * 60:
                continue
            kept = _cut(_thin(flat, least), self.box) if size > least * 2 else flat
            if len(kept) >= 6:
                if size > least * 2:
                    out.append(kept)
                elif size > largest[0]:
                    largest = (size, kept)
        return out or ([largest[1]] if largest[1] else [])


#: The outermost corners of the land on a map of the world, without the Antarctic.
_WORLD = [(-166, 65), (-160, 21), (-70, -55), (178, -46), (179, -17), (179, 66), (100, 80), (-35, 83)]


def _asked_view(view: str | None) -> tuple[list[tuple[float, float]], bool] | None:
    """What a map is to show when somebody has said it: a piece of the world, or any place by its name."""
    if not view or view == "auto":
        return None
    if plain(view) in _ALL:
        return _WORLD, True
    place = locate([view])[0][0]
    return (_reach(place, True), False) if place else None


def _placed(names: Sequence[object], points: Sequence[object] | None, **known) -> tuple[list[Place | None], str]:
    if points is None:
        return locate(names, **known)
    found: list[Place | None] = []
    for i, (name, point) in enumerate(zip(names, points)):
        try:
            lat, lon = (float(v) for v in point)  # type: ignore[union-attr]
            ok = -90 <= lat <= 90 and -180 <= lon <= 180 and (lat, lon) != (0, 0)
        except (TypeError, ValueError):
            ok = False
        spot = Place("town", f"p{i}", str(name if name is not None else ""), "", lon, lat) if ok else None
        found.append(replace(spot, country=home.country) if spot and (home := around(spot, "country")) else spot)
    return found, "town"


def _behind(level: str, found: list[Place], sheet: _Sheet) -> tuple[list[Place], list[Place]]:
    """The land the marks stand on, and the areas inside it whose borders are drawn thinly."""
    countries = [c for c in areas("country") if c.id != "AQ" or not sheet.whole or c in found]
    homes = {p.country for p in found if p.country}
    if sheet.whole or level in ("continent", "country") or not homes or (level not in AREAS and len(homes) > 1):
        return countries, []
    near = homes == {"NO"} and (level == "municipality" or sheet.width / sheet.scale < 0.05)
    inner = list(areas("municipality")) if near else _regions_of(homes)
    # The coast of Norway is finer in its own areas than in the outline of the country.
    land = [c for c in countries if c.country != "NO" or "NO" not in homes]
    return [*land, *(a for a in inner if a.country == "NO")], [a for a in inner if a.country != "NO"]


def _regions_of(homes: set[str]) -> list[Place]:
    # The counties Norway had before 2020 would lie on top of those of today.
    return [a for a in areas("region") if a.country in homes and not (a.country == "NO" and a.id.startswith("NO"))]


def map_of(names: Sequence[object], *, points: Sequence[object] | None = None, within: Sequence[object] | None = None,
           column: str | None = None, level: str | None = None, country: str | None = None, by: str | None = None,
           view: str | None = None) -> Map | None:
    """The map ``names`` are drawn on, or None when none of them is a place.

    ``points`` are their latitudes and longitudes where the data has them. ``by`` is how they are drawn: ``"circles"``,
    or a level of :data:`AREAS` that each place is counted in; without it an
    area is drawn as one and a town as a circle. ``view`` is the piece of the world to show.
    """
    found, level = _placed(names, points, within=within, column=column, level=level, country=country)
    if by in AREAS:
        found, level = _counted_in(found, by), by
    known = [p for p in found if p]
    if not known:
        return None
    filled = by != "circles" and (by in AREAS or level in AREAS)
    seen, whole = _asked_view(view) or ([q for p in known for q in _reach(p, filled)], False)
    sheet = _Sheet(seen, whole)
    behind, inner = _behind(level, known, sheet)
    marks = list(_marks(found, sheet, filled))
    credit = _credit(level, known, [*behind, *inner])
    land, lines = ([r for p in places for r in sheet.shape(p.rings)] for places in (behind, inner))
    unknown = [i for i, p in enumerate(found) if p is None and names[i] is not None and str(names[i]).strip()]
    return Map(sheet.width, sheet.height, land, lines, marks, unknown, level, credit)


def _counted_in(found: list[Place | None], by: str) -> list[Place | None]:
    """The area of the level ``by`` that each place is in."""
    held = {p.id: around(p, by) for p in {p.id: p for p in found if p}.values()}
    return [held[p.id] if p else None for p in found]


def _marks(found: list[Place | None], sheet: _Sheet, filled: bool) -> Iterator[Mark]:
    shapes: dict[str, list[Flat]] = {}
    for i, p in enumerate(found):
        if p is None:
            continue
        x, y = sheet.at(p.lon, p.lat)
        if not (filled and p.rings):
            yield Mark(i, _called(p), p.country, x, y, None, [])
            continue
        if p.id not in shapes:
            shapes[p.id] = sheet.shape(p.rings)
        yield Mark(i, _called(p), p.country, x, y, f"{p.level}:{p.id}", shapes[p.id])


def _reach(place: Place, filled: bool) -> list[tuple[float, float]]:
    """The corners of an area that is drawn as one, and the one point of anything else."""
    if not (place.rings and filled):
        return [(place.lon, place.lat)]
    return _edges(*box) if (box := frame(place)) else _points(large(place.rings))


def path(rings: Sequence[Flat]) -> str:
    """Outlines as the path of an SVG drawing, in whole units and as steps from one corner to the next."""
    out = []
    for ring in rings:
        x, y = round(ring[0]), round(ring[1])
        steps = []
        for i in range(2, len(ring), 2):
            to = round(ring[i]), round(ring[i + 1])
            if to != (x, y):
                steps.append(f"{to[0] - x} {to[1] - y}")
                x, y = to
        if steps:
            out.append(f"M{round(ring[0])} {round(ring[1])}l{' '.join(steps)}z")
    return "".join(out)


def _called(place: Place) -> str:
    return place.name if place.level != "postcode" else f"{place.id} {place.name}"


def _credit(level: str, known: list[Place], drawn: list[Place]) -> str:
    """Whom the licences of the data ask to be named."""
    kartverket = any(p.country == "NO" and p.level != "country" for p in drawn)
    geonames = level in ("town", "postcode") and any(not p.id.startswith("p") for p in known)
    return ", ".join([*(["Kartverket"] if kartverket else []), *(["GeoNames"] if geonames else []), "Natural Earth"])
