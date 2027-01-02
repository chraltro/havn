"""What a control that does not agree, and hides nothing, says: how much, in which periods, and what it means.

Two records of the same thing can both be right. Sales booked with no invoice
behind them are in the ledger and in no list of invoices, so sales by invoice
are as the invoices have them, and the reader is told what the books have more.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from havn.engine.wizard.copy import pick, t
from havn.engine.wizard.numbers.coverage import named
from havn.engine.wizard.plans import by_period

#: As many periods as are named.
MOST_NAMED = 3
_IN = {"nb": "Forskjellen er i {periods}.", "en": "The difference is in {periods}."}
_AND = {"nb": " og ", "en": " and "}


def _in_one(ours: str | None, theirs: str | None, period: str, locale: str) -> str:
    from havn.engine.wizard.plans.reconcile import written_amount

    left, right = Decimal(ours or 0), Decimal(theirs or 0)
    amounts = {"left": left, "right": right, "difference": abs(left - right)}
    return t("check.warn_one", locale, period=period[:1].upper() + period[1:],
             **{k: written_amount(v, locale) for k, v in amounts.items()})


def said(conn, control: dict, metric: Any, grain: str | None, same: Any, *, refused: bool, **numbers: dict) -> dict[str, str]:
    """The sentences, per language. ``numbers`` are those of ``check.warn_both``, in every language."""
    # Of two years one is half of them, and then nothing says that the dates are the same ones. Of 24 months it does.
    grain = grain if grain in ("day", "week") else "month"
    found = None if refused or control.get("newest") else by_period.of_control(conn, str(control["sql"]), metric, grain, same)
    days = list(found["differs"]) if found else []
    out = {}
    for locale in _IN:
        lines = [t("check.warn_both", locale, **{k: pick(v, locale) for k, v in numbers.items()})]
        if len(days) == 1:
            # The reader asked about 2026, and knows neither number of all the years together.
            period = named(date.fromisoformat(days[0]), grain, locale)
            lines = [_in_one(*found["differs"][days[0]], period, locale)]
        elif days and len(days) <= MOST_NAMED:
            names = [named(date.fromisoformat(d), grain, locale) for d in days]
            lines.append(_IN[locale].format(periods=_AND[locale].join([", ".join(names[:-1]), names[-1]] if names[1:] else names)))
        lines.append(str(pick(control.get("means"), locale) or ""))
        out[locale] = " ".join(x for x in lines if x)
    return out
