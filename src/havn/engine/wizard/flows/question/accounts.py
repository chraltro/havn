"""The step that asks which line an account belongs on, before any total is shown.

Only an answer that is a statement (:mod:`havn.engine.wizard.numbers.statement`) has it, and only when there are
accounts in use that no line holds. A new question asks on its way to the calculation. The flow ``place_accounts``
asks the same for a saved answer, when an account nobody has placed has come into use since.
"""

from __future__ import annotations

import logging
from decimal import Decimal

from havn.engine.currency import project_currency
from havn.engine.dashboards import numbered
from havn.engine.wizard.flows import Answer, Ctx
from havn.engine.wizard.numbers import statement
from havn.engine.wizard.numbers.figures import say
from havn.engine.wizard.numbers.money import symbol
from havn.engine.wizard.saved import answers
from havn.engine.wizard.steps import action, make_step

logger = logging.getLogger("havn.wizard")

#: More accounts than this are asked about by the hundred.
ONE_BY_ONE = 8
#: So many names stand under a group of accounts.
NAMED = 3

_IN_USE = """SELECT p.account_number, ANY_VALUE(a.account_name), SUM(p.amount)
FROM bronze.acc_ledger_posting AS p LEFT JOIN bronze.acc_ledger_account AS a ON a.account_number = p.account_number
WHERE p.account_number IS NOT NULL GROUP BY p.account_number"""


def not_placed(ctx: Ctx, plan: dict) -> list[dict]:
    """``[{"first", "last", "accounts", "names", "amount"}]`` for the accounts in use that have no line in ``plan``."""
    if not (plan.get("answer") or {}).get("statement"):
        return []
    try:
        with ctx.rt.read_cursor() as cur:
            rows = answers.read_rows(cur, _IN_USE, ctx.user)["rows"]
        used = {int(n): (str(name or ""), Decimal(str(amount or 0))) for n, name, amount in rows}
        missing = statement.unplaced(plan, used)
    except statement.NotAList as e:
        # Somebody has written the list another way, and places the accounts there.
        logger.info("No accounts to ask about: %s", e)
        return []
    return [
        {
            "first": first,
            "last": last,
            "accounts": len(found),
            "names": [used[n][0] for n in found[:NAMED] if used[n][0]],
            "amount": str(-sum(used[n][1] for n in found)),
        }
        for (first, last), found in _together(missing).items()
    ]


def _together(accounts: list[int]) -> dict[tuple[int, int], list[int]]:
    if len(accounts) <= ONE_BY_ONE:
        return {(n, n): [n] for n in accounts}
    out: dict[tuple[int, int], list[int]] = {}
    for n in accounts:
        hundred = 10 ** max(len(str(n)) - 2, 0)
        out.setdefault((n - n % hundred, n - n % hundred + hundred - 1), []).append(n)
    return {(at if len(found) > 1 else (found[0], found[0])): found for at, found in out.items()}


def step(ctx: Ctx, state: str, plan: dict, others: list[dict]) -> dict:
    """One choice of line for each of ``ctx.data["accounts"]``."""
    unit = symbol(project_currency(ctx.rt.project_dir))
    lines = statement.lines(statement.ranges(plan))
    said = numbered.names(lines, True, ctx.locale, "account_line")
    options = [{"id": line, "label": said[line]} for line in lines]
    fields = []
    for a in ctx.data["accounts"]:
        one = a["first"] == a["last"]
        amount = (say(Decimal(a["amount"]), unit, ctx.locale) or "").replace("-", "−")
        names = ", ".join(a["names"]) + (" …" if a["accounts"] > len(a["names"]) else "")
        fields.append(
            {
                "name": f"{a['first']}-{a['last']}",
                "type": "select",
                "required": True,
                "options": options,
                "label": " ".join(filter(None, [str(a["first"]), *a["names"]]))
                if one
                else ctx.t("accounts.many", first=a["first"], last=a["last"], count=a["accounts"]),
                "help": ctx.t("accounts.amount", amount=amount)
                if one
                else f"{names}. {ctx.t('accounts.amount', amount=amount)}",
            }
        )
    return make_step(
        state,
        "form",
        ctx.t("accounts.title" if len(fields) > 1 else "accounts.title_one"),
        body=ctx.t("accounts.text"),
        props={"fields": fields},
        actions=[action("continue", ctx.t("accounts.go"), "primary"), *others],
    )


def chosen(ctx: Ctx, answer: Answer) -> dict[tuple[int, int], str] | None:
    """The line for each account that was asked about, or None when one is missing."""
    said = answer.values.get("fields") or {}
    out = {(a["first"], a["last"]): str(said.get(f"{a['first']}-{a['last']}") or "") for a in ctx.data["accounts"]}
    return out if all(out.values()) else None
