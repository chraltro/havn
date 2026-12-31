"""Makes the files in ``src/havn/geo/data`` from public map data.

    python tools/map_data.py <folder with the downloads>

The folder holds, as downloaded:

- ``land10.json``, ``a10.json``, ``minor10.json``: Natural Earth 1:10m, admin 0 countries, admin 1 states and provinces
  and minor islands, as GeoJSON
  (public domain, https://github.com/nvkelso/natural-earth-vector)
- ``kommuner.zip``: Kartverket, "Administrative enheter kommuner", GeoJSON in EUREF89 UTM 33 (CC BY 4.0,
  https://kartkatalog.geonorge.no)
- ``cities5000.zip``, ``NOdump.zip`` (``dump/NO.zip``) and ``NOzip.zip`` (``zip/NO.zip``): GeoNames (CC BY 4.0,
  https://download.geonames.org)

Shapes are cut and made simpler with mapshaper (``npx mapshaper``), or the program named in ``MAPSHAPER``.
"""

from __future__ import annotations

import gzip
import json
import math
import os
import subprocess
import sys
import zipfile
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "src" / "havn" / "geo" / "data"
#: The counties of today, by the first two digits of the number of a municipality.
COUNTIES = {"03": "Oslo", "11": "Rogaland", "15": "Møre og Romsdal", "18": "Nordland", "31": "Østfold", "32": "Akershus",
            "33": "Buskerud", "34": "Innlandet", "39": "Vestfold", "40": "Telemark", "42": "Agder", "46": "Vestland",
            "50": "Trøndelag", "55": "Troms", "56": "Finnmark"}
SAMI = {"18": ["Nordlánnda"], "50": ["Trööndelage"], "55": ["Romsa"], "56": ["Finnmárku", "Finmarkku"]}
#: Languages the names of countries are known in: the two of havn, its neighbours and the large ones.
TONGUES = ("EN", "DE", "ES", "FR", "IT", "NL", "PL", "PT", "SV")
#: What Natural Earth has no column for: countries in Norwegian and Danish that are not spelt as in English or Swedish.
NORWEGIAN = {
    "DE": "Tyskland", "FR": "Frankrike|Frankrig", "ES": "Spania|Spanien", "IT": "Italia|Italien", "GB": "Storbritannia|Storbritannien|England|UK|Great Britain",
    "US": "USA|De forente stater|Amerika|U.S.|United States", "NL": "Nederland|Nederlandene|Holland|Netherlands", "BE": "Belgia|Belgien", "CH": "Sveits|Schweiz",
    "AT": "Østerrike|Østrig", "GR": "Hellas|Grækenland", "TR": "Tyrkia|Tyrkiet|Turkey", "RU": "Russland|Rusland|Russia", "CN": "Kina|China", "JP": "Japan",
    "IE": "Irland", "IS": "Island", "FI": "Finland", "SE": "Sverige", "DK": "Danmark", "NO": "Norge|Noreg", "PL": "Polen", "CZ": "Tsjekkia|Tjekkiet|Czech Republic",
    "SK": "Slovakia|Slovakiet", "HU": "Ungarn", "HR": "Kroatia|Kroatien", "RS": "Serbia|Serbien", "RO": "Romania|Rumænien", "BG": "Bulgaria|Bulgarien",
    "EE": "Estland", "LV": "Latvia|Letland", "LT": "Litauen", "BY": "Belarus|Hviterussland", "UA": "Ukraina|Ukraine", "BR": "Brasil|Brasilien", "ZA": "Sør-Afrika|Sydafrika",
    "EG": "Egypt|Egypten", "MA": "Marokko", "KR": "Sør-Korea|Sydkorea|South Korea|Korea", "KP": "Nord-Korea|Nordkorea|North Korea", "NZ": "New Zealand",
    "CY": "Kypros|Cypern", "LU": "Luxembourg|Luxemburg", "SI": "Slovenia|Slovenien", "BA": "Bosnia-Hercegovina|Bosnien-Hercegovina|Bosnia", "MK": "Nord-Makedonia|Nordmakedonien|Macedonia",
    "AL": "Albania|Albanien", "ME": "Montenegro", "GL": "Grønland", "FO": "Færøyene|Færøerne", "PH": "Filippinene|Filippinerne", "AE": "De forente arabiske emirater|Emiratene|UAE",
    "SA": "Saudi-Arabia|Saudi-Arabien", "IQ": "Irak", "SY": "Syria|Syrien", "LB": "Libanon", "DZ": "Algerie|Algeriet", "ET": "Etiopia|Etiopien", "CI": "Elfenbenskysten|Ivory Coast",
    "KZ": "Kasakhstan", "GE": "Georgia|Georgien", "AM": "Armenia|Armenien", "AZ": "Aserbajdsjan", "MD": "Moldova", "MX": "Mexico", "CU": "Cuba", "AU": "Australia|Australien",
    "IN": "India|Indien", "ID": "Indonesia|Indonesien", "TH": "Thailand", "VN": "Vietnam", "CD": "DR Kongo|Kongo-Kinshasa", "CG": "Kongo|Kongo-Brazzaville", "TD": "Tsjad", "LY": "Libya|Libyen",
    "TN": "Tunisia|Tunesien", "KE": "Kenya", "NG": "Nigeria", "VA": "Vatikanstaten", "MV": "Maldivene", "CV": "Kapp Verde", "DO": "Den dominikanske republikk", "JO": "Jordan", "SG": "Singapore",
}


