"""Undo and redo for a dashboard, many steps back: one history, whichever view a change was made in and whoever made it.

A step is kept as the difference it made: the name, the filters, the settings,
and the columns of each widget before and after. Taking it back puts only
those back, and only where they still are as the step left them. A step that
was made in the other view, or by somebody else, is not taken back unseen: it
is named first, and taken back when the person asks for it. The steps are kept
in ``_havn.dashboard_steps``, so a restart takes none of them away.

Every change has a number, ``rev``. A page says which it has seen, and a change
to something that was changed from another page after that is refused with both
versions (:mod:`havn.engine.clash`). Where things stand is not compared: two
tiles that were moved by two people both end up on the page.
"""

from __future__ import annotations

import json
from contextlib import contextmanager
from typing import Any, Iterator

import duckdb

from havn.engine import clash
from havn.engine.dashboards import layout, store

#: Steps kept for one dashboard.
MOST_STEPS = 100

#: The two places a dashboard is changed from.
SIMPLE, ENGINEER = "simple", "engineer"

#: In a dashboard's settings: colours of somebody's own that no tile has any more.
OWN_COLOURS, MOST_COLOURS = "own_colours", 12

#: Settings that are no step of their own: a saved view is deleted where it was saved, and a name is taken off by hand.
_NOT_STEPS = ("saved_views", store.CHECKED)

_MISSING = object()
#: How "was not there" is written down.
_NOT_THERE = {"havn": "missing"}
_PARTS = ("about", "settings", "widgets")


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
    """What is written inside is one step. A step that changed nothing, or failed, is none.

    Raises :class:`havn.engine.clash.Clash`, with everything as it was, when somebody else has changed the same since the page read it.
    """
    with clash.one_at_a_time(f"dashboard/{dashboard_id}"):
        was = _snapshot(conn, dashboard_id)
        yield
        now = _snapshot(conn, dashboard_id)
        _refuse_a_clash(conn, dashboard_id, was, now)
        if gone := [c for c in _colours(was) if c not in _colours(now)]:
            # One somebody mixed can be chosen again, on any tile here.
            store.update_settings(conn, dashboard_id, {OWN_COLOURS: [*gone, *(now["settings"].get(OWN_COLOURS) or [])][:MOST_COLOURS]})
            now = _snapshot(conn, dashboard_id)
        made = {part: _changed(was[part], now[part]) for part in _PARTS}
        if any(made.values()):
            _keep(conn, dashboard_id, {**made, "view": view, "what": _what(made)}, user)


# ---------------------------------------------------------------------------
# Kept in the warehouse
# ---------------------------------------------------------------------------


def _written(step: dict) -> str:
    sides = {part: {k: [_NOT_THERE if v is _MISSING else v for v in pair] for k, pair in step[part].items()} for part in _PARTS}
    return json.dumps({**step, **sides}, default=str)


def _read(text: str, who: str, page: str | None, seq: int) -> dict:
    step = json.loads(text)
    for part in _PARTS:
        step[part] = {k: tuple(_MISSING if v == _NOT_THERE else v for v in pair) for k, pair in step[part].items()}
    return {**step, "what": tuple(step["what"]), "who": who, "page": page, "seq": seq}


def _next(conn: duckdb.DuckDBPyConnection, dashboard_id: str) -> tuple[int, int]:
    seq, rev = conn.execute("SELECT coalesce(max(seq), 0), coalesce(max(rev), 0) FROM _havn.dashboard_steps WHERE dashboard_id = ?",
                            [dashboard_id]).fetchone()
    return seq + 1, rev + 1


def _keep(conn: duckdb.DuckDBPyConnection, dashboard_id: str, step: dict, user: str) -> None:
    seq, rev = _next(conn, dashboard_id)
    # What had been taken back cannot be made again once something else is done.
    conn.execute("DELETE FROM _havn.dashboard_steps WHERE dashboard_id = ? AND (undone OR seq <= ?)", [dashboard_id, seq - MOST_STEPS])
    conn.execute("INSERT INTO _havn.dashboard_steps (dashboard_id, seq, rev, undone, who, page, step) VALUES (?, ?, ?, false, ?, ?, ?)",
                 [dashboard_id, seq, rev, user, clash.page.get().id, _written(step)])


def _last(conn: duckdb.DuckDBPyConnection, dashboard_id: str, undone: bool) -> dict | None:
    """The step that is next to be taken back, or to be made again."""
    row = conn.execute(f"SELECT step, who, page, seq FROM _havn.dashboard_steps WHERE dashboard_id = ? AND undone = ? "
                       f"ORDER BY seq {'ASC' if undone else 'DESC'} LIMIT 1", [dashboard_id, undone]).fetchone()
    return _read(*row) if row else None


# ---------------------------------------------------------------------------
# Two people at once
# ---------------------------------------------------------------------------

#: Where a widget stands. Two that were moved are both moved.
_PLACES = ("position", "sort_order")


def _fields(changes: dict) -> dict[tuple, tuple[Any, Any]]:
    """What was changed, one by one: ``{(part, widget, field): (before, after)}``. A widget's settings are told apart."""
    out: dict[tuple, tuple[Any, Any]] = {("about", None, k): v for k, v in changes["about"].items()}
    out.update({("settings", None, k): v for k, v in changes["settings"].items()
                if k not in (store.PLACES, layout.ARRANGED, OWN_COLOURS, "suggestions")})
    for widget_id, (before, after) in changes["widgets"].items():
        if before is _MISSING or after is _MISSING:
            out[("widgets", widget_id, "there")] = (before is not _MISSING, after is not _MISSING)
            continue
        for column, (one, other) in _changed(before, after).items():
            if column in _PLACES:
                continue
            if isinstance(one, dict) and isinstance(other, dict):
                out.update({("widgets", widget_id, f"{column}.{k}"): v for k, v in _changed(one, other).items()})
            else:
                out[("widgets", widget_id, column)] = (one, other)
    return out


