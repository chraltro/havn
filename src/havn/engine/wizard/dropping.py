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


#: A dimension that several of what can be dropped are in.
_GROUP = re.compile(r"group|gruppe|categor|kategori|type|brand|merke", re.IGNORECASE)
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
    if not saves or not spec.get("dimensions"):
        return {**plan, "answer": {k: v for k, v in answer.items() if k != "drop"}}
    if len(spec["dimensions"]) > 1:
        plan = _by_one(plan)
        answer = plan["answer"]
        spec = answer["spec"]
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


def _by_one(plan: dict) -> dict:
    """``plan`` split by what can be dropped and by nothing else: a product, without the group it is in.

    Where the rows behind a number are found by the others too, the plan is as it was, and is sent back.
    """
    answer = plan["answer"]
    spec, drill = answer["spec"], plan.get("drill") or {}
    dims = [str(d) for d in spec["dimensions"]]
    kept = next((d for d in dims if not _GROUP.search(d)), dims[0])
    gone = [d for d in dims if d != kept]

    def without(sql: Any) -> Any:
        for d in gone if isinstance(sql, str) else ():
            is_it = rf"[\w.\"]+\s+(?:IS\s+NOT\s+DISTINCT\s+FROM|=)\s+\${re.escape(d)}\b"
            sql = re.sub(rf"\s+AND\s+{is_it}|{is_it}\s+AND\s+", " ", sql, flags=re.IGNORECASE)
        return sql

    drill = {**drill, **({"sql": without(drill["sql"])} if "sql" in drill else {}),
             **({"params": [p for p in drill["params"] if p not in gone]} if isinstance(drill.get("params"), list) else {}),
             **({"also": [{**a, "sql": without(a["sql"])} if isinstance(a, dict) and a.get("sql") else a for a in drill["also"]]}
                if isinstance(drill.get("also"), list) else {})}
    read = " ".join(str(d.get("sql") or "") for d in [drill, *(a for a in drill.get("also") or [] if isinstance(a, dict))])
    if any(re.search(rf"\${re.escape(d)}\b", read) for d in gone):
        return plan
    order = [o for o in spec.get("order_by") or [] if (str(o.get("field")) if isinstance(o, dict) else str(o).split(" ")[0]) not in gone]
    return {**plan, "answer": {**answer, "spec": {**spec, "dimensions": [kept], "order_by": order}}, **({"drill": drill} if plan.get("drill") else {})}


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


def _found(answer: dict, columns: list[str], rows: list[list], names: dict[Any, str]) -> list[_Row]:
    """The names with their numbers. Empty when the answer has no ``drop`` that can be read."""
    drop, spec = answer.get("drop"), answer.get("spec") or {}
    if not isinstance(drop, dict) or problems(drop, spec.get("metrics") or [], spec.get("dimensions") or []):
        return []
    at = {c.lower(): i for i, c in enumerate(columns)}
    try:
        label, saves = at[spec["dimensions"][0].lower()], at[drop["saves"].lower()]
        carries = at[drop["carries"].lower()] if drop.get("carries") else None
    except KeyError:
        return []
    return [_Row(str(names.get(r[label], r[label])), amount, _amount(r[carries]) if carries is not None else None, r[label])
            for r in rows if r[label] is not None and (amount := _amount(r[saves])) is not None]


