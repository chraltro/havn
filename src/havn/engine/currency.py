"""The currency of a project's amounts, for a number someone asked to see as money.

``currency:`` in project.yml, else the currency of the accounts the project
loads, else kroner where the project's own metrics add up columns with
Scandinavian names for money, such as ``belop_inkl_mva``. None when nothing
says: then an amount is shown without a currency, since the wrong one is worse
than none.
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

from havn import yamlio
from havn.engine.semantic import load_metrics
from havn.engine.wizard import library

CODE = re.compile(r"[A-Z]{3}")


def project_currency(project_dir: Path, config=None) -> str | None:
    from havn.config import load_project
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
    if not found:
        return "NOK" if _in_kroner(Path(project_dir)) else None
    return found.pop() if len(found) == 1 else None


def set_currency(project_dir: Path, code: str) -> None:
    """Write ``currency`` in project.yml. An empty ``code`` takes the setting away."""
    with yamlio.edit_yaml(Path(project_dir) / "project.yml") as raw:
        if code:
            yamlio.set_value(raw, "currency", code)
        else:
            yamlio.delete_key(raw, "currency")


def _in_kroner(project_dir: Path) -> bool:
    folder = project_dir / "metrics"
    try:
        files = sorted(folder.iterdir()) if folder.is_dir() else []
        return _named_in_kroner(str(project_dir), tuple((f.name, f.stat().st_mtime_ns) for f in files))
    except OSError:
        return False


@lru_cache(maxsize=16)
def _named_in_kroner(project_dir: str, stamp: tuple) -> bool:
    """``stamp`` is the state of the metric files, so that a changed one is read again."""
    from havn.engine.wizard.numbers import money

    return any(money.says_kroner(m.measure) for m in load_metrics(Path(project_dir))[0].values())


def with_currency(widget_config: dict | None, currency: str | None) -> dict:
    """``widget_config`` with the project's currency, where it asks for one and does not say which."""
    out = dict(widget_config or {})
    if currency and not out.get("currency") and "currency" in (out.get("numberFormat"), out.get("kpiValueFormat")):
        out["currency"] = currency
    return out
