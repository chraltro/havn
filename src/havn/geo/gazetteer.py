"""Which place in the world a name in the data means.

A column of names is read as a whole: "Georgia" beside "Texas" is a state and beside "Turkey" a country, and "Moss"
beside "Halden" is the one in Norway. A place is of one *level*: a continent or another group of countries, a
country, a region (a state or a county), a municipality in Norway, a town, or a postcode in Norway.
"""

from __future__ import annotations

import gzip
import json
import math
import re
import unicodedata
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from functools import cache
from importlib.resources import files

from havn.geo.groups import CONTINENT_OF, CONTINENTS, GROUPS, Group, joined, pieces_of

#: From the largest to the smallest.
LEVELS = ("continent", "country", "region", "municipality", "town", "postcode")
#: Levels that are areas, and not a point.
AREAS = LEVELS[:4]
#: Where as many names are known at several levels, the first of these.
_FIRST = ("country", "continent", "region", "town", "municipality", "postcode")

#: People in a town that is meant before a region with the same name.
_CITY = 100_000

_COLUMN = {
    "postcode": r"post_?(al)?_?(code|number|nr|nummer|no)|zip|postnr|postnummer",
    "municipality": r"kommun|municipal",
    "continent": r"continent|kontinent|verdensdel|world_?(region|part)",
    "region": r"fylke|county|counties|\bstate|_state|region|province|provins|l[aä]n\b|delstat",
    "country": r"country|countries|(^|[_ ])land($|[_ ])|nation",
    "town": r"city|cities|\bby\b|_by\b|^by_|town|poststed|\bsted|_sted|place|location|stad\b",
}
_SIGNS = re.compile(r"[\W_]+")
_EXTRA = re.compile(r"\s+(kommune|kommuna|municipality|fylke|fylkeskommune|county|region|province|state|city)$")
_LETTERS = str.maketrans({"ø": "o", "æ": "ae", "å": "a", "ß": "ss", "đ": "d", "ł": "l", "ð": "d", "þ": "th", "œ": "oe",
                          "ŋ": "n", "ŧ": "t"})


@dataclass(frozen=True)
class Place:
    """One place. ``rings`` are its outlines as flat rows of longitude and latitude in thousandths of a degree."""

    level: str
    id: str
    name: str
    country: str
    lon: float
    lat: float
    people: int = 0
    rings: tuple = field(default=(), repr=False, compare=False)


def plain(text: object) -> str:
    """A name without case, accents and signs."""
    small = str(text).casefold()
    if not small.isascii():
        small = unicodedata.normalize("NFKD", small.translate(_LETTERS))
        small = "".join(c for c in small if not unicodedata.combining(c))
    return small if small.isalnum() else " ".join(_SIGNS.sub(" ", small).split())


def _read(name: str) -> str:
    return gzip.decompress((files("havn.geo") / "data" / name).read_bytes()).decode()


def _size(ring: Sequence[int]) -> float:
    n = len(ring)
    return abs(sum(ring[i] * ring[(i + 3) % n] - ring[(i + 2) % n] * ring[i + 1] for i in range(0, n, 2))) / 2


def large(rings: Sequence[Sequence[int]]) -> list[Sequence[int]]:
    """The outlines that a shape is known by: its mainland, and islands of some size beside it."""
    # Degrees of longitude are short in the north, where Svalbard is.
    sizes = [_size(r) * math.cos(math.radians(r[1] / 1000)) for r in rings]
    return [r for r, s in zip(rings, sizes) if s >= max(sizes) * 0.2]


def _middle(rings: Sequence[Sequence[int]]) -> tuple[float, float]:
    """A point inside the largest outline: the middle of its widest stretch along a line through its middle."""
    ring = max(rings, key=_size)
    lats = ring[1::2]
    best = (0.0, 0.0, 0.0)
    for part in (0.5, 0.42, 0.58, 0.34, 0.66):
        lat = min(lats) + (max(lats) - min(lats)) * part + 0.5
        cross = sorted(_crossings(ring, lat))
        for a, b in zip(cross[::2], cross[1::2]):
            if (b - a) * (1 - abs(part - 0.5)) > best[0]:
                best = ((b - a) * (1 - abs(part - 0.5)), (a + b) / 2, lat)
    return best[1] / 1000, best[2] / 1000


