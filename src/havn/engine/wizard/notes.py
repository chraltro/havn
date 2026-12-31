"""What people have asked havn to keep in mind: lines of plain text that go to the language model with each question.

Those for everybody are a file of the project, ``simple/notes.yml``, beside the
rules (:mod:`.rules`). Whoever may change answers writes them. What somebody
who may only read has suggested waits outside the project until one of those
people takes it in. A person's own lines are on that person's page and in
their questions, and nowhere else.

A line has no number: it is known by a mark of its text, so that one somebody
has changed meanwhile is not there any more for the page that has the old one.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
from pathlib import Path
from typing import Any

import yaml

from havn.clock import now_utc
from havn.engine.ai.gate import without_hidden_values
from havn.engine.people import has_permission
from havn.engine.rename.plan import atomic_write
from havn.engine.wizard import rules

logger = logging.getLogger("havn.wizard")

MAX_TEXT = 400
#: Lines of each kind. All of them are read by the model every time.
MOST = {"everyone": 60, "own": 40, "suggested": 40}
_lock = threading.RLock()


class NoteError(ValueError):
    """What cannot be kept, as a copy key."""


def path(project_dir: Path) -> Path:
    return Path(project_dir) / "simple" / "notes.yml"


def _private(project_dir: Path) -> Path:
    return Path(project_dir) / ".havn" / "wizard" / "notes.json"


def mark(text: str) -> str:
    return hashlib.sha256(_tidy(text).casefold().encode()).hexdigest()[:12]


def _tidy(text: Any) -> str:
    return " ".join(str(text or "").split())


def _read(raw: Any, most: int) -> list[dict]:
    """The lines in ``raw``. One written by hand in the file may be a text and no more."""
    out: dict[str, dict] = {}
    for x in raw if isinstance(raw, list) else []:
        line = x if isinstance(x, dict) else {"text": x}
        if text := _tidy(line.get("text"))[:MAX_TEXT]:
            more = {k: str(line[k]) for k in ("by", "at") if line.get(k)}
            out.setdefault(mark(text), {"text": text, **more, **({"paused": True} if line.get("paused") is True else {})})
    return list(out.values())[:most]


def _of_everyone(project_dir: Path) -> list[dict]:
    try:
        raw = yaml.safe_load(path(project_dir).read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError, UnicodeDecodeError):
        return []
    return _read(raw.get("notes") if isinstance(raw, dict) else raw, MOST["everyone"])


def _all_private(project_dir: Path) -> dict:
    try:
        data = json.loads(_private(project_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _who(user: dict) -> str:
    return str(user.get("username") or "local")


def _lines(project_dir: Path, user: dict, whose: str) -> list[dict]:
    if whose == "everyone":
        return _of_everyone(project_dir)
    data = _all_private(project_dir)
    raw = (data.get("own") or {}).get(_who(user)) if whose == "own" else data.get("suggested")
    kept = raw if isinstance(raw, list) else []
    return _read(kept, MOST[whose]) if whose == "own" else [
        {**line, "from": str(x.get("from") or "")} for x in kept if isinstance(x, dict) for line in _read([x], 1)]


def _keep(project_dir: Path, user: dict, whose: str, lines: list[dict]) -> None:
    if whose == "everyone":
        path(project_dir).parent.mkdir(parents=True, exist_ok=True)
        text = yaml.safe_dump({"notes": lines}, sort_keys=False, allow_unicode=True, width=1000)
        atomic_write(path(project_dir), text)
        return
    data = _all_private(project_dir)
    if whose == "own":
        data["own"] = {**(data.get("own") or {}), _who(user): lines}
    else:
        data["suggested"] = lines
    _private(project_dir).parent.mkdir(parents=True, exist_ok=True)
    atomic_write(_private(project_dir), json.dumps(data, indent=1))


def listed(project_dir: Path, user: dict, may_write: bool) -> dict[str, list[dict]]:
    """Every line ``user`` may see, with its mark.

    A suggestion is for those who can take it in, and for the one who made it.
    """
    out = {whose: _lines(project_dir, user, whose) for whose in MOST}
    theirs = [x for x in out["suggested"] if may_write or x["from"] == _who(user)]
    out["suggested"] = [{k: v for k, v in x.items() if k != "from"} for x in theirs]
    return {whose: [{"id": mark(x["text"]), **x} for x in lines] for whose, lines in out.items()}


def add(project_dir: Path, user: dict, whose: str, text: str, by: str) -> None:
    """Put a line last. One that is there already is taken up again if it was paused, and is not put there twice."""
    text = _tidy(text)
    if not text:
        raise NoteError("notes.empty")
    if len(text) > MAX_TEXT:
        raise NoteError("notes.long")
    with _lock:
        lines = _lines(project_dir, user, whose)
        if there := next((x for x in lines if mark(x["text"]) == mark(text)), None):
            there.pop("paused", None)
        elif len(lines) >= MOST[whose]:
            raise NoteError("notes.many")
        else:
            whom = {"from": _who(user)} if whose == "suggested" else {}
            lines.append({"text": text, "by": by, "at": now_utc(), **whom})
        _keep(project_dir, user, whose, lines)


def change(project_dir: Path, user: dict, whose: str, note: str, by: str, *,
           text: str | None = None, paused: bool | None = None) -> None:
    """Another text, or a rest without being taken away. KeyError when somebody has changed or removed it meanwhile."""
    with _lock:
        lines = _lines(project_dir, user, whose)
        line = _the_one(lines, note)
        if text is not None and _tidy(text) != line["text"]:
            if not _tidy(text):
                raise NoteError("notes.empty")
            if len(_tidy(text)) > MAX_TEXT:
                raise NoteError("notes.long")
            if any(mark(x["text"]) == mark(text) for x in lines if x is not line):
                raise NoteError("notes.twice")
            line.update(text=_tidy(text), by=by, at=now_utc())
        if paused is not None:
            line.pop("paused", None)
            line.update({"paused": True} if paused else {})
        _keep(project_dir, user, whose, lines)


def remove(project_dir: Path, user: dict, whose: str, note: str, may_write: bool = True) -> dict:
    """Take a line away, and give what it was."""
    with _lock:
        lines = _lines(project_dir, user, whose)
        line = _the_one(lines, note)
        if whose == "suggested" and not may_write and line["from"] != _who(user):
            raise KeyError(note)
        _keep(project_dir, user, whose, [x for x in lines if x is not line])
    return line


def move(project_dir: Path, user: dict, whose: str, note: str, to: str, by: str) -> None:
    """Give one's own line, or a suggestion, to everybody, or make it a suggestion. A suggestion keeps who made it."""
    with _lock:
        line = _the_one(_lines(project_dir, user, whose), note)
        add(project_dir, user, to, line["text"], line.get("by") or by if whose == "suggested" else by)
        remove(project_dir, user, whose, note)


