"""Lists of work: who did it, and for which job. Told from a table's names, like the rest of :mod:`.gate`."""

from __future__ import annotations

import duckdb

from havn.engine.ai.gate import _columns, _folded, _is_away, _is_health, _name_pay, _reasons

#: What work is done for. A column that begins with one of these, or is one of the short ones, says which.
_WORK_STARTS = ("oppdrag", "prosjekt", "project", "ordre", "order", "kunde", "customer", "klient", "client",
                "faktura", "invoice")
_WORK_TOKENS = {"job", "jobb", "sak", "saksnr", "saksnummer", "case", "ticket"}
#: ``job_title`` is what somebody is, and not what they worked on.
_TITLE_TOKENS = {"title", "tittel", "role", "rolle", "kategori", "category", "grade"}


def names_work(column: str) -> bool:
    """Whether a column says which job, order, project or customer a row is for."""
    tokens = _folded(column)
    return not _TITLE_TOKENS & set(tokens) and any(t in _WORK_TOKENS or t.startswith(_WORK_STARTS) for t in tokens)


def is_work_record(conn: duckdb.DuckDBPyConnection, schema: str, table: str) -> bool:
    """Whether a table about persons is a list of their work: each row says what it was done for."""
    return any(names_work(c) for c, _ in _columns(conn, schema, table))


def private_columns(conn: duckdb.DuckDBPyConnection, schema: str, table: str) -> set[str] | None:
    """The columns of a table about persons with their pay or birth number. None when it is about absence or health."""
    why = _reasons(conn, schema, table)
    names = [c.lower() for c, _ in _columns(conn, schema, table)]
    words = [t for n in (table, *names) for t in _folded(n)]
    if {"name_health", "value_health"} & set(why.values()) or any(_is_health(t) or _is_away(t) for t in words):
        return None
    return {c for c in names if why.get(c) in ("name_pay", "value_national_id") or _name_pay(c, True)}
