"""Undo and redo for a dashboard, many steps back: one history, whichever view a change was made in and whoever made it.

A step is kept as the difference it made: the name, the filters, the settings,
and the columns of each widget before and after. Taking it back puts only
those back, and only where they still are as the step left them. A step that
was made in the other view, or by somebody else, is not taken back unseen: it
is named first, and taken back when the person asks for it. Steps are kept in
memory for as long as the server runs.
"""

from __future__ import annotations

from collections import OrderedDict
from contextlib import contextmanager
from typing import Any, Iterator

import duckdb

from havn.engine.dashboards import layout, store

#: Steps kept for one dashboard, and how many of those there may be.
MOST_STEPS, MOST_KEPT = 100, 200

#: The two places a dashboard is changed from.
SIMPLE, ENGINEER = "simple", "engineer"

#: In a dashboard's settings: colours of somebody's own that no tile has any more.
OWN_COLOURS, MOST_COLOURS = "own_colours", 12

#: Settings that are no step of their own: a saved view is deleted where it was saved, and a name is taken off by hand.
_NOT_STEPS = ("saved_views", store.CHECKED)

_MISSING = object()
_kept: OrderedDict[str, tuple[list[dict], list[dict]]] = OrderedDict()


class Elsewhere(Exception):
    """The next step was made in the other view or by somebody else. ``step`` is the step."""

    def __init__(self, step: dict) -> None:
        super().__init__("made elsewhere")
        self.step = step


