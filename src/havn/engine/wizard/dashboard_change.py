"""Changing a dashboard in words: what a model is told of it, the check on what came back, and carrying it out.

A change is kept as the difference to the dashboard that was read, never as a
new copy of it. It is carried out on the dashboard as it is by then, so a tile
someone else has added or changed meanwhile is not lost, and all of it in one
transaction, so a failure leaves the dashboard as it was. A tile the model
says nothing of stays: only what it names as removed is.
"""

from __future__ import annotations

import datetime as _dt
import re
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

import duckdb

from havn.engine.dashboards import forms, look, store
from havn.engine.dashboards.windows import PERIODS, valid_period
from havn.engine.wizard.copy import pick, t
from havn.engine.wizard.dashboard_sets import clean_proposal

_KINDS = {"kpi": "figure", "table": "table", "text": "text"}


# ---------------------------------------------------------------------------
# The dashboard as it stands
# ---------------------------------------------------------------------------


def tiles_of(d: dict, project_dir: Path, locale: str) -> dict[str, dict]:
    """The tiles a person sees on ``d``, by the short name the model gets for each, in reading order.

    ``shows`` is the summary of the answer behind it. SQL and text from the
    engineer view are not repeated: either can quote a value from the data.
    """
    from havn.engine.dashboards.queries import runs_query

    from havn.engine.wizard.plan import column_labels

    metrics = _metrics(project_dir)
    out: dict[str, dict] = {}
    for w in store.in_reading_order(d):
        text = w.get("widget_type") == "text" and str((w.get("config") or {}).get("content") or w.get("sql_query") or "").strip()
        if w.get("widget_type") == "filter" or not (text or runs_query(w)):
            continue
        tile = {"widget": w["id"], "title": w.get("title") or "", "shows": "", "forms": [], "steps": [], "step": None,
                "form": _KINDS.get(str(w.get("widget_type")), "chart"), "size": forms.size_of(w.get("position")),
                "rows": None, "look": look.told(w.get("config"), []), "config": look.of_config(w.get("config")), "numbers": [], "answer": None, "shape": {}}
        answer = _answer(project_dir, w)
        if answer:
            step = forms.fit_step(answer, (w.get("config") or {}).get("step"))
            title = pick(answer.get("title"), locale) or answer["slug"]
            labels = column_labels(answer, locale)
            tile.update(
                answer=answer["slug"], look=look.told(w.get("config"), forms.metrics_of(answer)), shape={k: answer.get(k) for k in ("spec", "chart", "labels")}, rows=forms.rows_of(w, answer),
                numbers=[labels.get(m.lower()) or m.replace("_", " ") for m in forms.metrics_of(answer)],
                named=bool(tile["title"]), title=tile["title"] or forms.title_rows(
                    forms.title_per(title, (answer.get("spec") or {}).get("grain"), step, locale),
                    forms.asked_rows(answer), forms.rows_of(w, answer)),
                shows=pick(answer.get("summary"), locale) or "", forms=forms.forms_for(answer, metrics),
                steps=forms.steps_for(answer), step=step,
                form=forms.fit_form(answer, forms.form_of(w, timed=bool((answer.get("spec") or {}).get("grain"))), metrics))
        elif not tile["title"]:
            tile["title"] = (str(w.get("source_ref") or "").replace("_", " ").capitalize()
                             or t("change.text_tile" if text else "change.unnamed_tile", locale))
        out[f"t{len(out) + 1}"] = tile
    return out


def _metrics(project_dir: Path) -> dict:
    """The definitions, which say whether a number can be stacked or make a pie."""
    from havn.engine.semantic import load_metrics

    return load_metrics(project_dir)[0]


def _answer(project_dir: Path, widget: dict) -> dict | None:
    from havn.engine.wizard import answers

    if store.source_of(widget) != "answer":
        return None
    try:
        return answers.load_answer(project_dir, str(widget.get("source_ref") or ""))
    except KeyError:
        return None