def _crossings(ring: Sequence[int], lat: float) -> list[float]:
    n, out = len(ring), []
    for i in range(0, n, 2):
        x0, y0, x1, y1 = ring[i], ring[i + 1], ring[(i + 2) % n], ring[(i + 3) % n]
        if (y0 > lat) != (y1 > lat):
            out.append(x0 + (lat - y0) * (x1 - x0) / (y1 - y0))
    return out


@cache
def _box(level: str, id: str) -> tuple[int, int, int, int]:
    rings = next(p.rings for p in areas(level) if p.id == id)
    lons, lats = [v for r in rings for v in r[::2]], [v for r in rings for v in r[1::2]]
    return min(lons), min(lats), max(lons), max(lats)


def _near(place: Place, lon: float, lat: float, room: int = 0) -> bool:
    west, south, east, north = _box(place.level, place.id)
    return west - room <= lon * 1000 <= east + room and south - room <= lat * 1000 <= north + room


def holds(place: Place, lon: float, lat: float) -> bool:
    if not _near(place, lon, lat):
        return False
    x, y = lon * 1000, lat * 1000 + 0.01
    return sum(1 for ring in place.rings for at in _crossings(ring, y) if at > x) % 2 == 1


@cache
def areas(level: str) -> tuple[Place, ...]:
    """Every area of a level. The counties Norway had before 2020 come last."""
    if level == "country":
        rows = [(r, r["id"]) for r in json.loads(_read("countries.json.gz"))]
    elif level == "municipality":
        rows = [(r, "NO") for r in json.loads(_read("municipalities.json.gz"))]
    else:
        now, world = json.loads(_read("counties.json.gz")), json.loads(_read("regions.json.gz"))
        rows = [(r, r["in"]) for r in [*now, *sorted(world, key=lambda w: bool(w.get("old")))]]
    return tuple(Place(level, r["id"], r["name"], country, *_middle(r["rings"]), rings=tuple(r["rings"]))
                 for r, country in rows if r["rings"])


@cache
def _area_names(level: str) -> dict[str, list[int]]:
    said: dict[str, list[str]] = {}
    for name in {"country": ("countries",), "municipality": ("municipalities",)}.get(level, ("counties", "regions")):
        for r in json.loads(_read(f"{name}.json.gz")):
            said.setdefault(f"{r['id']}|{r['name']}", []).extend([r["name"], r["id"], r.get("nb") or "", *r["alt"]])
    out: dict[str, list[int]] = {}
    for i, p in enumerate(areas(level)):
        for key in {plain(n) for n in said[f"{p.id}|{p.name}"] if n}:
            out.setdefault(key, []).append(i)
    return out


@cache
def norwegian_names() -> dict[str, str]:
    """What a country is called in Norwegian, by its code, and a group of countries, by its name."""
    countries = {r["id"]: r["nb"] for r in json.loads(_read("countries.json.gz")) if r.get("nb")}
    return {**countries, **{g.name: g.nb for g in _groups().values()}}


@cache
def _groups() -> dict[str, Group]:
    return {g.id: g for g in (*CONTINENTS, *GROUPS)}


@cache
def _group_names() -> dict[str, str]:
    # A group is not to take a name from a continent, which come last.
    return {plain(name): g.id for g in reversed(_groups().values()) for name in (g.name, g.nb, *g.also)}


@cache
def _pieces() -> tuple[tuple[str, str, Sequence[int]], ...]:
    """Every outline of a country, with its code and its continent."""
    named = {g.name: g.id for g in CONTINENTS}
    return tuple((code, CONTINENT_OF.get(code) or named.get(r["part"], ""), ring)
                 for r in json.loads(_read("countries.json.gz")) for code, ring in pieces_of(r["id"], r["rings"]))


@cache
def group(id: str) -> Place:
    """A continent or another group of countries, drawn as one area."""
    of = _groups()[id]
    parts = of.of or {id}
    rings = joined(ring for code, continent, ring in _pieces() if code in parts or continent in parts)
    return Place("continent", id, of.name, "", *(of.at or _middle(rings)), rings=rings)


def frame(place: Place) -> tuple[float, float, float, float] | None:
    """West, south, east and north of what a map of a group shows, where that is less than all of it."""
    return _groups()[place.id].seen if place.level == "continent" else None


