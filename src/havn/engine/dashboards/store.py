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

#: How often a write is tried when someone else is writing to the same dashboard, and the wait between.
ATTEMPTS, PAUSE_S = 5, 0.1

#: Widgets taken away in the simple view, with the place each had, until they are put back or as many again have been.
MOST_TAKEN = 200
_taken: OrderedDict[tuple[str, str], tuple[dict, int]] = OrderedDict()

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
OWN_SETTINGS = ("simple", "simple_places", "own_colours", "front", FRONT_DATES, "theme", "suggestions")


def saved_settings(conn: duckdb.DuckDBPyConnection, dashboard_id: str, settings: dict) -> dict:
    """``settings`` as the editor sends them, with what the simple view has there and the editor left out."""
    d = load_dashboard(conn, dashboard_id)
    return {**{k: v for k, v in (d["settings"] if d else {}).items() if k in OWN_SETTINGS}, **settings}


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


def _page(widget: dict) -> str:
    return str((widget.get("config") or {}).get("page_id") or "")


def _num(position: dict, key: str, default: int) -> int:
    try:
        return max(1, int(position.get(key) or default))
    except (TypeError, ValueError):
        return default


def in_reading_order(d: dict) -> list[dict]:
    """The widgets as a person reads them: page by page, rows from the top, each from the left."""
    pages = {str(p.get("id")): i for i, p in enumerate((d.get("settings") or {}).get("pages") or []) if isinstance(p, dict)}
    return sorted(d["widgets"], key=lambda w: (pages.get(_page(w), 0), _num(w["position"], "y", 1),
                                               _num(w["position"], "x", 1), w.get("sort_order") or 0))


def lay_out(widgets: list[dict]) -> dict[str, dict]:
    """Positions that put ``widgets`` one after another, each with the size it has: ``{id: position}``."""
    out: dict[str, dict] = {}
    at: dict[str, tuple[int, int, int]] = {}
    # A widget without a page stands on the first one.
    first = next((p for w in widgets if (p := _page(w))), "")
    for w in widgets:
        width = min(GRID_COLUMNS, _num(w["position"], "w", WIDTH["small"]))
        height = _num(w["position"], "h", 5)
        page = _page(w) or first
        x, y, tallest = at.get(page, (1, 1, 0))
        if x + width - 1 > GRID_COLUMNS:
            x, y, tallest = 1, y + tallest, 0
        out[w["id"]] = {"x": x, "y": y, "w": width, "h": height}
        at[page] = (x + width, y, max(tallest, height))
    return out


def place_after(d: dict, width: int, height: int) -> dict:
    """The next free place on the first page: beside the last tile when there is room, else below everything."""
    pages = (d.get("settings") or {}).get("pages") or []
    first = str(pages[0].get("id")) if pages and isinstance(pages[0], dict) else ""
    boxes = [{k: _num(w["position"], k, 1) for k in ("x", "y", "w", "h")}
             for w in d["widgets"] if _page(w) in ("", first)]
    if not boxes:
        return {"x": 1, "y": 1, "w": width, "h": height}
    last_row = max(b["y"] for b in boxes)
    x = max(b["x"] + b["w"] for b in boxes if b["y"] + b["h"] > last_row)
    if x + width - 1 <= GRID_COLUMNS:
        return {"x": x, "y": last_row, "w": width, "h": height}
    return {"x": 1, "y": max(b["y"] + b["h"] for b in boxes), "w": width, "h": height}


#: Where the tiles lie in the simple view, once somebody there has moved one on a page that was laid out by hand:
#: ``{widget id: position}`` in the dashboard's settings. What is on it is the same in both views.
PLACES = "simple_places"


def by_hand(d: dict) -> bool:
    """Whether somebody arranged the page: its places are not the ones the simple view would give."""
    places = lay_out(in_reading_order(d))
    return not (d.get("settings") or {}).get("simple") or any(
        {k: _num(w["position"], k, 1) for k in ("x", "y", "w", "h")} != places[w["id"]] for w in d["widgets"])


def in_simple_view(d: dict | None) -> dict | None:
    """``d`` as the simple view has it: with its own places when it has some, else the engineer view's.

    ``apart`` says that a move here is kept here.
    """
    if d is None:
        return None
    own = (d.get("settings") or {}).get(PLACES)
    if not isinstance(own, dict) or not any(w["id"] in own for w in d["widgets"]):
        own = None  # none of its own, or those of the dashboard this is a copy of
    out = {**d, "apart": own is not None or by_hand(d)}
    if own is None:
        return out
    known = [{**w, "position": own[w["id"]]} for w in d["widgets"] if isinstance(own.get(w["id"]), dict)]
    for w in in_reading_order({**d, "widgets": [w for w in d["widgets"] if not isinstance(own.get(w["id"]), dict)]}):
        # Put there in the engineer view since.
        size = w["position"]
        known.append({**w, "position": place_after({**d, "widgets": known}, _num(size, "w", WIDTH["small"]), _num(size, "h", 5))})
    return {**out, "widgets": known}