def _since(conn: duckdb.DuckDBPyConnection, dashboard_id: str, asking: clash.Page | None = None) -> list[tuple[dict, bool, Any]]:
    """``(step, taken back, when)`` for what has been done from another page and this one has not seen, the oldest first."""
    asking = asking or clash.page.get()
    if asking.seen is None:
        return []
    rows = conn.execute("SELECT step, who, page, seq, undone, made_at FROM _havn.dashboard_steps WHERE dashboard_id = ? AND rev > ? "
                        "AND page IS DISTINCT FROM ? ORDER BY rev", [dashboard_id, asking.seen, asking.id]).fetchall()
    return [(_read(*row[:4]), row[4], row[5]) for row in rows]


def _refuse_a_clash(conn: duckdb.DuckDBPyConnection, dashboard_id: str, was: dict, now: dict) -> None:
    others = _since(conn, dashboard_id)
    if not others:
        return
    mine = _fields({part: _changed(was[part], now[part]) for part in _PARTS})
    theirs = {k: (step, at) for step, _, at in others for k in _fields(step)}
    # What two agree on is no clash.
    both = [k for k in mine if k in theirs]
    token = str(_next(conn, dashboard_id)[1] - 1)
    if not both or clash.page.get().over == token:
        return
    _put_back(conn, dashboard_id, was, now)
    step, at = max((theirs[k] for k in both), key=lambda s: s[1])
    changes = [{"what": field, "of": _called(was, now, widget), "theirs": _shown(mine[(part, widget, field)][0]),
                "yours": _shown(mine[(part, widget, field)][1])} for part, widget, field in both]
    raise clash.Clash(changes, called(conn, step["who"]), at.astimezone(), token)


def _shown(value: Any) -> Any:
    return None if value is _MISSING else value


def _called(was: dict, now: dict, widget: str | None) -> str | None:
    return ((was["widgets"].get(widget) or now["widgets"].get(widget) or {}).get("title") or None) if widget else None


def _put_back(conn: duckdb.DuckDBPyConnection, dashboard_id: str, was: dict, now: dict) -> None:
    made = {part: _changed(was[part], now[part]) for part in _PARTS}
    store.all_or_nothing(conn, lambda: _put(conn, dashboard_id, made, back=True))


# ---------------------------------------------------------------------------
# What a step was
# ---------------------------------------------------------------------------

_SETTINGS = {"pages": "pages", "theme": "look", "canvasBgColor": "look", "darkMode": "look", "showFooters": "look", "period": "period",
             "suggestions": "suggestions", store.PLACES: "moved", layout.ARRANGED: None,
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


def called(conn: duckdb.DuckDBPyConnection, username: str) -> str:
    """The name ``username`` goes by on the pages of others."""
    row = conn.execute("SELECT display_name FROM _havn.users WHERE username = ?", [username]).fetchone()
    return (row[0] if row else None) or username


def left(conn: duckdb.DuckDBPyConnection, dashboard_id: str, locale: str = "en", titles: dict[str, str] | None = None,
         asking: clash.Page | None = None) -> dict:
    """``{"undo", "redo"}``, how many steps there are each way, and in words what the next one is.

    ``rev`` is the number of the last change. ``others`` says what somebody else has done that the page has not seen.
    """
    undo_, redo_, rev = conn.execute(
        "SELECT count(*) FILTER (NOT undone), count(*) FILTER (undone), coalesce(max(rev), 0) FROM _havn.dashboard_steps WHERE dashboard_id = ?",
        [dashboard_id]).fetchone()
    out: dict[str, Any] = {"undo": undo_, "redo": redo_, "rev": rev}
    if undo_ and (step := _last(conn, dashboard_id, False)):
        out["undo_what"] = words(step, locale, titles)
    if redo_ and (step := _last(conn, dashboard_id, True)):
        out["redo_what"] = words(step, locale, titles)
    if others := _since(conn, dashboard_id, asking):
        step, undone, _ = others[-1]
        out["others"] = {"who": called(conn, step["who"]), "what": words(step, locale, titles), "undone": undone}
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
    return _go(conn, dashboard_id, user, view, sure, back=True)


def redo(conn: duckdb.DuckDBPyConnection, dashboard_id: str, user: str, view: str = SIMPLE, *, sure: bool = False) -> dict | None:
    return _go(conn, dashboard_id, user, view, sure, back=False)


def _go(conn: duckdb.DuckDBPyConnection, dashboard_id: str, user: str, view: str, sure: bool, *, back: bool) -> dict | None:
    """Take the last step back, or make it again. Raises :class:`Elsewhere` when it was made in the other view or by
    somebody else and the caller has not said that it is meant. ``stands`` says that some of it had been changed since."""
    with clash.one_at_a_time(f"dashboard/{dashboard_id}"):
        step = _last(conn, dashboard_id, undone=not back)
        if step is None:
            return None
        if not sure and (step["view"] != view or step["who"] != user):
            raise Elsewhere(step)
        stands = store.all_or_nothing(conn, lambda: _put(conn, dashboard_id, step, back))
        conn.execute("UPDATE _havn.dashboard_steps SET undone = ?, rev = ?, page = ?, made_at = current_timestamp WHERE dashboard_id = ? AND seq = ?",
                     [back, _next(conn, dashboard_id)[1], clash.page.get().id, dashboard_id, step["seq"]])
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
