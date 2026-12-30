"""Months whose figures stand still in answers, dashboards and reports.

When somebody who may change answers locks the months up to one of them, the rows those months
have in the models behind the saved answers are copied into ``_havn``. Answers
then read the copy for the locked months and the model for the rest
(:func:`holder`, put on the query after the governance rewrites, so a mask or a
row policy holds for the copy too). Nothing else changes: the models, the
source and the engineer view have what was posted later, and
:func:`later_postings` says how much that is.

A copy is used as long as its model is calculated the same way. An answer
without a time dimension, such as what is owed today, has no months to lock.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import logging
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Any

import duckdb

from havn.engine.utils import quote_identifier

logger = logging.getLogger("havn.locked_months")

#: How many months back can be chosen.
MONTHS_BACK = 24


def _named(relation: str) -> str:
    return ".".join(quote_identifier(p) for p in relation.split(".", 1))


def until(conn: duckdb.DuckDBPyConnection) -> _dt.date | None:
    """The first day that is not locked, or None when no month is."""
    try:
        row = conn.execute("SELECT until FROM _havn.locked_months ORDER BY locked_at DESC LIMIT 1").fetchone()
    except duckdb.CatalogException:
        return None
    return row[0] if row else None


def described(conn: duckdb.DuckDBPyConnection, today: _dt.date) -> dict[str, Any]:
    """The last locked month, who locked it, and the months that can be chosen, newest first. All of them are over."""
    from havn.engine.wizard.periods import add_months

    row = None
    if until(conn):
        row = conn.execute("SELECT until, locked_by, locked_at FROM _havn.locked_months ORDER BY locked_at DESC LIMIT 1").fetchone()
    last = f"{add_months(row[0], -1):%Y-%m}" if row else None
    months = [f"{add_months(today.replace(day=1), -i):%Y-%m}" for i in range(1, MONTHS_BACK + 1)]
    return {"month": last, "by": row[1] if row else None, "at": row[2].isoformat() if row else None,
            "months": months if last in (None, *months) else [*months, last]}


def still_open(conn: duckdb.DuckDBPyConnection, period: dict, today: _dt.date) -> str | None:
    """The last month of ``period`` as YYYY-MM, when it is over and its figures can still change; None else."""
    try:
        last = _dt.date.fromisoformat(str(period["end"])[:10]) - _dt.timedelta(days=1)
        held = until(conn)
    except (KeyError, ValueError, duckdb.Error):
        return None
    month = last.replace(day=1)
    if month >= today.replace(day=1) or (held and month < held):
        return None
    return f"{month:%Y-%m}" if f"{month:%Y-%m}" in described(conn, today)["months"] else None


def _models(project_dir: Path, metrics: dict) -> dict[str, tuple[str, set[str]]]:
    """``{relation: (time column, grains)}`` of the models the saved answers read their numbers from."""
    from havn.engine.wizard import answers

    out: dict[str, tuple[str, set[str]]] = {}
    for answer in answers.list_answers(project_dir):
        spec = answer.get("spec") or {}
        for name in spec.get("metrics") or []:
            m = metrics.get(name)
            if m is not None and m.time_dimension and "." in m.model:
                out.setdefault(m.model.lower(), (m.time_dimension, set()))[1].add(str(spec.get("grain") or ""))
    return out


def _unit(conn, relation: str, column: str, grains: set[str]) -> str:
    """The stretch of time a row covers: a month at most, unless every row and every answer is per quarter or year."""
    if not grains <= {"quarter", "year"}:
        return "month"
    day = f"CAST({quote_identifier(column)} AS DATE)"
    for grain in ("year", "quarter"):
        if conn.execute(f"SELECT bool_and({day} = date_trunc('{grain}', {day})) FROM {_named(relation)}").fetchone()[0]:
            return grain
    return "month"


def _content(conn, relation: str) -> str:
    row = conn.execute("SELECT content_hash FROM _havn.model_state WHERE model_path = ?", [relation]).fetchone()
    return row[0] if row else ""


def _exists(conn, relation: str) -> bool:
    return bool(conn.execute(
        "SELECT 1 FROM information_schema.tables WHERE table_catalog = current_database() "
        "AND lower(table_schema) || '.' || lower(table_name) = ?", [relation]).fetchone())


def _hold(conn, relation: str, column: str, unit: str, end: _dt.date, had: tuple | None) -> None:
    """Keeps the rows of ``relation`` up to ``end``, whole quarters and years only. What is kept already stays as it is."""
    from havn.engine.wizard.periods import MONTHS_IN, add_months

    end = add_months(end, -((end.month - 1) % MONTHS_IN[unit]))
    copy = "locked_" + hashlib.sha256(relation.encode()).hexdigest()[:16]
    day, now = f"CAST({quote_identifier(column)} AS DATE)", _content(conn, relation)
    if had and had[4] == now and had[2] == column:
        conn.execute(f"DELETE FROM _havn.{copy} WHERE {day} >= ?", [end])
        if end > had[3]:
            conn.execute(f"INSERT INTO _havn.{copy} BY NAME SELECT * FROM {_named(relation)} WHERE {day} >= ? AND {day} < ?",
                         [had[3], end])
    else:
        conn.execute(f"CREATE OR REPLACE TABLE _havn.{copy} AS SELECT * FROM {_named(relation)} WHERE {day} < ?", [end])
    conn.execute("DELETE FROM _havn.locked_models WHERE relation = ?", [relation])
    conn.execute("INSERT INTO _havn.locked_models VALUES (?, ?, ?, ?, ?, ?)",
                 [relation, copy, column, end, now, unit])


def _kept(conn) -> dict[str, tuple]:
    return {r[0]: r for r in conn.execute("SELECT relation, copy, time_column, until, content_hash FROM _havn.locked_models").fetchall()}


def _apply(conn, project_dir: Path, metrics: dict, end: _dt.date | None, *, only_new: bool = False) -> None:
    kept = _kept(conn)
    models = _models(project_dir, metrics) if end else {}
    for relation, (_, copy, *_) in kept.items():
        if relation not in models:
            conn.execute(f"DROP TABLE IF EXISTS _havn.{copy}")
            conn.execute("DELETE FROM _havn.locked_models WHERE relation = ?", [relation])
    for relation, (column, grains) in models.items():
        if not _exists(conn, relation) or only_new and relation in kept and kept[relation][4] == _content(conn, relation):
            continue
        _hold(conn, relation, column, _unit(conn, relation, column, grains), end, kept.get(relation))


def lock(conn: duckdb.DuckDBPyConnection, project_dir: Path, metrics: dict, month: str | None, user: str) -> None:
    """Lock every month up to and including ``month`` (YYYY-MM), or none."""
    from havn.engine.wizard.periods import add_months

    end = add_months(_dt.date.fromisoformat(f"{month}-01"), 1) if month else None
    conn.execute("BEGIN")
    try:
        _apply(conn, project_dir, metrics, end)
        conn.execute("DELETE FROM _havn.locked_months")
        if end:
            conn.execute("INSERT INTO _havn.locked_months (until, locked_by) VALUES (?, ?)", [end, user])
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise


def after_change(conn: duckdb.DuckDBPyConnection, project_dir: Path, metrics: dict) -> None:
    """Keeps the locked months of an answer that is new or calculated in a new way, and lets go of the ones that are gone."""
    if end := until(conn):
        conn.execute("BEGIN")
        try:
            _apply(conn, project_dir, metrics, end, only_new=True)
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise


def _held(conn) -> dict[str, tuple[str, str, _dt.date, str]]:
    """``{relation: (copy, time column, first day read from the model, what a row covers)}`` of the copies in use."""
    try:
        rows = conn.execute(
            "SELECT k.relation, k.copy, k.time_column, k.until, k.unit FROM _havn.locked_models k "
            "LEFT JOIN _havn.model_state s ON s.model_path = k.relation "
            "WHERE k.content_hash = coalesce(s.content_hash, '')").fetchall()
    except duckdb.CatalogException:
        return {}
    return {r[0]: r[1:] for r in rows}


def holder(conn: duckdb.DuckDBPyConnection) -> Callable[[str], str] | None:
    """What makes a checked query read the locked months from their copy, or None when nothing is locked."""
    held = _held(conn)
    if not held:
        return None

    def hold(sql: str) -> str:
        import sqlglot
        from sqlglot import exp

        lowered = sql.lower()
        if not any(r.split(".", 1)[1] in lowered for r in held):
            return sql
        tree = sqlglot.parse_one(sql, read="duckdb")
        found = [t for t in tree.find_all(exp.Table) if f"{t.db}.{t.name}".lower() in held]
        for table in found:
            relation = f"{table.db}.{table.name}".lower()
            copy, column, end, _ = held[relation]
            day = f"CAST({quote_identifier(column)} AS DATE)"
            both = sqlglot.parse_one(
                f"SELECT * FROM {_named(relation)} WHERE {day} IS NULL OR {day} >= DATE '{end}' "
                f"UNION ALL BY NAME SELECT * FROM _havn.{copy}", read="duckdb")
            table.replace(exp.Subquery(this=both, alias=exp.TableAlias(this=exp.to_identifier(table.alias or table.name, quoted=True))))
        return tree.sql(dialect="duckdb") if found else sql

    return hold


def later_postings(conn, answer: dict, metrics: dict, user: dict, locale: str,
                   start: _dt.date | None = None, end: _dt.date | None = None) -> str | None:
    """What was posted in the answer's locked months after they were locked, or None. Up to, not including, ``end``."""
    held = _held(conn)
    spec = answer.get("spec") or {}
    metric = metrics.get(str((spec.get("metrics") or [""])[0]))
    if metric is None or metric.model.lower() not in held or not metric.time_dimension:
        return None
    try:
        return _said(conn, answer, metrics, user, locale, *held[metric.model.lower()][2:], start, end)
    except Exception:  # noqa: BLE001 - a person who may not read the number is told nothing about it
        logger.info("The locked months of %s were not compared", answer.get("slug"), exc_info=True)
        return None


