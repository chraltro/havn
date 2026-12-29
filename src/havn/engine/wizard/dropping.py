"""What a company saves by dropping something: the answer to "what do we lose money on".

``answer.drop`` in a plan::

    {"saves": "contribution", "carries": "shared_costs", "about": null, "split": {...}}

``saves`` is the metric with only what disappears together with the product:
sales, less the purchase price and the freight. ``carries`` is what it is made
to carry of rent, wages and other shared costs, which stay whatever is
dropped. ``about`` is the one thing a question is about, as it was written.
``split`` is how the shared costs are divided (:mod:`splitting`).

The sentences are put together here and not by a language model: whether to
drop something follows from the numbers, and a loss on paper that is made of
rent is not a reason to.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from havn.engine.wizard.parts import SourceMap

_KEYS = {"saves", "carries", "about", "split"}


def problems(drop: Any, metrics: list[str], dimensions: list[str]) -> list[str]:
    """Why a plan's ``answer.drop`` cannot be used."""
    if drop is None:
        return []
    if not isinstance(drop, dict) or set(drop) - _KEYS:
        return [f"answer.drop must be an object with {', '.join(sorted(_KEYS))}."]
    out = []
    known = {m.lower() for m in metrics}
    if str(drop.get("saves") or "").lower() not in known:
        out.append("answer.drop.saves must be one of the metrics in spec.metrics.")
    if drop.get("carries") is not None and (str(drop["carries"]).lower() not in known
                                            or str(drop["carries"]).lower() == str(drop.get("saves")).lower()):
        out.append("answer.drop.carries must be another of the metrics in spec.metrics, or null.")
    if len(dimensions) != 1:
        out.append("answer.drop needs one dimension in spec: what can be dropped, such as the product.")
    if drop.get("about") is not None and not isinstance(drop["about"], str):
        out.append("answer.drop.about must be the name the question uses, or null.")
    return out


def everyone(answer: dict, locale: str) -> str:
    """What the names in the answer are together: the products, or all of them."""
    from havn.engine.wizard.copy import t

    dim = str(((answer.get("spec") or {}).get("dimensions") or [""])[0])
    return t("drop.goods" if re.search(r"product|produkt|vare|item|sku", dim, re.IGNORECASE) else "drop.everyone", locale)


def _amount(value: Any) -> Decimal | None:
    return Decimal(str(value)) if isinstance(value, (int, float, Decimal)) and not isinstance(value, bool) else None


#: The number the server adds itself: what is left when the shared costs are taken off too.
AFTER = "after_shared_costs"


def fitted(plan: dict, locale: str, sources: SourceMap | None = None) -> dict:
    """``plan`` with an ``answer.drop`` that can be used, and with the result after the shared costs beside the two it is made of.

    What the numbers mean follows from their formulas, so nothing here is worth
    asking the language model about again: a metric that is in the plan's files
    but not in the answer is taken in, and a ``drop`` that fits nothing is left out.
    ``sources`` tells what the columns are worked out from.
    """
    from havn.engine.wizard.copy import t

    answer = plan.get("answer") or {}
    spec, drop = answer.get("spec") or {}, answer.get("drop")
    if drop is None:
        return plan
    entries = {str(e.get("name")).lower(): (f, e) for f in plan.get("files") or [] if isinstance(f, dict) for e in _entries(f)}
    metrics = [str(m) for m in spec.get("metrics") or []]
    known = {**{n: str(e["name"]) for n, (_, e) in entries.items()}, **{m.lower(): m for m in metrics}}
    given = drop if isinstance(drop, dict) else {}
    saves, carries = (known.get(str(given.get(k) or "").lower()) for k in ("saves", "carries"))
    if not saves or len(spec.get("dimensions") or []) != 1:
        return {**plan, "answer": {k: v for k, v in answer.items() if k != "drop"}}
    carries, after = None if carries == saves else carries, None
    drop = {"saves": saves, "carries": carries, "about": given["about"] if isinstance(given.get("about"), str) else None,
            **({"split": given["split"]} if carries and given.get("split") is not None else {})}
    metrics += [m for m in (saves, carries) if m and m not in metrics]
    labels, files = answer.get("labels"), plan.get("files") or []
    if carries and saves.lower() in entries and carries.lower() in entries:
        (file, one), (_, other) = entries[saves.lower()], entries[carries.lower()]
        both = _columns(one) | _columns(other)
        after = next((n for n in [*metrics, *known.values()] if n not in (saves, carries) and n.lower() in entries
                      and (both <= _columns(entries[n.lower()][1]) or _taken_off(sources, entries[n.lower()][1], one, other))), None)
        alike = all(one.get(k) == other.get(k) for k in ("model", "filters"))
        if not after and alike and both and AFTER not in known:
            after = AFTER
            entry = {**one, "name": after, "description": "What is left when the shared costs are taken off too",
                     "measure": f"({one['measure']}) - ({other['measure']})"}
            files = [_with_entry(f, entry) if f is file else f for f in files]
            if isinstance(labels, dict):
                word = t("drop.after", locale)
                labels = ({k: {**v, after: t("drop.after", k)} for k, v in labels.items()} if labels and all(isinstance(v, dict) for v in labels.values())
                          else {**labels, after: word})
        if after and after not in metrics:
            metrics.append(after)
    order = spec.get("order_by") or []
    if after and metrics[0] == saves and str(order[0] if order else "").lower() in ("", saves.lower(), f"{saves} asc".lower()):
        # Those that lose money when everything is counted are the ones the question is about.
        order = [f"{after} asc"]
    answer = {**answer, "spec": {**spec, "metrics": metrics, "order_by": order}, "drop": drop, **({"labels": labels} if labels is not None else {})}
    return {**plan, "answer": answer, "files": files}


