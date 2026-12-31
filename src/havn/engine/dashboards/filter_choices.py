"""The filters of a dashboard: what they can be set to, what they start with, and the ones that stand on the page."""

from __future__ import annotations

import datetime as dt
import logging
import re
from typing import Any

import duckdb

from havn.engine.dashboards.queries import EMPTY, FilterValueError, declared_filter_types, normalize_filter_value
from havn.engine.dashboards.widget import config_of
from havn.engine.governed_query import GovernedQueryError, QueryIdentity, run_governed_query
from havn.engine.report_charts.text import date_text
from havn.engine.utils import quote_identifier, quote_relation

logger = logging.getLogger("havn.dashboards")

MOST = 1000
#: How a filter is drawn: a list that opens, a button for each, a list that is open, or a range with two handles.
SHOWN = ("menu", "buttons", "list", "slider")
#: What a date filter can start with that moves with the days.
RELATIVE = ("last_7", "last_30", "this_month", "this_quarter", "this_year")
#: The size of one on the page, by how it is drawn, in the columns and rows of the engineer view.
_SIZE = {"menu": (6, 2), "buttons": (8, 2), "list": (6, 5), "slider": (8, 2)}
_TABLE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*){1,2}")


def options(conn: duckdb.DuckDBPyConnection, chosen: dict, identity: QueryIdentity) -> list[str]:
    """What the list of the filter ``chosen`` holds: its own list, or what its saved query gives. Raises GovernedQueryError."""
    if chosen.get("options"):
        return [str(o) for o in chosen["options"]][:MOST]
    sql = str(chosen.get("options_sql") or "").strip()
    if not sql:
        return []
    got = run_governed_query(conn, sql, identity, row_cap=MOST, timeout_s=30, task_label="dashboard:filter-options")
    return [EMPTY if row[0] is None else str(row[0]) for row in got["rows"] if row]


def extent(conn: duckdb.DuckDBPyConnection, chosen: dict, identity: QueryIdentity) -> dict[str, Any]:
    """``{low, high}`` of the column a range is about, as ``identity`` may read it. Empty when that cannot be told."""
    table, column = str(chosen.get("table") or ""), str(chosen.get("column") or "").rsplit(".", 1)[-1]
    if chosen.get("type") not in ("date_range", "number_range") or not column or not _TABLE.fullmatch(table):
        return {}
    kind = "DATE" if chosen["type"] == "date_range" else "DOUBLE"
    of, where = quote_identifier(column), quote_relation(table)
    try:
        got = run_governed_query(conn, f"SELECT TRY_CAST(min({of}) AS {kind}), TRY_CAST(max({of}) AS {kind}) FROM {where}", identity,
                                 row_cap=1, timeout_s=30, task_label="dashboard:filter-options")
    except GovernedQueryError as e:
        logger.info("How far a filter goes could not be read: %s", e)
        return {}
    low, high = got["rows"][0] if got["rows"] else (None, None)
    return {} if low is None or high is None else {"low": str(low)[:10] if kind == "DATE" else low, "high": str(high)[:10] if kind == "DATE" else high}


