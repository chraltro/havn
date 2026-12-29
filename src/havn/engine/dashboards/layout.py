"""Where the widgets of a dashboard stand: the pages, and one grid of 24 columns for both views.

A dashboard somebody has arranged has a place for each widget, ``{x, y, w, h}``
counted from 1, and both views draw it there. One that nobody has arranged
only has an order: the screen puts the widgets beside each other as they fit,
in the same way in both views (``frontend/src/dashboardFlow.ts``). The first
widget that is moved or resized arranges it: the others keep the place they
had on the screen.

Nothing here writes. A place is only ever changed for the widget it is about
and for those that lie in its way, which move down.
"""

from __future__ import annotations

from typing import Any

from havn.engine.dashboards.forms import GRID_COLUMNS, WIDTH

#: In a dashboard's settings: whether somebody has arranged it. Left out on the ones made before it was written.
ARRANGED = "arranged"
#: The page of a dashboard that has not been given any.
MAIN = {"id": "main", "name": "Main"}
#: The least a widget is, and what a width or a height is called in the simple view.
MIN_W, MIN_H = 3, 1
WIDTHS = {"quarter": 6, "small": WIDTH["small"], "half": 12, "wide": WIDTH["wide"], "full": GRID_COLUMNS}
HEIGHTS = {"low": 4, "": 6, "high": 9}


def number(position: Any, key: str, default: int) -> int:
    try:
        return max(1, int((position or {}).get(key) or default))
    except (AttributeError, TypeError, ValueError):
        return default


def box(position: Any) -> dict:
    """``position`` inside the grid."""
    w = min(GRID_COLUMNS, number(position, "w", WIDTH["small"]))
    return {"x": min(number(position, "x", 1), GRID_COLUMNS - w + 1), "y": number(position, "y", 1), "w": w, "h": number(position, "h", 5)}


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------


def pages_of(d: dict) -> list[dict]:
    """The pages of ``d``, at least one."""
    pages = (d.get("settings") or {}).get("pages")
    found = [{"id": str(p["id"]), "name": str(p.get("name") or "")} for p in (pages if isinstance(pages, list) else [])
             if isinstance(p, dict) and p.get("id")]
    return found or [dict(MAIN)]


def page_of(widget: dict, pages: list[dict]) -> str | None:
    """The page ``widget`` stands on: the first when it names none, and None when the one it names is gone."""
    named = str((widget.get("config") or {}).get("page_id") or "") or pages[0]["id"]
    return named if any(p["id"] == named for p in pages) else None


def on_pages(d: dict) -> list[dict]:
    """The widgets somebody can see. One whose page is gone is shown to nobody."""
    pages = pages_of(d)
    return [w for w in d["widgets"] if page_of(w, pages) is not None]


def on_no_page(d: dict) -> list[dict]:
    pages = pages_of(d)
    return [w for w in d["widgets"] if page_of(w, pages) is None]


def in_reading_order(d: dict) -> list[dict]:
    """The widgets as a person reads them: page by page, rows from the top, each from the left."""
    pages = pages_of(d)
    at = {p["id"]: i for i, p in enumerate(pages)}
    return sorted(d["widgets"], key=lambda w: (at.get(page_of(w, pages) or "", len(at)), number(w["position"], "y", 1),
                                               number(w["position"], "x", 1), w.get("sort_order") or 0))


# ---------------------------------------------------------------------------
# Places
# ---------------------------------------------------------------------------


def one_after_another(widgets: list[dict], pages: list[dict]) -> dict[str, dict]:
    """Positions that put ``widgets`` in rows in the order given, each with the size it has: ``{id: position}``."""
    out: dict[str, dict] = {}
    at: dict[str | None, tuple[int, int, int]] = {}
    for w in widgets:
        width, height = box(w["position"])["w"], number(w["position"], "h", 5)
        page = page_of(w, pages)
        x, y, tallest = at.get(page, (1, 1, 0))
        if x + width - 1 > GRID_COLUMNS:
            x, y, tallest = 1, y + tallest, 0
        out[w["id"]] = {"x": x, "y": y, "w": width, "h": height}
        at[page] = (x + width, y, max(tallest, height))
    return out


