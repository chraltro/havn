"""Rows that a model lists for somebody to look at, and what people have said about them.

A model whose rows are each something odd carries ``@assert judged(flag_id, amount), severity=warn``. The check holds
when every row has a judgement. The first column names the row, and the others are what the judgement was made on: when
one of them changes, the row is open again.

A row that is wrong is put right where it comes from, and is then no longer in the list. One that is still there when
the list is made again, :data:`DAYS_TO_PUT_RIGHT` days after somebody said so, is open again.

Rows with the same :data:`CASE` are about the same thing and are gone through as one.

A judgement is of one row and is kept in ``_havn.judgements``, which is only added to. A rule is of every row like it
and stands in ``rules.yml`` in the project, where it can be read, changed and followed in Git::

    - model: gold.odd_postings
      when: kind = 'cost_missing' AND about = '5000 Wages' AND MONTH(day) = 6
      reason: No wages in June. Holiday pay is paid instead.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import duckdb
import sqlglot
import yaml
from sqlglot import exp
from sqlglot.errors import SqlglotError

from havn.clock import stamp
from havn.engine.database import ensure_meta_table, meta_column_exists
from havn.engine.rename.plan import atomic_write
from havn.engine.utils import quote_identifier, quote_text

#: What can be said of a row. ``open`` takes back what was said.
ANSWERS = ("fine", "wrong", "open")
RULES_FILE = "rules.yml"
#: What a check that waits for people says after its numbers.
WAITING = "rows waiting for a judgement"
#: How long a row that is wrong can stand before it waits for somebody again.
DAYS_TO_PUT_RIGHT = 7
#: The columns a list can have for what belongs together, and how much money that is about,
#: the same on each of its rows.
CASE, CASE_AMOUNT = "case_id", "case_amount"
#: Those that have been put right are told of this long.
_REMEMBERED = "INTERVAL 90 DAY"
_CHECK = re.compile(r"judged\(\s*(\w+(?:\s*,\s*\w+)*)\s*\)\s*$")
_HEADER = "# Rows that need nobody to look at them: the check named judged(...) in a model leaves them out.\n"


class RulesError(ValueError):
    """``rules.yml`` cannot be used as it is."""


@dataclass(frozen=True)
class Rule:
    """One entry in ``rules.yml``. ``lines`` is where it stands, from and up to."""

    model: str
    when: str
    reason: str
    by: str | None = None
    since: str | None = None
    lines: tuple[int, int] = (0, 0)


def columns_of(expr: str) -> list[str] | None:
    """The columns of a ``judged(...)`` check, or None when ``expr`` is another one."""
    found = _CHECK.match(expr.strip())
    return [c.strip() for c in found.group(1).split(",")] if found else None


def check_of(model: Any) -> str | None:
    """The ``judged(...)`` check a model carries."""
    return next((e for e, _ in model.assertion_specs if columns_of(e)), None)


def project_of(model: Any) -> Path | None:
    path = getattr(model, "path", None)
    return next((p for p in Path(path).resolve().parents if (p / "project.yml").is_file()), None) if path else None


# -- the rules ---------------------------------------------------------------


def _condition(text: str) -> bool:
    """Whether ``text`` is one condition and nothing after it."""
    try:
        [parsed] = sqlglot.parse(f"SELECT 1 WHERE {text}", dialect="duckdb")
    except (SqlglotError, ValueError, RecursionError):
        return False
    if not isinstance(parsed, exp.Select) or parsed.args.get("where") is None:
        return False
    return not {k for k, v in parsed.args.items() if v} - {"expressions", "where", "kind"}


def rules_in(project_dir: Path | None) -> list[Rule]:
    """The rules of the project. Raises :class:`RulesError` with the number of the one that is wrong."""
    file = project_dir / RULES_FILE if project_dir else None
    if not file or not file.is_file():
        return []
    text = file.read_text(encoding="utf-8")
    try:
        node, given = yaml.compose(text, Loader=yaml.SafeLoader), yaml.safe_load(text)
    except yaml.YAMLError as e:
        raise RulesError(f"{RULES_FILE} is not valid YAML: {str(e).splitlines()[0]}") from e
    if given is None:
        return []
    if not isinstance(given, list):
        raise RulesError(f"{RULES_FILE} should be a list of rules")
    out = []
    for i, (entry, at) in enumerate(zip(given, node.value), 1):
        entry = entry if isinstance(entry, dict) else {}
        for name in ("model", "when", "reason"):
            if not isinstance(entry.get(name), str) or not entry[name].strip():
                raise RulesError(f"Rule {i} in {RULES_FILE} has no `{name}`")
        if not _condition(entry["when"]):
            raise RulesError(f"Rule {i} in {RULES_FILE}: `when` is not one SQL condition")
        model, when, reason = (entry[name].strip() for name in ("model", "when", "reason"))
        by, since = (str(entry[name]) if entry.get(name) else None for name in ("by", "since"))
        out.append(Rule(model, when, reason, by, since, (at.start_mark.line, at.end_mark.line)))
    return out


def rules_for(model: Any) -> list[Rule]:
    return [r for r in rules_in(project_of(model)) if r.model.lower() == model.full_name.lower()]


def add_rule(project_dir: Path, rule: Rule) -> None:
    """Put ``rule`` last in ``rules.yml``, and leave what stands there as it is."""
    rules_in(project_dir)
    file = project_dir / RULES_FILE
    text = file.read_text(encoding="utf-8") if file.is_file() else _HEADER
    entry = {"model": rule.model, "when": rule.when, "reason": rule.reason,
             **({"by": rule.by} if rule.by else {}), **({"since": rule.since} if rule.since else {})}
    written = yaml.safe_dump([entry], sort_keys=False, allow_unicode=True, width=1000)
    atomic_write(file, text.rstrip("\n") + "\n" + written)


def remove_rule(project_dir: Path, model: str, when: str) -> bool:
    """Take a rule out of ``rules.yml`` with the lines it stands on."""
    found = next((r for r in rules_in(project_dir) if r.model.lower() == model.lower() and r.when == when), None)
    if found is None:
        return False
    file = project_dir / RULES_FILE
    lines = file.read_text(encoding="utf-8").splitlines(keepends=True)
    del lines[found.lines[0]:max(found.lines[1], found.lines[0] + 1)]
    atomic_write(file, "".join(lines))
    return True


# -- which rows are open -----------------------------------------------------


def _held(columns: list[str], row: str = "") -> str:
    """What a judgement was made on, as one text."""
    values = ", ".join(f"CAST({row}{quote_identifier(c)} AS VARCHAR)" for c in columns)
    return f"CAST([{values}]::VARCHAR[] AS VARCHAR)"


def _latest(model: str) -> str:
    return (
        f"SELECT * FROM _havn.judgements WHERE model_path = {quote_text(model)} "
        "QUALIFY ROW_NUMBER() OVER (PARTITION BY flag ORDER BY decided_at DESC, rowid DESC) = 1"
    )


def _open(conn: duckdb.DuckDBPyConnection, model: Any, columns: list[str], rules: list[Rule]) -> str:
    """The condition a row that nobody has judged meets."""
    parts = [f"NOT COALESCE(({r.when}\n), FALSE)" for r in rules]
    if meta_column_exists(conn, "judgements"):
        parts.append(
            f"NOT EXISTS (SELECT 1 FROM ({_latest(model.full_name)}) AS j WHERE j.answer <> 'open' "
            f"AND j.flag = CAST(judged_row.{quote_identifier(columns[0])} AS VARCHAR) "
            f"AND j.held = {_held(columns[1:], 'judged_row.')}"
            f"{_not_overdue(conn, model.full_name)})"
        )
    return " AND ".join(parts) or "TRUE"


def _not_overdue(conn: duckdb.DuckDBPyConnection, model: str) -> str:
    """That a judgement ``j`` still counts: what was to be put right has not stood here for too long."""
    if not meta_column_exists(conn, "model_state", "last_run_at"):
        return ""
    return (f" AND NOT COALESCE(j.answer = 'wrong' AND j.decided_at + INTERVAL {DAYS_TO_PUT_RIGHT} DAY < "
            f"(SELECT MAX(last_run_at) FROM _havn.model_state WHERE model_path = {quote_text(model.lower())}), FALSE)")


def count(conn: duckdb.DuckDBPyConnection, model: Any, columns: list[str]) -> tuple[int, int]:
    """How many rows are open, of how many."""
    waits = _open(conn, model, columns, rules_for(model))
    return conn.execute(
        f"SELECT COUNT(*) FILTER (WHERE {waits}), COUNT(*) FROM {model.full_name} AS judged_row").fetchone()


def said_of(open_rows: int, rows: int) -> str:
    if open_rows:
        return f"{open_rows:,} of {rows:,} {WAITING}"
    return f"all {rows:,} rows are judged" if rows else "no rows to judge"


def standing(conn: duckdb.DuckDBPyConnection, model: Any, columns: list[str], *, limit: int) -> dict[str, dict]:
    """``{flag: {open, held, rule, judgement}}`` of the rows in the table, those that wait first.

    ``judgement`` is the last thing said about the row, also when the row has changed and it no longer counts.
    """
    rules = rules_for(model)
    which = " ".join(f"WHEN ({r.when}\n) THEN {i}" for i, r in enumerate(rules))
    rows = conn.execute(
        f"SELECT CAST({quote_identifier(columns[0])} AS VARCHAR), {_held(columns[1:])}, "
        f"{_open(conn, model, columns, rules)}, {f'CASE {which} END' if rules else 'NULL'} "
        f"FROM {model.full_name} AS judged_row ORDER BY 3 DESC, 1 LIMIT {int(limit)}"
    ).fetchall()
    said = _last_said(conn, model)
    return {
        flag: {"open": bool(waits), "held": held, "rule": None if rule is None else rules[rule],
               "judgement": said.get(flag)}
        for flag, held, waits, rule in rows if flag is not None
    }


def _last_said(conn: duckdb.DuckDBPyConnection, model: Any) -> dict[str, dict]:
    if not meta_column_exists(conn, "judgements"):
        return {}
    found = conn.execute(
        f"SELECT flag, held, answer, reason, decided_by, decided_at FROM ({_latest(model.full_name)})").fetchall()
    return {flag: {"answer": answer, "reason": reason, "by": by, "at": stamp(at), "held": held}
            for flag, held, answer, reason, by, at in found if answer != "open"}


def put_right(conn: duckdb.DuckDBPyConnection, model: Any, *, limit: int = 50) -> list[dict]:
    """The rows somebody said were wrong and that are no longer in the list, the last ones first.

    Each is ``{flag, row, judgement}``.
    """
    columns = columns_of(check_of(model) or "") or []
    if not columns or not meta_column_exists(conn, "judgements", "row_then"):
        return []
    found = conn.execute(
        f"SELECT flag, row_then, reason, decided_by, decided_at FROM ({_latest(model.full_name)}) AS j "
        f"WHERE answer = 'wrong' AND row_then IS NOT NULL AND decided_at > now()::TIMESTAMP - {_REMEMBERED} "
        f"AND flag NOT IN (SELECT CAST({quote_identifier(columns[0])} AS VARCHAR) FROM {model.full_name} "
        f"WHERE {quote_identifier(columns[0])} IS NOT NULL) ORDER BY decided_at DESC, flag LIMIT {int(limit)}"
    ).fetchall()
    return [
        {
            "flag": flag,
            "row": json.loads(row),
            "judgement": {"answer": "wrong", "reason": reason, "by": by, "at": stamp(at)},
        }
        for flag, row, reason, by, at in found
    ]


# -- what people say ---------------------------------------------------------


def judge(
    conn: duckdb.DuckDBPyConnection, model: Any, flags: list[str], answer: str, *, reason: str, by: str | None,
) -> list[str]:
    """Write ``answer`` down for the rows named ``flags``, on what they hold now. Returns those that are there."""
    if answer not in ANSWERS:
        raise ValueError(f"Unknown answer: {answer}")
    columns = columns_of(check_of(model) or "") or []
    if not columns:
        raise ValueError(f"{model.full_name} has no judged(...) check")
    ensure_meta_table(conn)
    key = f"CAST({quote_identifier(columns[0])} AS VARCHAR)"
    return sorted(r[0] for r in conn.execute(
        f"INSERT INTO _havn.judgements (model_path, flag, held, answer, reason, decided_by, decided_at, row_then) "
        f"SELECT DISTINCT ON ({key}) ?, {key}, {_held(columns[1:])}, ?, ?, ?, now()::TIMESTAMP, to_json(judged_row) "
        f"FROM {model.full_name} AS judged_row WHERE {key} IN (SELECT UNNEST(?::VARCHAR[])) RETURNING flag",
        [model.full_name, answer, reason or None, by, flags],
    ).fetchall())


def keep_advice(conn: duckdb.DuckDBPyConnection, model: str, by: str, rows: list[tuple[str, str, str, dict]]) -> None:
    """Keep what the language model said of rows of ``model``: ``[(flag, held, answer, said)]``, one for each row."""
    ensure_meta_table(conn)
    for flag, held, answer, said in rows:
        conn.execute("DELETE FROM _havn.row_advice WHERE model_path = ? AND flag = ?", [model, flag])
        conn.execute("INSERT INTO _havn.row_advice VALUES (?, ?, ?, ?, ?, ?, now()::TIMESTAMP)",
                     [model, flag, held, answer, json.dumps(said, ensure_ascii=False), by])


def advice_on(conn: duckdb.DuckDBPyConnection, model: str) -> list[tuple[str, str, str, dict, str]]:
    """``[(flag, held, answer, said, by)]`` that is kept of rows of ``model``."""
    if not meta_column_exists(conn, "row_advice"):
        return []
    found = conn.execute(
        "SELECT flag, held, answer, said, given_by FROM _havn.row_advice WHERE model_path = ?", [model]).fetchall()
    return [(flag, held, answer, json.loads(said), by) for flag, held, answer, said, by in found]


def rule_like(
    conn: duckdb.DuckDBPyConnection, model: Any, flag: str, same: list[str], month_of: str | None,
) -> str | None:
    """The condition for the rows that hold what the row ``flag`` holds in ``same``, in its month of the year.

    None when there is no such row.
    """
    columns = columns_of(check_of(model) or "") or []
    if not columns or not (same or month_of):
        raise ValueError("A rule needs at least one column")
    types = _types_of(conn, model, same, month_of)
    values = [f"CAST({quote_identifier(c)} AS VARCHAR)" for c in same]
    values.append(f"MONTH({quote_identifier(month_of)})" if month_of else "NULL")
    row = conn.execute(
        f"SELECT {', '.join(values)} FROM {model.full_name} "
        f"WHERE CAST({quote_identifier(columns[0])} AS VARCHAR) = ? LIMIT 1", [flag]).fetchone()
    if row is None:
        return None
    parts = []
    for name, value in zip(same, row):
        column = _by_hand(conn, name)
        left = column if types[name] == "VARCHAR" else f"CAST({column} AS VARCHAR)"
        parts.append(f"{column} IS NULL" if value is None else f"{left} = {quote_text(value)}")
    if month_of:
        day = _by_hand(conn, month_of)
        parts.append(f"MONTH({day}) = {row[-1]}" if row[-1] else f"{day} IS NULL")
    return " AND ".join(parts)


def _types_of(conn: duckdb.DuckDBPyConnection, model: Any, same: list[str], month_of: str | None) -> dict[str, str]:
    """The type of every column of the model. ``same`` and ``month_of`` have to be among them."""
    types = {r[0]: str(r[1]) for r in conn.execute(f"DESCRIBE {model.full_name}").fetchall()}
    if unknown := [c for c in [*same, *filter(None, [month_of])] if c not in types]:
        raise ValueError(f"{model.full_name} has no column {unknown[0]}")
    if month_of and not types[month_of].startswith(("DATE", "TIMESTAMP")):
        raise ValueError(f"{month_of} is not a date")
    return types


def _by_hand(conn: duckdb.DuckDBPyConnection, name: str) -> str:
    """A column as somebody would write it, quoted only where it has to be."""
    reserved = conn.execute(
        "SELECT 1 FROM duckdb_keywords() WHERE keyword_name = ? AND keyword_category <> 'unreserved'", [name],
    ).fetchall()
    return name if re.fullmatch(r"[a-z_][a-z0-9_]*", name) and not reserved else quote_identifier(name)
