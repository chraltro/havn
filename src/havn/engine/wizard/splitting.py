"""How shared costs are divided between products: one way, so that two questions never give two losses.

A row carries its month's shared costs times what it sold that month, divided
by all income in the books that month. What is sold outside the products in the
answer carries its own part, so the products never carry more than their share.

The language model gets the SQL that gives each month's rate (:func:`offer`) and
says in ``answer.drop.split`` what it used::

    {"month": "order_month", "sales": "sales", "costs": "lønn og husleie", "accounts": "5000-5499, 6300-6319", "own": null}

:func:`problems` holds that against the question, and :func:`measure` works out
every row's part anew from the books. ``own`` is the words of somebody who wants
another way. They are kept with the company's own rules (:func:`keep`).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Callable

from havn.engine.rounding import rounded
from havn.engine.wizard import rules

LEDGER = "bronze.acc_ledger_posting"
_NEEDS = {"posting_date", "account_number", "amount"}
KEYS = {"month", "sales", "costs", "accounts", "own"}

#: All costs that are no product's own. The purchase of goods is below 5000, and finance and tax are above.
_ALL = (5000, 7999)
#: What people call the costs they name, and the accounts of it in the Norwegian chart: wages with holiday pay, pension
#: and payroll tax, and the rent of premises.
_NAMED = (
    (re.compile(r"\b(lønn|lønns\w*|lønnin\w*|personalkost\w*|wages?|salar(?:y|ies)|payroll)\b", re.IGNORECASE), (5000, 5499)),
    (re.compile(r"\b(husleie\w*|leie|rent)\b", re.IGNORECASE), (6300, 6319)),
)
_FREIGHT = re.compile(r"frakt|freight|shipping", re.IGNORECASE)
_PIECES = re.compile(r"\s*(?:,|;|&|\+|\bog\b|\band\b)\s*", re.IGNORECASE)
#: A row may be this many kroner off in a month: every line of an order is rounded.
ROUNDING = 1


def named(text: str, groups: list[dict]) -> list[tuple[int, int]]:
    """The accounts of the costs ``text`` names. A group of the company's own counts before the usual one."""
    found = [r for g in groups if re.search(rf"\b{re.escape(g['name'])}\b", text, re.IGNORECASE) for r in rules.ranges(g["accounts"]) or []]
    own = " ".join(g["name"] for g in groups)
    found += [r for pattern, r in _NAMED if pattern.search(text) and not pattern.search(own)]
    return sorted(set(found))


def _every_one(costs: str, groups: list[dict]) -> bool:
    return all(named(piece, groups) for piece in _PIECES.split(costs.strip()) if piece)


def everything(chart: list[dict], freight: bool) -> list[tuple[int, int]]:
    """All shared costs. With ``freight`` the products have carried their own already, and it is left out."""
    out, start = [], _ALL[0]
    for number in sorted(a["number"] for a in chart if freight and _ALL[0] <= a["number"] <= _ALL[1] and _FREIGHT.search(a["name"])):
        if start < number:
            out.append((start, number - 1))
        start = number + 1
    return [*out, (start, _ALL[1])]


def written(accounts: list[tuple[int, int]]) -> str:
    return ", ".join(str(a) if a == b else f"{a}-{b}" for a, b in accounts)


def _where(accounts: list[tuple[int, int]]) -> str:
    return "(" + " OR ".join(f"account_number BETWEEN {a} AND {b}" for a, b in accounts) + ")"


def _months(accounts: list[tuple[int, int]]) -> str:
    """The SQL that gives the shared costs and the income of each month."""
    income = "-SUM(CASE WHEN account_number BETWEEN 3000 AND 3999 THEN amount ELSE 0 END)"
    return (f"SELECT CAST(date_trunc('month', posting_date) AS DATE) AS month, "
            f"CAST(SUM(CASE WHEN {_where(accounts)} THEN amount ELSE 0 END) AS DOUBLE) AS costs, CAST({income} AS DOUBLE) AS income "
            f"FROM {LEDGER} GROUP BY 1 HAVING {income} > 0")