def arrange(conn: duckdb.DuckDBPyConnection, d: dict, widgets: list[dict]) -> None:
    """Lay the widgets of ``d``, from :func:`in_simple_view`, out in the order given. A page made by hand is left as it is there."""
    if d.get("apart"):
        update_settings(conn, d["id"], {PLACES: lay_out(widgets)})
    else:
        save_order(conn, d["id"], widgets)


def save_order(conn: duckdb.DuckDBPyConnection, dashboard_id: str, widgets: list[dict]) -> None:
    """Lay ``widgets`` out again in the order given."""
    places = lay_out(widgets)
    for i, w in enumerate(widgets):
        update_widget(conn, dashboard_id, w["id"], {"position": places[w["id"]], "sort_order": i})


def placed(was: list[str], order: list[str]) -> list[str]:
    """``was`` in ``order``. One that ``order`` does not name stays after the one it stood behind."""
    place = {widget_id: i for i, widget_id in enumerate(order)}
    keys, last = {}, -1
    for n, widget_id in enumerate(was):
        last = place.get(widget_id, last)
        keys[widget_id] = (last, widget_id not in place, n)
    return sorted(was, key=keys.__getitem__)


def reorder(conn: duckdb.DuckDBPyConnection, d: dict, order: list[str]) -> None:
    """Put the widgets in ``order``, as :func:`placed` reads it."""
    was = {w["id"]: w for w in in_reading_order(d)}
    now = placed(list(was), order)
    if now != list(was):
        arrange(conn, d, [was[i] for i in now])


def take_away(conn: duckdb.DuckDBPyConnection, d: dict, widget_id: str) -> None:
    """Delete a widget and remember it for :func:`put_back`. The others move together, except on a page made by hand."""
    order = in_reading_order(d)
    at = next((i for i, w in enumerate(order) if w["id"] == widget_id), None)
    if at is None:
        raise KeyError(widget_id)
    taken = next(w for w in load_dashboard(conn, d["id"])["widgets"] if w["id"] == widget_id)
    delete_widget(conn, d["id"], widget_id)
    if not d.get("apart") or d["settings"].get(PLACES):
        arrange(conn, d, order[:at] + order[at + 1:])
    _taken[(d["id"], widget_id)] = (taken, at)
    while len(_taken) > MOST_TAKEN:
        _taken.popitem(last=False)


def put_back(conn: duckdb.DuckDBPyConnection, d: dict, widget_id: str) -> None:
    """Undo :func:`take_away`: the widget as it was, where it stood. KeyError when it is no longer remembered."""
    widget, at = _taken[(d["id"], widget_id)]
    if source_of(widget) == "answer" and sum(source_of(w) == "answer" for w in d["widgets"]) >= MAX_ANSWER_TILES:
        raise DashboardError(f"a dashboard holds at most {MAX_ANSWER_TILES} answers")
    insert_widget(conn, d["id"], widget, as_id=widget_id)
    if not d.get("apart") or d["settings"].get(PLACES):
        order = in_reading_order(d)
        order.insert(at, widget)
        arrange(conn, d, order)
    del _taken[(d["id"], widget_id)]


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
    if len(widgets) > MAX_ANSWER_TILES:
        raise DashboardError(f"a dashboard holds at most {MAX_ANSWER_TILES} answers")
    numbered = [{**w, "id": str(i), "sort_order": i} for i, w in enumerate(widgets)]
    places = lay_out(numbered)
    return create(conn, free_title(conn, title), user=user, settings=settings or {},
                  widgets=[{**w, "position": places[w["id"]]} for w in numbered])


def add_answer(conn: duckdb.DuckDBPyConnection, d: dict, answer: dict, *, form: Any = None, size: Any = None,
               title: str = "", at: int | None = None, step: Any = None, rows: Any = None, settings: dict | None = None) -> str:
    """Put ``answer`` on the dashboard, last or at position ``at``; returns the widget's id."""
    if sum(source_of(w) == "answer" for w in d["widgets"]) >= MAX_ANSWER_TILES:
        raise DashboardError(f"a dashboard holds at most {MAX_ANSWER_TILES} answers")
    from havn.engine.dashboards import look

    settings = look.merged(look.of_board(d["widgets"], answer, fit_form(answer, form)), settings or {})
    return add_widget(conn, d, answer_widget(answer, form, size, title, step, rows, settings), at)


def add_widget(conn: duckdb.DuckDBPyConnection, d: dict, widget: dict, at: int | None = None) -> str:
    """Put ``widget`` on the dashboard, last or at position ``at``; returns its id."""
    # A free place in both arrangements: nothing is laid over what somebody has put there.
    stored = load_dashboard(conn, d["id"]) or d
    size = widget["position"]
    widget["position"] = place_after(stored, size["w"], size["h"])
    pages = d["settings"].get("pages") or []
    if pages and isinstance(pages[0], dict) and pages[0].get("id"):
        widget["config"] = {**widget["config"], "page_id": pages[0]["id"]}
    widget["sort_order"] = max((w.get("sort_order") or 0 for w in d["widgets"]), default=-1) + 1
    widget["id"], _ = insert_widget(conn, d["id"], widget)
    if at is not None and at < len(d["widgets"]):
        order = in_reading_order(d)
        order.insert(at, widget)
        arrange(conn, d, order)
    touch(conn, d["id"])
    return widget["id"]