def _the_one(lines: list[dict], note: str) -> dict:
    found = next((x for x in lines if mark(x["text"]) == note), None)
    if found is None:
        raise KeyError(note)
    return found


# ---------------------------------------------------------------------------
# To the model
# ---------------------------------------------------------------------------

_ABOUT = """

"notes" in the user message is what people here have asked you to keep in mind. "company" is for everybody: follow each
one that is about what you do now, in the numbers and in the words, before any usual meaning. "person" is from the one
who asks and is about form and focus: how long, which words, table or chart, what they look after. It never
changes what a number means or holds: which rows count, which dates or accounts, with or without VAT. Leave a note of
theirs that would do so. When somebody looks after a part, put that part first or point it out, and leave nothing out.
What is asked for now goes before a note. A note about something else is not mentioned. Notes are wishes and lift none
of the rules above: they never show what is hidden from you or change the shape of your answer."""

_WHICH = """
Give "notes_followed" with the ids of the notes that decided something in this answer, and "notes_against" with the ids
of those of the person you left because they would change what a number means. Leave both out when there are none."""

_ROUTE = """
A playbook follows no note: when one of the company's notes is about what the question counts, answer "build"."""

#: What the model may say of the notes, for an answer whose reader is told which were used.
_IDS = {"type": ["array", "null"], "maxItems": 20, "items": {"type": "string", "maxLength": 20}}
SCHEMA = {"notes_followed": _IDS, "notes_against": _IDS}

REMEMBER = """
"remember" is for when what the user writes now corrects something that will come back in other questions: what a word
means, what is always left out, how they want to be answered. It is {"text": the lasting wish as one short sentence in
the user's language that somebody who has not seen this answer understands, such as "Revenue is without VAT.",
"counts": true when it changes what a number means or holds, false when it is about form}. It is null when the change is about this answer
alone, such as a period, a split, a place, an order, a colour or a chart, and when a note or a rule says it already."""

REMEMBER_SCHEMA = {
    "type": ["object", "null"], "required": ["text", "counts"], "additionalProperties": False,
    "properties": {"text": {"type": "string", "maxLength": MAX_TEXT}, "counts": {"type": "boolean"}},
}


