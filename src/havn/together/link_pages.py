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
from pathlib import Path
from typing import Any, Iterator

import sqlglot
from sqlglot import exp

from havn.engine.ai.gate import give_away
from havn.engine.wizard.meetings import meeting, report_layout
from havn.engine.wizard.saved import answers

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
    if not names:
        return page
    said = meeting.name_pattern(names)

    def clean(value: Any, key: str) -> Any:
        if isinstance(value, dict):
            return {k: clean(v, str(k)) for k, v in value.items()}
        if isinstance(value, list):
            return [clean(v, key) for v in value]
        return said.sub(_MASKED, value) if isinstance(value, str) and key not in WRITTEN else value

    return clean(page, key)


def written_with(page: Any, names: list[str]) -> list[dict]:
    """``{"text", "names"}`` for each text people wrote that holds one of ``names``."""
    if not names:
        return []
    said = meeting.name_pattern(names)
    out: dict[str, list[str]] = {}
    for key, text in _strings(page):
        if key in WRITTEN and (found := sorted(set(said.findall(text)))):
            out[text] = found
    return [{"text": text, "names": found} for text, found in out.items()]


def for_link(conn, project_dir: Path, content: dict, metrics: dict, names_shown: bool | None = None) -> dict:
    """The words and the public sections of a prepared report as whoever has a link gets them.

    ``names_shown`` is the sender's choice, None for a link made before there
    was one. Then a name masked in a section's table is masked in the words
    people wrote too. Otherwise their words stand, and ``hidden`` says which
    names were taken out of the figures, for the sender. A summary written from
    a section the reader does not get goes with it.
    """
    sections = [report_layout.numbered(masked_for_link(conn, project_dir, s, metrics, bool(names_shown)), content["locale"])
                for s in content["sections"]]
    names: set[str] = set()
    for was, s in zip(content["sections"], sections):
        table = s.get("table") or {"columns": []}
        for i, c in enumerate(table["columns"]):
            if c.get("hidden"):
                names |= {r[i] for r in was["table"]["rows"] if isinstance(r[i], str)}
        for column, found in (was.get("named") or {}).items():
            if s["problem"] == "withheld" or any(c["name"] == column and c.get("hidden") for c in table["columns"]):
                names |= set(found)
    names = {n for n in names if n.strip() and not n.startswith("***")}
    said = meeting.name_pattern(names)
    words = said if names_shown is None else meeting.name_pattern(())
    gone = {s["slug"] for s in sections if s["problem"] == "withheld"}
    return {"summary": "" if gone & set(content.get("summary_from") or []) else words.sub("***", content["summary"]),
            "hidden": sorted(names),
            "sections": [meeting.public_section({**s, "comment": words.sub("***", s["comment"]),
                                         **({"about": words.sub("***", s["about"])} if s.get("about") else {}),
                                         **({"notes": [words.sub("***", n) for n in s["notes"]]} if s.get("notes") else {}),
                                         **({"caveat": said.sub("***", s["caveat"])} if s.get("caveat") else {})}) for s in sections]}


def masked_for_link(conn, project_dir: Path, s: dict, metrics: dict, names_shown: bool = False) -> dict:
    """A section as whoever has a link to the report gets it: with every mask that a viewer without a name has,
    or with ``names_shown`` only those such a viewer has on a page of the simple view.

    The figures were read by whoever prepared the report, who may be exempt
    from a mask, and the simple view shows people the columns a language model
    may not see. A chart by a masked name goes, since all its bars would have
    the same one. A number calculated from a masked column takes the section
    with it.
    """
    if "relations" not in s:
        return s
    relations = {str(r).lower() for r in s["relations"]}
    masks = answers.policies_for(conn, project_dir, reader(names_shown)).masks
    masked = {(r, c) for r, c in ((f"{p['schema_name']}.{p['table_name']}".lower(), p["column_name"].lower()) for p in masks)
              if r in relations}
    if s.get("tile"):
        # What a query of its own does with a hidden column cannot be told from here.
        read = set(s["columns_read"])
        return meeting.public_section(s, hide=True) if "*" in relations or masked and ("*" in read or {c for _, c in masked} & read) else s
    if not masked:
        return s
    metric = metrics.get(s.get("metric") or "")
    if s.get("value") is not None:
        if metric is None:
            return meeting.public_section(s, hide=True)
        read = {c.name.lower() for c in sqlglot.parse_one(metric.measure, read="duckdb").find_all(exp.Column)}
        if any((metric.model.lower(), c) in masked for c in read):
            return meeting.public_section(s, hide=True)
    table = s.get("table")
    if not table:
        return s
    names = {c for _, c in masked}
    starred = {c["name"] for c in table["columns"] if c["name"].lower() in names}
    if not starred:
        return s
    starred |= give_away([c["name"] for c in table["columns"]], starred)
    at = {i for i, c in enumerate(table["columns"]) if c["name"] in starred}
    # The colours a chart was asked for are kept by the names they are for.
    return {**s, "picture": None, "look": None, **{k: None for k in ("said", "opening") if s.get(k)}, "table": {**table,
                           "columns": [{**c, "hidden": True} if i in at else c for i, c in enumerate(table["columns"])],
                           "rows": [["***" if i in at and v is not None else v for i, v in enumerate(r)] for r in table["rows"]]}}