def _continent_around(place: Place) -> Place | None:
    code = place.country or (home.country if (home := around(place, "country")) else "")
    here = CONTINENT_OF.get(code) or next((part for c, part, _ in _pieces() if c == code), "")
    return group(here) if here else None


@cache
def _towns() -> tuple[list[str], dict[str, list[int]]]:
    """Towns as lines of text, the largest first, and where each name is among them."""
    lines, at = _read("places.tsv.gz").split("\n"), {}
    for i, line in enumerate(lines):
        name, other, _ = line.split("\t", 2)
        for key in {plain(n) for n in (name, *other.split("|")) if n}:
            at.setdefault(key, []).append(i)
    return lines, at


@cache
def _postcodes() -> dict[str, tuple[str, float, float]]:
    rows = (line.split("\t") for line in _read("postcodes.tsv.gz").split("\n"))
    return {code: (name, float(lat), float(lon)) for code, name, lat, lon in rows}


def _town(i: int) -> Place:
    name, _, country, lat, lon, people = _towns()[0][i].split("\t")
    return Place("town", f"t{i}", name, country, float(lon), float(lat), int(people))


def _known(level: str, key: str, raw: str) -> list[Place]:
    """The places of a level that have this name, the likeliest first."""
    if level == "postcode":
        code = re.match(r"(?:n(?:o)?\s*)?(\d{3,4})\b", key)
        found = _postcodes().get(code[1].zfill(4)) if code else None
        if not code or not found:
            return []
        name, lat, lon = found
        return [Place("postcode", code[1].zfill(4), name, "NO", lon, lat)]
    if level == "town":
        found = [_town(i) for i in _towns()[1].get(key, [])[:60]]
        # "Bø" is not "Bo", where both are there.
        same = [p for p in found if p.name.casefold() == raw.casefold()]
        return [*same, *(p for p in found if p not in same)] if any(p.people for p in same) else found
    # A code is written in capitals: "no" and "in" are words.
    if len(key) < 4 and not raw.isupper() and not raw.isdigit() and level != "municipality":
        return []
    if level == "continent":
        return [group(_group_names()[key])] if key in _group_names() else []
    return [areas(level)[i] for i in _area_names(level).get(key, [])]


@dataclass(frozen=True)
class _Name:
    raw: str
    key: str
    within: str | None


def _name(value: object, within: object = None) -> _Name:
    raw = str(value).strip() if value is not None else ""
    if raw.endswith(".0") and raw[:-2].isdigit():
        raw = raw[:-2]
    inner = re.fullmatch(r"(.+?)(?:,\s*([^,]+)|\s*\(([^)]+)\))", raw)
    if inner and _country(inner[2] or inner[3]):
        raw, within = inner[1].strip(), inner[2] or inner[3]
    return _Name(raw, plain(raw), _country(within))


def _country(value: object) -> str | None:
    if value in (None, ""):
        return None
    said = str(value).strip()
    found = _known("country", plain(value), said.upper() if len(said) < 4 else said)
    return found[0].country if found else None


def _candidates(name: _Name, level: str, home: str | None) -> list[Place]:
    found = _known(level, name.key, name.raw)
    if not found and (short := _EXTRA.sub("", name.key)) != name.key:
        found = _known(level, short, _EXTRA.sub("", name.raw.casefold()))
    if name.within:
        return [p for p in found if p.country == name.within]
    return [p for p in found if p.country == home] or found if home else found


def level_of(column: str | None) -> str | None:
    """The level a column says it holds, by its name: "kommune", "Customer country"."""
    said = str(column or "").casefold()
    return next((level for level, words in _COLUMN.items() if re.search(words, said)), None)


def _as_code(name: object) -> object:
    """Two or three letters in a column of countries are a code, however they are written."""
    return name.upper() if isinstance(name, str) and len(name.strip()) < 4 else name


def _asked(names: Sequence[object], within: Sequence[object] | None, codes: bool) -> list[_Name]:
    return [_name(_as_code(n) if codes else n, w) for n, w in zip(names, within or [None] * len(names))]