def told(d: dict, tiles: dict[str, dict]) -> dict:
    """The dashboard as the model gets it: names and settings, no numbers."""
    fields = ("title", "shows", "numbers", "form", "forms", "step", "steps", "size", "rows", "look")
    return {"title": d["name"], "period": (d.get("settings") or {}).get("period"),
            "tiles": [{"id": k, **{f: tile[f] for f in fields}} for k, tile in tiles.items()]}


# ---------------------------------------------------------------------------
# The difference
# ---------------------------------------------------------------------------


def unchanged(d: dict, tiles: dict[str, dict]) -> dict:
    """A change that does nothing yet. ``was`` is what the user was shown."""
    shown = [tile["widget"] for tile in tiles.values()]
    return {"was": {tile["widget"]: tile for tile in tiles.values()}, "order": shown, "remove": [], "edits": {},
            "title": None, "period": None, "note": "", "refused": []}


def read_change(raw: dict, d: dict, tiles: dict[str, dict], offered: dict[str, dict], max_new: int,
                locale: str) -> tuple[dict, list[dict], list[str]]:
    """What the model answered as ``(change, tiles to add, questions there was no room for)``."""
    got = clean_proposal(raw, offered, max_new, present=tiles)
    change = {**unchanged(d, tiles), "order": [], "note": got["note"]}
    added = []
    for item in got["items"]:
        if "tile" not in item:
            change["order"].append(item["id"])
            added.append(item)
            continue
        tile = tiles[item["tile"]]
        change["order"].append(tile["widget"])
        edit: dict[str, Any] = {}
        for field, allowed in (("form", tile["forms"]), ("step", tile["steps"]), ("size", forms.SIZES)):
            wanted = item[field]
            if wanted in (None, tile[field]):
                continue
            if wanted in allowed:
                edit[field] = wanted
            else:
                change["refused"].append(tile["title"])
        if item["rows"] not in (None, tile.get("rows")):
            if tile.get("answer") and edit.get("form", tile["form"]) in ("bars", "pie", "table"):
                edit["rows"] = item["rows"]
            else:
                change["refused"].append(tile["title"])
        if item["look"]:
            edit["look"] = item["look"]
        if item["title"] and item["title"] != tile["title"]:
            edit["title"] = item["title"]
        elif "step" in edit and tile.get("named"):
            # A name of its own does not follow the length of time by itself.
            title = forms.title_per(tile["title"], tile["step"], edit["step"], locale)
            edit.update({"title": title} if title != tile["title"] else {})
        if edit:
            change["edits"][tile["widget"]] = edit
    named = {str(i) for i in raw.get("remove") or []}
    # One that is named both ways stays: the user can ask again, and a tile that is gone is gone.
    change["remove"] = [tile["widget"] for k, tile in tiles.items() if k in named and tile["widget"] not in change["order"]]
    if got["title"] and got["title"] != d["name"]:
        change["title"] = got["title"]
    period = raw.get("period")
    if period and period != (d.get("settings") or {}).get("period") and valid_period(period):
        change["period"] = period
    change["refused"] = list(dict.fromkeys(change["refused"]))
    return change, added, got["suggestions"]


def settle_looks(change: dict, settle) -> list[str]:
    """Turn what was said of each tile's look into settings; returns why some of it is not done.

    ``settle`` is ``(tile, what was said, form) -> (settings, reasons)``. What a tile has already is no change.
    """
    out: list[str] = []
    for widget, edit in list(change["edits"].items()):
        if "look" not in edit:
            continue
        tile = change["was"][widget]
        settings, why = settle(tile, edit.pop("look"), edit.get("form", tile["form"]))
        out += why
        if settings := look.news(settings, tile["config"]):
            edit["look"] = settings
        elif not edit:
            del change["edits"][widget]
    return out