def as_shown(widgets: list[dict], pages: list[dict]) -> dict[str, dict]:
    """The places a laptop gives the widgets of a dashboard nobody has arranged: ``sixths`` in dashboardFlow.ts.

    Two wide ones that follow each other share a row, and the last in a row takes what the others leave.
    """
    out: dict[str, dict] = {}
    for page in pages:
        here = [w for w in widgets if page_of(w, pages) == page["id"]]
        want = [6 if (s := _size(w)) == "full" else 4 if s == "wide" else 2 for w in here]
        spans: list[int] = []
        left = 6
        for n in want:
            if n > left:
                spans[-1] += left
                left = 6
            spans.append(n)
            left = left - n or 6
        if spans and left < 6:
            spans[-1] += left
        i = 0
        while i + 1 < len(spans):
            if want[i] == want[i + 1] == 4 and spans[i] == spans[i + 1] == 6:
                spans[i] = spans[i + 1] = 3
                i += 1
            i += 1
        y, row = 1, []
        for w, n in zip(here, spans):
            row.append((w, n))
            if sum(k for _, k in row) < 6:
                continue
            h, x = max(_height(v) for v, _ in row), 1
            for v, k in row:
                out[v["id"]] = {"x": x, "y": y, "w": k * 4, "h": h}
                x += k * 4
            y, row = y + h, []
    return out


def _size(widget: dict) -> str:
    from havn.engine.dashboards.forms import size_of

    size = size_of(widget.get("position"))
    # A text needs more than a third to be read.
    return "wide" if size == "small" and widget.get("widget_type") == "text" else size


def _height(widget: dict) -> int:
    """How many rows high it is; ``height`` in its config is what somebody chose before the dashboard was arranged."""
    return HEIGHTS.get((widget.get("config") or {}).get("height") or None, number(widget["position"], "h", 5))


def _meet(a: dict, b: dict) -> bool:
    return a["x"] < b["x"] + b["w"] and b["x"] < a["x"] + a["w"] and a["y"] < b["y"] + b["h"] and b["y"] < a["y"] + a["h"]


def put(places: dict[str, dict], widget_id: str, to: dict, locked: frozenset[str] | set[str] = frozenset()) -> dict[str, dict]:
    """``places`` of one page with ``widget_id`` at ``to``, so that nothing is covered. ``placed`` in gridLayout.js is the same.

    A widget in the way takes the place that was left when it fits there, and moves down otherwise. Locked widgets
    stay, and the moved one goes below them. Widgets that covered each other before are left as they were.
    """
    was, now, left = places, dict(places), places[widget_id]
    fixed = [k for k in now if k in locked and k != widget_id]
    others = [k for k in now if k != widget_id and k not in fixed]

    def below(at: dict) -> dict:
        while hit := next((now[k] for k in fixed if _meet(now[k], at)), None):
            at = {**at, "y": hit["y"] + hit["h"]}
        return at

    def in_way(k: str) -> list[str]:
        return sorted((o for o in others if o != k and _meet(now[o], now[k])), key=lambda o: (now[o]["y"], now[o]["x"]))

    def free(k: str, at: dict) -> bool:
        return at["x"] + at["w"] - 1 <= GRID_COLUMNS and not any(o != k and _meet(at, p) for o, p in now.items())

    now[widget_id] = below(box(to))
    push = False
    for k in in_way(widget_id):
        spot = next((p for p in ({**now[k], "y": left["y"]}, {**now[k], "x": left["x"], "y": left["y"]}) if free(k, p)), None)
        if spot:
            now[k] = spot
        else:
            push = True
    queue = [widget_id] if push else []
    while queue:
        k = queue.pop(0)
        for o in in_way(k):
            if k != widget_id and _meet(was[o], was[k]) and was[o]["y"] == now[o]["y"]:
                continue
            now[o] = below({**now[o], "y": now[k]["y"] + now[k]["h"]})
            queue.append(o)
    return now