def _taken_off(sources: SourceMap | None, entry: dict, one: dict, other: dict) -> bool:
    """Whether ``entry`` adds up a column of the same model that is worked out from all the one and the other are."""
    if sources is None or any(entry.get(k) != of.get(k) for of in (one, other) for k in ("model", "filters")):
        return False
    mine, model = _columns(entry), str(entry.get("model")).lower()
    if len(mine) != 1 or not re.fullmatch(r"\s*SUM\s*\(\s*\w+\s*\)\s*", entry["measure"], re.IGNORECASE):
        return False

    def behind(of: dict) -> set[tuple[str, str]]:
        return {o for c in _columns(of) for o in sources.origins(model, c)}

    parts = [behind(one), behind(other)]
    return all(parts) and parts[0] | parts[1] <= behind(entry)


def _entries(f: dict) -> list[dict]:
    from havn.engine.wizard.changes import _metric_entries

    return [e for e in _metric_entries(f) if e.get("name") and isinstance(e.get("measure"), str)]


def _with_entry(f: dict, entry: dict) -> dict:
    import yaml

    from havn.engine.wizard.changes import _metric_entries

    return {**f, "content": yaml.safe_dump({"metrics": [*_metric_entries(f), entry]}, sort_keys=False, allow_unicode=True)}


def _columns(entry: dict) -> set[str]:
    from havn.engine.wizard.parts import columns_in, expression

    tree = expression(entry["measure"])
    return set(columns_in(tree)) if tree is not None else set()


def names_one(answer: dict, value: Any) -> bool:
    """Whether ``value``, the first in the answer's order, is a loss to put a name on. The lowest of what all bring something in is none."""
    drop, metrics = answer.get("drop"), (answer.get("spec") or {}).get("metrics") or [None]
    if not isinstance(drop, dict) or str(drop.get("saves")).lower() != str(metrics[0]).lower():
        return True
    amount = _amount(value)
    return amount is not None and amount < 0


def asked(answer: dict, names: list[str]) -> int | None:
    """The place in ``names`` of the one thing the question is about, as it was written; None when it is about all of them."""
    drop = answer.get("drop")
    about = str(drop.get("about") or "").strip().casefold() if isinstance(drop, dict) else ""
    if not about:
        return None
    folded = [n.casefold() for n in names]
    return next((i for i, n in enumerate(folded) if n == about), next((i for i, n in enumerate(folded) if about in n or n in about), None))


def alike(answer: dict, columns: list[str], rows: list[list]) -> bool:
    """Whether the numbers of a ``drop`` are of the same rows. Costs of sales nobody can put a product on have no
    contribution beside them, and the two sums under the columns are then of different things."""
    drop = answer.get("drop")
    if not isinstance(drop, dict):
        return True
    at = [i for i, c in enumerate(columns) if c.lower() in {str(drop.get(k)).lower() for k in ("saves", "carries") if drop.get(k)}]
    return all(len({row[i] is None for i in at}) < 2 for row in rows)