def told(answer: dict, columns: list[str], rows: list[list], names: dict[Any, str], locale: str, *, count: int | None, most: int,
         unit: str | None = None, behind: Any = None, stop: bool = False) -> dict | None:
    """What :func:`openings.opening` says of an answer about losses: who loses and how much, whether to drop them, and why.

    ``count`` is how many names the question asks for, else those that lose, at most ``most``. ``behind`` is an
    :class:`openings.Behind`, which knows how many of each were sold and what each must cost. ``stop`` is whether the question is what to
    drop, which gets its yes or no before anything else. None when the numbers do not say.
    """
    from havn.engine.wizard import pricing
    from havn.engine.wizard.copy import t
    from havn.engine.wizard.openings import SAME, amount, question
    from havn.engine.wizard.splitting import costs

    found = sorted(_found(answer, columns, rows, names), key=lambda f: f.left)
    if not found:
        return None
    place = asked(answer, [f.name for f in found])
    one = found[place] if place is not None else None
    losing = [f for f in found if f.left < 0]
    shown = [one] if one else found[:count] if count else losing[:most] or found[:most]
    others = [f for f in found if f not in shown]
    unit = unit or ("kr" if locale == "nb" else "NOK")

    def money(value: Decimal) -> str:
        return amount(abs(value), unit, locale)

    def listed(rows: list[_Row]) -> str:
        parts = [f.name.replace(" ", SAME) for f in rows]
        return parts[0] if len(parts) == 1 else t("drop.and", locale, first=", ".join(parts[:-1]), last=parts[-1])

    shared = costs(answer, locale)
    # The long name of them all is for the explanation.
    fixed = t("split.some", locale) if shared == t("split.costs", locale) else shared
    sold_of = behind.sold() if behind else {}
    dead, paper = [f for f in shown if f.saves < 0], [f for f in shown if f.saves >= 0 and f.left < 0]
    top, goods = shown[0], everyone(answer, locale) == t("drop.goods", locale)
    freight = _freight(answer, locale)
    # What one of them must cost is told when it is asked about, also of one that earns money.
    prices = behind.prices([f.key for f in shown if f.left < 0 or one], freight) if behind and (paper or one) else {}

    def each_one(f: _Row) -> str | None:
        """How many were sold, what one gives and what it carries, or the two amounts of all of them where nobody knows how many."""
        units = _amount(sold_of.get(f.key))
        if units and units > 0:
            return per_unit(f, units, unit, fixed, freight, locale)
        if f.carries is None or f.saves < 0:
            return None
        return t("open.all_but" if f.left < 0 else "open.all_and", locale, name=listed([f]), amount=money(f.saves),
                 after=t("open.after_freight" if freight else "open.after_goods", locale), carried=money(f.carries), costs=fixed)

    def detail(f: _Row) -> dict | None:
        """What stands behind the name when it is pressed."""
        price, line = prices.get(f.key), each_one(f)
        lines = [line] if line else []
        if price and price.must is None:
            lines.append(t("open.rise_it" if goods else "open.rise", locale, percent=price.percent, name=listed([f])))
        written = pricing.payload(price, unit, locale)
        return {"lines": lines, "price": written} if lines or written else None

    out: dict[str, Any] = {"rows": [{"label": f.name, "value": float(f.left), "text": amount(f.left, unit, locale), "detail": detail(f)} for f in shown],
                           "rest": None, "first": None, "why": [],
                           # What is taken off is said where the numbers stand, and not only behind them.
                           "counted": t("open.counted", locale, costs=fixed) if any(f.carries for f in found) else None}
    if others and not one:
        minus = sum(f.left < 0 for f in others)
        key = "open.more" if not losing else "open.plus" if not minus else "open.minus" if minus == len(others) else "open.both"
        out["rest"] = t(key, locale, count=len(others), minus=minus, plus=len(others) - minus)

    said: list[str] = []
    if dead:
        verdict = t("open.yes", locale) if not paper else t("open.yes_some", locale, names=listed(dead))
        each, sold = dead[0], _amount(sold_of.get(dead[0].key))
        if sold and sold > 0:
            said.append(t("open.each_costs_it" if len(shown) == 1 else "open.each_costs", locale, name=listed([each]), amount=money(each.saves / sold)))
        said.append(t("open.saves_one" if len(dead) == 1 else "open.saves", locale, count=len(dead), name=listed([each]), amount=money(sum((f.saves for f in dead), Decimal(0)))))
        if paper:
            said.append(t("open.not_these", locale, names=listed(paper), costs=fixed))
    else:
        verdict = t("open.none_now" if paper and stop and len(shown) > 1 else "open.not_now" if paper else "open.no", locale)
        if paper:
            said.append(t("open.stay", locale, costs=fixed[:1].upper() + fixed[1:]))
        less = sum((f.saves for f in shown), Decimal(0))
        if less > 0:
            who = listed([top]) if len(shown) == 1 else t("open.those", locale, count=in_words(len(shown), locale))
            of = "open.short_of_them" if re.search(r",| og | and ", fixed) else "open.short_of_it"
            said.append(t(of if paper else "open.without", locale, who=who, amount=money(less)))
        if paper and len(shown) == 1 and (row := out["rows"][0]["detail"]):
            # Where it is about one of them, what to do about it is said at once.
            said += [row["price"]["said"]] if row["price"] else row["lines"][1:]
    if not losing:
        out["first"] = t("open.none", locale, total=len(found))
        ask = t("open.ask_any", locale)
    else:
        ask = t("open.ask_one", locale, name=listed([top])) if len(shown) == 1 else t("open.ask", locale)
    if stop and losing:
        out.update(first=verdict, said=" ".join(said), asked=question(answer), ask=ask)
    else:
        out["said"] = " ".join([ask, verdict, *said])

    for row in out["rows"]:
        behind_it = row["detail"] or {"lines": [], "price": None}
        written = behind_it["price"]
        if line := " ".join([*behind_it["lines"][:1], *([written["said"]] if written else [])]):
            out["why"].append(line)
    if prices:
        first = [t("price.all_without_vat", locale)] if any(p.without_vat for p in prices.values()) else []
        out["why"].append(" ".join([*first, t("open.rise_why" if not any(p.discount for p in prices.values()) else "open.rise_why_discount", locale, costs=fixed)]))
    if carried := [f for f in found if f.carries is not None]:
        if losing and all(f.saves >= 0 for f in carried):
            out["why"].append(t("drop.none_before", locale, total=len(found), costs=shared))
    return out


