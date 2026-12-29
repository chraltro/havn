"""The dashboards in ``_havn.dashboards`` and ``_havn.dashboard_widgets``.

Everything that creates, copies or changes a dashboard writes through here:
the editor's routes, export and import, and the simple view. ``conn`` is a
cursor on the caller's write path.
"""

from __future__ import annotations

import json
import re
import time
from collections import OrderedDict
from collections.abc import Callable
from datetime import date
from typing import Any, TypeVar

import duckdb

from havn.engine.dashboards import layout
from havn.engine.dashboards.forms import (
    GRID_COLUMNS,
    HEIGHT,
    MAX_ROWS,
    WIDTH,
    default_size,
    fit_form,
    steps_for,
    stored_as,
    with_form,
)
from havn.engine.dashboards.queries import load_all, load_dashboard

__all__ = ["DashboardError", "load_dashboard"]

SOURCES = ("sql", "answer", "metric")
WIDGET_TYPES = ("chart", "kpi", "table", "text", "filter", "image", "divider")
MAX_TITLE = 80
#: More than this on one page is a report, and slow to open.
MAX_ANSWER_TILES = 100

#: In a dashboard's settings: who has checked its numbers, and when (:mod:`.signed`).
CHECKED = "checked"

#: How often a write is tried when someone else is writing to the same dashboard, and the wait between.
ATTEMPTS, PAUSE_S = 5, 0.1

#: Widgets taken away in the simple view, with the place each had, until they are put back or as many again have been.
MOST_TAKEN = 200
_taken: OrderedDict[tuple[str, str], tuple[dict, int, dict]] = OrderedDict()

_T = TypeVar("_T")
_REF_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_-]{0,119}")
WIDGET_COLUMNS = ("widget_type", "chart_type", "title", "sql_query", "config", "position", "filters",
                   "cache_ttl", "sort_order", "source", "source_ref")
_JSON = {"config": {}, "position": {"x": 1, "y": 1, "w": 6, "h": 4}, "filters": []}


class DashboardError(ValueError):
    """A change that does not fit the dashboard."""


def source_of(widget: dict) -> str:
    return widget.get("source") or "sql"


def check_source(source: Any, ref: Any) -> tuple[str, str | None]:
    """``(source, source_ref)`` as they may be stored. Raises DashboardError."""
    source = source or "sql"
    if source not in SOURCES:
        raise DashboardError(f"source must be one of: {', '.join(SOURCES)}")
    if source == "sql":
        return source, None
    if not isinstance(ref, str) or not _REF_RE.fullmatch(ref):
        raise DashboardError(f"source_ref must name the {source} the widget shows")
    return source, ref


# ---------------------------------------------------------------------------
# Widgets
# ---------------------------------------------------------------------------


def insert_widget(conn: duckdb.DuckDBPyConnection, dashboard_id: str, widget: dict, *,
                  as_id: str | None = None) -> tuple[str, Any]:
    """Add ``widget`` (the keys of ``load_dashboard``'s widgets); returns its id and when it was made.

    One that was taken away comes back ``as_id``, the id it had.
    """
    if widget.get("widget_type", "chart") not in WIDGET_TYPES:
        raise DashboardError(f"Invalid widget_type: {widget.get('widget_type')}")
    source, ref = check_source(widget.get("source"), widget.get("source_ref"))
    values = {
        **{k: widget.get(k) for k in ("chart_type", "sql_query")},
        "widget_type": widget.get("widget_type", "chart"), "title": widget.get("title") or "",
        "cache_ttl": widget.get("cache_ttl") or 0, "sort_order": widget.get("sort_order") or 0,
        **{k: json.dumps(default if widget.get(k) is None else widget[k]) for k, default in _JSON.items()},
        "source": source, "source_ref": ref,
    }
    columns = ["dashboard_id", *WIDGET_COLUMNS]
    params = [dashboard_id, *(values[c] for c in WIDGET_COLUMNS)]
    if as_id:
        if conn.execute("SELECT 1 FROM _havn.dashboard_widgets WHERE id = ?", [as_id]).fetchone():
            raise DashboardError("the widget is there already")
        columns.append("id")
        params.append(as_id)
    row = conn.execute(
        f"INSERT INTO _havn.dashboard_widgets ({', '.join(columns)}) "
        f"VALUES ({', '.join('?' for _ in columns)}) RETURNING id, created_at", params).fetchone()
    return row[0], row[1]


