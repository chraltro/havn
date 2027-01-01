"""What each relation in the warehouse was made from, column by column."""

from __future__ import annotations

from typing import Any

import duckdb
import sqlglot
from sqlglot import exp

from havn.engine.sql_analysis import fetch_column_catalog

from .lineage import READS_ANYTHING, VERSION, load_model_lineage, named_in_code, trace_columns, with_inlined
from .relations import CatalogInfo, Key, ViewInfo, called_functions, key_of
from .trace import column_names, fully_read, spell_out

#: What havn adds to a snapshot model's rows that says nothing of their values.
_SNAPSHOT_COLUMNS = frozenset({"valid_from", "valid_to", "is_current", "is_deleted"})


def _as_built(record: dict, actual: list[str], column_catalog: dict[str, list[str]]) -> dict[str, dict]:
    """The record's columns under the names the relation has, and an entry for every column it does not explain.

    DuckDB names an expression without an alias after its text. A column an
    older version of the model left behind, or one havn added, can hold
    anything the model reads.
    """
    columns = dict(record.get("columns") or {})
    missing = [c for c in actual if c not in columns]
    if record.get("materialized") == "snapshot":
        missing = [c for c in missing if c not in _SNAPSHOT_COLUMNS]
    unnamed = [c for c in columns if c.startswith("_col_") and c not in actual]
    if missing and len(missing) == len(unnamed):
        given = dict(zip(unnamed, missing))
        return {given.get(c, c): entry for c, entry in columns.items()}
    everything = [[t, c.lower()] for t in record.get("reads", []) for c in column_catalog.get(str(t).lower(), [])]
    for c in missing:
        columns[c] = {"sources": everything, "passthrough": None, "unresolved": True}
    return columns


def _query_as_built(model: Any, record: dict | None, lineage: dict[Key, dict], catalog: CatalogInfo,
                    columns: list[str]) -> str | None:
    """The query that gives the table ``model`` built, or None when running it now could give something else.

    Only a plain table in SQL whose file is the one it was built from. The
    others hold more than their query gives (an incremental model, a
    snapshot), or read what no policy is applied to.
    """
    key = (model.schema.lower(), model.name.lower())
    mine = lineage.get(key) or {}
    if (record is None or model.is_python or model.materialized != "table" or record.get("materialized") != "table"
            or record.get("content_hash") != model.content_hash or not mine.get("traced", True) or mine.get("_reads_anything")
            or [c.lower() for c in mine.get("columns") or {}] != columns
            or len(mine.get("_reads_keys", [])) != len(mine.get("reads", []))
            or not all(catalog.exists(k) for k in mine["_reads_keys"])):
        return None
    try:
        tree = sqlglot.parse_one(model.query, read="duckdb")
        if not isinstance(tree, exp.Query) or tree.find(exp.Pivot, exp.TableSample) or called_functions(tree) & set(catalog.macros):
            return None
        catalog.canonicalize(tree, search=("main",))
        return tree.sql(dialect="duckdb")
    except sqlglot.errors.SqlglotError:
        return None


