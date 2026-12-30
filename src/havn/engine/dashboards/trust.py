"""Whether the numbers of an answer hold: its checks, when they were last run, and how old the data is."""

from __future__ import annotations

from pathlib import Path

from havn.engine.wizard import warehouse
from havn.engine.wizard.numbers import yesterday
from havn.engine.wizard.saved import answers


def trust(conn, project_dir: Path, answer: dict, user: dict, locale: str) -> dict:
    """The answer's checks as ``user`` may see them, whether they still hold, and how old the data is."""
    models = list(answer.get("models") or [])
    built = [b for b in (warehouse.last_built(conn, m) for m in models) if b is not None]
    # Old rows that are worked out again are no newer.
    out = {"checks": [], "checked_at": None, "stale": True, "built_at": min(built) if built else None,
           "updated_at": yesterday.loaded_at(conn, project_dir, answer.get("sources") or []) or (min(built) if built else None)}
    if answer.get("slug"):
        stored = answers.load_checks(project_dir, answer["slug"])
        out.update(checks=answers.shown_checks(conn, project_dir, stored.get("checks") or [], answer, user, locale),
                   checked_at=stored.get("checked_at"),
                   stale=not stored.get("checked_at") or answers.built_at(conn, models) != stored.get("built_at"))
    return out


def checked(t: dict | None) -> str:
    """One word for :func:`trust`: ``failed``, ``warning``, ``none``, ``stale``, ``source`` (the figure
    agrees with the source system) or ``rows`` (it agrees with the rows behind it)."""
    checks = (t or {}).get("checks") or []
    states = {c.get("status") for c in checks}
    if "fail" in states:
        # The number has been built again since, and what failed was about the one before it.
        return "stale" if (t or {}).get("stale") else "failed"
    if "warn" in states:
        return "warning"
    if not checks:
        return "none"
    if (t or {}).get("stale"):
        return "stale"
    return "source" if any(str(c.get("id") or "").startswith("control_") for c in checks) else "rows"