def update_widget(conn: duckdb.DuckDBPyConnection, dashboard_id: str, widget_id: str, changes: dict) -> None:
    """Set the given columns of one widget. KeyError when it is not on the dashboard."""
    unknown = set(changes) - set(WIDGET_COLUMNS)
    if unknown:
        raise DashboardError(f"unknown widget fields: {', '.join(sorted(unknown))}")
    sets = ", ".join(f"{c} = ?" for c in changes)
    values = [json.dumps(v) if c in _JSON else v for c, v in changes.items()]
    if not conn.execute(f"UPDATE _havn.dashboard_widgets SET {sets} WHERE dashboard_id = ? AND id = ? RETURNING id",
                        [*values, dashboard_id, widget_id]).fetchall():
        raise KeyError(widget_id)


def delete_widget(conn: duckdb.DuckDBPyConnection, dashboard_id: str, widget_id: str) -> None:
    if not conn.execute("DELETE FROM _havn.dashboard_widgets WHERE dashboard_id = ? AND id = ? RETURNING id",
                        [dashboard_id, widget_id]).fetchall():
        raise KeyError(widget_id)


def touch(conn: duckdb.DuckDBPyConnection, dashboard_id: str, user: str | None = None) -> None:
    by, params = (", updated_by = ?", [user]) if user else ("", [])
    conn.execute(f"UPDATE _havn.dashboards SET updated_at = current_timestamp{by} WHERE id = ?", [*params, dashboard_id])


# ---------------------------------------------------------------------------
# Dashboards
# ---------------------------------------------------------------------------


def create(conn: duckdb.DuckDBPyConnection, name: str, *, user: str, description: str = "", layout: Any = None,
           filters: Any = None, settings: Any = None, widgets: list[dict] | None = None, as_id: str | None = None) -> str:
    """Write a dashboard and its widgets; returns the id. A widget that is refused leaves nothing behind.

    One that was deleted comes back ``as_id``, and its widgets with the ids they had.
    """
    if isinstance(settings, dict) and not as_id:
        # Who has checked the numbers of another dashboard has not checked these.
        settings = {k: v for k, v in settings.items() if k != CHECKED}
    columns, values = ["name", "description", "created_by", "updated_by"], [name, description, user, user]
    for column, value in (("layout", layout), ("filters", filters), ("settings", settings)):
        if value is not None:
            columns.append(column)
            values.append(json.dumps(value))
    if as_id:
        columns.append("id")
        values.append(as_id)
    dashboard_id = conn.execute(
        f"INSERT INTO _havn.dashboards ({', '.join(columns)}) VALUES ({', '.join('?' for _ in values)}) RETURNING id",
        values).fetchone()[0]
    try:
        made = [(w, insert_widget(conn, dashboard_id, w, as_id=w["id"] if as_id else None)[0]) for w in widgets or []]
        copies = {w["id"]: new for w, new in made if isinstance(w.get("id"), str)}
        for w, new in made:
            config = w.get("config") if isinstance(w.get("config"), dict) else {}
            ignores = config.get("ignores") if isinstance(config.get("ignores"), dict) else {}
            if isinstance(ignores.get("clicks"), list):
                # The copies do not follow the copies of what the originals do not follow.
                clicks = [copies[c] for c in ignores["clicks"] if c in copies]
                update_widget(conn, dashboard_id, new, {"config": {**config, "ignores": {**ignores, "clicks": clicks}}})
        views = (settings if isinstance(settings, dict) else {}).get("saved_views")
        if isinstance(views, list) and any(isinstance(v, dict) and v.get("clicks") for v in views):
            # What is pressed in a saved view is pressed in the copy's own charts.
            moved = [{**v, "clicks": [{**k, "sourceWidgetId": copies[k["sourceWidgetId"]]} for k in v.get("clicks") or []
                                      if isinstance(k, dict) and k.get("sourceWidgetId") in copies]} if isinstance(v, dict) else v for v in views]
            conn.execute("UPDATE _havn.dashboards SET settings = ? WHERE id = ?", [json.dumps({**settings, "saved_views": moved}), dashboard_id])
    except Exception:
        conn.execute("DELETE FROM _havn.dashboard_widgets WHERE dashboard_id = ?", [dashboard_id])
        conn.execute("DELETE FROM _havn.dashboards WHERE id = ?", [dashboard_id])
        raise
    return dashboard_id


def list_dashboards(conn: duckdb.DuckDBPyConnection) -> list[dict]:
    """Every dashboard with its widgets, the first one made first. Templates are left out."""
    return load_all(conn)


def copy(conn: duckdb.DuckDBPyConnection, d: dict, title: Any, *, user: str) -> str:
    """Another dashboard with the same widgets, places and look; returns its id. It is on no front page."""
    settings = {**{k: v for k, v in d["settings"].items() if k not in (FRONT_DATES, PLACES)}, **NOT_ON_FRONT}
    made = create(conn, free_title(conn, title), user=user, description=d.get("description") or "", layout=d.get("layout"),
                  filters=d.get("filters"), settings=settings, widgets=d["widgets"])
    own = d["settings"].get(PLACES)
    if isinstance(own, dict):
        # The widgets of the copy have ids of their own, and stand in the order they were written.
        new = load_dashboard(conn, made)["widgets"]
        ids = {old["id"]: w["id"] for old, w in zip(_as_written(d["widgets"]), _as_written(new))}
        update_settings(conn, made, {PLACES: {ids[k]: v for k, v in own.items() if k in ids}})
    return made


