"""Deleted answers, kept for a while so that somebody who deleted the wrong one gets it back.

The answer's file lies here whole, with the links to it that stopped working then. What only this answer used goes a
little later than the answer itself (:func:`tidy`), so that "undo" finds its table where it was.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from havn.engine.wizard import answers
from havn.engine.wizard.sessions import private_dir

KEEP_DAYS = 30


def _folder(project_dir: Path) -> Path:
    return Path(project_dir) / ".havn" / "wizard" / "deleted"


def _path(project_dir: Path, slug: str) -> Path:
    if not answers.valid_slug(slug):
        raise KeyError(slug)
    return _folder(project_dir) / f"{slug}.json"


def _read(path: Path) -> dict | None:
    try:
        kept = json.loads(path.read_text(encoding="utf-8"))
        old = datetime.fromisoformat(kept["at"]) < datetime.now(timezone.utc) - timedelta(days=KEEP_DAYS)
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return None if old else kept


def put(project_dir: Path, slug: str, user: str, *, links: list[str], rest: bool) -> None:
    """Take the answer ``slug`` away. ``links`` are those that stopped with it, and ``rest`` whether what only it used is to go too."""
    for path in _folder(project_dir).glob("*.json"):
        if _read(path) is None:
            path.unlink(missing_ok=True)
    kept = {"slug": slug, "by": user, "at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "links": links, "rest": rest,
            "title": answers.load_answer(project_dir, slug).get("title"), "file": answers.take_files(project_dir, [slug])[slug],
            "checks": answers.load_checks(project_dir, slug)}
    private_dir(_folder(project_dir))
    _path(project_dir, slug).write_text(json.dumps(kept, default=str), encoding="utf-8")
    answers.delete_answer(project_dir, slug)
    answers.delete_checks(project_dir, slug)


def content(project_dir: Path) -> list[dict]:
    """The deleted answers, the last one first."""
    found = [kept for path in _folder(project_dir).glob("*.json") if (kept := _read(path))]
    return sorted(found, key=lambda k: k["at"], reverse=True)


def held(project_dir: Path, slug: str) -> bool:
    """Whether a deleted answer has the name still, which links and dashboards know it by."""
    return _read(_path(project_dir, slug)) is not None


def put_back(project_dir: Path, slug: str) -> dict:
    """Make the answer be there again, and return what was kept. KeyError when it is not here."""
    kept = _read(_path(project_dir, slug))
    if kept is None:
        raise KeyError(slug)
    answers.put_back(project_dir, {slug: kept["file"]})
    if (kept.get("checks") or {}).get("checked_at"):
        answers.put_back_checks(project_dir, slug, kept["checks"])
    _path(project_dir, slug).unlink(missing_ok=True)
    return kept


def tidy(conn, project_dir: Path, config, user: str, slug: str | None = None) -> bool:
    """Take away what only the deleted answers used, for the ones that were asked to go whole. Says whether anything went.

    ``slug`` is the one to do it for; without it every one that waits, such as where the page was closed first.
    """
    from havn.engine.wizard import leftovers

    went = False
    for kept in content(project_dir):
        if not kept.get("rest") or slug not in (None, kept["slug"]):
            continue
        if not answers.exists(project_dir, kept["slug"]):
            leftovers.remove(conn, project_dir, kept["slug"], leftovers.plan(conn, project_dir, config, kept["slug"], file=kept["file"]), user)
            went = True
        # Its table is gone, and the answer alone is nothing to get back.
        _path(project_dir, kept["slug"]).unlink(missing_ok=True)
    return went