#: Names that are too long to stand on a map.
SHORT = {"US": "USA", "CN": "China", "CD": "DR Congo"}


def shaped(source: Path, target: Path, *steps: str) -> list[dict]:
    program = os.environ.get("MAPSHAPER", "npx mapshaper").split()
    subprocess.run([*program, str(source), *steps, "-o", str(target), "format=geojson", "precision=0.0005"], check=True)
    return json.loads(target.read_text())["features"]


def rings(geometry: dict | None) -> list[list[list[float]]]:
    """The outlines of a shape, holes too: they are filled by the even-odd rule. A number is thousandths of a degree."""
    if not geometry:
        return []
    many = geometry["coordinates"] if geometry["type"] == "MultiPolygon" else [geometry["coordinates"]]
    return [[round(v * 1000) for point in ring[:-1] for v in point[:2]] for polygon in many for ring in polygon if len(ring) > 3]


def write(name: str, value: object) -> None:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    with open(OUT / name, "wb") as f, gzip.GzipFile(fileobj=f, mode="wb", compresslevel=9, mtime=0, filename="") as z:
        z.write(text.encode())
    print(name, (OUT / name).stat().st_size)


def names_of(*texts: object) -> list[str]:
    return list(dict.fromkeys(str(t).strip() for t in texts if t and str(t).strip() not in ("-99", "-1")))


def countries(src: Path, work: Path) -> None:
    out = []
    for f in shaped(src / "land10.json", work / "countries.json", "-simplify", "9%", "weighted", "keep-shapes"):
        p = f["properties"]
        code = p["ISO_A2_EH"] if p["ISO_A2_EH"] != "-99" else ""
        out.append({"id": code or p["ADM0_A3"], "name": SHORT.get(code) or p["NAME_EN"] or p["NAME"], "nb": NORWEGIAN.get(code, "").split("|")[0] or None,
                    "alt": names_of(p["NAME_EN"], p["NAME"], p["NAME_LONG"], p["FORMAL_EN"], p["ADM0_A3"], p["ISO_A3_EH"], *(p.get(f"NAME_{t}") for t in TONGUES), *NORWEGIAN.get(code, "").split("|")),
                    "part": p["CONTINENT"], "rings": rings(f["geometry"])})
    write("countries.json.gz", out)


def regions(src: Path, work: Path) -> None:
    raw = json.loads((src / "a10.json").read_text())
    kept = [{"type": "Feature", "properties": {k: f["properties"].get(k) for k in ("name", "name_alt", "name_local", "name_en", "iso_3166_2", "iso_a2", "postal", "woe_name")}, "geometry": f["geometry"]}
            for f in raw["features"]]
    (work / "a1.json").write_text(json.dumps({"type": "FeatureCollection", "features": kept}))
    out = []
    for f in shaped(work / "a1.json", work / "regions.json", "-simplify", "4%", "weighted", "keep-shapes"):
        p = f["properties"]
        if not p["name"] and not p["name_en"]:
            continue
        code = str(p["iso_3166_2"] or "").strip("~")
        # The counties of Norway before 2020 are still in many books. Those of today come from the municipalities.
        out.append({"id": code, "in": p["iso_a2"], "name": p["name"] or p["name_en"], "alt": names_of(p["name_en"], p["name_local"], *str(p["name_alt"] or "").split("|"), p["woe_name"], p["postal"] if p["iso_a2"] in ("US", "CA", "AU") else None),
                    **({"old": True} if p["iso_a2"] == "NO" else {}), "rings": rings(f["geometry"])})
    write("regions.json.gz", out)


def island(geometry: dict) -> dict:
    """A round island, two kilometres across, in the middle of an area at sea."""
    ring = max((p[0] for p in (geometry["coordinates"] if geometry["type"] == "MultiPolygon" else [geometry["coordinates"]])), key=len)
    lon, lat = (sum(p[i] for p in ring) / len(ring) for i in (0, 1))
    turns = [2 * math.pi * i / 16 for i in range(17)]
    return {"type": "Polygon", "coordinates": [[[lon + 0.009 * math.sin(t) / math.cos(math.radians(lat)), lat + 0.009 * math.cos(t)] for t in turns]]}


