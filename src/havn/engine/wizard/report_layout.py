"""How a meeting report looks: what a person chose to show in each part of it.

:func:`meeting.content` reads everything a section can say. What of it is
shown is decided here, last: just before a draft is sent to the page and just
before a report is frozen. What is turned off is not in what is sent. The
choices change no figure, so a text written about the figures stays valid.

``choices`` is ``{"author", "ore", "appendix": {"figures", "checks"}, "sections": {slug: …}}``
and holds only what differs from the usual.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

#: What a section shows unless somebody chose otherwise. ``table`` None is the usual: a table the chart does not say already.
#: ``compared`` is every comparison with another period or a budget, ``without`` the columns that are left out, and
#: ``ore`` whether amounts have two decimals, None for what is chosen for the whole report.
SECTION = {"title": None, "about": None, "figure": True, "compared": True, "caveat": True, "chart": True, "table": None, "all_rows": False,
           "paper_rows": True, "checks": True, "new_page": False, "lines": False, "ore": None, "without": []}
APPENDIX = {"figures": True, "checks": False}
#: The part of an answer's explanation that fits under its heading.
ABOUT_MAX = 240
#: The lines a table from a dashboard shows, as every other table in the report. One or two more are not left out.
ROWS = 10
#: And the most of the lines that go with it, for the one who asks for all of them and for paper.
ALL_ROWS = 200


def in_short(text: str | None) -> str | None:
    """The first two sentences of ``text``, one when they are long."""
    if not text:
        return None
    sentences = re.split(r"(?<=[.!?])\s+(?=[A-ZÆØÅ])", str(text).strip())
    both = " ".join(sentences[:2])
    return both if len(both) <= ABOUT_MAX else sentences[0]


def chosen(choices: dict | None, slug: str) -> dict:
    """What is shown of the section, the usual where nobody chose."""
    own = ((choices or {}).get("sections") or {}).get(slug) or {}
    return {**SECTION, **{k: v for k, v in own.items() if k in SECTION}}


def appendix(choices: dict | None) -> dict:
    return {**APPENDIX, **((choices or {}).get("appendix") or {})}


def lasting(choices: dict | None) -> dict | None:
    """The choices the next report of a schedule starts with: all but the comments on single lines."""
    if not choices:
        return None
    sections = {slug: {k: v for k, v in s.items() if k != "notes"} for slug, s in (choices.get("sections") or {}).items()}
    return {**choices, "sections": {slug: s for slug, s in sections.items() if s}}


def _key(row: list, split: int) -> str:
    """A name for a line that stays when its numbers change."""
    return hashlib.sha256(json.dumps(row[:split], ensure_ascii=False, default=str).encode()).hexdigest()[:12]


def of_chart(s: dict, locale: str) -> dict | None:
    """The numbers a section's chart is drawn from, as a table."""
    from havn.engine.dashboards.pictures import _word

    drawn, chart, tile = s.get("picture"), s.get("chart"), s.get("tile")
    if tile:
        got = tile.get("result")
        if tile.get("form") != "chart" or not got:
            return None
        return {"columns": [{"name": n, "type": t} for n, t in zip(got["columns"], got["column_types"])], "rows": got["rows"],
                "row_count": len(got["rows"]), "truncated": bool(got.get("truncated"))}
    if drawn and (drawn.get("grain") or len(drawn["rows"]) > 1):
        grain, last = drawn.get("grain"), len(drawn["rows"]) - 1
        known = {c["name"]: c.get("label") for c in (s.get("table") or {}).get("columns") or []}
        name = grain or drawn["x"]
        columns = [{"name": name, "type": "DATE" if grain else "VARCHAR", **({"label": known[name]} if known.get(name) else {})}]
        for x in drawn["series"]:
            label = x.get("label") or (_word(x["name"], x["rest"], locale) if x["rest"] or drawn.get("split") else None)
            columns.append({"name": str(x["name"] or x["metric"]), "type": "DOUBLE", **({"label": str(label)} if label else {})})
        rows = [[_word(r[0], bool(drawn.get("rest")) and i == last, locale) if not grain else r[0], *r[1:]] for i, r in enumerate(drawn["rows"])]
    elif chart:
        columns = [{"name": chart["grain"], "type": "DATE"},
                   {"name": s.get("metric") or "value", "type": "DOUBLE", **({"label": s["label"]} if s.get("label") else {})}]
        rows = chart["points"]
    else:
        return None
    return {"columns": columns, "rows": rows, "row_count": len(rows), "truncated": False}


def numbered(s: dict, locale: str) -> dict:
    """The section with the numbers behind its chart, where the report has them at its end."""
    out = {k: v for k, v in s.items() if k != "figures_at_end"}
    # Bars have their numbers written on them.
    if s.get("figures_at_end") and s.get("problem") is None and (s.get("picture") or {}).get("form") != "bars":
        out["numbers"] = of_chart(s, locale)
    return out


def _uncompared(every: dict, table: dict) -> dict:
    """``every`` without what each row was in the earlier periods, and without the rows only they have."""
    width, held = len(table["columns"]), min(len(table["rows"]), len(every["rows"]))
    return {**every, "columns": every["columns"][:width], "rows": [r[:width] for r in every["rows"][:held]], "at": [i for i in every["at"] if i < held]}