class Origins:
    """What each relation was made from: views as DuckDB has them, tables as their models said when they were built."""

    def __init__(self, conn: duckdb.DuckDBPyConnection, catalog: CatalogInfo, models: dict[str, Any]) -> None:
        self.catalog, self.models = catalog, models
        self.persisted = load_model_lineage(conn)
        self.columns = with_inlined(fetch_column_catalog(conn), self.persisted)
        # An ephemeral model has no table: its consumers read what is behind it, through its record.
        self.inlined = {tuple(name.split(".", 1)) for name, record in self.persisted.items()
                        if record.get("materialized") == "ephemeral"}
        self.lineage: dict[Key, dict] = {key: self._of_view(view) for key, view in catalog.views.items()}
        for key in sorted(catalog.tables | (self.inlined - set(catalog.views))):
            record = self._of_table(f"{key[0]}.{key[1]}")
            if record is not None:
                self.lineage[key] = {**record, "kind": "table"}
        for key, record in self.lineage.items():
            self._complete(key, record)

    def _of_view(self, view: ViewInfo) -> dict:
        if view.query is None:
            return {"columns": {}, "reads": [], "traced": False, "kind": "view"}
        record = trace_columns(view.query, self.columns) or {"columns": {}, "reads": [], "traced": False}
        if view.columns:
            # CREATE VIEW v (a, b): the body's projections are renamed in order.
            record["columns"] = dict(zip(view.columns, record["columns"].values()))
        record["kind"] = "view"
        return record

    def _of_table(self, name: str) -> dict | None:
        record, model = self.persisted.get(name), self.models.get(name)
        if record is not None and record.get("v") != VERSION:
            # Written by an older havn, which could miss a column. The model's file says the same
            # only if it is the same.
            if model is None or model.content_hash != record["content_hash"]:
                return {**record, "columns": {}, "traced": False}
            record = None
        elif record is not None and not record.get("traced") and self._still(model, record):
            # What havn could not follow when it was built it may have learned to since.
            return self._of_model(model)
        return record if record is not None or model is None else self._of_model(model)

    @staticmethod
    def _still(model: Any, record: dict) -> bool:
        """Whether a table is what the model's SQL makes now."""
        return (model is not None and getattr(model, "python", None) is None
                and model.content_hash == record["content_hash"])

    def _of_model(self, model: Any) -> dict:
        try:
            tree = sqlglot.parse_one(model.query, read="duckdb")
            known = fully_read(model.query, spell_out(tree), column_names(tree, self.columns))
            self.catalog.canonicalize(tree, search=("main",))
            record = trace_columns(tree.sql(dialect="duckdb"), self.columns, list(model.depends_on)) if known else None
        except Exception:
            record = None
        record = record or {"columns": {}, "traced": False}
        record["reads"] = sorted(set(record.get("reads", [])) | {d.lower() for d in model.depends_on}
                                 | named_in_code(model, self.columns))
        record["materialized"] = model.materialized
        return record

    def _complete(self, key: Key, record: dict) -> None:
        """Add what the functions it calls read, the relations it reads, and the columns its query does not explain."""
        catalog = self.catalog
        calls = set(record.get("calls") or []) | (catalog.views[key].macro_calls if key in catalog.views else set())
        record["_reads_anything"] = bool(calls & READS_ANYTHING) or any(
            m in catalog.macros and not catalog.macros[m].parsed for m in calls)
        if record["_reads_anything"]:
            record["traced"] = False
        behind = {base for m in calls for base in catalog.macro_closure(m)}
        if behind:  # a SQL macro that reads a table brings values no column lineage shows
            record["reads"] = sorted({*record.get("reads", []), *(".".join(b) for b in behind)})
            record["traced"] = False
        reads = [key_of(ref) for ref in record.get("reads", [])]
        record["_reads_keys"] = [r for r in reads if r[1] and (catalog.exists(r) or r in self.lineage)]
        if record.get("traced", True) and key not in self.inlined:
            record["columns"] = _as_built(record, self._columns_of(key), self.columns)

    def _columns_of(self, key: Key) -> list[str]:
        return [c.lower() for c in self.columns.get(f"{key[0]}.{key[1]}", [])]

    def queries(self) -> dict[Key, str]:
        """The query of each table that can be worked out again as it was built."""
        out: dict[Key, str] = {}
        for name, model in self.models.items():
            key = (model.schema.lower(), model.name.lower())
            if key in self.catalog.tables:
                query = _query_as_built(
                    model, self.persisted.get(name), self.lineage, self.catalog, self._columns_of(key))
                if query:
                    out[key] = query
        return out

    def parents_first(self) -> list[Key]:
        order: list[Key] = []
        seen: set[Key] = set()

        def visit(key: Key) -> None:
            if key in seen:
                return  # done, or a cycle (should not happen): break it
            seen.add(key)
            for up in self.lineage.get(key, {}).get("_reads_keys", []):
                visit(up)
            order.append(key)

        for key in sorted(self.catalog.tables | set(self.catalog.views) | set(self.lineage)):
            visit(key)
        return order
