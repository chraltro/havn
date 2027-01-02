"""What havn did, and why: what was asked, what the language model thought and wrote, and what was done about it.

One line of JSON for each thing that happened, in ``.havn/why/<day>.jsonl``, out of git as the sessions are. Something
somebody started, such as a question, is one *thread*, and what belongs to it has the thread's id. The server's own log
gets a line of it too, made of names and fixed words only. What a person or a model wrote is in the file, and in the
server's log only where an administrator has turned that on (:func:`tell_server`), for whoever looks after the server to read.

Writing it down never stands in the way of the thing itself.
"""

from __future__ import annotations

import contextlib
import json
import logging
import re
import threading
import time
from collections.abc import Iterator
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from havn.clock import now_utc
from havn.engine.secrets import redact

logger = logging.getLogger("havn.why")

#: What was asked for, what the model thought, what was decided, what was done, and what went wrong.
ASKED, THOUGHT, DECIDED, DID, FAILED = KINDS = ("asked", "thought", "decided", "did", "failed")

KEEP_DAYS = 30
#: The longest text of one entry. A plan is some thousand characters.
LONGEST = 60_000
#: The same for a line of the server's log.
LONGEST_LINE = 12_000
_TELL = "in-server-log"
#: The most read for the list of threads: the newest days come first.
MOST_LINES = 20_000

_DAY = re.compile(r"\d{4}-\d{2}-\d{2}\.jsonl")
_guard = threading.Lock()
_cleaned: dict[str, date] = {}


@dataclass(frozen=True)
class Thread:
    project_dir: Path
    id: str
    #: "new_question", "ask", "agent": what kind of thing was started.
    about: str
    user: str | None = None


_thread: ContextVar[Thread | None] = ContextVar("havn_why", default=None)


@contextlib.contextmanager
def thread(project_dir: Path, id: str, about: str, user: str | None = None) -> Iterator[None]:
    """What is noted inside belongs to ``id``, also in a job started with a copy of the context."""
    token = _thread.set(Thread(Path(project_dir), str(id), about, user))
    try:
        yield
    finally:
        _thread.reset(token)


def note(kind: str, what: str, why: str = "", *, text: str | None = None, more: dict[str, Any] | None = None) -> None:
    """Write down that ``what`` happened because of ``why``. Both are made of names and fixed words.

    ``text`` is what somebody or a model wrote, and ``more`` what else there is to know. Without a thread it is only in
    the server's log.
    """
    here = _thread.get()
    logger.info("%s %s: %s%s", here.id if here else "-", kind, redact(what), f" (because {redact(why)})" if why else "")
    if here is None:
        return
    entry = {"at": now_utc(), "thread": here.id, "about": here.about, "user": here.user, "kind": kind, "what": what}
    entry |= {k: v for k, v in (("why", why), ("text", (text or "")[:LONGEST]), ("more", more)) if v}
    try:
        line = redact(json.dumps(entry, ensure_ascii=False, default=str))
        with _guard:
            path = folder(here.project_dir) / f"{entry['at'][:10]}.jsonl"
            with open(path, "a", encoding="utf-8") as f:
                f.write(line + "\n")
            _clean(path.parent)
            told = (path.parent / _TELL).exists()
        if told:
            logger.info("%s text: %s", here.id, redact(_said(entry))[:LONGEST_LINE])
    except (OSError, TypeError, ValueError):
        logger.warning("What was done could not be written down", exc_info=True)


def model(purpose: str, provider: Any, began: float, reply: dict | None, error: str | None = None) -> None:
    """One question to a language model: what it thought, in its own summary, and what it answered."""
    took = f"{getattr(provider, 'model', '') or 'unknown'}, {time.monotonic() - began:.0f} s"
    if thought := getattr(provider, "thought", ""):
        note(THOUGHT, f"about {purpose}", took, text=thought)
    if error is not None:
        note(FAILED, f"{purpose} got no answer", took, text=error)
    else:
        note(DECIDED, f"{purpose} was answered by the model", took, more={"answer": reply})


def chunk(said: dict) -> None:
    """A piece of what the agent in the engineer view does, as its adapter tells it."""
    kind, content = said.get("type", "text"), str(said.get("content") or "")
    if kind == "thinking":
        note(THOUGHT, "the agent thought", text=content)
    elif kind == "tool_use":
        given = {"input": said["tool_input"]} if said.get("tool_input") else None
        note(DID, f"the agent used {content}", text=str(said.get("detail") or ""), more=given)
    elif kind == "error":
        note(FAILED, "the agent stopped", text=content)
    elif content:
        note(DECIDED, "the agent answered", text=content)


def _said(entry: dict) -> str:
    """The texts of ``entry`` on one line. Why something failed can hold figures, and is left in the file."""
    keep = {"more": {k: v for k, v in (entry.get("more") or {}).items() if k != "input"}}
    if entry["kind"] != FAILED:
        keep["text"] = entry.get("text")
    return json.dumps({k: v for k, v in keep.items() if v}, ensure_ascii=False, default=str)


def tells_server(project_dir: Path) -> bool:
    return (Path(project_dir) / ".havn" / "why" / _TELL).exists()


def tell_server(project_dir: Path, on: bool) -> None:
    """Whether what people and models write goes to the server's log as well. It is off until somebody turns it on."""
    path = folder(project_dir) / _TELL
    if on:
        path.touch()
    else:
        path.unlink(missing_ok=True)


def folder(project_dir: Path) -> Path:
    path = Path(project_dir) / ".havn" / "why"
    if not (path / ".gitignore").exists():
        path.mkdir(parents=True, exist_ok=True)
        (path / ".gitignore").write_text("*\n", encoding="utf-8")
    return path


def _clean(path: Path) -> None:
    """Once a day, what is older than :data:`KEEP_DAYS` goes."""
    today = date.fromisoformat(now_utc()[:10])
    if _cleaned.get(str(path)) == today:
        return
    _cleaned[str(path)] = today
    oldest = (today - timedelta(days=KEEP_DAYS)).isoformat()
    for old in path.glob("*.jsonl"):
        if _DAY.fullmatch(old.name) and old.stem < oldest:
            old.unlink(missing_ok=True)


def _lines(project_dir: Path) -> Iterator[dict]:
    """Every entry, the newest first."""
    for path in sorted((Path(project_dir) / ".havn" / "why").glob("*.jsonl"), reverse=True):
        for line in reversed(path.read_text(encoding="utf-8", errors="replace").splitlines()):
            try:
                entry = json.loads(line)
            except ValueError:
                continue  # cut off when the disk was full
            if isinstance(entry, dict):
                yield entry


def threads(project_dir: Path, limit: int = 100) -> list[dict]:
    """What was started, the one something happened in last first, with the first thing that was asked in each."""
    found: dict[str, dict] = {}
    for n, e in enumerate(_lines(project_dir)):
        if n >= MOST_LINES:
            break
        new = {"id": e["thread"], "about": e.get("about"), "user": e.get("user"), "last": e["at"],
               "asked": None, "entries": 0, "failed": 0}
        one = found.setdefault(e["thread"], new)
        one["began"] = e["at"]
        one["entries"] += 1
        one["failed"] += e["kind"] == FAILED
        if e["kind"] == ASKED and e.get("text"):
            one["asked"] = e["text"][:300]
    return list(found.values())[:limit]


def entries(project_dir: Path, id: str) -> list[dict]:
    """Everything in one thread, in the order it happened."""
    return [e for e in _lines(project_dir) if e["thread"] == id][::-1]
