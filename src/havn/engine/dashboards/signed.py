"""Who has checked the numbers of a dashboard that no check of havn's covers, and whether that still holds.

A figure made in the engineer view, or a metric without a saved answer, has nothing to be held against. Somebody who
may change the dashboard can go through them and put their name to the page. The name stands for how the numbers are
worked out: the queries on the page, the answers and metrics it shows, and the models they read. When one of those is
changed it stands no more, and new rows in the tables do not change it.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from havn.engine.ai.spec import spec_of
from havn.engine.dashboards import placed, store
from havn.engine.dashboards.widget import config_of
from havn.engine.wizard.plans.plan import table_refs
from havn.engine.wizard.saved import answers

#: In a dashboard's settings: ``{"by", "name", "at", "of"}``.
CHECKED = store.CHECKED


def _models_behind(names: set[str], project_dir: Path) -> list[tuple[str, str]]:
    """``(name, SQL)`` of each model among ``names`` and of those it reads."""
    from havn.engine.transform.discovery import discover_models

    try:
        models = {m.full_name.lower(): m for m in discover_models(project_dir / "transform")}
    except (ValueError, OSError):
        return []
    seen: dict[str, str] = {}
    left = [n.lower() for n in names]
    while left:
        name = left.pop()
        if name in seen or name not in models:
            continue
        seen[name] = models[name].query or models[name].sql
        left.extend(str(d).lower() for d in models[name].depends_on)
    return sorted(seen.items())


def behind(d: dict, project_dir: Path, metrics: dict) -> str:
    """A hash of how each number on ``d`` is worked out."""
    said: list[Any] = []
    reads: set[str] = set()
    for w in sorted(d["widgets"], key=lambda w: w["id"]):
        source, ref = store.source_of(w), w.get("source_ref")
        config = config_of(w)
        if source == "sql":
            if not (w.get("sql_query") or "").strip() or w["widget_type"] in ("text", "divider", "image"):
                continue
            said.append([w["id"], w["sql_query"], config.get("periodColumn"), config.get("ignores")])
            try:
                reads |= table_refs(placed.marked(w["sql_query"]))[0]
            except Exception:  # noqa: BLE001 - a query with parameters may not be readable: its text is in the hash
                pass
            continue
        names = [str(ref)]
        if source == "answer":
            try:
                answer = answers.load_answer(project_dir, str(ref))
            except (KeyError, ValueError):
                continue
            reads |= answers.relations_behind(answer)
            names = spec_of(answer).metrics
            said.append([w["id"], answer.get("spec")])
        known = [metrics[n] for n in names if n in metrics]
        reads |= {m.model for m in known}
        said.append([w["id"], [m.to_dict() for m in known]])
    text = json.dumps([said, _models_behind(reads, project_dir)], sort_keys=True, default=str)
    return hashlib.sha256(text.encode()).hexdigest()


def sign(conn, d: dict, project_dir: Path, metrics: dict, user: dict) -> None:
    """Put the name of ``user`` to the numbers as they are worked out now."""
    name = str(user.get("display_name") or user.get("username") or "")
    at = datetime.now(timezone.utc).replace(microsecond=0, tzinfo=None).isoformat() + "Z"
    store.update_settings(conn, d["id"], {CHECKED: {"by": user.get("username"), "name": name, "at": at, "of": behind(d, project_dir, metrics)}})


def take_back(conn, dashboard_id: str) -> None:
    store.update_settings(conn, dashboard_id, {CHECKED: None})


def state(d: dict, project_dir: Path, metrics: dict) -> dict | None:
    """``{"name", "at", "holds"}`` for the name on the page, None where nobody has put theirs to it."""
    kept = d["settings"].get(CHECKED)
    if not isinstance(kept, dict) or not kept.get("at"):
        return None
    return {"name": str(kept.get("name") or kept.get("by") or ""), "at": str(kept["at"]),
            "holds": kept.get("of") == behind(d, project_dir, metrics)}