def _as_written(widgets: list[dict]) -> list[dict]:
    return sorted(widgets, key=lambda w: (w.get("sort_order") or 0, json.dumps([w["position"], w["config"], w["title"]], sort_keys=True)))


def delete(conn: duckdb.DuckDBPyConnection, dashboard_id: str, user: str = "", answers: dict[str, str] | None = None) -> None:
    """Remove a dashboard with its widgets and links. Its reports are switched off, with the reason on them.

    It lies in the bin (:mod:`.bin`) for a while, together with the files of the ``answers`` that go with it.
    """
    from havn.engine.dashboards import bin as deleted
    from havn.engine.reports import disable_reports_for_dashboard
    from havn.engine.sharing import delete_shares_for_dashboard

    d = load_dashboard(conn, dashboard_id)
    if d is None:
        raise KeyError(dashboard_id)
    deleted.put(conn, d, user, answers)
    conn.execute("DELETE FROM _havn.dashboard_cache WHERE expires_at < current_timestamp")
    conn.execute("DELETE FROM _havn.dashboard_widgets WHERE dashboard_id = ?", [dashboard_id])
    conn.execute("DELETE FROM _havn.dashboards WHERE id = ?", [dashboard_id])
    delete_shares_for_dashboard(conn, dashboard_id)
    disable_reports_for_dashboard(conn, dashboard_id)


def update_about(conn: duckdb.DuckDBPyConnection, dashboard_id: str, changes: dict) -> None:
    """Set the description or the filters of a dashboard."""
    for column, value in changes.items():
        if column not in ("description", "filters"):
            raise DashboardError(f"unknown dashboard field: {column}")
        conn.execute(f"UPDATE _havn.dashboards SET {column} = ? WHERE id = ?",
                     [json.dumps(value) if column == "filters" else value, dashboard_id])


def update_settings(conn: duckdb.DuckDBPyConnection, dashboard_id: str, changes: dict) -> None:
    """Merge ``changes`` into the dashboard's settings; a None value removes its key."""
    d = load_dashboard(conn, dashboard_id)
    if d is None:
        raise KeyError(dashboard_id)
    settings = {**d["settings"], **changes}
    conn.execute("UPDATE _havn.dashboards SET settings = ? WHERE id = ?",
                 [json.dumps({k: v for k, v in settings.items() if v is not None}), dashboard_id])


def all_or_nothing(conn: duckdb.DuckDBPyConnection, write: Callable[[], _T]) -> _T:
    """Run ``write`` in one transaction. Tried again when someone else was writing to the same rows at that moment."""
    for left in reversed(range(ATTEMPTS)):
        conn.execute("BEGIN TRANSACTION")
        try:
            result = write()
            conn.execute("COMMIT")
            return result
        except BaseException as e:
            try:
                conn.execute("ROLLBACK")
            except duckdb.Error:
                pass  # a commit that failed has ended the transaction
            if not (isinstance(e, duckdb.TransactionException) and left):
                raise
            time.sleep(PAUSE_S)
    raise AssertionError("unreachable")


def show_on_front(conn: duckdb.DuckDBPyConnection, dashboard_id: str) -> None:
    """Make it the one the simple view's front page shows. The last one chosen is, so no other has to be changed."""
    from datetime import datetime, timezone

    update_settings(conn, dashboard_id, {"front": datetime.now(timezone.utc).isoformat()})


def take_off_front(conn: duckdb.DuckDBPyConnection, dashboard_id: str) -> None:
    """Back to what the front page had before: the one chosen before it, else the answers.

    One that nobody has chosen does not come there because another one leaves.
    """
    for d in list_dashboards(conn):
        if d["id"] == dashboard_id or "front" not in d["settings"]:
            update_settings(conn, d["id"], {"front": False})


#: The setting of a new dashboard that does not come on the front page until somebody says so.
NOT_ON_FRONT = {"front": False}


#: In a dashboard's settings: ``[first day, last day]`` it is on the front page, in place of the one that is there.
FRONT_DATES = "front_dates"


def front_dates(d: dict) -> list[str] | None:
    dates = d["settings"].get(FRONT_DATES)
    return [str(x) for x in dates] if isinstance(dates, list) and len(dates) == 2 else None


