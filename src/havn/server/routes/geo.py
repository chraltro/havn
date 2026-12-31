"""The map behind a chart of places: outlines and where each name is on them.

What it answers is public map data, and nothing of the workspace: the page that asks already has the names. So it is
open to everybody who can see a chart, a visitor of a published dashboard too.
"""

from __future__ import annotations

import threading
from functools import lru_cache

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from havn.geo.drawing import map_of, path
from havn.geo.gazetteer import norwegian_names

router = APIRouter()

#: Names on one map, and letters of a name that are read.
MOST, LONGEST = 1000, 80
#: One map is worked out at a time, so that nobody can keep the whole computer busy with them.
_ONE = threading.Lock()


class MapAsked(BaseModel):
    names: list[str | int | float | bool | None] = Field(max_length=MOST)
    #: Latitude and longitude of each, where the data has them.
    points: list[tuple[float | None, float | None] | None] | None = Field(default=None, max_length=MOST)
    #: The country of each.
    within: list[str | None] | None = Field(default=None, max_length=MOST)
    #: What the column with the names is called.
    column: str | None = Field(default=None, max_length=200)
    #: What the names are, which country they are in, how they are drawn and which piece of the world to show.
    level: str | None = Field(default=None, max_length=40)
    country: str | None = Field(default=None, max_length=LONGEST)
    by: str | None = Field(default=None, max_length=40)
    view: str | None = Field(default=None, max_length=LONGEST)


@lru_cache(maxsize=128)
def _drawn(names: tuple, points: tuple | None, within: tuple | None, how: tuple) -> dict | None:
    column, level, country, by, view = how
    found = map_of(names, points=points, within=within, column=column, level=level, country=country, by=by, view=view)
    if found is None:
        return None
    norwegian = norwegian_names() if found.level in ("continent", "country") else {}
    # Several rows can be in one area, and its outline is sent once.
    areas = {m.area: [[round(v) for v in ring] for ring in m.rings] for m in found.marks if m.area}
    return {"width": round(found.width), "height": round(found.height),
            "land": path(found.land), "lines": path(found.lines),
            "marks": [{"at": m.at, "name": m.name, "nb": norwegian.get(m.country or m.name, m.name), "x": round(m.x, 1),
                       "y": round(m.y, 1), "area": m.area} for m in found.marks],
            "areas": areas, "unknown": found.unknown, "level": found.level, "credit": found.credit}


@router.post("/api/geo/map")
def draw_map(body: MapAsked) -> dict:
    """Where ``names`` are, with the coastline and borders around them. ``map`` is null when none of them is a place."""
    count = len(body.names)
    if any(beside is not None and len(beside) != count for beside in (body.points, body.within)):
        raise HTTPException(400, "Every name needs a point and a country, or none of them has one")
    names = tuple(str(n)[:LONGEST] if n is not None else None for n in body.names)
    points = tuple(body.points) if body.points else None
    within = tuple(w[:LONGEST] if w else None for w in body.within) if body.within else None
    if not _ONE.acquire(timeout=10):
        raise HTTPException(503, "Many maps are being drawn. Try again in a moment")
    try:
        return {"map": _drawn(names, points, within, (body.column, body.level, body.country, body.by, body.view))}
    finally:
        _ONE.release()
