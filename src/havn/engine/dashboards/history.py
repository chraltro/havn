"""Undo and redo for what somebody does to a dashboard in the simple view, many steps back.

A step is kept as the difference it made: the name, the settings, and the
columns of each widget before and after. Taking it back puts only those back,
and only where they still are as the step left them, so what somebody else has
done to the same dashboard meanwhile stands. Steps are kept in memory, per
person and dashboard, for as long as the server runs.
"""

from __future__ import annotations

from collections import OrderedDict
from contextlib import contextmanager
from typing import Any, Iterator

import duckdb

from havn.engine.dashboards import store

#: Steps kept for one person on one dashboard, and how many of those there may be.
MOST_STEPS, MOST_KEPT = 100, 200

#: In a dashboard's settings: colours of somebody's own that no tile has any more.
OWN_COLOURS, MOST_COLOURS = "own_colours", 12

_MISSING = object()
_kept: OrderedDict[tuple[str, str], tuple[list[dict], list[dict]]] = OrderedDict()


def _snapshot(conn: duckdb.DuckDBPyConnection, dashboard_id: str) -> dict:
    d = store.load_dashboard(conn, dashboard_id)
    if d is None:
        raise KeyError(dashboard_id)
    return {"name": {"name": d["name"]}, "settings": dict(d["settings"]),
            "widgets": {w["id"]: {c: w.get(c) for c in store.WIDGET_COLUMNS} for w in d["widgets"]}}


def _colours(d: dict) -> list[str]:
    from havn.engine.dashboards import look

    own = d["settings"].get(OWN_COLOURS)
    return list(dict.fromkeys([*(c for w in d["widgets"].values() for c in look.own_colours(w["config"])),
                               *(str(c) for c in (own if isinstance(own, list) else []))]))


def own_colours(d: dict) -> list[str]:
    """The colours besides havn's own that ``d`` has or has had."""
    return _colours({"settings": d["settings"], "widgets": {w["id"]: w for w in d["widgets"]}})


def _changed(was: dict, now: dict) -> dict:
    """``{key: (before, after)}`` for what is not the same."""
    keys = [*was, *(k for k in now if k not in was)]
    return {k: (was.get(k, _MISSING), now.get(k, _MISSING)) for k in keys if was.get(k, _MISSING) != now.get(k, _MISSING)}


@contextmanager
def step(conn: duckdb.DuckDBPyConnection, dashboard_id: str, user: str) -> Iterator[None]:
    """What is written inside is one step. A step that changed nothing, or failed, is none."""
    was = _snapshot(conn, dashboard_id)
    yield
    now = _snapshot(conn, dashboard_id)
    if gone := [c for c in _colours(was) if c not in _colours(now)]:
        # One somebody mixed can be chosen again, on any tile here.
        store.update_settings(conn, dashboard_id, {OWN_COLOURS: [*gone, *(now["settings"].get(OWN_COLOURS) or [])][:MOST_COLOURS]})
        now = _snapshot(conn, dashboard_id)
    made = {part: _changed(was[part], now[part]) for part in ("name", "settings", "widgets")}
    if not any(made.values()):
        return
    done, _ = _of(dashboard_id, user)
    done.append(made)
    del done[:-MOST_STEPS]
    _kept[(dashboard_id, user)] = (done, [])
    while len(_kept) > MOST_KEPT:
        _kept.popitem(last=False)


def _of(dashboard_id: str, user: str) -> tuple[list[dict], list[dict]]:
    found = _kept.get((dashboard_id, user), ([], []))
    if (dashboard_id, user) in _kept:
        _kept.move_to_end((dashboard_id, user))
    return found


def left(dashboard_id: str, user: str) -> dict:
    """``{"undo", "redo"}``: how many steps there are each way."""
    done, undone = _of(dashboard_id, user)
    return {"undo": len(done), "redo": len(undone)}


def undo(conn: duckdb.DuckDBPyConnection, dashboard_id: str, user: str) -> bool:
    """Take the last step back. False when there is none."""
    done, undone = _of(dashboard_id, user)
    if not done:
        return False
    store.all_or_nothing(conn, lambda: _put(conn, dashboard_id, done[-1], back=True))
    undone.append(done.pop())
    return True


def redo(conn: duckdb.DuckDBPyConnection, dashboard_id: str, user: str) -> bool:
    done, undone = _of(dashboard_id, user)
    if not undone:
        return False
    store.all_or_nothing(conn, lambda: _put(conn, dashboard_id, undone[-1], back=False))
    done.append(undone.pop())
    return True


def _wanted(changes: dict, now: dict, back: bool) -> dict[Any, Any]:
    """What to write of ``changes``: the other side of each that still is as it was left."""
    out = {}
    for key, (before, after) in changes.items():
        here, there = (after, before) if back else (before, after)
        if now.get(key, _MISSING) == here:
            out[key] = there
    return out


def _put(conn: duckdb.DuckDBPyConnection, dashboard_id: str, made: dict, back: bool) -> None:
    now = _snapshot(conn, dashboard_id)
    if name := _wanted(made["name"], now["name"], back):
        store.rename(conn, dashboard_id, name["name"])
    if settings := _wanted(made["settings"], now["settings"], back):
        store.update_settings(conn, dashboard_id, {k: None if v is _MISSING else v for k, v in settings.items()})
    for widget_id, (before, after) in made["widgets"].items():
        here, there = (after, before) if back else (before, after)
        standing = now["widgets"].get(widget_id)
        if there is _MISSING:
            if standing is not None:
                store.delete_widget(conn, dashboard_id, widget_id)
        elif here is _MISSING:
            if standing is None:
                store.insert_widget(conn, dashboard_id, there, as_id=widget_id)
        elif standing is not None:
            columns = _wanted(_changed(before, after), standing, back)
            if columns:
                store.update_widget(conn, dashboard_id, widget_id, columns)