def front_of(dashboards: list[dict], answers: set[str], today: date | None = None) -> dict | None:
    """The one the front page shows: one whose days have come, else the last one chosen for it, else the first one made
    with an answer on it. One that is made where the answers are on the front page already waits until somebody says so.

    ``dashboards`` in the order they were made, ``answers`` the slugs of the saved ones.
    """
    day = (today or date.today()).isoformat()
    now = [d for d in dashboards if d["widgets"] and (dates := front_dates(d)) and dates[0] <= day <= dates[1]]
    if now:
        # Of two at once the one that began last: a week in the middle of a season.
        return max(now, key=lambda d: front_dates(d)[0])
    fit = [d for d in dashboards if d["widgets"] and d["settings"].get("front") is not False and (
        d["settings"].get("front") or any(source_of(w) == "answer" and w["source_ref"] in answers for w in d["widgets"]))]
    # One that is there on some days only is not there on the others, unless it is the only one.
    usual = [d for d in fit if d["settings"].get("front") or not front_dates(d)]
    return max(usual or fit, key=lambda d: str(d["settings"].get("front") or ""), default=None)


#: What the simple view keeps in a dashboard's settings, and the engineer view's editor knows nothing about.
OWN_SETTINGS = (CHECKED, "simple", "simple_places", layout.ARRANGED, "own_colours", "front", FRONT_DATES, "theme", "suggestions")


def saved_settings(conn: duckdb.DuckDBPyConnection, dashboard_id: str, settings: dict) -> dict:
    """``settings`` as the editor sends them, with what the simple view has there and the editor left out."""
    d = load_dashboard(conn, dashboard_id)
    return {**{k: v for k, v in (d["settings"] if d else {}).items() if k in OWN_SETTINGS}, **{k: v for k, v in settings.items() if k != CHECKED}}


# ---------------------------------------------------------------------------
# Titles and the grid
# ---------------------------------------------------------------------------


def clean_title(title: Any) -> str:
    text = " ".join(str(title or "").split())
    if not text:
        raise DashboardError("a dashboard needs a name")
    return text[:MAX_TITLE]


def free_title(conn: duckdb.DuckDBPyConnection, title: Any) -> str:
    """``title``, with a number after it when another dashboard has it."""
    base = title = clean_title(title)
    taken = {str(n).lower() for (n,) in conn.execute("SELECT name FROM _havn.dashboards").fetchall()}
    n = 1
    while title.lower() in taken:
        n += 1
        title = f"{base} {n}"
    return title


def rename(conn: duckdb.DuckDBPyConnection, dashboard_id: str, title: Any) -> None:
    conn.execute("UPDATE _havn.dashboards SET name = ? WHERE id = ?", [clean_title(title), dashboard_id])


def in_reading_order(d: dict) -> list[dict]:
    """The widgets as a person reads them: page by page, rows from the top, each from the left."""
    return layout.in_reading_order(d)


def lay_out(widgets: list[dict], pages: list[dict] | None = None) -> dict[str, dict]:
    """Positions that put ``widgets`` one after another, each with the size it has: ``{id: position}``."""
    return layout.one_after_another(widgets, pages or [layout.MAIN])


#: Where the tiles lie in the simple view of a dashboard that has an arrangement of its own there:
#: ``{widget id: position}`` in the dashboard's settings. What is on it is the same in both views.
PLACES = "simple_places"


def arranged(d: dict) -> bool:
    """Whether somebody has arranged the dashboard, so that each widget has a place, and not only an order."""
    said = (d.get("settings") or {}).get(layout.ARRANGED)
    if isinstance(said, bool):
        return said
    # Made before that was written: its places are not the ones that follow from the order.
    places = lay_out(in_reading_order(d), layout.pages_of(d))
    return not (d.get("settings") or {}).get("simple") or any(
        {k: layout.number(w["position"], k, 1) for k in ("x", "y", "w", "h")} != places[w["id"]] for w in d["widgets"])


def in_simple_view(d: dict | None) -> dict | None:
    """``d`` as the simple view has it: what stands on a page, where it stands in both views, or at its own places
    here when it has some.

    ``arranged`` as :func:`arranged` says, and ``apart`` that a move here is kept here.
    """
    if d is None:
        return None
    own = (d.get("settings") or {}).get(PLACES)
    if not isinstance(own, dict) or not any(w["id"] in own for w in d["widgets"]):
        own = None  # none of its own, or those of the dashboard this is a copy of
    widgets = layout.on_pages(d)
    out = {**d, "widgets": widgets, "apart": own is not None, "arranged": own is not None or arranged(d)}
    if own is None:
        return out
    pages = layout.pages_of(d)
    known = [{**w, "position": own[w["id"]]} for w in widgets if isinstance(own.get(w["id"]), dict)]
    for w in in_reading_order({**d, "widgets": [w for w in widgets if not isinstance(own.get(w["id"]), dict)]}):
        # Put there in the engineer view since.
        size, page = layout.box(w["position"]), layout.page_of(w, pages)
        known.append({**w, "position": layout.at_the_end([v["position"] for v in known if layout.page_of(v, pages) == page], size["w"], size["h"])})
    return {**out, "widgets": known}