def moved_to(places: dict[str, dict], widget_id: str, index: int, locked: frozenset[str] | set[str] = frozenset()) -> dict[str, dict]:
    """``places`` of one page with ``widget_id`` as number ``index`` in the reading order.

    Widgets of one size change places along the row. Otherwise it takes the place of the one that stood there. Where
    that would mix up a row, it stands on a row of its own above it.
    """
    order = sorted(places, key=lambda k: (places[k]["y"], places[k]["x"]))
    at, index = order.index(widget_id), max(0, min(index, len(order) - 1))
    if at == index:
        return places
    low, high = min(at, index), max(at, index)
    slots = order[low:high + 1]
    if len({(places[k]["w"], places[k]["h"]) for k in slots}) == 1 and not locked.intersection(slots):
        rest = [k for k in slots if k != widget_id]
        turned = [widget_id, *rest] if index < at else [*rest, widget_id]
        return {**places, **{k: places[slot] for k, slot in zip(turned, slots)}}
    target, own = places[order[index]], places[widget_id]
    others = {k: p for k, p in places.items() if k != widget_id}
    want = [k for k in order if k != widget_id]
    want.insert(index, widget_id)

    def as_asked(now: dict[str, dict]) -> bool:
        got = sorted(now, key=lambda k: (now[k]["y"], now[k]["x"]))
        # Two of one size that change places leave a row as it was.
        return got == want or (now[order[index]] == own and all(now[k] == places[k] for k in others if k != order[index]))

    if index < at:
        now = put(places, widget_id, {**own, "x": target["x"], "y": target["y"]}, locked)
        if (as_asked(now) and own["w"] < GRID_COLUMNS) or locked:
            return now
        # What stood beside the one in the way would come before it, and where one as wide as the page comes in the row
        # must not trade places with it and leave a hole: the whole row goes down instead.
        top = target["y"] if index else 1
        now = {k: {**p, "y": p["y"] + own["h"]} if p["y"] >= top else p for k, p in others.items()}
        now = put({**now, widget_id: own}, widget_id, {**own, "x": 1, "y": top})
        return closed(now, {**own, "y": own["y"] + own["h"]})
    # After the one that stood there: beside it where that is free, else under its row.
    beside = {**own, "x": target["x"] + target["w"], "y": target["y"]}
    if beside["x"] + own["w"] - 1 <= GRID_COLUMNS and not any(_meet(beside, p) for p in others.values()):
        now = {**places, widget_id: beside}
    else:
        now = put(places, widget_id, {**own, "x": 1, "y": max(p["y"] + p["h"] for p in others.values() if p["y"] <= target["y"])}, locked)
    return now if locked else closed(now, own)


def resized(places: dict[str, dict], widget_id: str, w: int, h: int, locked: frozenset[str] | set[str] = frozenset()) -> dict[str, dict]:
    """``places`` of one page with one widget as wide and as high as said.

    Where the page ends too soon for it, it moves to the left if that is free, and otherwise under the ones it stood beside.
    """
    at = places[widget_id]
    to = {**at, "w": w, "h": h}
    if to["x"] + w - 1 > GRID_COLUMNS:
        to["x"] = GRID_COLUMNS - w + 1
        left = [p for k, p in places.items() if k != widget_id and p["x"] < at["x"] and _meet(p, {**to, "h": at["h"]})]
        if left:
            to = {**to, "x": 1, "y": max(p["y"] + p["h"] for p in left)}
    return put(places, widget_id, to, locked)


def at_the_end(places: list[dict], w: int, h: int, beside: list[dict] | None = None) -> dict:
    """The first free place at the end of a page, on top of nothing: a row of its own, or next to ``beside``, the ones
    that came with it, as long as there is room."""
    last = (beside or [None])[-1]
    if last is not None:
        at = {"x": last["x"] + last["w"], "y": last["y"], "w": w, "h": h}
        if at["x"] + w - 1 <= GRID_COLUMNS and not any(_meet(at, p) for p in places):
            return at
    return {"x": 1, "y": max((p["y"] + p["h"] for p in places), default=1), "w": w, "h": h}


def closed(places: dict[str, dict], gone: dict) -> dict[str, dict]:
    """``places`` of one page after the widget at ``gone`` was taken away: rows that hold nothing any more are closed."""
    empty = [y for y in range(gone["y"], gone["y"] + gone["h"]) if not any(p["y"] <= y < p["y"] + p["h"] for p in places.values())]
    return {k: {**p, "y": p["y"] - sum(y < p["y"] for y in empty)} for k, p in places.items()}
