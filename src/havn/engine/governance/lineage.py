"""Column lineage for governance: what each output column was made from.

``sql_analysis.extract_column_lineage`` answers "which source columns feed
this column". Governance needs one more fact per column: whether it is the
source column passed through unchanged (``passthrough``). Masking follows any
derivation (``upper(email)`` is still an email), but a row filter can only be
moved onto a downstream column that holds exactly the upstream value: a
``CASE`` that swaps regions would otherwise turn ``region = 'north'`` into
"show me the south".

What a built table holds is what its model said *when it was built*, so the
lineage of every model is recorded at build time in ``_havn.model_lineage``
(:func:`save_model_lineage`) and read back at query time. Editing a model
file without rebuilding it does not change what governance believes the
table contains.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Iterable

import duckdb
from sqlglot import exp

logger = logging.getLogger("havn.governance")

# record = {"columns": {out: {"sources": [[table, col], ...], "passthrough": [t, c] | None}},
#           "reads": [table, ...], "traced": bool, "calls": [function, ...],
#           "rows": [[table, col], ...], "v": VERSION}. A column that only counts has "count": True.
# "value" is there when the column holds the values of its sources and not something worked out from them:
# {"of": [[table, col], ...], "done": [...]}, see Tracer.value.

#: Of the rules a record was written by. What an older havn wrote may leave out a column it did not recognise.
VERSION = 2

#: Functions that read a table named in a text, and what the storage knows of its values.
READS_ANYTHING = frozenset({"query", "query_table", "pragma_storage_info", "storage_info", "pragma_metadata_info"})
#: Functions that bring in something their arguments do not show.
_BRINGS_IN = READS_ANYTHING | {"getvariable", "stats"}


def trace_columns(
    query: str,
    column_catalog: dict[str, list[str]] | None,
    reads: list[str] | None = None,
) -> dict | None:
    """Lineage record for ``query``, or None when it cannot be traced at all.

    ``query`` must reference its tables schema-qualified (the governance
    catalog canonicalises view bodies before tracing them). ``calls`` are the
    functions in it that are not DuckDB's own as far as sqlglot knows, and
    ``rows`` the columns that decided how many rows one row became.
    """
    from havn.engine.sql_analysis import SKIP_SCHEMAS, _disambiguate, _table_fqn, parse_sql

    from .trace import Tracer, fully_read, function_name, resolve, spell_out

    parsed = parse_sql(query)
    if parsed is None or not isinstance(parsed, exp.Query):
        return None
    parsed = spell_out(parsed.copy())
    tables = sorted({
        _table_fqn(t) for t in parsed.find_all(exp.Table)
        if t.db and isinstance(t.this, exp.Identifier)
        and (t.db or "").lower() not in SKIP_SCHEMAS
    })
    calls = sorted({function_name(f) for f in parsed.find_all(exp.Func)})
    record: dict[str, Any] = {"columns": {}, "reads": tables, "traced": False, "calls": calls, "rows": [], "v": VERSION}
    if not fully_read(query, parsed):
        return record
    found = resolve(parsed, column_catalog or {}, reads or [])
    if found is None:
        return record
    root, _ = found
    tracer = Tracer(root, column_catalog or {}, lambda f: function_name(f) not in _BRINGS_IN)
    record["traced"] = True
    try:
        for index, select in enumerate(root.expression.selects):
            if isinstance(select, exp.Star) or (isinstance(select, exp.Column) and isinstance(select.this, exp.Star)):
                record["traced"] = False  # an unexpandable star: no idea which columns came out
                continue
            name = (select.alias_or_name or "").lower() or f"_col_{index}"
            origin = tracer.output(root, index)
            through = tracer.passed_on(root, select) if isinstance(root.expression, exp.Select) else None
            entry: dict[str, Any] = {"sources": sorted(map(list, origin.sources)), "passthrough": list(through) if through else None}
            if isinstance(root.expression, exp.Select) and tracer.counts(root, select):
                entry["count"] = True
            if held := tracer.output_value(root, index):
                entry["value"] = {"of": sorted(map(list, held[0])), "done": sorted(held[1])}
            if not origin.known:
                entry["unresolved"] = True
                record["traced"] = False
            record["columns"][_disambiguate(name, record["columns"])] = entry
        rows = tracer.row_making()
        record["rows"] = sorted(map(list, rows.sources))
    except Exception as e:  # noqa: BLE001 - not followed is an answer here
        logger.debug("Governance lineage failed: %s", e)
        record.update(columns={}, traced=False)
    return record


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------


def ensure_lineage_table(conn: duckdb.DuckDBPyConnection) -> None:
    """Kept for compatibility; the table is defined in :mod:`havn.engine.migrations`."""
    from havn.engine.database import ensure_meta_table

    ensure_meta_table(conn)


def save_model_lineage(conn: duckdb.DuckDBPyConnection, model: Any) -> None:
    """Record what ``model``'s built object was made from. Never raises."""
    try:
        from havn.engine.sql_analysis import fetch_column_catalog

        columns = with_inlined(fetch_column_catalog(conn), load_model_lineage(conn))
        record = trace_columns(model.query, columns, list(model.depends_on or []))
        if record is None:
            record = {"columns": {}, "reads": sorted(set(model.depends_on or [])), "traced": False, "v": VERSION}
        # A model's own dependency list is the better record of what it read
        # (it also has @depends_on and refs sqlglot found outside projections).
        record["reads"] = sorted(set(record.get("reads", [])) | {d.lower() for d in model.depends_on or []}
                                 | named_in_code(model, columns))
        ensure_lineage_table(conn)
        conn.execute("DELETE FROM _havn.model_lineage WHERE model_path = ?", [model.full_name])
        conn.execute(
            "INSERT INTO _havn.model_lineage (model_path, content_hash, materialized, lineage, built_at) "
            "VALUES (?, ?, ?, ?, current_timestamp)",
            [model.full_name, model.content_hash, model.materialized, json.dumps(record)],
        )
    except Exception as e:
        logger.debug("Could not save lineage for %s: %s", getattr(model, "full_name", "?"), e)