def _shown(d: dict, shown: dict | None) -> dict[str, dict]:
    """Where each widget of ``d``, from :func:`in_simple_view`, stands: its place, or the one the screen gave it.

    ``shown`` is where the caller's screen had them, for a dashboard that nobody has arranged.
    """
    if d["arranged"]:
        return {w["id"]: layout.box(w["position"]) for w in d["widgets"]}
    usual = layout.as_shown(in_reading_order(d), layout.pages_of(d))
    if isinstance(shown, dict) and all(isinstance(shown.get(k), dict) for k in usual):
        return {k: layout.box(shown[k]) for k in usual}
    return usual


def _on_the_page(d: dict, places: dict[str, dict], widget_id: str) -> tuple[dict[str, dict], frozenset[str]]:
    """The places on the page ``widget_id`` is on, and which of the widgets there are locked. KeyError when it is on none."""
    pages = layout.pages_of(d)
    page = {w["id"]: layout.page_of(w, pages) for w in d["widgets"]}
    return ({k: p for k, p in places.items() if page[k] == page[widget_id]},
            frozenset(w["id"] for w in d["widgets"] if (w.get("config") or {}).get("locked")))


def save_places(conn: duckdb.DuckDBPyConnection, d: dict, places: dict[str, dict]) -> None:
    """Write where the widgets of ``d``, from :func:`in_simple_view`, stand: in both views, or here alone when ``apart``."""
    if d.get("apart"):
        own = {w["id"]: w["position"] for w in d["widgets"]}
        update_settings(conn, d["id"], {PLACES: {**own, **places}})
        return
    was = {w["id"]: w["position"] for w in d["widgets"]}
    for widget_id, place in places.items():
        if widget_id in was and was[widget_id] != place:
            update_widget(conn, d["id"], widget_id, {"position": place})
    if (d.get("settings") or {}).get(layout.ARRANGED) is not True:
        update_settings(conn, d["id"], {layout.ARRANGED: True})


def move(conn: duckdb.DuckDBPyConnection, d: dict, widget_id: str, *, to: dict | None = None, index: int | None = None,
         shown: dict | None = None) -> None:
    """Put one widget at the place ``to``, or as number ``index`` in the reading order of its page. What lies in the way
    moves down; nothing gets another size. ``d`` is from :func:`in_simple_view`. KeyError when it is not there."""
    places = _shown(d, shown)
    page, locked = _on_the_page(d, places, widget_id)
    now = layout.put(page, widget_id, {**places[widget_id], **to}, locked) if to else layout.moved_to(page, widget_id, index or 0, locked)
    if now != page:
        save_places(conn, d, {**places, **now})


def resize(conn: duckdb.DuckDBPyConnection, d: dict, widget_id: str, *, w: int | None = None, h: int | None = None,
           shown: dict | None = None) -> None:
    """Give one widget another width or height, as :func:`.layout.resized` says."""
    places = _shown(d, shown)
    page, locked = _on_the_page(d, places, widget_id)
    at = places[widget_id]
    now = layout.resized(page, widget_id, w or at["w"], h or at["h"], locked)
    if now != page:
        save_places(conn, d, {**places, **now})


def to_page(conn: duckdb.DuckDBPyConnection, d: dict, widget_id: str, page_id: str, shown: dict | None = None) -> dict:
    """Put one widget last on another page; returns the dashboard as :func:`in_simple_view` has it then.

    ``widget_id`` may stand on no page at all. KeyError when there is no such widget or page.
    """
    stored = load_dashboard(conn, d["id"])
    pages = layout.pages_of(stored)
    widget = next(w for w in [*stored["widgets"], {"id": None}] if w["id"] in (widget_id, None))
    if widget["id"] is None or not any(p["id"] == page_id for p in pages):
        raise KeyError(widget_id)
    if layout.page_of(widget, pages) == page_id:
        return in_simple_view(stored)
    places = _shown(d, shown)
    size = places.get(widget_id) or layout.box(widget["position"])
    there = [places[w["id"]] for w in d["widgets"] if layout.page_of(w, pages) == page_id]
    update_widget(conn, d["id"], widget_id, {"config": {**(widget.get("config") or {}), "page_id": page_id}})
    if d["arranged"]:
        save_places(conn, {**d, "widgets": [*(w for w in d["widgets"] if w["id"] != widget_id), widget]},
                    {**places, widget_id: layout.at_the_end(there, size["w"], size["h"])})
    else:
        now = load_dashboard(conn, d["id"])
        rest = [w for w in in_reading_order(now) if w["id"] != widget_id]
        save_order(conn, d["id"], [*rest, next(w for w in now["widgets"] if w["id"] == widget_id)], pages)
    return in_simple_view(load_dashboard(conn, d["id"]))