def order_after(change: dict, added: list[str]) -> list[str]:
    """Every tile the user will see, in order: widget ids, and ``added``'s for those to come."""
    stays = [w for w in change["was"] if w not in change["remove"]]
    return store.placed([*stays, *added], change["order"])


def moved(change: dict) -> set[str]:
    """The tiles that change places with the others, not those that only close a gap."""
    was = [w for w in change["was"] if w not in change["remove"]]
    now = order_after(change, [])
    same = {was[b.a + i] for b in SequenceMatcher(None, was, now, autojunk=False).get_matching_blocks() for i in range(b.size)}
    return set(was) - same


def does_something(change: dict) -> bool:
    return bool(change["remove"] or change["edits"] or change["title"] or change["period"] or moved(change))


def said(change: dict, added: dict[str, tuple[str, str]], locale: str) -> list[list[str]]:
    """``[tile, what happens to it]`` for each tile the change touches, in the order they will stand; removed ones last.

    ``added`` has the title of each tile to come by its id, and how it is shown.
    """
    rows, order, away = [], order_after(change, list(added)), moved(change)
    for at, w in enumerate(order):
        if w in added:
            title, what = added[w][0], [added[w][1]]
        else:
            title, edit = change["was"][w]["title"], change["edits"].get(w) or {}
            what = [t("change.form", locale, form=t(f"form.{edit['form']}", locale).lower())] if "form" in edit else []
            if "step" in edit:
                what.append(t("change.step", locale, step=t(f"step.{edit['step']}", locale)))
            if "size" in edit:
                what.append(t(f"change.{edit['size']}", locale))
            if "rows" in edit:
                what.append(t("change.rows", locale, rows=edit["rows"]))
            what += look.said(edit.get("look") or {}, change["was"][w].get("shape") or {}, locale)
            if "title" in edit:
                what.append(t("change.title", locale, title=edit["title"]))
        # A new tile stands last unless something else is said.
        if w in away or (w in added and any(x not in added for x in order[at:])):
            what.append(t("change.first", locale) if at == 0 else t("change.last", locale) if at == len(order) - 1
                        else t("change.place", locale, at=at + 1))
        if what:
            rows.append([title, ". ".join(what)])
    return rows + [[change["was"][w]["title"], t("change.removed", locale)] for w in change["remove"]]


_MONTHS = {
    "nb": "januar februar mars april mai juni juli august september oktober november desember".split(),
    "en": "January February March April May June July August September October November December".split(),
}


def month_name(day: _dt.date, locale: str) -> str:
    return _MONTHS.get(locale, _MONTHS["en"])[day.month - 1]


def period_words(period: str, locale: str) -> str:
    if period in PERIODS:
        return t(f"period.{period}", locale)
    months = _MONTHS.get(locale, _MONTHS["en"])
    if m := re.fullmatch(r"(\d{4})-(\d{2})", period):
        period = f"{months[int(m[2]) - 1]} {m[1]}"
    elif m := re.fullmatch(r"(\d{4})-Q([1-4])", period):
        period = t("period.quarter", locale, quarter=m[2], year=m[1])
    elif "_" in period:
        first, last = ((int(d[8:]), months[int(d[5:7]) - 1], d[:4]) for d in period.split("_"))
        period = t("period.dates", locale, first=f"{first[0]}{'.' if locale == 'nb' else ''} {first[1]} {first[2]}",
                   last=f"{last[0]}{'.' if locale == 'nb' else ''} {last[1]} {last[2]}")
    return t("period.other", locale, period=period)


# ---------------------------------------------------------------------------
# Carrying it out
# ---------------------------------------------------------------------------


def has_room(d: dict, change: dict, adding: int) -> bool:
    stays = [w for w in d["widgets"] if store.source_of(w) == "answer" and w["id"] not in change["remove"]]
    return len(stays) + adding <= store.MAX_ANSWER_TILES