def named_in_code(model: Any, relations: Iterable[str]) -> set[str]:
    """The relations a Python model names anywhere in its file or its helpers.

    ``depends_on`` has those of ``ref`` and of SQL written where it is run.
    One put together first, or read with ``db.table``, is only seen here. What
    a placeholder stands for (``f"{layer}.customers"``) can be any schema.
    """
    info = getattr(model, "python", None)
    if info is None:
        return set()
    text = ""
    helpers = [root / h for h in info.helpers for root in info.search_path]
    for file in [model.path, *helpers]:
        try:
            text += file.read_text(encoding="utf-8") + "\n"
        except (OSError, UnicodeDecodeError):
            continue
    return relations_named(text, relations) - {model.full_name.lower()}


def relations_named(text: str, relations: Iterable[str]) -> set[str]:
    """Those of ``relations`` that ``text``, SQL or Python, has the name of."""
    named = {(s.lower(), t.lower()) for s, t in re.findall(r"""([\w}]+)["']?\s*\.\s*["']?(\w+)""", text)}
    anywhere = {t for s, t in named if s.endswith("}")}
    return {rel for rel in map(str.lower, relations) if (key := rel.split(".", 1)) and len(key) == 2
            and ((key[0], key[1]) in named or key[1] in anywhere)}


def with_inlined(columns: dict[str, list[str]], records: dict[str, dict]) -> dict[str, list[str]]:
    """``columns`` with those of the ephemeral models, which the database does not have."""
    return {**{path: list(record.get("columns") or {}) for path, record in records.items()
               if record.get("materialized") == "ephemeral"}, **columns}


def load_model_lineage(conn: duckdb.DuckDBPyConnection) -> dict[str, dict]:
    """``{model_path: record}`` for every model built since lineage was recorded."""
    try:
        rows = conn.execute(
            "SELECT model_path, materialized, lineage, content_hash FROM _havn.model_lineage"
        ).fetchall()
    except duckdb.Error:
        return {}
    out: dict[str, dict] = {}
    for path, materialized, raw, content_hash in rows:
        try:
            record = json.loads(raw) if isinstance(raw, str) else dict(raw or {})
        except (TypeError, ValueError):
            continue
        record["materialized"], record["content_hash"] = materialized, content_hash
        out[str(path).lower()] = record
    return out