def own_arrangement(conn: duckdb.DuckDBPyConnection, d: dict, on: bool, shown: dict | None = None) -> None:
    """Let the simple view have its own places, that begin as they are now, or give them up for the ones both views have."""
    if on == d["apart"]:
        return
    update_settings(conn, d["id"], {PLACES: _shown(d, shown) if on else None})


def save_order(conn: duckdb.DuckDBPyConnection, dashboard_id: str, widgets: list[dict], pages: list[dict] | None = None) -> None:
    """Lay ``widgets`` of a dashboard nobody has arranged out in the order given."""
    places = lay_out(widgets, pages)
    for i, w in enumerate(widgets):
        update_widget(conn, dashboard_id, w["id"], {"position": places[w["id"]], "sort_order": i})
    d = load_dashboard(conn, dashboard_id)
    if d["settings"].get(layout.ARRANGED) is not False:
        update_settings(conn, dashboard_id, {layout.ARRANGED: False})


def placed(was: list[str], order: list[str]) -> list[str]:
    """``was`` in ``order``. One that ``order`` does not name stays after the one it stood behind."""
    place = {widget_id: i for i, widget_id in enumerate(order)}
    keys, last = {}, -1
    for n, widget_id in enumerate(was):
        last = place.get(widget_id, last)
        keys[widget_id] = (last, widget_id not in place, n)
    return sorted(was, key=keys.__getitem__)


def reorder(conn: duckdb.DuckDBPyConnection, d: dict, order: list[str]) -> None:
    """Put the widgets in ``order``, as :func:`placed` reads it. ``d`` is from :func:`in_simple_view`."""
    was = {w["id"]: w for w in in_reading_order(d)}
    now = placed(list(was), order)
    if now == list(was):
        return
    pages = layout.pages_of(d)
    if not d["arranged"]:
        save_order(conn, d["id"], [was[i] for i in now], pages)
        return
    places = _shown(d, None)
    for page in pages:
        want = [i for i in now if layout.page_of(was[i], pages) == page["id"]]
        on, locked = {i: places[i] for i in want}, _locked(d)
        have = sorted(on, key=lambda k: (on[k]["y"], on[k]["x"]))
        if one := _one_moved(have, want):
            on = layout.moved_to(on, one, want.index(one), locked)
        else:
            for n, i in enumerate(want):
                on = layout.moved_to(on, i, n, locked)
        places.update(on)
    save_places(conn, d, places)


def _locked(d: dict) -> frozenset[str]:
    return frozenset(w["id"] for w in d["widgets"] if (w.get("config") or {}).get("locked"))


def _one_moved(have: list[str], want: list[str]) -> str | None:
    """The one whose move alone makes ``want`` of ``have``."""
    return next((i for i in have if have.index(i) != want.index(i) and [k for k in have if k != i] == [k for k in want if k != i]), None)


def take_away(conn: duckdb.DuckDBPyConnection, d: dict, widget_id: str) -> None:
    """Delete a widget and remember it for :func:`put_back`. The others stay where they are; on a dashboard nobody has
    arranged they move together."""
    order = in_reading_order(d)
    at = next((i for i, w in enumerate(order) if w["id"] == widget_id), None)
    if at is None:
        raise KeyError(widget_id)
    taken = next(w for w in load_dashboard(conn, d["id"])["widgets"] if w["id"] == widget_id)
    delete_widget(conn, d["id"], widget_id)
    keep_flowing(conn, d)
    _taken[(d["id"], widget_id)] = (taken, at, order[at]["position"])
    while len(_taken) > MOST_TAKEN:
        _taken.popitem(last=False)


def put_back(conn: duckdb.DuckDBPyConnection, d: dict, widget_id: str) -> None:
    """Undo :func:`take_away`: the widget as it was, where it stood. KeyError when it is no longer remembered."""
    widget, at, stood = _taken[(d["id"], widget_id)]
    if source_of(widget) == "answer" and sum(source_of(w) == "answer" for w in d["widgets"]) >= MAX_ANSWER_TILES:
        raise DashboardError(f"a dashboard holds at most {MAX_ANSWER_TILES} answers")
    insert_widget(conn, d["id"], widget, as_id=widget_id)
    if not d["arranged"]:
        order = in_reading_order(d)
        order.insert(at, widget)
        save_order(conn, d["id"], order, layout.pages_of(d))
    else:
        # What has come to its place since moves down.
        now = in_simple_view(load_dashboard(conn, d["id"]))
        places = {**_shown(now, None), widget_id: layout.box(stood)}
        page, locked = _on_the_page(now, places, widget_id)
        save_places(conn, now, {**places, **layout.put(page, widget_id, stood, locked)})
    del _taken[(d["id"], widget_id)]


