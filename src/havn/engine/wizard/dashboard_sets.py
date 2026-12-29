"""Dashboards havn puts together: the ready sets, and the check on what a model proposed.

Plain data and plain code. The dashboards themselves are kept and read by
:mod:`havn.engine.dashboards`.
"""

from __future__ import annotations

import datetime as _dt
import re
from dataclasses import dataclass
from typing import Any

from havn.engine.dashboards.forms import FORMS, MAX_ROWS, SIZES, STEPS
from havn.engine.dashboards.store import MAX_TITLE

MAX_SUGGESTIONS = 8
MAX_SUGGESTION = 200


# ---------------------------------------------------------------------------
# Ready sets
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ReadySet:
    id: str
    title: dict
    #: ``(ready question, form, size)`` in reading order.
    items: tuple[tuple[str, str, str], ...]
    #: Without these the set would not be what its name says.
    needs: tuple[str, ...] = ()


#: A set names more than a workspace may have the data for. What is missing is left out.
SETS = (
    ReadySet("profitability", {"nb": "Lønnsomhet", "en": "Profitability"}, (
        ("gross_margin_per_month", "column", "wide"),
        ("cost_growth", "bars", "small"),
        ("revenue_per_month", "line", "wide"),
        ("margin_per_product_group_month", "bars", "small"),
    ), needs=("gross_margin_per_month",)),
    ReadySet("money", {"nb": "Penger inn og ut", "en": "Money in and out"}, (
        ("bank_balance_per_month", "line", "wide"),
        ("outstanding_per_customer", "figure", "small"),
        ("overdue_per_customer", "bars", "small"),
        ("days_late_per_customer", "bars", "small"),
    ), needs=("bank_balance_per_month",)),
    ReadySet("webshop", {"nb": "Nettbutikk og regnskap", "en": "Webshop and books"}, (
        ("margin_per_product_group_month", "bars", "small"),
        ("revenue_per_month", "column", "wide"),
        ("gross_margin_per_month", "line", "wide"),
        ("revenue_per_customer_month", "bars", "small"),
    ), needs=("margin_per_product_group_month",)),
    ReadySet("sales", {"nb": "Salg og kunder", "en": "Sales and customers"}, (
        ("revenue_per_month", "column", "wide"),
        ("outstanding_per_customer", "figure", "small"),
        ("revenue_per_customer_month", "bars", "small"),
        ("overdue_per_customer", "bars", "small"),
    ), needs=("revenue_per_month",)),
)

#: A set with one number in it is that number, not a dashboard.
MIN_SET_ITEMS = 2


def offered_sets(available: set[str]) -> list[tuple[ReadySet, list[tuple[str, str, str]]]]:
    """The sets worth offering, each with the items ``available`` ready questions cover."""
    out = []
    for s in SETS:
        items = [i for i in s.items if i[0] in available]
        if len(items) >= MIN_SET_ITEMS and set(s.needs) <= available:
            out.append((s, items))
    return out


# ---------------------------------------------------------------------------
# What a model proposed
# ---------------------------------------------------------------------------

MAX_PROPOSED = 8
MAX_QUESTION = 600
MAX_NOTE = 400


#: What a number counts, as far as it decides whether it is the one asked for.
UNITS = ("money", "percent", "count")
_UNIT_WORDS = {"%": "percent", "prosent": "percent", "percent": "percent", "nok": "money", "kr": "money", "kroner": "money",
               "sek": "money", "dkk": "money", "eur": "money", "usd": "money", "gbp": "money"}


def unit_kind(unit: str | None) -> str | None:
    """``percent`` or ``money``; None when it is something else or nothing says it."""
    return _UNIT_WORDS.get(str(unit or "").strip().lower())


def unfit(known: dict, tile: dict) -> bool:
    """Whether an answer that is there differs from what the model was asked for: another unit, a length of time it
    cannot be shown per, or a period it does not reach although the data does.

    ``known`` may have ``unit`` and ``reach``, a function of two dates that says whether the answer holds them.
    """
    unit, asked = unit_kind(known.get("unit")), tile.get("unit")
    if asked in ("money", "percent") and unit and unit != asked:
        return True
    if asked == "count" and unit:
        return True
    if tile.get("step") in STEPS and tile["step"] not in known["steps"]:
        return True
    first, last = (_as_day(tile.get(k)) for k in ("from", "to"))
    return bool((first or last) and known.get("reach") and not known["reach"](first, last))