def _said(conn, answer: dict, metrics: dict, user: dict, locale: str, cut: _dt.date, step: str,
          start: _dt.date | None, end: _dt.date | None) -> str | None:
    from havn.engine.ai.spec import QuerySpec, compile_spec
    from havn.engine.wizard import answers, small_groups
    from havn.engine.wizard.copy import t
    from havn.engine.wizard.figures import say, say_period
    from havn.engine.wizard.plan import unit

    own = answer["spec"]
    spec = QuerySpec.from_dict({**own, "metrics": own["metrics"][:1], "dimensions": [], "order_by": [], "limit": None,
                                "grain": step})
    spec.start = max((str(x) for x in (own.get("start"), start) if x), default=None)
    spec.end = min(str(x) for x in (own.get("end"), end, cut) if x)
    if spec.start and spec.start >= spec.end:
        return None
    sql = compile_spec(spec, metrics)

    def read(live: bool) -> dict:
        got = small_groups.hide(conn, answer, metrics, spec, answers.read_rows(conn, sql, user, live=live))
        return {row[0]: row[-1] for row in got["rows"] if row[0] is not None}

    then, now = read(False), read(True)
    if any(isinstance(v, str) for v in (*then.values(), *now.values())):
        return None
    apart = []
    for day in sorted({*then, *now}):
        a, b = Decimal(str(then.get(day) or 0)), Decimal(str(now.get(day) or 0))
        if abs(b - a) >= Decimal("0.005"):
            apart.append((say_period(day, spec.grain, locale), a, b))
    if not apart:
        return None
    of = unit(answer, locale)
    points = "points" if of == "%" else of
    if len(apart) == 1:
        name, a, b = apart[0]
        return t("locked.one", locale, period=name[:1].upper() + name[1:], then=say(a, of, locale), now=say(b, of, locale),
                 change=say(b - a, points, locale, signed=True))
    listed = ", ".join(f"{name} ({say(b - a, points, locale, signed=True)})" for name, a, b in apart[-3:])
    return t("locked.some" if len(apart) < 4 else "locked.many", locale, periods=listed, n=len(apart))