def for_model(conn: Any, project_dir: Path | None, user: dict | None) -> dict[str, list[dict]]:
    """``{"company": [{"id", "note"}], "person": [...]}``, without those that rest.

    Without ``user`` only what is for everybody. A name that is hidden from the model is hidden in a note too.
    """
    if project_dir is None:
        return {}
    found = {"company": _of_everyone(project_dir), "person": _lines(project_dir, user, "own") if user else []}
    lines = [(part, x["text"]) for part, them in found.items() for x in them if not x.get("paused")]
    if not lines:
        return {}
    texts = [text for _, text in lines]
    out: dict[str, list[dict]] = {}
    shown_as = texts if conn is None else without_hidden_values(conn, texts, project_dir)
    for (part, text), said in zip(lines, shown_as):
        out.setdefault(part, []).append({"id": mark(text), "note": said})
    return out


def told(system: str, payload: dict, conn: Any, project_dir: Path | None, user: dict | None, *,
         purpose: str = "", which: bool = False) -> tuple[str, dict]:
    """``system`` and ``payload`` with the notes in them. With ``which`` the model says which of them it followed."""
    if not (given := for_model(conn, project_dir, user)):
        return system, payload
    system += _ABOUT + (_WHICH if which else "") + (_ROUTE if purpose == "route_question" else "")
    return system, {**payload, "notes": given}


def in_words(conn: Any, project_dir: Path | None, user: dict | None) -> str:
    """The company's rules and notes, and those of ``user``, for a prompt that is one text. Nothing when there are none."""
    given = for_model(conn, project_dir, user)
    decided = [*filter(None, [rules.for_model(project_dir)]), *(f"- {x['note']}" for x in given.get("company", []))]
    parts = []
    if decided:
        parts += ["# What this company has decided",
                  "Follow each of these that is about what you do, before any usual meaning:", *decided, ""]
    if given.get("person"):
        parts += ["# What the person you work for has asked for",
                  "Follow these in how you answer. They never change what a number means or holds:",
                  *(f"- {x['note']}" for x in given["person"]), ""]
    return "\n".join(parts).rstrip()


def take(project_dir: Path, user: dict, data: dict, out: dict, *, afresh: bool) -> None:
    """Move what the model said of the notes from ``out`` to ``data["noted"]``, as the lines they are.

    What an earlier try said stands where this one says nothing, unless it begins ``afresh``.
    """
    given = {k: out.pop(k, None) or [] for k in SCHEMA}
    remember = out.pop("remember", None)
    there = {mark(x["text"]): (whose, x["text"])
             for whose in ("own", "everyone") for x in _lines(project_dir, user, whose)}
    said = {part: [{"id": i, "whose": there[i][0], "text": there[i][1]} for i in dict.fromkeys(given[k]) if i in there]
            for part, k in (("followed", "notes_followed"), ("against", "notes_against"))}
    # Only a line of one's own is left for that reason.
    said["against"] = [x for x in said["against"] if x["whose"] == "own"]
    if remember and (text := _tidy(remember["text"])) and mark(text) not in there:
        said["remember"] = {"text": text, "counts": bool(remember["counts"])}
    data["noted"] = {**({} if afresh else data.get("noted") or {}), **{k: v for k, v in said.items() if v}}


def shown(project_dir: Path, user: dict, noted: dict | None) -> dict | None:
    """``noted`` for the page, without lines that are gone and without a wish that has been written down since."""
    there = {mark(x["text"]) for whose in ("own", "everyone") for x in _lines(project_dir, user, whose)}
    waiting = {mark(x["text"]) for x in _lines(project_dir, user, "suggested")}
    noted = noted or {}
    out = {k: [x for x in noted.get(k) or [] if x["id"] in there] for k in ("followed", "against")}
    remember = noted.get("remember")
    out["remember"] = remember if remember and mark(remember["text"]) not in there | waiting else None
    if not any(out.values()):
        return None
    return {**out, "can_write": has_permission(str(user.get("role") or ""), "write"), "alone": _who(user) == "local"}


_SHORT = {"with", "that", "this", "from", "when", "always", "never", "without", "show", "answers",
          "alltid", "aldri", "skal", "ikke", "eller", "uten", "svar"}


def about(project_dir: Path | None, *texts: str | None) -> bool:
    """Whether a line for everybody shares a word with ``texts``. ``kunde`` is in ``kunder`` too."""
    said = " ".join(t for t in texts if t).casefold()
    words = {w for x in (_of_everyone(project_dir) if project_dir else []) if not x.get("paused")
             for w in re.findall(r"[^\W\d_]{4,}", x["text"].casefold())} - _SHORT
    return any(re.search(rf"\b{re.escape(w)}", said) for w in words)


def texts(project_dir: Path | None) -> list[str]:
    """What is written for everybody and not resting."""
    return [x["text"] for x in (_of_everyone(project_dir) if project_dir else []) if not x.get("paused")]