def _as_day(text: Any) -> _dt.date | None:
    try:
        return _dt.date.fromisoformat(str(text)[:10])
    except ValueError:
        return None


def _line(text: Any, most: int) -> str:
    return " ".join(text.split())[:most] if isinstance(text, str) else ""


def _own_name(text: Any, taken: set[str]) -> str:
    """A name for the files of a new answer that no other tile of the proposal has."""
    base = re.sub(r"[^a-z0-9]+", "_", str(text or "").lower()).strip("_")[:40].strip("_") or "tile"
    base = base if base[0].isalpha() else f"tile_{base}"
    name, n = base, 2
    while name in taken:
        name, n = f"{base}_{n}", n + 1
    taken.add(name)
    return name


def clean_proposal(raw: dict, offered: dict[str, dict], max_new: int, present: dict[str, dict] | None = None) -> dict:
    """The model's proposal held against what it was offered.

    ``offered`` maps an item id to ``{"forms", "form", "steps", ...}``. An id
    that was not offered is dropped unless it came with a question, a second
    mention of the same item or question too. An item that is not what was asked
    for (:func:`unfit`) gives way to the question. A form the data cannot take
    becomes the one havn would pick, and what is over the limits is cut: a
    question too many is kept as a suggestion to ask later. ``present`` are the
    tiles of a dashboard that is being changed: one of those comes back as
    ``{"tile": id, ...}`` with what was said of it, for the caller to check. A
    number that takes the place of one of those has its id in ``instead``. One
    that another answer says in another way has that one's id in ``or``.
    """
    items: list[dict] = []
    ideas: list[str] = []
    names: set[str] = set()
    for tile in raw.get("tiles") or []:
        if not isinstance(tile, dict):
            continue
        item_id, question = tile.get("id"), _line(tile.get("question"), MAX_QUESTION)
        form, step, size = tile.get("form"), tile.get("step"), tile.get("size")
        # What the look is worth is told when the answer it is for is known.
        look = {k: v for k, v in (tile.get("look") or {}).items() if v is not None} or None
        rows = tile.get("rows") if isinstance(tile.get("rows"), int) and 0 < tile["rows"] <= MAX_ROWS else None
        if isinstance(item_id, str) and item_id in (present or {}):
            if not any(i.get("tile") == item_id for i in items):
                items.append({"tile": item_id, "title": _line(tile.get("title"), MAX_TITLE), "form": form, "step": step,
                              "size": size, "rows": rows, "look": look})
            continue
        size = size if size in SIZES else None
        took = tile.get("instead_of")
        took = {"instead": took, "own_title": _line(tile.get("title"), MAX_TITLE)} if took in (present or {}) else {}
        new = [i for i in items if "tile" not in i]
        if isinstance(item_id, str) and item_id in offered and not (question and unfit(offered[item_id], tile)):
            known = offered[item_id]
            step = step if step in known["steps"][1:] else None
            if len(new) < MAX_PROPOSED and not any(i["id"] == item_id and i["step"] == step for i in new):
                items.append({"id": item_id, "form": form if form in known["forms"] else known["form"], "asked_form": form, "step": step,
                              "size": size, "rows": rows, "look": look, **took,
                              **({"or": other} if (other := tile.get("or")) in offered and other != item_id else {})})
        elif question and not any(i.get("question") == question for i in new):
            if len(new) >= MAX_PROPOSED or sum("question" in i for i in new) >= max_new:
                ideas.append(question[:MAX_SUGGESTION])
                continue
            items.append({**new_item(question, names, tile.get("name"), tile.get("title")),
                          "form": form if form in FORMS else None, "step": step if step in STEPS else None, "size": size,
                          "rows": rows, "look": look, **took})
    return {"title": _line(raw.get("title"), MAX_TITLE), "items": items, "suggestions": ideas[:MAX_SUGGESTIONS],
            "note": _line(raw.get("note"), MAX_NOTE)}


def new_item(question: str, names: set[str], name: Any = None, title: Any = None) -> dict:
    """A number that has to be made. ``names`` holds the names given so far, and gets this one's."""
    own = _own_name(name or question, names)
    return {"id": f"new:{len(names)}", "question": question, "name": own,
            "title": _line(title, MAX_TITLE) or question[:MAX_TITLE], "form": None, "step": None, "size": None}
