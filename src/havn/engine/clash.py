"""Two people have the same thing open, and both save it.

The one who saves last is told, and nothing is overwritten before that person
has seen both versions and chosen. It holds for everything a page saves:

- What is on a dashboard has a history (:mod:`havn.engine.dashboards.history`).
  The page says how far it has seen, and a change to something that somebody
  else has changed after that is a clash.
- For anything else the page says what stood there when it was opened
  (``was``), and :func:`saving` compares it with what stands there now.

Two changes to different things are both kept, and nobody is asked. A program
that says neither overwrites as before.
"""

from __future__ import annotations

import hashlib
import json
import threading
from collections import OrderedDict
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Iterator

#: Things whose last writer is remembered. One that is forgotten is said to be changed by somebody.
MOST_KEPT = 2000


@dataclass(frozen=True)
class Page:
    """The page a request comes from: an id of its own, how much of the dashboard's history it has seen, and the clash it has been asked about."""

    id: str | None = None
    seen: int | None = None
    #: The token of the clash whose other version the person has chosen to replace.
    over: str | None = None


NOWHERE = Page()
page: ContextVar[Page] = ContextVar("havn_page", default=NOWHERE)


class Clash(Exception):
    """Somebody else saved this first. ``changes`` is ``[{"what", "theirs", "yours"}]``, and nothing has been written."""

    def __init__(self, changes: list[dict], who: str | None, at: datetime | None, token: str) -> None:
        super().__init__("Somebody else changed this while you had it open")
        self.changes, self.who, self.at, self.token = changes, who, at, token

    def payload(self) -> dict:
        return {"detail": str(self), "clash": {"changes": self.changes, "who": self.who, "token": self.token,
                                               "at": self.at.isoformat() if self.at else None}}


_lock = threading.Lock()
_locks: dict[str, threading.RLock] = {}
_last: OrderedDict[tuple[str, str], tuple[str, str | None, datetime]] = OrderedDict()


def one_at_a_time(about: str) -> threading.RLock:
    """What compares and then writes ``about`` has it to itself meanwhile."""
    with _lock:
        return _locks.setdefault(about, threading.RLock())


def _plain(value: Any) -> Any:
    """As it is after a trip to the page and back. Nothing written is the same as an empty text."""
    value = json.loads(json.dumps(value, default=str))
    return value.strip() if isinstance(value, str) else "" if value is None else value


def _token(values: dict) -> str:
    return hashlib.sha256(json.dumps(values, sort_keys=True, default=str).encode()).hexdigest()[:20]


@contextmanager
def saving(about: str, user: str, was: dict | None, now: Callable[[], dict], new: dict) -> Iterator[None]:
    """Write ``new`` inside, unless one of its fields has been changed since the page read ``was``.

    ``now()`` gives the fields as they are stored. Raises :class:`Clash` before anything is written.
    """
    asking = page.get()
    with one_at_a_time(about):
        if was:
            stored = now()
            changes, writers = [], []
            for what in new:
                if what not in was or what not in stored:
                    continue
                theirs, yours = _plain(stored[what]), _plain(new[what])
                who = _last.get((about, what))
                own = who is not None and asking.id is not None and who[1] == asking.id
                if theirs != _plain(was[what]) and theirs != yours and not own:
                    changes.append({"what": what, "theirs": theirs, "yours": yours})
                    writers.append(who)
            token = _token({c["what"]: c["theirs"] for c in changes})
            if changes and asking.over != token:
                known = max((w for w in writers if w), key=lambda w: w[2], default=None)
                raise Clash(changes, known[0] if known else None, known[2] if known else None, token)
        yield
        at = datetime.now(timezone.utc)
        with _lock:
            for what in new:
                _last[(about, what)] = (user, asking.id, at)
                _last.move_to_end((about, what))
            while len(_last) > MOST_KEPT:
                _last.popitem(last=False)
