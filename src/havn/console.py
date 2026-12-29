"""The console every ``havn`` command prints on.

Messages are written with a few of Rich's style tags (``[red]``, ``[bold]``).
Whatever else stands in square brackets is text: an error from DuckDB, a list
in SQL, the title of a pull request. Rich reads that as markup too, drops it,
and raises when it looks like a closing tag, so a command could end in a
traceback over the message it was about to print.
"""

from __future__ import annotations

import os
import re
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from rich import box
from rich.console import Console
from rich.errors import MarkupError
from rich.measure import Measurement
from rich.segment import Segment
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


def count(n: int, what: str) -> str:
    """``1 check``, ``3 checks``."""
    return f"{n:,} {what}{'' if n == 1 else 's'}"


def printed_whole(console: Console) -> bool:
    """Whether the lines go to a file or another program, which has no width, unless ``COLUMNS`` gives it one."""
    return not console.is_terminal and not os.environ.get("COLUMNS")


class _Whole:
    """A table at its full width, wherever it is printed."""

    def __init__(self, table: Table, width: int) -> None:
        self.table, self.width = table, width

    def __rich_console__(self, console: Console, options: Any) -> Iterator[Any]:
        for line in console.render_lines(self.table, options.update(width=self.width), pad=False):
            yield from line
            yield Segment.line()


def _fitted(table: Table, console: Console) -> Any:
    """``table`` so that no name in it is broken over two lines.

    A file or another program gets one line for each row, however long. In a terminal that is too narrow the
    lines between the columns go first, then sentences are wrapped, and when the names alone do not fit, each row
    is written as a block with one line for each column.
    """
    for column in table.columns:
        # A cut name cannot be told from its neighbour, nor used in the next command.
        if column.overflow == "ellipsis" and not column.no_wrap:
            column.overflow = "fold"
    wide = console.options.update(width=100_000)
    needs = Measurement.get(console, wide, table).maximum
    if needs <= console.width or not table.columns or table.expand:
        return table
    if printed_whole(console):
        table.title_justify = "left"
        return _Whole(table, needs)

    table.box, table.show_edge, table.pad_edge, table.padding = box.SIMPLE_HEAD, False, False, (0, 1, 0, 0)
    sizes = [table._measure_column(console, wide, column) for column in table.columns]
    left = console.width - (len(sizes) - 1) - sum(m.minimum for m in sizes)
    if left < 0:
        return _as_blocks(table, console)
    for column, size in sorted(zip(table.columns, sizes), key=lambda p: p[1].maximum - p[1].minimum):
        more = min(left, size.maximum - size.minimum)
        left -= more
        column.min_width = column.max_width = None
        column.width = size.minimum + more - (0 if column is table.columns[-1] else 1)
    return table


def _as_blocks(table: Table, console: Console) -> Table:
    """Each row as a block of lines, "column  value"."""
    blocks = Table(title=table.title, box=None, show_header=False, padding=(0, 1, 0, 0), title_justify="left")
    blocks.add_column(style="dim", no_wrap=True)
    blocks.add_column(overflow="fold")
    rows = list(zip(*(column.cells for column in table.columns)))
    for i, row in enumerate(rows):
        if i:
            blocks.add_row("", "")
        for column, value in zip(table.columns, row):
            if not isinstance(value, str) or value.strip() not in ("", "-"):
                blocks.add_row(column.header, value)
    return blocks


def lean_table(columns: list[tuple[str, dict[str, Any]]], rows: list[list[str]], **options: Any) -> Table:
    """A table without the columns that have nothing in them. ``columns`` is header and options."""
    used = [i for i, _ in enumerate(columns) if any(row[i] for row in rows)]
    table = Table(**options)
    for i in used:
        table.add_column(columns[i][0], **columns[i][1])
    for row in rows:
        table.add_row(*(row[i] for i in used))
    return table


_CARET = re.compile(r"^ *\^[\^~ ]*$")


def _under_the_word(text: str, width: int) -> str:
    """``text`` with each line of code that has a caret under it cut to ``width`` around the caret.

    Wrapped, the caret would stand on a line of its own and point at nothing.
    """
    lines = text.split("\n")
    for i in range(len(lines) - 1):
        code, caret = lines[i], lines[i + 1]
        if len(code) <= width or not _CARET.match(caret):
            continue
        at = caret.index("^")
        end = min(len(code), at + max(width // 3, len(caret.strip())))
        start = max(0, end - (width - 6))
        lines[i] = ("..." if start else "") + code[start:start + width - 6] + ("..." if start + width - 6 < len(code) else "")
        lines[i + 1] = (caret[start:] if not start else " " * (3 + at - start) + caret.strip())[:width]
    return "\n".join(lines)


class HavnConsole(Console):
    """A Rich console that styles havn's own tags and prints the rest as it is."""

    def __init__(self, **options: Any) -> None:
        # Without this, "status:ok:" comes out with an emoji in it.
        super().__init__(**{"emoji": False, **options})

    @property
    def room(self) -> int:
        """How many characters there are on a line where this prints; plenty in a file or for another program."""
        other = _elsewhere.get()
        target = other[1 if self.stderr else 0] if other else self
        return 1000 if printed_whole(target) else target.width

    def print(self, *objects: Any, **options: Any) -> None:
        other = _elsewhere.get()
        target = other[1 if self.stderr else 0] if other else self
        if len(objects) == 1 and isinstance(objects[0], Table) and not options:
            objects = (_fitted(objects[0], target),)
            options = {"crop": not isinstance(objects[0], _Whole)}
        elif printed_whole(target) and objects and all(isinstance(o, str) for o in objects):
            options = {"soft_wrap": True, **options}
        elif any(isinstance(o, str) and "^" in o for o in objects):
            objects = tuple(_under_the_word(o, target.width) if isinstance(o, str) else o for o in objects)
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
