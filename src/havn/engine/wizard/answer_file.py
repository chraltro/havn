"""How an answer is written on disk: a file a person can review, and change in one place.

SQL stands as a block with a line for each clause. An account number that
several of the queries use stands once, under ``accounts``, and the queries and
the words name it. What only havn reads, the session and the digests, is last.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Any, Callable

import yaml

#: What nobody reviews, in this order at the end of the file.
MACHINE = ("written_for", "change_set_id", "session_id")

_CLASSES = {"1": "assets", "2": "debt", "3": "sales", "4": "goods", "5": "wages", "6": "costs", "7": "other_costs", "8": "finance"}
_ACCOUNT = r"(?:account|konto)(?!\w*name)(?!\w*navn)\w*(?:\"|\)|\s+AS\s+\w+\s*\)|::\w+)*\s+(?:NOT\s+)?"
_BETWEEN = re.compile(rf"({_ACCOUNT}BETWEEN\s+'?)(\d+)('?\s+AND\s+'?)(\d+)", re.IGNORECASE)
_IN = re.compile(rf"({_ACCOUNT}IN\s*\()(\d+(?:, \d+)+)(\))", re.IGNORECASE)
_PROSE = re.compile(r"\b(\d+)( to | til | and | og | ?[-\u2013] ?)(\d+)\b")
_NAMED = re.compile(r"\{accounts\.(\w+)\}")

# ---------------------------------------------------------------------------
# SQL with a line for each clause
# ---------------------------------------------------------------------------

_CLAUSES = {"SELECT", "FROM", "WHERE", "GROUP", "HAVING", "QUALIFY", "ORDER", "LIMIT", "UNION", "EXCEPT", "INTERSECT", "WINDOW"}
_JOINS = {"LEFT", "RIGHT", "FULL", "INNER", "OUTER", "CROSS", "SEMI", "ANTI", "ASOF", "NATURAL", "POSITIONAL", "JOIN"}
#: A query in parentheses, or a list of columns, that is no longer than this stays on its line.
_SHORT = 80


def laid_out(sql: str) -> str:
    """``sql`` over several lines with not one word changed. A text that has lines already, or comments, is left."""
    import sqlglot

    sql = sql.strip()
    if "\n" in sql:
        return "\n".join(line.rstrip() for line in sql.splitlines())
    if len(sql) <= _SHORT or "--" in sql or "/*" in sql:
        return sql
    try:
        tokens = sqlglot.tokenize(sql, read="duckdb")
    except sqlglot.errors.SqlglotError:
        return sql
    words = [sql[t.start:t.end + 1] for t in tokens]
    upper = [w.upper() for w in words]
    ends = _closing(words)
    out: list[str] = []
    # One for each parenthesis that is open: is it a query over several lines, are its columns one to a line, CASEs and BETWEENs that are open.
    levels: list[dict] = [_level(True, _long_list(tokens, upper, ends, 0))]

    def line(extra: int = 0) -> None:
        out.append("\n" + "  " * (2 * (sum(lv["query"] for lv in levels) - 1) + extra))

    for i, word in enumerate(words):
        now, before = levels[-1], upper[i - 1] if i else ""
        gap = " " if i and tokens[i].start > tokens[i - 1].end + 1 else ""
        is_join = upper[i] in _JOINS and (i + 1 >= len(words) or words[i + 1] != "(" or upper[i] == "JOIN")
        if word == ")" and len(levels) > 1:
            closed = levels.pop()
            if closed["query"]:
                line(1)
                gap = ""
        elif now["query"] and i and before != "(" and (
                (upper[i] in _CLAUSES and before not in ("DISTINCT", "ALL") and not now["case"]) or (is_join and before not in _JOINS)):
            line()
            gap = ""
            if upper[i] == "SELECT":
                now["columns"] = _long_list(tokens, upper, ends, i)
            elif upper[i] in _CLAUSES:
                now["columns"] = False
        elif upper[i] == "SELECT" and before == "ALL" and now["query"]:
            line()
            gap, now["columns"] = "", _long_list(tokens, upper, ends, i)
        elif now["query"] and now["columns"] and (before == "," or (before == "SELECT" and upper[i] not in ("DISTINCT", "ALL"))):
            line(1)
            gap = ""
        elif upper[i] in ("AND", "OR") and now["query"] and not now["case"] and not (upper[i] == "AND" and now["between"]):
            line(1)
            gap = ""
        if upper[i] == "BETWEEN":
            now["between"] += 1
        elif upper[i] == "AND" and now["between"]:
            now["between"] -= 1
        elif upper[i] == "CASE":
            now["case"] += 1
        elif upper[i] == "END" and now["case"]:
            now["case"] -= 1
        out.append(gap + word)
        if word == "(":
            end = ends.get(i, i)
            query = i + 1 < len(words) and upper[i + 1] in ("SELECT", "WITH") and tokens[end].end - tokens[i].start > _SHORT
            levels.append(_level(query, query and _long_list(tokens, upper, ends, i + 1)))
            if query:
                line()
    text = "".join(out)
    return text if "".join(text.split()) == "".join(sql.split()) else sql


def _level(query: bool, columns: bool) -> dict:
    return {"query": query, "columns": columns, "case": 0, "between": 0}


def _closing(words: list[str]) -> dict[int, int]:
    open_, ends = [], {}
    for i, word in enumerate(words):
        if word == "(":
            open_.append(i)
        elif word == ")" and open_:
            ends[open_.pop()] = i
    return ends


def _long_list(tokens: list, upper: list[str], ends: dict[int, int], at: int) -> bool:
    """Whether the columns of the SELECT at ``at`` are too long for one line."""
    i = at + 1
    while i < len(upper) and upper[i] not in ("FROM", ")", "UNION"):
        i = ends.get(i, i) + 1
    last = min(i, len(tokens)) - 1
    return upper[at] == "SELECT" and tokens[last].end - tokens[at].start > _SHORT


# ---------------------------------------------------------------------------
# One place for the accounts
# ---------------------------------------------------------------------------


def _each_text(data: Any, change: Callable[[str], str]) -> Any:
    if isinstance(data, str):
        return change(data)
    if isinstance(data, dict):
        return {k: _each_text(v, change) for k, v in data.items()}
    if isinstance(data, list):
        return [_each_text(v, change) for v in data]
    return data


def _each_sql(data: dict, change: Callable[[str], str]) -> dict:
    """``data`` with its queries through ``change``: the rows behind each number, and the controls."""
    def one(entry: Any) -> Any:
        return {**entry, "sql": change(entry["sql"])} if isinstance(entry, dict) and isinstance(entry.get("sql"), str) else entry

    out = dict(data)
    if isinstance(out.get("drill"), dict):
        drill = one(out["drill"])
        out["drill"] = {**drill, "also": [one(a) for a in drill["also"]]} if isinstance(drill.get("also"), list) else drill
    if isinstance(out.get("controls"), list):
        out["controls"] = [one(c) for c in out["controls"]]
    return out


class _Names:
    """What each account number or list is called. A name the file has already is kept."""

    def __init__(self, before: Any):
        self.names: dict[tuple[str, str], str] = {}
        for name, value in (before if isinstance(before, dict) else {}).items():
            role = "in" if isinstance(value, list) else "from" if str(name).endswith("_from") else "to"
            self.names[(role, _text(value))] = str(name)

    def of(self, role: str, value: str) -> str:
        if (role, value) not in self.names:
            stem = _CLASSES.get(value[0], "group") if re.match(r"\d{4}\b", value) else "group"
            taken, tail, n = set(self.names.values()), "" if role == "in" else f"_{role}", 1
            while (name := f"{stem}{'' if n == 1 else f'_{n}'}{tail}") in taken:
                n += 1
            self.names[(role, value)] = name
        return f"{{accounts.{self.names[(role, value)]}}}"


def _text(value: Any) -> str:
    return ", ".join(map(str, value)) if isinstance(value, list) else str(value)


def _once(data: dict) -> dict:
    """The accounts that two places in the queries name, written once and named there."""
    used: Counter = Counter()

    def count(sql: str) -> str:
        for m in _BETWEEN.finditer(sql):
            used.update([("from", m[2]), ("to", m[4])])
        used.update(("in", m[2]) for m in _IN.finditer(sql))
        return sql

    _each_sql(data, count)
    names = _Names(data.get("accounts"))

    def lift(role: str, value: str) -> str:
        return names.of(role, value) if used[(role, value)] > 1 else value

    def in_sql(sql: str) -> str:
        sql = _BETWEEN.sub(lambda m: m[1] + lift("from", m[2]) + m[3] + lift("to", m[4]), sql)
        return _IN.sub(lambda m: m[1] + lift("in", m[2]) + m[3], sql)

    def in_words(text: str) -> str:
        return _PROSE.sub(lambda m: lift("from", m[1]) + m[2] + lift("to", m[3])
                          if used[("from", m[1])] > 1 and used[("to", m[3])] > 1 else m[0], text)

    out = {k: v for k, v in _each_sql(data, in_sql).items() if k != "accounts"}
    out.update({k: _each_text(out[k], in_words) for k in ("summary", "steps", "assumptions") if out.get(k)})
    found = {name: [int(v) for v in value.split(", ")] if role == "in" else int(value)
             for (role, value), name in sorted(names.names.items(), key=lambda n: (int(n[0][1].split(",")[0]), n[1])) if used[(role, value)] > 1}
    if not found:
        return out
    before = "drill" if "drill" in out else "controls"
    return {k: v for key, value in out.items() for k, v in ((("accounts", found), (key, value)) if key == before else ((key, value),))}


# ---------------------------------------------------------------------------
# The file
# ---------------------------------------------------------------------------


class _Dumper(yaml.SafeDumper):
    pass


_Dumper.add_representer(str, lambda dumper, text: dumper.represent_scalar(
    "tag:yaml.org,2002:str", text, style="|" if "\n" in text else None))


def dump(data: dict) -> str:
    """The text of an answer's file."""
    data = _once(_each_sql(data, laid_out))
    data = {k: v for k, v in data.items() if k not in MACHINE} | {k: data[k] for k in MACHINE if k in data}
    return yaml.dump(data, Dumper=_Dumper, sort_keys=False, allow_unicode=True)


def load(text: str) -> dict:
    """What :func:`dump` was given, with the accounts back in the queries and the words."""
    data = yaml.safe_load(text) or {}
    accounts = data.get("accounts") if isinstance(data, dict) else None
    if not isinstance(accounts, dict):
        return data
    known = {str(k): _text(v) for k, v in accounts.items()}
    return {k: v if k == "accounts" else _each_text(v, lambda s: _NAMED.sub(lambda m: known.get(m[1], m[0]), s)) for k, v in data.items()}