def delete_page(conn: duckdb.DuckDBPyConnection, dashboard_id: str, page_id: str) -> int:
    """Take a page away with everything on it; returns how many widgets that was. KeyError when there is no such page."""
    d = load_dashboard(conn, dashboard_id)
    pages = layout.pages_of(d)
    if not any(p["id"] == page_id for p in pages):
        raise KeyError(page_id)
    if len(pages) < 2:
        raise DashboardError("a dashboard has at least one page")
    gone = [w["id"] for w in d["widgets"] if layout.page_of(w, pages) == page_id]
    for widget_id in gone:
        delete_widget(conn, dashboard_id, widget_id)
    update_settings(conn, dashboard_id, {"pages": [p for p in d["settings"]["pages"] if str(p.get("id")) != page_id]})
    return len(gone)


def with_step(config: dict, answer: dict, step: Any) -> dict:
    """``config`` with the length of time a tile shows ``answer`` per; without one when it is the answer's own."""
    kept = {k: v for k, v in config.items() if k != "step"}
    return {**kept, "step": step} if step in steps_for(answer)[1:] else kept


def with_rows(config: dict, rows: int) -> dict:
    """``config`` with the number of rows a tile shows; 0 leaves it to the question and the tile's size."""
    kept = {k: v for k, v in config.items() if k != "rows"}
    return {**kept, "rows": min(rows, MAX_ROWS)} if rows > 0 else kept


def with_along(config: dict, along: int) -> dict:
    """``config`` with the number of names along the axis of a chart that also splits them; 0 leaves it to the question."""
    kept = {k: v for k, v in config.items() if k != "along"}
    return {**kept, "along": min(along, MAX_ROWS)} if along > 0 else kept


