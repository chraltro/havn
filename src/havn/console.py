"""The console every ``havn`` command prints on.

Messages are written with a few of Rich's style tags (``[red]``, ``[bold]``).
Whatever else stands in square brackets is text: an error from DuckDB, a list
in SQL, the title of a pull request. Rich reads that as markup too, drops it,
and raises when it looks like a closing tag, so a command could end in a
traceback over the message it was about to print.
"""

from __future__ import annotations

import re
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from rich.console import Console
from rich.errors import MarkupError
from rich.table import Table
from rich.text import Text

_STYLE = (
    r"(?:bold|dim|underline|reverse|strike"
    r"|(?:bright_)?(?:black|red|green|yellow|blue|magenta|cyan|white))"
)
_TAG = re.compile(r"(\\*)(\[([a-z#/@][^\[]*?)\])")
_OURS = re.compile(rf"/|/?{_STYLE}(?: {_STYLE})*")


def _literal(match: re.Match[str]) -> str:
    slashes, whole, inside = match.groups()
    # An odd number of backslashes: the caller has escaped it already.
    if len(slashes) % 2 or _OURS.fullmatch(inside):
        return match.group(0)
    return f"{slashes}\\{whole}"


#: Where what is printed goes instead of this process's own terminal: (normal output, errors).
_elsewhere: ContextVar[tuple[Console, Console] | None] = ContextVar("havn_console_elsewhere", default=None)


@contextmanager
def printed_on(out: Console, err: Console) -> Iterator[None]:
    """Send what the block prints, on any :class:`HavnConsole` or with :func:`plain`, to these two."""
    token = _elsewhere.set((out, err))
    try:
        yield
    finally:
        _elsewhere.reset(token)


def plain(text: str, *, end: str = "\n") -> None:
    """Print ``text`` as it stands, for a file or another program to read."""
    other = _elsewhere.get()
    out = other[0].file if other else sys.stdout
    out.write(text + end)
    out.flush()


class HavnConsole(Console):
    """A Rich console that styles havn's own tags and prints the rest as it is."""

    def __init__(self, **options: Any) -> None:
        # Without this, "status:ok:" comes out with an emoji in it.
        super().__init__(**{"emoji": False, **options})

    def print(self, *objects: Any, **options: Any) -> None:
        for table in objects:
            if isinstance(table, Table):
                for column in table.columns:
                    # A cut name cannot be told from its neighbour, nor used in the next command.
                    if column.overflow == "ellipsis" and not column.no_wrap:
                        column.overflow = "fold"
        other = _elsewhere.get()
        target = other[1 if self.stderr else 0] if other else self
        if target is self:
            super().print(*objects, **options)
        else:
            target.print(*objects, **options)

    def render_str(self, text: str, **options: Any) -> Text:  # type: ignore[override]
        if "[" not in text:
            return super().render_str(text, **options)
        try:
            return super().render_str(_TAG.sub(_literal, text), **options)
        except MarkupError:
            # A closing tag nothing opened: part of the text after all.
            return super().render_str(text, **{**options, "markup": False})
