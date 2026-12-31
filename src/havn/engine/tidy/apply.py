"""Putting a merge into the project, and taking it out again. Either everything is there afterwards, or nothing is."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from havn.engine.changesets import apply_change_set, create_change_set
from havn.engine.changesets.store import get_change_set
from havn.engine.tidy import merge as merges
from havn.engine.wizard import warehouse
from havn.engine.wizard.saved import answers, written_for


class Edited(Exception):
    """A file is not as it was when this was worked out."""


def answer_texts(project_dir: Path, slugs: list[str] | None = None) -> dict[str, str]:
    root = answers.answers_dir(project_dir)
    return {
        p.stem: p.read_text(encoding="utf-8") for p in sorted(root.glob("*.yml")) if slugs is None or p.stem in slugs
    }


def write_answers(project_dir: Path, new: dict[str, str]) -> None:
    for slug, text in new.items():
        answers.replace_file(project_dir, slug, text)


def files(
    project_dir: Path,
    change_set: str,
    new_answers: dict[str, str],
    were: dict[str, str],
    user: str,
    *,
    words_hold: bool,
) -> dict[str, str]:
    """Write the change set and the answers. Returns the answers that were changed, as they were.

    ``were`` are the answers the new ones were made from. With ``words_hold`` no number has changed, and what
    the answers say of their calculation is as right as it was.
    """
    if answer_texts(project_dir, list(new_answers)) != {s: were.get(s) for s in new_answers}:
        raise Edited
    before = answer_texts(project_dir)
    right = [
        a["slug"] for a in answers.list_answers(project_dir) if words_hold and not written_for.changed(project_dir, a)
    ]
    apply_change_set(project_dir, change_set, user=user)
    try:
        now = merges.with_words_that_hold(project_dir, right, {**before, **new_answers})
        changed = {s: text for s, text in now.items() if text != before[s] and (s in new_answers or s in right)}
        write_answers(project_dir, changed)
    except BaseException:
        write_answers(project_dir, before)
        _models_back(project_dir, change_set, user)
        raise
    return {s: before[s] for s in changed}


def undo_files(project_dir: Path, change_set: str, were: dict[str, str], now: dict[str, str], user: str) -> None:
    """The files as they were before :func:`files`. Refuses when somebody has edited one since."""
    cs = get_change_set(project_dir, change_set)
    for f in cs.files:
        path = project_dir / f.path
        there = path.read_text(encoding="utf-8").replace("\r\n", "\n") if path.is_file() else None
        if there != (None if f.action == "delete" else f.content):
            raise Edited
    if answer_texts(project_dir, list(were)) != now:
        raise Edited
    _models_back(project_dir, change_set, user)
    write_answers(project_dir, were)


def _models_back(project_dir: Path, change_set: str, user: str) -> None:
    cs = get_change_set(project_dir, change_set)
    back = create_change_set(
        project_dir,
        [{"path": f.path, "content": f.base} for f in cs.files],
        source=cs.source,
        title=f"Undo: {cs.title}",
    )
    apply_change_set(project_dir, back.id, force=True, user=user)


def drop(conn: Any, names: list[str]) -> None:
    for name in names:
        warehouse.drop_relation(conn, *name.split(".", 1))
