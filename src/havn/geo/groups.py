"""The continents, and other groups of countries that numbers are kept by: the Nordics, the EU, EMEA.

A country is in one continent and can be in several groups. A group is drawn as one area, without the borders between
its countries.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass

Ring = Sequence[int]
Corner = tuple[int, int]


@dataclass(frozen=True)
class Group:
    """``of`` are the codes of its countries; a continent has them in the data. ``seen`` is west, south, east and north
    of what a map of it shows, and ``at`` where its name stands, where its outlines would say something else."""

    id: str
    name: str
    nb: str
    also: tuple[str, ...] = ()
    of: frozenset[str] = frozenset()
    seen: tuple[float, float, float, float] | None = None
    at: tuple[float, float] | None = None


#: What the data calls islands in the open ocean, and where havn differs from it.
CONTINENT_OF = {
    "CY": "europe",
    "SC": "africa",
    "MU": "africa",
    "SH": "africa",
    "MV": "asia",
    "IO": "asia",
    "GS": "south_america",
    "TF": "antarctica",
    "HM": "antarctica",
    "GF": "south_america",
    "GP": "north_america",
    "MQ": "north_america",
    "BQ": "north_america",
    "RE": "africa",
    "YT": "africa",
    "SJ": "europe",
}

_EU = "AT BE BG HR CY CZ DK EE FI FR DE GR HU IE IT LV LT LU MT NL PL PT RO SK SI ES SE AX"
_NORDIC = "NO SE DK FI IS FO AX"
_BALTIC = "EE LV LT"
_ISLES = "GB IE IM JE GG"
_GULF = "AE BH KW OM QA SA"
_MIDDLE_EAST = f"{_GULF} IQ IR IL JO LB PS SY TR YE EG"
_NORTH_AFRICA = "DZ EG LY MA SD TN EH"
_WEST_AFRICA = "BJ BF CV CI GM GH GN GW LR ML MR NE NG SN SL TG SH"
_EAST_AFRICA = "BI KM DJ ER ET KE MG MW MU MZ RW SC SO SOL SS TZ UG ZM ZW RE YT"
_MIDDLE_AFRICA = "AO CM CF TD CG CD GQ GA ST"
_SOUTHERN_AFRICA = "BW SZ LS NA ZA"
_SOUTH_ASIA = "AF BD BT IN MV NP PK LK KAS"
_EAST_ASIA = "CN HK JP KP KR MO MN TW"
_SOUTHEAST_ASIA = "BN KH ID LA MY MM PH SG TH TL VN"
_CENTRAL_AMERICA = "BZ CR SV GT HN NI PA"
_CARIBBEAN = "AG AI AW BB BL BQ BS CU CW DM DO GD GP HT JM KN KY LC MF MQ MS PR SX TC TT VC VG VI"

CONTINENTS = (
    Group("europe", "Europe", "Europa", seen=(-11.0, 35.5, 32.0, 70.5), at=(17.0, 50.0)),
    Group("asia", "Asia", "Asia", ("Asien",), seen=(35.0, -10.0, 132.0, 54.0), at=(95.0, 38.0)),
    Group("africa", "Africa", "Afrika", at=(20.0, 8.0)),
    Group(
        "north_america",
        "North America",
        "Nord-Amerika",
        ("Nordamerika",),
        seen=(-150.0, 8.0, -55.0, 72.0),
        at=(-100.0, 45.0),
    ),
    Group("south_america", "South America", "Sør-Amerika", ("Søramerika", "Sydamerika"), at=(-58.0, -12.0)),
    Group(
        "oceania",
        "Oceania",
        "Oseania",
        ("Oceanien", "Australia", "Australia and Oceania", "Australia/Oceania"),
        seen=(112.0, -47.0, 179.0, 0.0),
        at=(134.0, -25.0),
    ),
    Group("antarctica", "Antarctica", "Antarktis", ("Antarktika",)),
)


def _group(id: str, name: str, nb: str, of: str, also: tuple[str, ...] = (), **how: tuple) -> Group:
    return Group(id, name, nb, also, frozenset(of.split()), **how)


#: The parts of Europe and Africa are those of the United Nations. The id of a continent in ``of`` is
#: all of it.
GROUPS = (
    _group(
        "nordics",
        "Nordics",
        "Norden",
        _NORDIC,
        ("The Nordics", "Nordic", "Nordic countries", "Nordiske land"),
        seen=(4.5, 54.6, 31.0, 71.0),
        at=(15.5, 63.0),
    ),
    _group(
        "scandinavia",
        "Scandinavia",
        "Skandinavia",
        "NO SE DK",
        ("Skandinavien",),
        seen=(4.5, 54.6, 24.5, 71.0),
        at=(14.0, 62.0),
    ),
    _group(
        "baltics",
        "Baltics",
        "Baltikum",
        _BALTIC,
        ("The Baltics", "Baltic", "Baltic states", "Baltic countries", "Baltiske land"),
    ),
    _group("benelux", "Benelux", "Benelux", "BE NL LU"),
    _group("dach", "DACH", "DACH", "DE AT CH", ("D-A-CH",)),
    _group(
        "british_isles",
        "UK and Ireland",
        "Storbritannia og Irland",
        _ISLES,
        ("UK & Ireland", "British Isles", "UKI", "De britiske øyer"),
    ),
    _group("iberia", "Iberia", "Iberia", "ES PT", ("Spain and Portugal", "Spania og Portugal")),
    _group("balkans", "Balkans", "Balkan", "AL BA BG HR XK ME MK RS GR", ("The Balkans",)),
    _group(
        "eu",
        "EU",
        "EU",
        _EU,
        ("European Union", "The EU", "Den europeiske union", "EU countries", "EU-land"),
        seen=(-10.0, 34.5, 34.6, 70.2),
        at=(14.0, 49.5),
    ),
    _group(
        "eea",
        "EEA",
        "EØS",
        f"{_EU} NO IS LI",
        ("European Economic Area", "EU/EEA", "EU/EØS", "EØS-land", "EEA countries"),
        seen=(-24.5, 34.5, 34.6, 71.2),
        at=(14.0, 49.5),
    ),
    _group(
        "northern_europe",
        "Northern Europe",
        "Nord-Europa",
        f"{_NORDIC} {_BALTIC} {_ISLES}",
        ("North Europe", "Nordeuropa"),
        seen=(-24.5, 49.8, 31.0, 71.2),
        at=(15.5, 63.0),
    ),
    _group(
        "western_europe",
        "Western Europe",
        "Vest-Europa",
        "AT BE FR DE LI LU MC NL CH",
        ("West Europe", "Vesteuropa", "Västeuropa"),
    ),
    _group(
        "southern_europe",
        "Southern Europe",
        "Sør-Europa",
        "AL AD BA HR GI GR VA IT MT ME MK PT SM RS SI ES XK",
        ("South Europe", "Søreuropa", "Sydeuropa"),
        seen=(-10.0, 35.0, 29.0, 47.5),
    ),
    _group(
        "eastern_europe",
        "Eastern Europe",
        "Øst-Europa",
        "BY BG CZ HU PL MD RO RU SK UA",
        ("East Europe", "Østeuropa", "Östeuropa"),
        seen=(12.0, 41.0, 60.0, 70.0),
        at=(35.0, 53.0),
    ),
    _group(
        "central_europe",
        "Central Europe",
        "Sentral-Europa",
        "DE AT CH LI PL CZ SK HU SI",
        ("Mellom-Europa", "Mellomeuropa", "Centraleuropa"),
    ),
    _group(
        "middle_east",
        "Middle East",
        "Midtøsten",
        _MIDDLE_EAST,
        ("The Middle East", "Mellemøsten", "Mellanöstern"),
        at=(45.0, 25.0),
    ),
    _group("gulf", "Gulf states", "Gulf-statene", _GULF, ("GCC", "Gulfstatene", "The Gulf"), at=(46.0, 23.5)),
    _group("north_africa", "North Africa", "Nord-Afrika", _NORTH_AFRICA, ("Northern Africa", "Nordafrika")),
    _group(
        "sub_saharan_africa",
        "Sub-Saharan Africa",
        "Afrika sør for Sahara",
        f"{_WEST_AFRICA} {_EAST_AFRICA} {_MIDDLE_AFRICA} {_SOUTHERN_AFRICA}",
        ("Subsaharan Africa", "SSA"),
        at=(22.0, 0.0),
    ),
    _group("west_africa", "West Africa", "Vest-Afrika", _WEST_AFRICA, ("Western Africa", "Vestafrika")),
    _group("east_africa", "East Africa", "Øst-Afrika", _EAST_AFRICA, ("Eastern Africa", "Østafrika")),
    _group("central_africa", "Central Africa", "Sentral-Afrika", _MIDDLE_AFRICA, ("Middle Africa", "Centralafrika")),
    _group("southern_africa", "Southern Africa", "Det sørlige Afrika", _SOUTHERN_AFRICA, ("Sørlige Afrika",)),
    _group(
        "mena",
        "MENA",
        "MENA",
        f"{_MIDDLE_EAST} {_NORTH_AFRICA}",
        ("Middle East and North Africa", "Midtøsten og Nord-Afrika"),
        at=(20.0, 26.0),
    ),
    _group(
        "emea",
        "EMEA",
        "EMEA",
        f"europe africa {_MIDDLE_EAST}",
        ("Europe, Middle East and Africa", "Europe, the Middle East and Africa"),
        at=(20.0, 12.0),
    ),
    _group("central_asia", "Central Asia", "Sentral-Asia", "KZ KG TJ TM UZ", ("Centralasien",)),
    _group("south_asia", "South Asia", "Sør-Asia", _SOUTH_ASIA, ("Southern Asia", "Sydasien"), at=(78.0, 22.0)),
    _group("east_asia", "East Asia", "Øst-Asia", _EAST_ASIA, ("Eastern Asia", "Østasien"), at=(104.0, 35.0)),
    _group(
        "southeast_asia",
        "Southeast Asia",
        "Sørøst-Asia",
        _SOUTHEAST_ASIA,
        ("South-East Asia", "South East Asia", "Sydøstasien", "ASEAN"),
    ),
    _group(
        "apac",
        "APAC",
        "APAC",
        f"oceania {_SOUTH_ASIA} {_EAST_ASIA} {_SOUTHEAST_ASIA}",
        ("Asia Pacific", "Asia-Pacific", "Asia and Pacific", "Asia og Stillehavet"),
        at=(104.0, 35.0),
    ),
    _group(
        "anz",
        "Australia and New Zealand",
        "Australia og New Zealand",
        "AU NZ",
        ("ANZ", "Australasia"),
        at=(134.0, -25.0),
    ),
    _group(
        "americas",
        "The Americas",
        "Amerika",
        "north_america south_america",
        ("Americas", "America", "AMER"),
        at=(-100.0, 42.0),
    ),
    _group(
        "latin_america",
        "Latin America",
        "Latin-Amerika",
        f"south_america MX {_CENTRAL_AMERICA} {_CARIBBEAN}",
        ("LATAM", "Latinamerika", "Latin America and the Caribbean"),
        seen=(-110.0, -54.0, -35.0, 30.0),
        at=(-58.0, -12.0),
    ),
    _group(
        "central_america", "Central America", "Mellom-Amerika", _CENTRAL_AMERICA, ("Mellomamerika", "Centralamerika")
    ),
    _group(
        "caribbean", "Caribbean", "Karibia", _CARIBBEAN, ("The Caribbean", "Karibien"), seen=(-85.0, 10.0, -59.0, 27.0)
    ),
)


def pieces_of(code: str, rings: Iterable[Ring]) -> Iterator[tuple[str, Ring]]:
    """Each outline of a country with the code it goes by here: French Guiana is France, and not in Europe."""
    for ring in rings:
        lon = ring[0] / 1000
        overseas = None if code != "FR" or -10 < lon < 12 else "GF" if -55 < lon < -45 else "GP" if lon < 0 else "RE"
        yield overseas or code, ring


def _borders(rings: Iterable[Ring]) -> dict[Corner, list[Corner]]:
    """The neighbours of each corner along the borders that have an area on one side only."""
    once: set[tuple[Corner, Corner]] = set()
    for ring in rings:
        corners = list(zip(ring[::2], ring[1::2]))
        for a, b in zip(corners, [*corners[1:], corners[0]]):
            once ^= {(min(a, b), max(a, b))}
    beside: dict[Corner, list[Corner]] = {}
    for a, b in sorted(once):
        beside.setdefault(a, []).append(b)
        beside.setdefault(b, []).append(a)
    return beside


def joined(rings: Iterable[Ring]) -> tuple[Ring, ...]:
    """The outlines around areas that lie side by side, without the borders between them."""
    beside, out = _borders(rings), []
    for start in beside:
        while beside[start]:
            ring: list[int] = []
            at, to = start, None
            while to != start:
                ring += at
                to = beside[at].pop()
                beside[to].remove(at)
                at = to
            out.append(tuple(ring))
    return tuple(out)
