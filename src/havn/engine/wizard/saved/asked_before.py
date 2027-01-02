"""What somebody has asked before, saved or not: so that it is opened, and not worked out again."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from havn.engine.ai.gate import speaks_of_people
from havn.engine.wizard import sessions
from havn.engine.wizard.copy import pick
from havn.engine.wizard.saved import answers, deleted_answers

#: So many are told, the newest first.
MOST = 30
#: Where an answer that is not saved waits.
READY = ("proposal", "result", "swap", "findings")


def asked(project_dir: Path, user: str, locale: str, about: Callable) -> list[dict]:
    """``[{"text", "at", "id" | "slug" | "deleted"}]`` of what ``user`` has asked, the last first.

    ``id`` is a conversation whose answer is not saved, ``slug`` a saved answer and ``deleted`` one that can be had back.
    ``about`` says what may stand of a conversation on a page that others may see.
    """
    out = []
    for s in sessions.list_open(project_dir, user):
        if s.kind != "new_question" or not (s.state in READY or is_kept(s)):
            continue
        said = about(s)
        if said.get("about") and any(s.data.get(k) for k in ("change", "replaces", "feedback")):
            # "Per month instead" says nothing by itself: the answer it became has a name.
            said = {**said, "about": pick((s.data.get("plan") or {}).get("title"), locale) or said["about"], "changed": True}
        out.append({"id": s.id, "text": said.get("about"), "private": bool(said.get("private")),
                    "at": s.updated_at, "changed": bool(said.get("changed")), "kept": is_kept(s)})
    for a in answers.list_answers(project_dir):
        if a.get("created_by") != user:
            continue
        title, words = str(pick(a.get("title"), locale) or a["slug"]), " ".join(str(a.get("question") or "").split())
        fits = words and len(words) <= 80 and not speaks_of_people(words)
        out.append({"slug": a["slug"], "text": words if fits else title, "at": str(a.get("changed_at") or a.get("created_at") or ""), "changed": not fits})
    out += [{"deleted": k["slug"], "text": str(pick(k["title"], locale) or k["slug"]), "at": k["at"], "changed": True}
            for k in deleted_answers.content(project_dir) if k["by"] == user]
    told, seen = [], set()
    for x in sorted(out, key=lambda x: x["at"], reverse=True):
        # The same question asked three times is one question, with its last answer.
        words = same(str(x["text"] or ""))
        if words and not x.get("deleted"):
            if words in seen:
                continue
            seen.add(words)
        told.append(x)
    return told[:MOST]


def is_kept(session: sessions.Session) -> bool:
    """Whether an answer in words is saved: it stands among their own answers."""
    return bool(session.data.get("kept"))


def any_kept(project_dir: Path, user: str) -> bool:
    return any(is_kept(s) for s in sessions.list_open(project_dir, user))


def same(text: str) -> str:
    """The words of a question with nothing else, so that two ways to type it are one."""
    return " ".join("".join(c if c.isalnum() else " " for c in text.casefold()).split())