def locate(names: Sequence[object], *, within: Sequence[object] | None = None, column: str | None = None,
           level: str | None = None, country: str | None = None) -> tuple[list[Place | None], str]:
    """The place each of ``names`` means, None for those nobody knows, and the level most of them are of.

    ``within`` is the country of each, where the data has it, and ``country`` one for all of them. ``column`` is what
    the names stand in, which says more than they do: "0301" is Oslo as a municipality and a street as a postcode.
    """
    home = _country(country)
    asked = _asked(names, within, (level or level_of(column)) in ("continent", "country", "region"))
    tried = (level,) if level in LEVELS else LEVELS
    of = {lv: [_candidates(n, lv, home) if n.key else [] for n in asked] for lv in tried}
    best = _level(of, level_of(column), sum(1 for n in asked if n.key))
    found = [c[0] if c else None for c in of[best]]
    if best in ("town", "region") and not home:
        found = [_at_home(c, _most_common(found)) for c in of[best]]
    near = _most_common(found)
    pairs = enumerate(zip(found, asked))
    return [p if p or n.key.isdigit() else _of_any_level(of, i, near) for i, (p, n) in pairs], best


def _of_any_level(of: dict[str, list[list[Place]]], at: int, near: str | None) -> Place | None:
    return next((_at_home(of[lv][at], near) for lv in _FIRST if lv in of and of[lv][at]), None)


def _level(of: dict[str, list[list[Place]]], hint: str | None, wanted: int) -> str:
    """What the names are, where ``of`` has the places each may be by level and ``hint`` is what their column says."""
    counts = {lv: sum(map(bool, found)) for lv, found in of.items()}
    # Sales are kept by region, and the regions are often parts of the world.
    wide = hint == "region" and counts.get("continent", 0) > counts.get("region", 0)
    if hint in counts and counts[hint] * 2 >= max(wanted, 1) and not wide:
        return hint
    # A number is a postcode or a municipality only where its column says so, or it would be on every map.
    best = max((lv for lv in _FIRST if lv in counts), key=lambda lv: counts[lv])
    # A district of the same name does not make a list of large cities a list of regions.
    if best == "region" and counts.get("town") == counts["region"]:
        return "town" if all(c[0].people >= _CITY for c in of["town"] if c) else best
    return best


def _most_common(found: Sequence[Place | None]) -> str | None:
    """The country that at least half of the places are in, when each is taken for the largest of its name."""
    known = [p.country for p in found if p]
    top = Counter(known).most_common(1)
    return top[0][0] if top and top[0][1] * 2 >= len(known) else None


def _at_home(candidates: list[Place], home: str | None) -> Place | None:
    return next((p for p in candidates if p.country == home), candidates[0]) if candidates else None


def around(place: Place, level: str) -> Place | None:
    """The area of ``level`` that ``place`` lies in: the county of a town."""
    if place.level in (level, "continent"):
        return place if place.level == level else None
    if level == "continent":
        return _continent_around(place)
    here = [a for a in areas(level) if place.country in ("", a.country)]
    if level == "country" and place.country:
        return here[0] if here else None
    if found := next((a for a in here if holds(a, place.lon, place.lat)), None):
        return found
    # A harbour can lie just outside a coastline that has been made simpler.
    near = [(_far(a, place), i) for i, a in enumerate(here) if _near(a, place.lon, place.lat, 200)]
    far, i = min(near, default=(1.0, 0))
    return here[i] if far < 0.15 else None


def _far(area: Place, place: Place) -> float:
    """Degrees of latitude to the nearest corner of ``area``."""
    corners = ((x / 1000, y / 1000) for r in area.rings for x, y in zip(r[::2], r[1::2]))
    return min(max(abs(lon - place.lon) / 2, abs(lat - place.lat)) for lon, lat in corners)


def known_places(names: Sequence[object], column: str | None = None) -> tuple[list[Place], str]:
    """The places among ``names`` and the level they are of. A village counts only where the column says it holds
    places: "Ola" and "Kari" are villages too."""
    found, level = locate(names, column=column)
    said = level_of(column)
    return [p for p in found if p and (said or p.level != "town" or p.people >= 5000)], level


def looks_like_places(names: Sequence[object], column: str | None = None) -> bool:
    """Whether a column holds places, so that a map of it is worth offering."""
    named = list(dict.fromkeys(str(n).strip() for n in names if n not in (None, "")))[:60]
    if not named:
        return False
    known, level = known_places(named, column)
    if level_of(column):
        return len(known) * 2 >= len(named)
    # Without a word from the column it takes more: "Nice", "Mobile" and "Orange" are towns.
    if level == "postcode" or len(named) < 2 or all(n.isdigit() for n in named):
        return False
    return len(known) * 5 >= len(named) * 4
