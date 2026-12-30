"""What is added to havn from outside its own modules.

havn by itself is for the one person at the computer. A package that adds to
it is installed beside it with a name that begins with ``havn_``, and describes
what it brings in a :class:`Part` called ``PART``. havn asks here and does not
know any of them by name. Everything in a part is written as
``"package.module:name"`` and read when it is first needed, so ``havn --help``
does not wait for a web server.
"""
from __future__ import annotations

import importlib
import pkgutil
from collections.abc import Iterator
from dataclasses import dataclass
from functools import cache, lru_cache
from typing import Any

#: What the name of a package that adds to havn begins with.
PREFIX = "havn_"


@dataclass(frozen=True)
class Part:
    name: str
    #: Who is asking and who else there is: a :class:`havn.engine.people.OnePerson`.
    people: str = ""
    #: Where it is written down who did what: a :class:`havn.engine.audit.NoLog`.
    log: str = ""
    #: The links to what is made here: a :class:`havn.engine.links.NoLinks`.
    links: str = ""
    #: Addresses: each an ``APIRouter``.
    routes: tuple[str, ...] = ()
    #: Modules that add commands to ``havn.cli.app`` when they are imported.
    commands: tuple[str, ...] = ()
    #: Asked before the warehouse is changed under the server: each says such as ``"a build is running"``, or None.
    busy: tuple[str, ...] = ()
    #: Given a connection when the server starts, to close out what a stopped one left running: ``{what: how many}``.
    interrupted: tuple[str, ...] = ()
    #: What runs beside ``havn serve``: each something with ``start()`` and ``stop()``.
    services: tuple[str, ...] = ()
    #: How the backup every night stands, as Home and Settings say it: ``() -> dict``.
    nightly_backup: str = ""
    #: More for the simple view's front page to know: each ``(request, user) -> dict``.
    on_front_page: tuple[str, ...] = ()
    #: The folder with the built pages, in place of havn's own, when the part has pages too: ``() -> Path``.
    pages: str = ""


#: The part that is in this package itself: everything that is for more than one person.
OWN = ("havn.together:PART",)


def _read(where: str) -> Any:
    module, _, name = where.partition(":")
    return getattr(importlib.import_module(module), name)


@lru_cache(maxsize=1)
def every() -> tuple[Part, ...]:
    """The parts there are.

    One that cannot be read stops havn. Without the part that asks people to
    sign in, everybody who reaches the server would be its administrator.
    """
    beside = sorted(m.name for m in pkgutil.iter_modules() if m.ispkg and m.name.startswith(PREFIX))
    return tuple(_read(where) for where in (*OWN, *(f"{name}:PART" for name in beside)))


@cache
def the(what: str) -> Any | None:
    """The one thing of its kind that the parts bring, such as ``people``. None when no part has it."""
    named = [(part.name, where) for part in every() if (where := getattr(part, what))]
    if len(named) > 1:
        raise RuntimeError(f"{' and '.join(name for name, _ in named)} both say {what}, and havn can only ask one")
    return _read(named[0][1]) if named else None


def brought(what: str) -> Iterator[Any]:
    """Everything of one kind that the parts bring, such as ``routes``."""
    for part in every():
        for where in getattr(part, what):
            yield _read(where)


def add_commands() -> None:
    for part in every():
        for module in part.commands:
            importlib.import_module(module)