def carry_out(conn: duckdb.DuckDBPyConnection, project_dir: Path, dashboard_id: str, change: dict, added: list[dict], *,
              asked: list[str], ideas: list[str], user: str) -> list[str]:
    """Write the change to the dashboard as it is now; returns the titles of tiles it was about that someone has removed.

    ``added`` are ``{"id", "answer", "form", "size", "step", "rows", "look"}`` with the saved answer. ``asked`` are the suggested
    questions that have their tile now, ``ideas`` those to suggest from here on. Raises KeyError when the dashboard is
    gone and DashboardError when it is full.
    """
    return store.all_or_nothing(
        conn, lambda: _write(conn, project_dir, dashboard_id, change, added, asked, ideas, user))


def _write(conn, project_dir: Path, dashboard_id: str, change: dict, added: list[dict], asked: list[str],
           ideas: list[str], user: str) -> list[str]:
    d = store.load_dashboard(conn, dashboard_id)
    if d is None:
        raise KeyError(dashboard_id)
    here = {w["id"]: w for w in d["widgets"]}
    if not has_room(d, change, len(added)):
        raise store.DashboardError("full")
    gone = [change["was"][w]["title"] for w in change["edits"] if w not in here]
    # The size goes with the places, and those are written once, at the end.
    lay_out_again = False
    for widget_id, edit in change["edits"].items():
        w = here.get(widget_id)
        if w is None:
            continue
        columns = _columns(project_dir, w, edit)
        if columns:
            store.update_widget(conn, dashboard_id, widget_id, columns)
        lay_out_again |= "size" in edit
    for widget_id in change["remove"]:
        if widget_id in here:
            store.delete_widget(conn, dashboard_id, widget_id)
            # A page an engineer laid out keeps the places it has.
            lay_out_again |= bool(d["settings"].get("simple"))
    ids = {}
    for item in added:
        now = store.load_dashboard(conn, dashboard_id)
        ids[item["id"]] = store.add_answer(conn, now, item["answer"], form=item["form"], size=item["size"], step=item["step"],
                                              rows=item.get("rows"), settings=item.get("look"))

    now = store.load_dashboard(conn, dashboard_id)
    standing = {w["id"]: w for w in store.in_reading_order(now)}
    for widget_id, edit in change["edits"].items():
        if widget_id in standing and "size" in edit:
            place = standing[widget_id]["position"]
            standing[widget_id]["position"] = {**place, "w": forms.WIDTH[edit["size"]]}
    order = store.placed(list(standing), [ids.get(i, i) for i in change["order"]])
    if lay_out_again or order != list(standing):
        store.save_order(conn, dashboard_id, [standing[i] for i in order])

    if change["title"]:
        store.rename(conn, dashboard_id, change["title"])
    known = d["settings"].get("suggestions")
    kept = [s for s in (known if isinstance(known, list) else []) if s not in asked]
    settings: dict[str, Any] = {"suggestions": [*kept, *(i for i in ideas if i not in kept)]}
    if change["period"]:
        settings["period"] = change["period"]
    store.update_settings(conn, dashboard_id, settings)
    store.touch(conn, dashboard_id, user)
    return gone


def _columns(project_dir: Path, widget: dict, edit: dict) -> dict:
    """The stored columns of ``widget`` that ``edit`` changes, held against the answer as it is now."""
    out: dict[str, Any] = {}
    if "title" in edit:
        out["title"] = edit["title"]
    answer = _answer(project_dir, widget)
    was = config = widget.get("config") or {}
    if answer and edit.get("form") in forms.forms_for(answer, _metrics(project_dir)):
        out["widget_type"], out["chart_type"] = forms.stored_as(edit["form"])
        config = forms.with_form(config, edit["form"])
    if answer and edit.get("step") in forms.steps_for(answer):
        config = store.with_step(config, answer, edit["step"])
    if answer and "rows" in edit:
        config = store.with_rows(config, edit["rows"])
    if "look" in edit:
        config = look.merged(config, edit["look"])
    if config != was:
        out["config"] = config
    return out
