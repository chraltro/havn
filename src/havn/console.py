"""The console every ``havn`` command prints on.

Messages are written with a few of Rich's style tags (``[red]``, ``[bold]``).
Whatever else stands in square brackets is text: an error from DuckDB, a list
in SQL, the title of a pull request. Rich reads that as markup too, drops it,
and raises when it looks like a closing tag, so a command could end in a
traceback over the message it was about to print.
"""

from __future__ import annotations

import re
from typing import Any

from rich.console import Console
from rich.errors import MarkupError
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


class HavnConsole(Console):
    """A Rich console that styles havn's own tags and prints the rest as it is."""

    def __init__(self, **options: Any) -> None:
        # Without this, "status:ok:" comes out with an emoji in it.
        super().__init__(**{"emoji": False, **options})

    def render_str(self, text: str, **options: Any) -> Text:  # type: ignore[override]
        if "[" not in text:
            return super().render_str(text, **options)
        try:
            return super().render_str(_TAG.sub(_literal, text), **options)
        except MarkupError:
            # A closing tag nothing opened: part of the text after all.
            return super().render_str(text, **{**options, "markup": False})
