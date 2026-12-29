"""The currency of a project's amounts, for a number someone asked to see as money.

``currency:`` in project.yml, else the currency of the accounts the project
loads. None when neither says: then an amount is shown without a currency,
since the wrong one is worse than none.
"""

from __future__ import annotations

import re
from pathlib import Path

CODE = re.compile(r"[A-Z]{3}")


def project_currency(project_dir: Path, config=None) -> str | None:
    from havn.config import load_project
    from havn.engine.wizard import library
    from havn.engine.wizard.flows.new_source import connections

    try:
        config = config or load_project(Path(project_dir))
        if config.currency:
            return config.currency
        used = {c.type for c in config.connections.values()}
        used |= {str(e.get("connector")) for e in connections(project_dir).values()}
        found = {s.currency for name, s in library.sources().items() if name in used and s.currency}
    except Exception:  # noqa: BLE001 - a number is shown without a currency rather than not at all
        return None
    return found.pop() if len(found) == 1 else None


def with_currency(widget_config: dict | None, currency: str | None) -> dict:
    """``widget_config`` with the project's currency, where it asks for one and does not say which."""
    out = dict(widget_config or {})
    if currency and not out.get("currency") and "currency" in (out.get("numberFormat"), out.get("kpiValueFormat")):
        out["currency"] = currency
    return out