def in_words(count: int, locale: str) -> str:
    """The number written out, and as a figure above ten."""
    from havn.engine.wizard.figures import _NUMERALS

    return next((w for w, n in _NUMERALS[locale].items() if n == count), str(count)) if 1 < count <= 10 else str(count)


def per_unit(f: _Row, units: Decimal, unit: str, costs: str, freight: bool, locale: str) -> str:
    """How many were sold, what each one gives, and what it carries of the shared costs."""
    from havn.engine.wizard.copy import num, t
    from havn.engine.wizard.openings import SAME, amount

    each = amount(abs(f.saves / units), unit, locale)
    text = t("open.sold", locale, name=f.name.replace(" ", SAME), units=num(units, locale))
    after = t("open.after_freight" if freight else "open.after_goods", locale)
    if f.carries is None or f.saves < 0:
        return f"{text} {t('open.gives' if f.saves >= 0 else 'open.costs', locale, amount=each, after=after)}"
    return f"{text} " + t("open.gives_but" if f.left < 0 else "open.gives_and", locale, amount=each, after=after, costs=costs,
                         carried=amount(f.carries / units, unit, locale))


def _freight(answer: dict, locale: str, labels: dict[str, str] | None = None) -> bool:
    from havn.engine.wizard.copy import pick
    from havn.engine.wizard.plan import column_labels

    labels = column_labels(answer, locale) if labels is None else labels
    said = f"{labels.get(str(answer['drop']['saves']).lower())} {pick(answer.get('caveat'), locale)}"
    return bool(_FREIGHT.search(said))


def labels(answer: dict, said: dict[str, str], locale: str) -> dict[str, str]:
    """What the two amounts of an answer about losses are called, the same in every such answer: each says what is taken off.

    ``said`` are the names the language model gave them. A number of what is lost, above 0, keeps its own.
    """
    from havn.engine.wizard.copy import t
    from havn.engine.wizard.splitting import costs

    drop, metrics = answer.get("drop"), [str(m).lower() for m in (answer.get("spec") or {}).get("metrics") or []]
    if not isinstance(drop, dict) or not drop.get("saves") or not said:
        return {}
    saves, carries = str(drop["saves"]).lower(), str(drop.get("carries") or "").lower()
    after = t("open.after_freight" if _freight(answer, locale, said) else "open.after_goods", locale)
    out = {saves: t("label.earned", locale, after=after)}
    shared = costs(answer, locale)
    fixed = t("split.some", locale) if shared == t("split.costs", locale) else shared
    if carries:
        out[carries] = t("label.carried", locale, costs=fixed)
    left = [m for m in metrics if m not in (saves, carries)]
    if carries and len(left) == 1 and not _LOST.search(f"{left[0]} {said.get(left[0], '')}"):
        out[left[0]] = t("label.earned_after", locale, costs=fixed)
    return {k: v for k, v in out.items() if k in said}


_FREIGHT = re.compile(r"frakt|freight|shipping", re.IGNORECASE)
_LOST = re.compile(r"\btap|taper|loss|lose", re.IGNORECASE)


@dataclass
class _Row:
    name: str
    saves: Decimal
    carries: Decimal | None
    #: The name as it is in the data.
    key: Any

    @property
    def left(self) -> Decimal:
        """What is left when its part of the shared costs is taken off too."""
        return self.saves - (self.carries or 0)
