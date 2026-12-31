"""What each person has put on their own front page in the simple view: any number of answers, and one dashboard.

It was one page for everybody once, kept with the answer and the dashboard. What was put there then is what a person
starts with, until they put something on their page or take something off it.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path

from havn.clock import now_utc

_lock = threading.Lock()


def _path(project_dir: Path) -> Path:
    return Path(project_dir) / ".havn" / "wizard" / "fronts.json"


def _who(user: dict) -> str:
    return str(user.get("username") or "local")


def _all(project_dir: Path) -> dict:
    try:
        data = json.loads(_path(project_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _keep(project_dir: Path, user: dict, part: str, value) -> None:
    from havn.engine.wizard.flows.new_source import write_json

    data = _all(project_dir)
    write_json(_path(project_dir), {**data, _who(user): {**(data.get(_who(user)) or {}), part: value}})


def answers_of(project_dir: Path, user: dict) -> dict[str, str]:
    """``{slug: when it was put there}`` for the answers on the front page of ``user``."""
    own = (_all(project_dir).get(_who(user)) or {}).get("answers")
    if own is not None:
        return own
    from havn.engine.wizard.saved.answers import list_answers

    return {a["slug"]: str(a["front"]) for a in list_answers(project_dir) if a.get("front")}


def put_answer(project_dir: Path, user: dict, slug: str, on: bool) -> None:
    """Put the answer on the front page of ``user``, after those that are there, or take it off."""
    with _lock:
        there = {k: v for k, v in answers_of(project_dir, user).items() if k != slug}
        _keep(project_dir, user, "answers", {**there, **({slug: now_utc("auto")} if on else {})})


def order_answers(project_dir: Path, user: dict, slugs: list[str]) -> list[str]:
    """Put the answers on the front page of ``user`` in the order of ``slugs``, and those it leaves out after them."""
    with _lock:
        there = answers_of(project_dir, user)
        order = [s for s in dict.fromkeys(slugs) if s in there]
        order += sorted(there.keys() - set(order), key=lambda s: (there[s], s))
        # What is put there later is dated later, and comes last.
        now = now_utc("auto")
        _keep(project_dir, user, "answers", {slug: f"{now} {at:04d}" for at, slug in enumerate(order)})
    return order


def dashboard_of(project_dir: Path, user: dict, dashboards: list[dict]) -> str | None:
    """The id of the one of ``dashboards``, those ``user`` may open, that is on their front page."""
    there = {d["id"]: d for d in dashboards if d["widgets"]}
    own = _all(project_dir).get(_who(user)) or {}
    if "dashboard" in own:
        return own["dashboard"] if own["dashboard"] in there else None
    return max((i for i, d in there.items() if d["settings"].get("front")), key=lambda i: str(there[i]["settings"]["front"]), default=None)


def put_dashboard(project_dir: Path, user: dict, dashboard_id: str, on: bool) -> None:
    """Make it the one on the front page of ``user``, in place of what is there, or take it off."""
    with _lock:
        _keep(project_dir, user, "dashboard", dashboard_id if on else None)


def forget_answer(project_dir: Path, slug: str) -> None:
    """Off every front page: another answer may get the same name later."""
    from havn.engine.wizard.flows.new_source import write_json

    with _lock:
        data = _all(project_dir)
        if any(slug in (own.get("answers") or {}) for own in data.values()):
            write_json(_path(project_dir), {who: {**own, **({"answers": {k: v for k, v in own["answers"].items() if k != slug}} if own.get("answers") else {})}
                                             for who, own in data.items()})
