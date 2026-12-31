"""An answer whose rows are lines that add up on the way down, as an income statement does.

``statement`` in the answer says what the sum so far is called after some of the lines, and which model holds the list
of accounts for each line::

    {"list": "silver.result_lines", "none": "99 Ikke plassert",
     "stops": {"6": {"nb": "Driftsresultat", "en": "Operating result"}}}

The list is a model like any other: ranges of accounts in a ``VALUES``, where the narrowest range counts. An account
that somebody places gets a line of its own there, so the choice is in the project's files and nowhere else.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import sqlglot
from sqlglot import exp

from havn.engine.ai.spec import spec_of
from havn.engine.wizard.copy import pick
from havn.engine.wizard.plans.plan import sql_body

_NUMBER = re.compile(r"(\d+)\s")
#: The start of a line that is not part of the result.
LEFT_OUT = "0 "


class NotAList(ValueError):
    """The model that holds the lines has been written another way."""


def number_of(line: Any) -> int | None:
    found = _NUMBER.match(str(line or ""))
    return int(found[1]) if found else None


def stops(answer: dict, got: dict, locale: str) -> list[dict]:
    """``[{"after": 4, "name": "Driftsresultat"}]``: what all the rows down to there come to. The one after the last row
    names the sum of the table. None where the rows are not all here, in their own order."""
    named = (answer.get("statement") or {}).get("stops") or {}
    spec = spec_of(answer)
    if not named or got.get("truncated") or got.get("few") or len(spec.dimensions) != 1:
        return []
    at = [c.lower() for c in got["columns"]].index(spec.dimensions[0].lower())
    numbers = [number_of(row[at]) for row in got["rows"]]
    if None in numbers or numbers != sorted(numbers):
        return []
    out: dict[int, str] = {}
    for last, name in sorted((int(k), v) for k, v in named.items()):
        after = sum(1 for n in numbers if n <= last)
        # Two that come to the same are said once, by the one that promises the least.
        if after > 1 and after not in out:
            out[after] = pick(name, locale) or ""
    return [{"after": n, "name": name} for n, name in out.items()]


def leaves(answer: dict, got: dict) -> bool:
    """Whether some of the rows are of accounts that nobody has placed."""
    none, spec = (answer.get("statement") or {}).get("none"), spec_of(answer)
    if not none or len(spec.dimensions) != 1:
        return False
    at = [c.lower() for c in got["columns"]].index(spec.dimensions[0].lower())
    return any(row[at] == none for row in got["rows"])


# -- the accounts of each line -------------------------------------------------


def _list(plan: dict) -> dict:
    """The file of ``plan`` that has the list."""
    name = str(((plan.get("answer") or {}).get("statement") or {}).get("list") or "")
    where = f"transform/{name.replace('.', '/', 1)}.sql"
    file = next((f for f in plan.get("files") or [] if f.get("path") == where), None)
    if file is None:
        raise NotAList(where)
    return file


def _row(node: Any) -> tuple[int, int, str] | None:
    values = [e.this for e in node.expressions if isinstance(e, exp.Literal)] if isinstance(node, exp.Tuple) else []
    if not len(values) == len(node.expressions) == 3 or not values[0].isdigit() or not values[1].isdigit():
        return None
    return int(values[0]), int(values[1]), values[2]


def ranges(plan: dict) -> list[tuple[int, int, str]]:
    """``(first account, last account, line)`` for each row of the list.

    :class:`NotAList` when somebody has made it something else.
    """
    try:
        tree = sqlglot.parse_one(sql_body(str(_list(plan)["content"])), read="duckdb")
    except sqlglot.errors.SqlglotError as e:
        raise NotAList("the list does not parse") from e
    lists = list(tree.find_all(exp.Values))
    found = [_row(r) for r in lists[0].expressions] if len(lists) == 1 else []
    if not found or None in found:
        raise NotAList("the list is not one VALUES of accounts")
    return [r for r in found if r]


def line_of(account: int, held: list[tuple[int, int, str]]) -> str | None:
    """The line ``account`` is on, the way the SQL finds it.

    That is by its own number or the first four digits, narrowest range first.
    """
    numbers = {account, int(str(account)[:4])}
    fits = [(last - first, line) for first, last, line in held if any(first <= n <= last for n in numbers)]
    return min(fits)[1] if fits else None


def lines(held: list[tuple[int, int, str]]) -> list[str]:
    """The lines there are to choose, in their order, with the one that is not part of the result last."""
    found = sorted({line for _, _, line in held}, key=lambda x: (x.startswith(LEFT_OUT), number_of(x) or 0))
    return found


def unplaced(plan: dict, in_use: Iterable[int]) -> list[int]:
    """The accounts among ``in_use`` that no line holds."""
    held = ranges(plan)
    return sorted(n for n in in_use if line_of(n, held) is None)


def place(plan: dict, chosen: dict[tuple[int, int], str]) -> dict:
    """``plan`` with each range of accounts in ``chosen`` on its line. What is left out of the result is left out of the
    checks against the ledger too."""
    file, held = _list(plan), ranges(plan)
    if wrong := set(chosen.values()) - set(lines(held)):
        raise ValueError(f"no such line: {sorted(wrong)}")
    held = [r for r in held if r[:2] not in chosen] + [(*r, line) for r, line in chosen.items()]
    text = str(file["content"])
    if (found := _ROWS.search(text)) is None:
        raise NotAList("the list is not where it was")
    indent = " " * (found.start() - text.rfind("\n", 0, found.start()) - 1)
    written = f",\n{indent}".join(f"""({a}, {b}, '{line.replace("'", "''")}')""" for a, b, line in sorted(held))
    files = [
        {**f, "content": text[: found.start()] + written + text[found.end() :]} if f is file else f
        for f in plan["files"]
    ]
    return {**plan, "files": files, "controls": controls({**plan, "files": files})}