def _table(s: dict, every: dict, own: dict, noted: list[int]) -> dict:
    """The rows with what each was in the earlier periods, and which of them are shown before somebody asks for the rest.

    ``noted`` are the ones with a comment beside them.
    """
    from havn.engine.dashboards.forms import cut

    table = {k: v for k, v in s["table"].items() if k != "ends"}
    first, held = sorted({*every["at"], *noted}), min(len(table["rows"]), ALL_ROWS)
    # A line that only an earlier period has is not one more of the answer's rows, and stands here only when it moved much.
    kept = [i for i in range(len(every["rows"])) if own["all_rows"] or i < held or i in first]
    columns = every["columns"]
    if len(kept) < len(every["rows"]):
        # The rest of an earlier period is not here to be added up.
        columns = [*columns[:len(table["columns"])], *({k: v for k, v in c.items() if k != "adds"} for c in columns[len(table["columns"]):])]
    out = {**table, "columns": columns, "rows": [every["rows"][i] for i in kept]}
    if own["all_rows"] or len(first) == len(kept):
        return {**out, "row_count": max(table["row_count"], len(kept))}
    ends = s["table"].get("ends")
    if ends and first == cut(list(range(len(kept))), tuple(ends)):
        return {**out, "ends": ends}
    return {**out, "at": [kept.index(i) for i in first]}


def laid_out(content: dict, choices: dict | None, *, draft: bool) -> dict:
    """``content`` with only what is to be shown. For a ``draft`` with what can be chosen as well."""
    locale, at_end = content["locale"], appendix(choices)
    return {**content, "appendix": at_end, "ore": bool((choices or {}).get("ore")), "choices": choices or None,
            "sections": [_section(s, chosen(choices, s["slug"]), ((choices or {}).get("sections") or {}).get(s["slug"]) or {},
                                  at_end, locale, draft, bool((choices or {}).get("ore"))) for s in content["sections"]]}


def _section(s: dict, own: dict, raw: dict, at_end: dict, locale: str, draft: bool, ore: bool) -> dict:
    every = s.get("every")
    beside = bool(every and s.get("table") and len(every["columns"]) > len(s["table"]["columns"]))
    out: dict[str, Any] = {k: v for k, v in s.items() if k != "every"}
    can = {"about": bool(s.get("about")), "caveat": bool(s.get("caveat")), "checks": bool(s.get("checks")),
           "chart": bool(s.get("chart") or s.get("picture")), "table": bool(s.get("table")) or bool(of_chart(s, locale)) and not s.get("tile"),
           "all_rows": bool(every and len(every["rows"]) > len(every["at"])), "lines": False,
           "figure": s.get("value") is not None, "compared": bool(s.get("changes") or s.get("budget") or beside)}
    if not own["compared"]:
        out.update(changes=[], budget=None)
        every = _uncompared(every, s["table"]) if beside else every
    if not own["figure"]:
        out["figure_off"] = True
    if ore if own["ore"] is None else own["ore"]:
        out["look"] = {**(s.get("look") or {}), "amounts": "ore"}
    out["paper_rows"] = own["paper_rows"]
    if draft:
        out["usual"] = {"title": s["title"], "about": s.get("about") or ""}
    out["title"] = own["title"] or s["title"]
    out["about"] = s.get("about") if own["about"] is None else own["about"] or None
    if not own["caveat"]:
        out["caveat"] = None
    out["new_page"] = own["new_page"]
    if s.get("problem") is None:
        if s.get("table") and every:
            earlier = len(every["columns"]) > len(s["table"]["columns"])
            said = raw.get("notes") or {}
            known = [_key(r, every["split"]) for r in every["rows"]] if every["split"] else []
            can["lines"] = bool(known) and len(set(known)) == len(known)
            noted = [i for i, k in enumerate(known) if said.get(k)] if can["lines"] and own["lines"] else []
            out["table"] = _table(s, every, own, noted)
            keys = [_key(r, every["split"]) for r in out["table"]["rows"]] if every["split"] else []
            if can["lines"] and own["lines"]:
                out["notes"] = [str(said.get(k) or "") for k in keys]
                if draft:
                    out["keys"] = keys
                elif not any(out["notes"]):
                    del out["notes"]
            # The bars say each number themselves, and not what it was before.
            out["show_table"] = bool(earlier or own["table"] or own["lines"] or own["all_rows"])
        if out.get("table"):
            # The first column says what each line is.
            columns = [{"name": c["name"], "label": c.get("label")} for c in out["table"]["columns"][1:]]
            if gone := [c["name"] for c in columns if c["name"] in own["without"]]:
                # They stay with the report, as the table does: which names are to be hidden is read from it.
                out["columns_off"] = gone
        if own["table"] is False:
            # It stays with the report: which names are in the chart, and are to be hidden, is read from it.
            out["table_off"] = True
        elif own["table"] and not s.get("table"):
            out["table"], out["show_table"] = None if s.get("tile") else of_chart(s, locale), True
        if own["chart"]:
            out["figures_at_end"] = at_end["figures"]
        else:
            out.update(chart=None, picture=None)
            if s.get("tile") and s["tile"].get("form") == "chart":
                # The numbers instead of the drawing.
                out["tile"] = {**s["tile"], "form": "table"}
        tile = out.get("tile")
        rows = ((tile or {}).get("result") or {}).get("rows") or []
        if tile and tile.get("form") == "table" and len(rows) > ROWS + 2:
            can["all_rows"] = True
            if not own["all_rows"]:
                out["tile"] = {**tile, "result": {**tile["result"], "rows": rows[:ROWS], "row_count": len(rows)}}
    if not own["checks"] and not any(c["status"] == "fail" for c in s.get("checks") or []):
        # What does not agree is said whatever was chosen.
        out["checks_off"], out["checks"] = True, []
    if draft:
        out["choices"], out["can"] = {**own, "ore": bool(ore if own["ore"] is None else own["ore"])}, {**can, "ore": True}
        if s.get("problem") is None and out.get("table") and not out.get("table_off"):
            out["columns"] = columns
    return out


def public(content: dict) -> dict:
    """What the whole report says of itself beside its sections."""
    return {k: content.get(k) for k in ("appendix", "ore", "author", "wrote")}