def rate(accounts: list[tuple[int, int]]) -> str:
    """The SQL that gives the shared costs of each month for one krone of income."""
    income = "-SUM(CASE WHEN account_number BETWEEN 3000 AND 3999 THEN amount ELSE 0 END)"
    return (f"SELECT CAST(date_trunc('month', posting_date) AS DATE) AS month, "
            f"CAST(SUM(CASE WHEN {_where(accounts)} THEN amount ELSE 0 END) AS DOUBLE) / CAST({income} AS DOUBLE) AS rate "
            f"FROM {LEDGER} GROUP BY 1 HAVING {income} > 0")


def offer(project_dir: Path | None, columns: dict[str, set[str]], chart: list[dict], question: str) -> dict | None:
    """``{"accounts", "rate"}`` for the question, with ``own_way`` when the company has chosen another. None without books."""
    if not _NEEDS <= {c.lower() for c in columns.get(LEDGER, set())}:
        return None
    freight = any(_FREIGHT.search(c) for table, has in columns.items() if table != LEDGER for c in has)
    accounts = named(question, rules.load(project_dir)["groups"]) or everything(chart, freight)
    own = own_way(project_dir)
    return {"accounts": written(accounts), "rate": rate(accounts), **({"own_way": own} if own else {})}


def problems(plan: dict, offered: dict | None, said: list[str], groups: list[dict], chart: list[dict], usual: bool = False) -> list[str]:
    """What is wrong with how a plan divides the shared costs, before anything is calculated.

    ``usual`` is whether the answer is being changed in words, which can be back to the usual way.
    """
    drop = (plan.get("answer") or {}).get("drop") or {}
    if not offered or not drop.get("carries"):
        return []
    split = drop.get("split")
    if not isinstance(split, dict) or set(split) - KEYS:
        return [f"answer.drop.split must say how the shared costs are divided: an object with {', '.join(sorted(KEYS))}."]
    words = " ".join(" ".join(s.split()).casefold() for s in said if s)

    def theirs(text: Any) -> bool:
        return isinstance(text, str) and bool(text.strip()) and " ".join(text.split()).casefold() in words

    own = split.get("own")
    if own is not None and not theirs(own):
        return ["answer.drop.split.own must be the user's own words, as they are written, or null."]
    if own is None and "own_way" in offered and not usual:
        return ["The company divides shared costs in a way of its own: do as shared_costs.own_way says, and copy its words into answer.drop.split.own."]
    out = [] if own else [f"answer.drop.split.{k} must name the column of the model behind {drop['carries']} that holds {what}."
           for k, what in (("month", "the month"), ("sales", "the sales")) if not isinstance(split.get(k), str) or not split[k].isidentifier()]
    accounts = rules.ranges(str(split.get("accounts") or ""))
    if not accounts:
        return [*out, 'answer.drop.split.accounts must be the accounts that were counted, such as "5000-5499, 6300".']
    costs = split.get("costs")
    if costs is not None and not theirs(costs):
        return [*out, "answer.drop.split.costs must be words of the question that name which costs, as they are written, or null."]
    numbers = {a["number"] for a in chart} or {n for a, b in accounts for n in (a, b)}

    def held(of: list[tuple[int, int]]) -> set[int]:
        return {n for n in numbers if any(a <= n <= b for a, b in of)}

    wanted, got = held(rules.ranges(offered["accounts"]) or []), held(accounts)
    if costs is None or _every_one(costs, groups):
        if wanted != got:
            out.append(f"the shared costs must be those of the accounts {offered['accounts']}, as shared_costs has them.")
    elif held(named(costs, groups)) - got:
        out.append(f"the shared costs must have the accounts {written(named(costs, groups))} among them, which the question names.")
    return out