def said(answer: dict, columns: list[str], rows: list[list], names: dict[Any, str], locale: str) -> dict | None:
    """``{"text", "short", "lead"}``: whether to drop it and what stays, the same without a list of names, and the name and number to stand largest.

    ``rows`` are those of the answer in the period of the page, and ``names``
    what a name is shown as when that is something else. ``lead`` is left out
    where the answer's own order says it, and None where there is nobody to
    name. None when the numbers do not say.
    """
    from havn.engine.wizard.copy import t
    from havn.engine.wizard.figures import say
    from havn.engine.wizard.splitting import costs

    drop, spec = answer.get("drop"), answer.get("spec") or {}
    if not isinstance(drop, dict) or problems(drop, spec.get("metrics") or [], spec.get("dimensions") or []):
        return None
    at = {c.lower(): i for i, c in enumerate(columns)}
    try:
        label, saves, first = at[spec["dimensions"][0].lower()], at[drop["saves"].lower()], at[str(spec["metrics"][0]).lower()]
        carries = at[drop["carries"].lower()] if drop.get("carries") else None
    except KeyError:
        return None
    found = [_Row(str(names.get(r[label], r[label])), amount, _amount(r[carries]) if carries is not None else None, _amount(r[first]))
             for r in rows if r[label] is not None and (amount := _amount(r[saves])) is not None]
    if not found:
        return None

    def money(value: Decimal) -> str:
        return say(abs(value).quantize(Decimal(1)), "kr" if locale == "nb" else "NOK", locale) or ""

    all_of_them, shared = everyone(answer, locale), costs(answer, locale)
    place = asked(answer, [f.name for f in found])
    one = found[place] if place is not None else None
    losing = sorted((f for f in found if f.saves < 0), key=lambda f: f.saves)
    worst = min(found, key=lambda f: f.saves)
    paper = sorted((f for f in found if f.after is not None and f.after < 0), key=lambda f: f.after or 0)
    # The answer is itself the result after the shared costs, or the loss, which is the same with the other sign.
    own = saves != first and all(f.after is not None and f.first is not None and abs(abs(f.first) - abs(f.after)) < 1 for f in found)

    def listed(rows: list[_Row]) -> str:
        parts = [t("drop.with", locale, name=f.name, amount=money(f.after or Decimal(0))) for f in rows]
        return parts[0] if len(parts) == 1 else t("drop.and", locale, first=", ".join(parts[:-1]), last=parts[-1])

    def on_paper(rows: list[_Row], short: bool = False, what: str = shared) -> str:
        key = "drop.paper_one" if len(rows) == 1 else "drop.paper_count" if short else "drop.paper_few" if len(rows) <= NAMED else "drop.paper_many"
        text = t(key, locale, count=len(rows), name=rows[0].name, amount=money(rows[0].after or Decimal(0)), everyone=all_of_them, costs=what,
                 names=listed(rows if len(rows) <= NAMED else rows[:3]))
        return f"{text} " + (t("drop.stay_and_lose", locale, name=rows[0].name, amount=money(rows[0].saves)) if rows[0].saves > 0 else t("drop.stay", locale))

    def whole(short: bool) -> str:
        if one:
            return about_one(one)
        if losing:
            text = t("drop.some", locale, count=len(losing), total=len(found), name=worst.name, amount=money(worst.saves))
            if rest := [f for f in paper if f not in losing]:
                return f"{text} {on_paper(rest, short)}"
            return f"{text} {t('drop.stay_whatever', locale, costs=shared[:1].upper() + shared[1:])}" if paper else text
        if paper:
            return on_paper(paper, short) if own else (
                t("drop.none_before", locale, total=len(found), costs=shared) + " " + on_paper(paper, short, t("split.they", locale)))
        return t("drop.none_after" if carries is not None else "drop.none", locale, total=len(found), name=worst.name, amount=money(worst.saves),
                 everyone=all_of_them, costs=shared)

    def about_one(one: _Row) -> str:
        text = t("drop.this_one" if one.saves < 0 else "drop.not_this_one", locale, name=one.name, amount=money(one.saves))
        if one.saves >= 0 and one in paper:
            return text + " " + t("drop.this_paper", locale, name=one.name, amount=money(one.after or Decimal(0)), everyone=all_of_them, costs=shared)
        if one.carries:
            return text + " " + t("drop.shared", locale, name=one.name, amount=money(one.carries))
        return text

    told = {"text": whole(False), "short": whole(True)}
    if one:
        return {**told, "lead": {"label": one.name, "value": one.first if one.first is not None else one.saves}}
    if saves != first:
        return told
    return {**told, "lead": {"label": worst.name, "value": worst.saves} if worst.saves < 0 else None}


#: So many that lose money are named with their amounts. Of more, the three that lose the most.
NAMED = 4


@dataclass
class _Row:
    name: str
    saves: Decimal
    carries: Decimal | None
    #: The answer's first number, which stands beside the name.
    first: Decimal | None

    @property
    def after(self) -> Decimal | None:
        return self.saves - self.carries if self.carries is not None else None
