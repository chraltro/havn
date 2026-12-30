"""What a link to an answer, a dashboard or a report shows, and the names it leaves out.

A link reads as nobody in particular. The names a language model may not see
stand as stars in it, unless the sender says they are to be shown. Then it
shows what someone who may only read sees on the page, so a column that is
hidden from people is stars in every link. havn's own sentences follow the
figures. The words people wrote are never changed: the sender is told which
hidden names are in them before the link is made.
"""

from __future__ import annotations

import re
from typing import Any, Iterator

#: In a page's payload, the words that people wrote.
WRITTEN = ("title", "text", "summary", "comment", "about", "notes")
#: And where its tables and charts keep their rows.
ROWS = ("rows", "bars")
_MASKED = "***"
#: How many hidden names the sender is shown.
SHOWN_NAMES = 200


def reader(names: bool, shown_to: dict | None = None) -> dict:
    """Whoever opens a link, as a read of the warehouse has it.

    ``shown_to`` is somebody who is shown beforehand what that will be. The rows that person may not see stay out of it.
    """
    return {"username": "link", "role": "viewer", "simple_view": names, "on_page": True, **({"behalf": shown_to} if shown_to else {})}


def _strings(value: Any, key: str = "") -> Iterator[tuple[str, str]]:
    if isinstance(value, dict):
        for k, v in value.items():
            yield from _strings(v, str(k))
    elif isinstance(value, list):
        for v in value:
            yield from _strings(v, key)
    elif isinstance(value, str):
        yield key, value


def _cells(value: Any, inside: bool = False) -> Iterator[str]:
    """The texts in the rows of the tables and charts of a page."""
    if isinstance(value, dict):
        for k, v in value.items():
            yield from _cells(v, k in ROWS or inside and k in ("label", "name", "names"))
    elif isinstance(value, list):
        for v in value:
            yield from _cells(v, inside)
    elif isinstance(value, str) and inside:
        yield value


def left_out(own: Any, theirs: Any) -> list[str]:
    """The names in the figures the sender sees and the reader does not, read from the page as each of them gets it."""
    seen = set(_cells(theirs))
    return sorted({s.strip() for s in _cells(own) if s not in seen and _MASKED not in s and re.search(r"[^\W\d]{2}", s)})


def same_figures(page: dict, full: dict) -> dict:
    """``page`` with the number over a list of names as it stands on the dashboard.

    Names that are left out are one name to the reader, and "the 10 largest together" is then all of them. The number
    of those ten names nobody, so the reader gets it, where the rows are the same ones.
    """
    whole = {t["id"]: t for t in full.get("tiles") or [] if t.get("id")}

    def of(tile: dict) -> dict:
        other = whole.get(tile.get("id")) or {}
        told = other.get("of") or {}
        if (tile.get("of") or told.get("kind") != "listed" or [b[0] for b in tile.get("bars") or []] != [_MASKED]
                or tile.get("value") is None or tile["value"] != other.get("value") or tile.get("from") != other.get("from")):
            return tile
        return {**tile, "of": told}

    return {**page, "tiles": [of(t) for t in page["tiles"]]} if page.get("tiles") else page


def without(page: Any, names: list[str], key: str = "") -> Any:
    """``page`` with ``names`` taken out of everything but what people wrote."""
    from havn.engine.wizard.meeting import name_pattern

    if not names:
        return page
    said = name_pattern(names)

    def clean(value: Any, key: str) -> Any:
        if isinstance(value, dict):
            return {k: clean(v, str(k)) for k, v in value.items()}
        if isinstance(value, list):
            return [clean(v, key) for v in value]
        return said.sub(_MASKED, value) if isinstance(value, str) and key not in WRITTEN else value

    return clean(page, key)


def written_with(page: Any, names: list[str]) -> list[dict]:
    """``{"text", "names"}`` for each text people wrote that holds one of ``names``."""
    from havn.engine.wizard.meeting import name_pattern

    if not names:
        return []
    said = name_pattern(names)
    out: dict[str, list[str]] = {}
    for key, text in _strings(page):
        if key in WRITTEN and (found := sorted(set(said.findall(text)))):
            out[text] = found
    return [{"text": text, "names": found} for text, found in out.items()]