def text_line(text: str) -> dict:
    """A widget with a few words across the page."""
    widget = still_widget(text, None)
    lines = sum(1 + len(line) // 110 for line in text.splitlines())
    return {**widget, "position": {**widget["position"], "w": WIDTH["full"], "h": min(1 + (lines + 1) // 3, 6)}}


def still_widget(text: str | None, picture: str | None, title: str = "") -> dict:
    """A widget that shows a text or a picture."""
    kind, config, high = ("image", {"image_url": picture, "fit": "contain"}, 5) if picture else ("text", {"content": text}, 3)
    return {"widget_type": kind, "title": title, "source": "sql", "config": config,
            "position": {"x": 1, "y": 1, "w": WIDTH["small" if picture else "wide"], "h": high}}


def answer_widget(answer: dict, form: Any = None, size: Any = None, title: str = "", step: Any = None,
                  rows: Any = None, settings: dict | None = None) -> dict:
    """A widget that shows a saved answer. ``title``, ``step`` and ``rows`` only when they are to differ from the
    answer's own, and ``settings`` (:mod:`.look`) for what its chart is to look like besides what the answer asks for."""
    from havn.engine.dashboards import look

    form = fit_form(answer, form)
    config = with_rows(with_step(look.merged(look.of_answer(answer, form), settings or {}), answer, step), rows or 0)
    size = size if size in WIDTH else default_size(form)
    widget_type, chart_type = stored_as(form)
    return {"widget_type": widget_type, "chart_type": chart_type, "title": title, "source": "answer",
            "source_ref": answer["slug"], "config": with_form(config, form),
            "position": {"x": 1, "y": 1, "w": WIDTH[size], "h": HEIGHT[form]}}


def create_from_answers(conn: duckdb.DuckDBPyConnection, title: Any, widgets: list[dict], *, user: str,
                        settings: dict | None = None) -> str:
    """A dashboard of ``widgets`` laid out in order, under a free name."""
    if sum(w["source"] == "answer" for w in widgets) > MAX_ANSWER_TILES:
        raise DashboardError(f"a dashboard holds at most {MAX_ANSWER_TILES} answers")
    numbered = [{**w, "id": str(i), "sort_order": i} for i, w in enumerate(widgets)]
    places = lay_out(numbered)
    return create(conn, free_title(conn, title), user=user, settings=settings or {},
                  widgets=[{**w, "position": places[w["id"]]} for w in numbered])


def add_answer(conn: duckdb.DuckDBPyConnection, d: dict, answer: dict, *, form: Any = None, size: Any = None,
               title: str = "", at: int | None = None, step: Any = None, rows: Any = None, settings: dict | None = None,
               page: str | None = None, beside: list[str] | None = None) -> str:
    """Put ``answer`` on the dashboard, last or at position ``at``; returns the widget's id."""
    if sum(source_of(w) == "answer" for w in d["widgets"]) >= MAX_ANSWER_TILES:
        raise DashboardError(f"a dashboard holds at most {MAX_ANSWER_TILES} answers")
    from havn.engine.dashboards import look

    settings = look.merged(look.of_board(d["widgets"], answer, fit_form(answer, form)), settings or {})
    widget = answer_widget(answer, form, size, title, step, rows, settings)
    if d["arranged"] and size not in WIDTH and widget["widget_type"] != "kpi":
        widget["position"]["w"] = GRID_COLUMNS
    return add_widget(conn, d, widget, at, page=page, beside=beside)


def add_widget(conn: duckdb.DuckDBPyConnection, d: dict, widget: dict, at: int | None = None, *, page: str | None = None,
               beside: list[str] | None = None) -> str:
    """Put ``widget`` last on ``page``, the first one when it is not said, or at position ``at``; returns its id.

    On a dashboard somebody has arranged it comes in a row of its own at the end, on top of nothing and moving nothing,
    or next to ``beside``, the ones that were added together with it. ``d`` is from :func:`in_simple_view`.
    """
    pages = layout.pages_of(d)
    page = page if any(p["id"] == page for p in pages) else pages[0]["id"]
    if (d["settings"].get("pages") or []) and not (widget.get("config") or {}).get("page_id"):
        widget["config"] = {**(widget.get("config") or {}), "page_id": page}
    stored = load_dashboard(conn, d["id"]) or d
    size = layout.box(widget["position"])
    if beside is None and widget.get("widget_type") == "kpi":
        # A number may stand beside the numbers the page ends with.
        here = [w for w in in_reading_order(d) if layout.page_of(w, pages) == page]
        beside = [here[-1]["id"]] if here and here[-1].get("widget_type") == "kpi" else None

    def free(widgets: list[dict]) -> dict:
        here = {w["id"]: layout.box(w["position"]) for w in widgets if layout.page_of(w, pages) == page}
        return layout.at_the_end(list(here.values()), size["w"], size["h"], [here[i] for i in beside or [] if i in here])

    widget["position"] = free(stored["widgets"])
    widget["sort_order"] = max((w.get("sort_order") or 0 for w in stored["widgets"]), default=-1) + 1
    widget["id"], _ = insert_widget(conn, d["id"], widget)
    if not d["arranged"]:
        order = in_reading_order(d)
        order.insert(len(order) if at is None else at, widget)
        save_order(conn, d["id"], in_reading_order({**d, "widgets": order}) if at is None and len(pages) > 1 else order, pages)
    elif d["apart"]:
        update_settings(conn, d["id"], {PLACES: {**{w["id"]: w["position"] for w in d["widgets"]}, widget["id"]: free(d["widgets"])}})
    if d["arranged"] and at is not None:
        now = in_simple_view(load_dashboard(conn, d["id"]))
        on = [w["id"] for w in in_reading_order(now) if layout.page_of(w, pages) == page]
        if at < len(on) - 1:
            move(conn, now, widget["id"], index=at)
    touch(conn, d["id"])
    return widget["id"]


def now_arranged(conn: duckdb.DuckDBPyConnection, was: dict) -> None:
    """After somebody has put a widget where they want it: ``was`` is the dashboard before that."""
    if (was.get("settings") or {}).get(layout.ARRANGED) is not True:
        update_settings(conn, was["id"], {layout.ARRANGED: True})


def keep_flowing(conn: duckdb.DuckDBPyConnection, was: dict | None) -> None:
    """After widgets have come or gone: ``was`` is the dashboard before that.

    One nobody had arranged still is not. In one that was, the others stay, and rows that hold nothing any more are closed.
    """
    if was is None or (now := load_dashboard(conn, was["id"])) is None:
        return
    pages = layout.pages_of(now)
    if not was.get("arranged", arranged(was)):
        save_order(conn, was["id"], in_reading_order(now), pages)
        return
    now, standing = in_simple_view(now), {w["id"] for w in now["widgets"]}
    before = in_simple_view(was) if "apart" not in was else was
    places = {w["id"]: layout.box(w["position"]) for w in now["widgets"]}
    page = {w["id"]: layout.page_of(w, pages) for w in now["widgets"]}
    for w in sorted(before["widgets"], key=lambda w: -layout.number(w["position"], "y", 1)):
        if w["id"] not in standing:
            here = layout.page_of(w, pages)
            places.update(layout.closed({k: p for k, p in places.items() if page[k] == here}, layout.box(w["position"])))
    save_places(conn, now, places)
