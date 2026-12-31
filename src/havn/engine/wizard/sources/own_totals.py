"""Whether everything a source has was loaded, as the source's own totals say it (``engine/control_totals.py``)."""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

from havn.engine import control_totals
from havn.engine.account_names import in_english
from havn.engine.governance.rewrite import viewer_policies
from havn.engine.utils import or_without
from havn.engine.wizard.copy import t
from havn.engine.wizard.numbers.figures import say_period

logger = logging.getLogger("havn.wizard.own_totals")

#: How many differences the page lists. It says how many there are.
SHOWN = 50


def _name(difference: control_totals.Difference, locale: str) -> str:
    """With its number in both languages: that is what somebody looks it up by."""
    name = f"{difference.key} {difference.name or ''}".strip()
    english = in_english(name) if locale == "en" else None
    return f"{difference.key} {english}" if english else name


def of_source(conn, tables: list[str], locale: str) -> dict[str, Any] | None:
    """How a source's tables in landing compare with it, without any amount. None when nobody has compared them."""
    found = next(filter(None, (control_totals.standing(conn, f"landing.{name}") for name in tables)), None)
    if found is None:
        return None
    why = f"books.{found.problem}" if found.problem in ("forbidden", "changed") else "books.other"
    return {
        "status": found.status,
        "with": found.source,
        "at": found.at,
        "accounts": len({d.key for d in found.differences}),
        "problem": t(why, locale, source=found.source) if found.problem else None,
    }


def may_see(conn, project_dir: Path, found: control_totals.Standing, user: dict) -> bool:
    """Whether ``user`` reads every row of the table, and the columns it was compared by as they are."""
    policies = viewer_policies(conn, user, project_dir)
    schema, _, table = found.table.partition(".")
    if (schema, table) in {*policies.rows, *policies.opaque}:
        return False
    masked = {m["column_name"].lower() for m in policies.masks
              if (m["schema_name"].lower(), m["table_name"].lower()) == (schema, table)}
    return masked.isdisjoint(found.columns)


def differences(conn, project_dir: Path, table: str, user: dict, locale: str) -> dict[str, Any] | None:
    """The accounts and months that differ, when ``user`` may see them: ``{"with", "count", "rows"}``."""
    found = control_totals.standing(conn, table)
    if found is None or not found.differences or not may_see(conn, project_dir, found, user):
        return None
    return {
        "with": found.source,
        "count": len(found.differences),
        "rows": [
            {
                "account": _name(d, locale),
                "month": d.period.isoformat(),
                "stated": d.stated,
                "loaded": d.loaded,
                "difference": d.stated - d.loaded,
            }
            for d in found.differences[:SHOWN]
        ],
    }


def checks(conn, behind: Callable[[], set[str]], locale: str) -> list[dict]:
    """A check for each compared table among ``behind()``, the tables an answer is made of."""
    from havn.engine.wizard.plans.reconcile import written_amount

    def compared() -> list[control_totals.Standing]:
        tables = control_totals.compared(conn)
        mine = sorted(set(tables) & behind()) if tables else []
        return [s for s in (control_totals.standing(conn, table) for table in mine) if s and not s.problem]

    found = or_without([], compared, logger, "Whether everything behind an answer was loaded could not be told")
    out = []
    for i, s in enumerate(found):
        most = s.differences[0] if s.differences else None
        out.append(
            {
                "id": f"all_loaded_{i}",
                "status": "warn" if most else "pass",
                "label": t("check.all_loaded", locale, source=s.source),
                "detail": t("check.all_loaded_yes", locale, source=s.source)
                if most is None
                else t(
                    "check.all_loaded_no",
                    locale,
                    source=s.source,
                    accounts=len({d.key for d in s.differences}),
                    account=_name(most, locale),
                    month=say_period(most.period, "month", locale),
                    amount=written_amount(most.stated - most.loaded, locale),
                ),
                "left": "",
            }
        )
    return out