def municipalities(src: Path, work: Path) -> None:
    """The municipalities and counties of Norway, cut at the coast. One on islands the coastline does not have is a round
    island where it lies: its own border is out in the sea."""
    with zipfile.ZipFile(src / "kommuner.zip") as z:
        raw = json.loads(z.read(z.namelist()[0]))
    kept = []
    for f in raw["features"]:
        if "olygon" in f["geometry"]["type"]:
            p = f["properties"]
            said = [n["navn"] if isinstance(n, dict) else n for n in p.get("administrativenhetnavn") or []]
            kept.append({"type": "Feature", "properties": {"no": p["kommunenummer"], "county": p["kommunenummer"][:2], "name": p["kommunenavn"], "alt": "|".join(said)}, "geometry": f["geometry"]})
    (work / "kom.json").write_text(json.dumps({"type": "FeatureCollection", "features": kept}))
    norway = [f for f in json.loads((src / "land10.json").read_text())["features"] if f["properties"]["ADM0_A3"] == "NOR"]
    norway += [f for f in json.loads((src / "minor10.json").read_text())["features"] if (r := rings(f["geometry"])) and 4000 < r[0][0] < 32000 and r[0][1] > 57000]
    (work / "nor.json").write_text(json.dumps({"type": "FeatureCollection", "features": norway}))
    whole = {f["properties"]["no"]: f for f in shaped(work / "kom.json", work / "kom_whole.json", "-proj", "wgs84", "from=EPSG:25833")}
    cut = {f["properties"]["no"]: f for f in shaped(work / "kom_whole.json", work / "kom_cut.json", "-clip", str(work / "nor.json")) if f["geometry"]}
    (work / "kom_all.json").write_text(json.dumps({"type": "FeatureCollection", "features": [cut.get(no) or {**f, "geometry": island(f["geometry"])} for no, f in whole.items()]}))
    simple = ("-simplify", "12%", "weighted", "keep-shapes")
    out = [{"id": f["properties"]["no"], "name": f["properties"]["name"], "alt": names_of(*f["properties"]["alt"].split("|")), "rings": rings(f["geometry"])}
           for f in shaped(work / "kom_all.json", work / "kom_simple.json", *simple)]
    write("municipalities.json.gz", sorted(out, key=lambda m: m["id"]))
    out = [{"id": f["properties"]["county"], "in": "NO", "name": COUNTIES[f["properties"]["county"]], "alt": SAMI.get(f["properties"]["county"], []), "rings": rings(f["geometry"])}
           for f in shaped(work / "kom_all.json", work / "counties.json", "-dissolve", "county", *simple)]
    write("counties.json.gz", sorted(out, key=lambda m: m["id"]))


def latin(text: str) -> bool:
    return all(ord(c) < 0x250 or c in "\u2019\u02bb" for c in text)


def places(src: Path) -> None:
    """Towns with 5,000 people or more anywhere, and every named place in Norway: name, other names, country, place, people."""
    rows, seen = [], set()
    with zipfile.ZipFile(src / "NOdump.zip") as z:
        norway = [line.split("\t") for line in z.read("NO.txt").decode().splitlines()]
    with zipfile.ZipFile(src / "cities5000.zip") as z:
        world = [line.split("\t") for line in z.read("cities5000.txt").decode().splitlines()]
    for r in [*world, *(r for r in norway if r[6] == "P")]:
        if r[0] in seen or (r[7] in ("PPLH", "PPLQ", "PPLW")):
            continue
        seen.add(r[0])
        people = int(r[14] or 0)
        other = [r[2], *(a for a in r[3].split(",") if latin(a) and len(a) > 3)] if people >= 100_000 or (r[8] in ("NO", "SE", "DK") and people >= 5000) else [r[2]]
        alt = [a for a in names_of(*other) if a.lower() != r[1].lower()]
        rows.append((r[1], "|".join(alt), r[8], round(float(r[4]), 3), round(float(r[5]), 3), people))
    rows.sort(key=lambda r: (-r[5], r[0], r[2]))
    write("places.tsv.gz", "\n".join("\t".join(map(str, r)) for r in rows))


def postcodes(src: Path) -> None:
    with zipfile.ZipFile(src / "NOzip.zip") as z:
        rows = [line.split("\t") for line in z.read("NO.txt").decode().splitlines()]
    write("postcodes.tsv.gz", "\n".join(f"{r[1]}\t{r[2]}\t{float(r[9]):.3f}\t{float(r[10]):.3f}" for r in sorted(rows, key=lambda r: r[1]) if r[9] and r[10]))


if __name__ == "__main__":
    here = Path(sys.argv[1]).resolve()
    (made := here / "made").mkdir(exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)
    countries(here, made)
    regions(here, made)
    municipalities(here, made)
    places(here)
    postcodes(here)
