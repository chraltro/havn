"""Dashboards havn puts together: the ready sets, and the check on what a model proposed.

Plain data and plain code. The dashboards themselves are kept and read by
:mod:`havn.engine.dashboards`.
"""

from __future__ import annotations

from dataclasses import dataclass

from havn.engine.dashboards.store import MAX_TITLE

MAX_SUGGESTIONS = 2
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


def clean_proposal(raw: dict, offered: dict[str, dict]) -> dict:
    """The model's proposal held against what it was offered.

    ``offered`` maps an item id to ``{"forms", "form", ...}``. An id that was
    not offered is dropped, a second mention of the same one too, a form the
    data cannot take becomes the one havn would pick, and what is over the
    limits is cut. Suggested questions are kept as plain text only.
    """
    items: list[dict] = []
    for item in raw.get("items") or []:
        item_id = item.get("id") if isinstance(item, dict) else None
        if not isinstance(item_id, str) or item_id not in offered or any(i["id"] == item_id for i in items):
            continue
        known = offered[item_id]
        form = item.get("form")
        items.append({"id": item_id, "form": form if form in known["forms"] else known["form"]})
    ideas: list[str] = []
    for text in raw.get("new_questions") or []:
        text = " ".join(str(text).split())[:MAX_SUGGESTION] if isinstance(text, str) else ""
        if text and text not in ideas:
            ideas.append(text)
    title = " ".join(str(raw.get("title") or "").split())[:MAX_TITLE]
    return {"title": title, "items": items[:MAX_PROPOSED], "suggestions": ideas[:MAX_SUGGESTIONS]}