def _relative(name: str, today: dt.date) -> dict[str, str]:
    start = {"last_7": today - dt.timedelta(days=7), "last_30": today - dt.timedelta(days=30), "this_month": today.replace(day=1),
             "this_quarter": today.replace(month=(today.month - 1) // 3 * 3 + 1, day=1), "this_year": today.replace(month=1, day=1)}[name]
    return {"from": start.isoformat(), "to": today.isoformat()}


def starting(filters: list | None, today: dt.date) -> dict[str, Any]:
    """``{column: value}`` the dashboard opens with. A value that does not fit its filter is passed over."""
    out: dict[str, Any] = {}
    for column, kind in declared_filter_types(filters).items():
        start = next((f.get("start") for f in filters or [] if isinstance(f, dict) and f.get("column") == column), None)
        if kind == "date_range" and start in RELATIVE:
            start = _relative(start, today)
        try:
            value = normalize_filter_value(kind, start, column)
        except FilterValueError:
            continue
        if value is not None:
            out[column] = value
    return out


def emptied(given: dict | None) -> dict[str, None]:
    """The columns somebody has emptied, which is another thing than not saying anything about them."""
    return {c: None for c, v in (given or {}).items() if v in (None, "", [])}


def unseen(conn: duckdb.DuckDBPyConnection, filters: list | None, chosen: dict[str, Any], identity: QueryIdentity) -> set[str]:
    """The columns where ``chosen`` holds a name that ``identity`` may not read, so that the page does not tell it."""
    out = set()
    for f in filters or []:
        if not isinstance(f, dict) or not f.get("start") or f.get("column") not in chosen or f.get("type") not in ("dropdown", "multi_select", "text") or f.get("options"):
            continue
        if f["type"] == "text" or not str(f.get("options_sql") or "").strip():
            if identity.on_page:
                out.add(f["column"])
            continue
        value = chosen[f["column"]]
        try:
            there = set(options(conn, f, identity))
        except GovernedQueryError:
            there = set()
        if not {str(v) for v in (value if isinstance(value, list) else [value])} <= there:
            out.add(f["column"])
    return out


_WORDS = {
    "is": {"nb": "{label}: {value}", "en": "{label}: {value}"},
    "span": {"nb": "{a} til {b}", "en": "{a} to {b}"},
    "since": {"nb": "fra {a}", "en": "from {a}"},
    "until": {"nb": "til {b}", "en": "up to {b}"},
    "more": {"nb": " og {count} til", "en": " and {count} more"},
    "yes": {"nb": "ja", "en": "yes"},
    "no": {"nb": "nei", "en": "no"},
    "empty": {"nb": "tom", "en": "empty"},
    "hidden": {"nb": "skjult for deg", "en": "hidden from you"},
}


def in_words(of: dict, value: Any, locale: str) -> str:
    """``Region: North`` for a filter that is set to ``value``. None is a value the reader may not see."""
    lang = "nb" if locale == "nb" else "en"

    def one(v: Any) -> str:
        if of.get("type") == "date_range":
            try:
                return date_text(dt.datetime.fromisoformat(str(v)[:10]), "day", lang)
            except ValueError:
                return str(v)
        if isinstance(v, bool):
            return _WORDS["yes" if v else "no"][lang]
        if isinstance(v, (int, float)):
            text = f"{v:,.2f}".rstrip("0").rstrip(".")
            return text.replace(",", "\u00a0").replace(".", ",") if lang == "nb" else text
        if v == EMPTY:
            return _WORDS["empty"][lang]
        # The choices are text, also those of a column of yes and no.
        return _WORDS["yes" if v.lower() == "true" else "no"][lang] if str(v).lower() in ("true", "false") else str(v)

    if value is None:
        said = _WORDS["hidden"][lang]
    elif isinstance(value, dict):
        low, high = (value.get(k) for k in (("from", "to") if of.get("type") == "date_range" else ("min", "max")))
        word = "span" if low is not None and high is not None else "since" if high is None else "until"
        said = _WORDS[word][lang].format(a=one(low), b=one(high))
    else:
        some = value if isinstance(value, list) else [value]
        said = ", ".join(one(v) for v in some[:5]) + (_WORDS["more"][lang].format(count=len(some) - 5) if len(some) > 5 else "")
    return _WORDS["is"][lang].format(label=of.get("label") or of.get("column") or "", value=said)


def on_page(d: dict, widget: dict) -> dict | None:
    """The filter that ``widget`` draws on the page, or None when it is not there any more."""
    if widget.get("widget_type") != "filter":
        return None
    about = config_of(widget).get("filter")
    return next((f for f in d.get("filters") or [] if isinstance(f, dict) and f.get("id") == about and f.get("column")), None)


def put(conn: duckdb.DuckDBPyConnection, d: dict, filters: list[dict]) -> list[dict]:
    """The filters as they are stored, after their widgets are put on the page or taken away from it.

    ``place`` of a filter is ``"page"`` or ``"strip"``, ``page_id`` where it goes, and ``ignored_by`` the widgets that do
    not follow it. They are kept with the widgets. ``d`` is the dashboard before.
    """
    from havn.engine.dashboards import layout, look, store

    kept, place, ignored = [], {}, {}
    for f in filters:
        if not isinstance(f, dict):
            continue
        rest = {k: v for k, v in f.items() if k not in ("place", "page_id", "ignored_by")}
        if rest.get("shown") not in SHOWN:
            rest.pop("shown", None)
        kept.append(rest)
        place[rest.get("id")] = (f.get("place"), f.get("page_id"))
        if isinstance(f.get("ignored_by"), list) and rest.get("column"):
            ignored[rest["column"]] = {str(w) for w in f["ignored_by"]}
    pages = layout.pages_of(d)
    stands = [(config_of(w).get("filter"), layout.page_of(w, pages), w["id"]) for w in d["widgets"] if w.get("widget_type") == "filter"]
    # One that is given another page leaves the one it is on.
    moved = {about for about, (where, page) in place.items()
             if where == "page" and any(p["id"] == page for p in pages) and page not in {p for a, p, _ in stands if a == about}}
    gone = [w for about, _, w in stands if about not in place or place[about][0] == "strip" or about in moved]
    drawn = {about for about, _, w in stands if w not in gone}
    for widget_id in gone:
        store.delete_widget(conn, d["id"], widget_id)
    if gone:
        store.keep_flowing(conn, d)
    beside: list[str] = []
    for f in kept:
        where, page = place[f.get("id")]
        if where != "page" or f.get("id") in drawn or not f.get("column"):
            continue
        w, h = _SIZE[f.get("shown") or "menu"]
        now = store.in_simple_view(store.load_dashboard(conn, d["id"]))
        # On the same ground as the others.
        ground = look.of_page(d["widgets"]).get("bgColor")
        beside.append(store.add_widget(conn, now, {"widget_type": "filter", "config": {"filter": f["id"], **({"bgColor": ground} if ground else {})}, "position": {"x": 1, "y": 1, "w": w, "h": h}},
                                       page=page, beside=beside[-1:]))
    for w in d["widgets"]:
        if w["id"] in gone or w.get("widget_type") == "filter":
            continue
        config = config_of(w)
        was = config.get("ignores") if isinstance(config.get("ignores"), dict) else {}
        now = [c for c in was.get("filters") or [] if c not in ignored] + [c for c, by in ignored.items() if w["id"] in by]
        if sorted(now) != sorted(was.get("filters") or []):
            rest = {k: v for k, v in was.items() if k != "filters"}
            store.update_widget(conn, d["id"], w["id"], {"config": {**{k: v for k, v in config.items() if k != "ignores"},
                                                                    **({"ignores": {**rest, **({"filters": now} if now else {})}} if now or rest else {})}})
    return kept