def measure(run: Callable[[str], list], answer: dict, metrics: dict) -> dict | None:
    """``{"off", "rows", "share"}``: how many rows carry another part than theirs, and the products' share of the costs.

    None for an answer that does not say how, or that is divided in a way of the user's own.
    """
    drop = answer.get("drop") or {}
    split, metric = drop.get("split") or {}, metrics.get(drop.get("carries"))
    accounts = rules.ranges(str(split.get("accounts") or ""))
    dims = (answer.get("spec") or {}).get("dimensions") or []
    if split.get("own") or not accounts or metric is None or not dims:
        return None
    if not all(isinstance(split.get(k), str) and split[k].isidentifier() for k in ("month", "sales")):
        return None
    where = " AND ".join(f"({f})" for f in getattr(metric, "filters", None) or [])
    ((off, rows, carried, pool),) = run(
        f"WITH own AS (SELECT \"{dims[0]}\" AS name, CAST(date_trunc('month', \"{split['month']}\") AS DATE) AS month, "
        f"SUM(\"{split['sales']}\") AS sales, {metric.measure} AS part FROM {metric.model} {'WHERE ' + where if where else ''} GROUP BY 1, 2), "
        f"rates AS ({rate(accounts)}) "
        f"SELECT COUNT(*) FILTER (WHERE ABS(COALESCE(part, 0) - COALESCE(sales, 0) * COALESCE(rate, 0)) > {ROUNDING}), COUNT(*), SUM(part), "
        f"(SELECT SUM(amount) FROM {LEDGER} WHERE {_where(accounts)} "
        f"AND CAST(date_trunc('month', posting_date) AS DATE) BETWEEN (SELECT MIN(month) FROM own) AND (SELECT MAX(month) FROM own)) "
        f"FROM own LEFT JOIN rates USING (month)")
    return {"off": int(off), "rows": int(rows), "share": float(carried) / float(pool) if carried is not None and pool else None}


def costs(answer: dict, locale: str) -> str:
    """What the shared costs of an answer are called: as the question named them, or all of them."""
    from havn.engine.wizard.copy import t

    split = (answer.get("drop") or {}).get("split")
    if not isinstance(split, dict) or split.get("own"):
        # An answer from before it was said which they are.
        return t("split.some", locale)
    return " ".join(str(split.get("costs") or t("split.costs", locale)).split())


def sentence(answer: dict, share: float | None, locale: str) -> str | None:
    """How large a part of the shared costs the products carry, and why."""
    from havn.engine.wizard.copy import pick, t
    from havn.engine.wizard.dropping import everyone

    split = (answer.get("drop") or {}).get("split") or {}
    if own := split.get("own"):
        return t("split.own", locale, own=" ".join(str(own).split()).rstrip("."))
    if share is None:
        return None
    who, scope = everyone(answer, locale), str(pick(answer.get("scope"), locale) or "")
    what = costs(answer, locale)
    if share >= 0.995:
        return t("split.whole", locale, costs=what[:1].upper() + what[1:], who=who)
    who = " ".join(filter(None, [who, scope]))
    return t("split.share", locale, who=who[:1].upper() + who[1:], costs=what, share=rounded(100 * share))


def shared_said(run: Callable[[str], list], answer: dict, metrics: dict, locale: str) -> str | None:
    """:func:`sentence` with the part measured from the books. None for somebody who may not read them."""
    if not (answer.get("drop") or {}).get("split"):
        return None
    try:
        found = measure(run, answer, metrics)
    except Exception:  # noqa: BLE001 - somebody who may not read the books gets the numbers without the sentence
        return None
    return sentence(answer, found["share"] if found and not found["off"] else None, locale)


def own_way(project_dir: Path | None) -> str | None:
    """How the company has said that shared costs are to be divided."""
    from havn.engine.wizard.copy import COPY

    names = {w.casefold() for w in COPY["split.word"].values()}
    return next((w["means"] for w in rules.load(project_dir)["words"] if w["word"].casefold() in names), None)


def keep(project_dir: Path, answer: dict, asked: bool, locale: str) -> bool:
    """Keep the way somebody chose for later questions, or forget it when they ask for the usual one. Whether anything changed.

    ``asked`` is whether this answer was changed in words before it was saved.
    """
    from havn.engine.wizard.copy import t

    split = (answer.get("drop") or {}).get("split")
    if not isinstance(split, dict):
        return False
    before, own = own_way(project_dir), " ".join(str(split.get("own") or "").split())
    if own == (before or "") or (not own and not asked):
        return False
    now = rules.load(project_dir)
    names = {before} if before else set()
    words = [w for w in now["words"] if w["means"] not in names]
    if own:
        words.append({"word": t("split.word", locale), "means": own[:rules.MAX_MEANING]})
    rules.save(project_dir, words, now["groups"])
    return True