def _snapshot(conn: duckdb.DuckDBPyConnection, dashboard_id: str) -> dict:
    d = store.load_dashboard(conn, dashboard_id)
    if d is None:
        raise KeyError(dashboard_id)
    return {"about": {"name": d["name"], "description": d.get("description"), "filters": d.get("filters")},
            "settings": {k: v for k, v in d["settings"].items() if k not in _NOT_STEPS},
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
def step(conn: duckdb.DuckDBPyConnection, dashboard_id: str, user: str, view: str = SIMPLE) -> Iterator[None]:
    """What is written inside is one step. A step that changed nothing, or failed, is none."""
    was = _snapshot(conn, dashboard_id)
    yield
    now = _snapshot(conn, dashboard_id)
    if gone := [c for c in _colours(was) if c not in _colours(now)]:
        # One somebody mixed can be chosen again, on any tile here.
        store.update_settings(conn, dashboard_id, {OWN_COLOURS: [*gone, *(now["settings"].get(OWN_COLOURS) or [])][:MOST_COLOURS]})
        now = _snapshot(conn, dashboard_id)
    made = {part: _changed(was[part], now[part]) for part in ("about", "settings", "widgets")}
    if not any(made.values()):
        return
    done, _ = _of(dashboard_id)
    done.append({**made, "who": user, "view": view, "what": _what(made)})
    del done[:-MOST_STEPS]
    _kept[dashboard_id] = (done, [])
    while len(_kept) > MOST_KEPT:
        _kept.popitem(last=False)


def _of(dashboard_id: str) -> tuple[list[dict], list[dict]]:
    if dashboard_id in _kept:
        _kept.move_to_end(dashboard_id)
    return _kept.get(dashboard_id, ([], []))


# ---------------------------------------------------------------------------
# What a step was
# ---------------------------------------------------------------------------

_SETTINGS = {"pages": "pages", "theme": "look", "canvasBgColor": "look", "darkMode": "look", "showFooters": "look", "period": "period",
             "suggestions": "suggestions", "front": "front", "front_dates": "front", store.PLACES: "moved", layout.ARRANGED: None,
             OWN_COLOURS: None}


def _what(made: dict) -> tuple[str, str | None, str | None]:
    """``(what kind of change, the name of the widget it was about, its source when it has no name)``."""
    came = [w for w, (before, _) in made["widgets"].items() if before is _MISSING]
    went = [w for w, (_, after) in made["widgets"].items() if after is _MISSING]
    changed = {w: _changed(before, after) for w, (before, after) in made["widgets"].items() if w not in came and w not in went}

    def called(widget_id: str) -> tuple[str | None, str | None]:
        before, after = made["widgets"][widget_id]
        w = before if after is _MISSING else after
        return w.get("title") or None, w.get("source_ref") if w.get("source") == "answer" else None

    if "pages" in made["settings"]:
        return ("pages", None, None)
    if came or went:
        only = [*came, *went]
        kind = "changed" if came and went else "added" if came else "removed"
        return (kind, *called(only[0])) if len(only) == 1 else (kind, None, None)
    places = {store.PLACES: made["settings"].get(store.PLACES)} if store.PLACES in made["settings"] else {}
    shaped = {w: c for w, c in changed.items() if set(c) - {"position", "sort_order"}}
    if shaped:
        w = next(iter(shaped))
        kind = "renamed" if set(shaped[w]) == {"title"} else "changed"
        return (kind, *called(w)) if len(shaped) == 1 else ("changed", None, None)
    if changed or places:
        sized = [w for w, c in changed.items() if "position" in c and any(
            layout.number(c["position"][0], k, 0) != layout.number(c["position"][1], k, 0) for k in ("w", "h"))]
        moved = [w for w, c in changed.items() if "position" in c]
        if made["settings"].get(layout.ARRANGED):
            return ("moved", None, None)
        if len(sized) == 1:
            return ("resized", *called(sized[0]))
        return ("moved", *called(moved[0])) if len(moved) == 1 else ("moved", None, None)
    if "name" in made["about"]:
        return ("name", None, None)
    if "filters" in made["about"]:
        return ("filters", None, None)
    kinds = list(dict.fromkeys(k for s in made["settings"] if (k := _SETTINGS.get(s, "settings"))))
    return (kinds[0] if len(kinds) == 1 else "settings", None, None)


def words(step: dict, locale: str, titles: dict[str, str] | None = None) -> str:
    """A step in a few words, such as ``Width of Sales per month``. ``titles`` are the answers' own, by slug."""
    from havn.engine.wizard.copy import t

    kind, name, source = step["what"]
    name = name or (titles or {}).get(source or "")
    return t(f"step.{kind}_named", locale, title=name) if name and kind in ("added", "removed", "changed", "renamed", "moved", "resized") else t(f"step.{kind}", locale)


def left(dashboard_id: str, locale: str = "en", titles: dict[str, str] | None = None) -> dict:
    """``{"undo", "redo"}``, how many steps there are each way, and in words what the next one is."""
    done, undone = _of(dashboard_id)
    out: dict[str, Any] = {"undo": len(done), "redo": len(undone)}
    if done:
        out["undo_what"] = words(done[-1], locale, titles)
    if undone:
        out["redo_what"] = words(undone[-1], locale, titles)
    return out


# ---------------------------------------------------------------------------
# Back and forth
# ---------------------------------------------------------------------------


def asked(step: dict, way: str, user: str, locale: str, titles: dict[str, str] | None = None) -> str:
    """What to say before a step that was made elsewhere is taken back: what it was, where and by whom."""
    from havn.engine.wizard.copy import t

    where = t(f"steps.in_{step['view']}", locale)
    where = where if step["who"] == user else t("steps.by", locale, who=step["who"], where=where)
    return t(f"steps.elsewhere_{way}", locale, where=where, what=words(step, locale, titles))


def told(step: dict, way: str, locale: str, titles: dict[str, str] | None = None) -> str:
    """What to say when ``step`` has been taken back or made again."""
    from havn.engine.wizard.copy import t

    said = t("steps.undone" if way == "undo" else "steps.redone", locale, what=words(step, locale, titles))
    return f"{said} {t('steps.stands', locale)}" if step["stands"] else said


def undo(conn: duckdb.DuckDBPyConnection, dashboard_id: str, user: str, view: str = SIMPLE, *, sure: bool = False) -> dict | None:
    """Take the last step back; returns the step with ``stands``, or None when there is none. See :func:`_go`."""
    done, undone = _of(dashboard_id)
    return _go(conn, dashboard_id, done, undone, user, view, sure, back=True)


def redo(conn: duckdb.DuckDBPyConnection, dashboard_id: str, user: str, view: str = SIMPLE, *, sure: bool = False) -> dict | None:
    done, undone = _of(dashboard_id)
    return _go(conn, dashboard_id, undone, done, user, view, sure, back=False)


def _go(conn: duckdb.DuckDBPyConnection, dashboard_id: str, here: list[dict], there: list[dict], user: str, view: str,
        sure: bool, *, back: bool) -> dict | None:
    """Move the last step of ``here`` over to ``there``. Raises :class:`Elsewhere` when it was made in the other view or by
    somebody else and the caller has not said that it is meant. ``stands`` says that some of it had been changed since."""
    if not here:
        return None
    step = here[-1]
    if not sure and (step["view"] != view or step["who"] != user):
        raise Elsewhere(step)
    stands = store.all_or_nothing(conn, lambda: _put(conn, dashboard_id, step, back))
    there.append(here.pop())
    return {**step, "stands": stands}


def _wanted(changes: dict, now: dict, back: bool) -> tuple[dict[Any, Any], bool]:
    """What to write of ``changes``, the other side of each that still is as it was left, and whether any was not."""
    out, stands = {}, False
    for key, (before, after) in changes.items():
        here, there = (after, before) if back else (before, after)
        if now.get(key, _MISSING) == here:
            out[key] = there
        elif now.get(key, _MISSING) != there:
            stands = True
    return out, stands


def _put(conn: duckdb.DuckDBPyConnection, dashboard_id: str, made: dict, back: bool) -> bool:
    now = _snapshot(conn, dashboard_id)
    about, stands = _wanted(made["about"], now["about"], back)
    if "name" in about:
        store.rename(conn, dashboard_id, about["name"])
    if rest := {k: v for k, v in about.items() if k != "name"}:
        store.update_about(conn, dashboard_id, rest)
    settings, kept = _wanted(made["settings"], now["settings"], back)
    stands |= kept
    if settings:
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
            columns, kept = _wanted(_changed(before, after), standing, back)
            stands |= kept
            if columns:
                store.update_widget(conn, dashboard_id, widget_id, columns)
        else:
            stands = True
    return stands