_ROW = r"\(\s*\d+\s*,\s*\d+\s*,\s*'(?:[^']|'')*'\s*\)"
_ROWS = re.compile(rf"{_ROW}(?:\s*,\s*{_ROW})*")


def controls(plan: dict) -> list[dict]:
    """The checks of ``plan``, each leaving out the accounts the list leaves out."""
    held = sorted(ranges(plan))
    out = []
    for c in plan.get("controls") or []:
        sql = str(c["sql"]).rstrip()
        for a, b, line in held:
            if not line.startswith(LEFT_OUT) or f"NOT BETWEEN {a} AND {b}" in sql:
                continue
            # An account in the range that has a line of its own is part of the result after all.
            still = [f"{_digits(d)} BETWEEN {c} AND {d}" for c, d, own in held
                     if a <= c and d <= b and (c, d) != (a, b) and not own.startswith(LEFT_OUT)]
            left_out = f"{_digits(b)} NOT BETWEEN {a} AND {b}"
            sql += f" AND ({' OR '.join([left_out, *still])})" if still else f" AND {left_out}"
        out.append({**c, "sql": sql})
    return out


def _digits(last: int) -> str:
    """The number an account is compared by: its first four digits where the range is of four."""
    return "CAST(LEFT(CAST(account_number AS VARCHAR), 4) AS INTEGER)" if last <= 9999 else "account_number"


def as_here(project_dir: Path, plan: dict) -> dict:
    """``plan`` with the list the company has already, where it has one: an account is placed once."""
    if not (plan.get("answer") or {}).get("statement"):
        return plan
    file = _list(plan)
    there = Path(project_dir) / file["path"]
    if not there.is_file():
        return plan
    text = there.read_text(encoding="utf-8")
    # A model that only happens to have the name is left alone, and the list gets another one.
    if not all(column in text for column in ("first_account", "last_account", "account_line")):
        return plan
    own = {**plan, "files": [{**f, "content": text} if f is file else f for f in plan["files"]]}
    try:
        return {**own, "controls": controls(own)}
    except NotAList:
        return own
