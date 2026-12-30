"""The rules about rows and columns as they hold across the whole warehouse, and for one viewer.

:class:`GovernanceSnapshot` has the masking and row policies somebody made,
and the ones *inherited* through column lineage. A column derived from a
masked column is masked the same way unless its model declassifies it; a
model that reads a row-protected table carries the row filter if it passes
the filter's columns through unchanged, and shows a policy's subjects
nothing if it does not (unless it declares ``@declassify rows``).
Classification tags (``@pii``) propagate the same way, for reporting.

It is worked out in three steps: which relations, views and macros there are
(:mod:`.relations`), what each was made from (:mod:`.made_from`), and what
follows from one to the next (:mod:`.inheritance`).

Snapshots are viewer-independent and cached on a fingerprint of everything
they are computed from; :meth:`GovernanceSnapshot.for_viewer` narrows one to
what applies to a given viewer.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import duckdb

from havn.engine.masking import SIMPLE_VIEW, STAND_IN, is_exempt, load_policies
from havn.engine.row_policies import load_row_policies, policy_applies

from .inheritance import Inheritance
from .made_from import Origins
from .relations import CatalogInfo, Key
from .viewer import Viewer

logger = logging.getLogger("havn.governance")


# Schemas no non-admin may read: password hashes, tokens, other users'
# cached dashboard results and audit trails live there.
INTERNAL_SCHEMA = "_havn"


@dataclass
class GovernanceSnapshot:
    """Explicit plus inherited policies for the whole warehouse."""

    catalog: CatalogInfo
    masks: list[dict]
    row_policies: list[dict]
    classifications: dict[Key, dict[str, dict]]
    opaque: dict[Key, str]  # relation -> why masking cannot follow it
    lineage: dict[Key, dict]
    declassified: dict[Key, dict[str, str]]
    notes: list[dict]
    #: The tables about persons that somebody hid a column of from everybody (only ``on_page``).
    about_people: set[Key] = field(default_factory=set)
    #: The query of each table that can be worked out again as it was built, for :meth:`ViewerPolicies.worked_out`.
    queries: dict[Key, str] = field(default_factory=dict)

    def shows_nothing(self, policy: dict) -> bool:
        """Whether ``policy`` leaves its subjects without a row of its table: it cannot follow, nor can the table be worked out again."""
        return bool(policy.get("deny")) and (policy["schema_name"].lower(), policy["table_name"].lower()) not in self.queries

    # -- per viewer ------------------------------------------------------

    def behind(self, key: Key) -> set[Key]:
        """``key`` and everything it was made from, through built tables and views."""
        found: set[Key] = set()
        left = [key]
        while left:
            at = left.pop()
            if at not in found:
                found.add(at)
                left += (self.lineage.get(at) or {}).get("_reads_keys", [])
                left += self.catalog.closure(at)
        return found

    def for_viewer(self, viewer: Viewer) -> ViewerPolicies:
        # Whoever applies a mask later asks for the role again, so a mask that holds here names nobody exempt.
        # An agent is never left out.
        held = self.masks if viewer.agent else [p for p in self.masks if not is_exempt(p, viewer.role, viewer.username)]
        masks = [{**p, "exempted_roles": [], "exempted_users": [], "exempt_from_each": None} for p in held]
        rows: dict[Key, list[dict]] = {}
        for p in self.row_policies:
            key = (p["schema_name"].lower(), p["table_name"].lower())
            if p.get("inherited_from") and self.catalog.is_view(key):
                continue  # enforced on what the view reads (inlined)
            if policy_applies(p, viewer):
                rows.setdefault(key, []).append(p)
            if viewer.behalf and policy_applies(p, viewer.behalf):
                rows.setdefault(key, []).append({**p, "read_for": viewer.behalf})
        masked = {(p["schema_name"].lower(), p["table_name"].lower()) for p in masks}
        masked_base: set[Key] = set()
        for key in masked:
            masked_base |= set(self.catalog.closure(key))
        opaque = {}
        for key, reason in self.opaque.items():
            reach = self.behind(key)
            if reach & masked_base or key in masked or (
                    (masks or rows) and any((self.lineage.get(k) or {}).get("_reads_anything") for k in reach)):
                opaque[key] = reason
        return ViewerPolicies(
            viewer=viewer,
            snapshot=self,
            masks=masks,
            rows=rows,
            masked=masked,
            opaque=opaque,
            blocked_schemas=set() if viewer.sees_internal else {INTERNAL_SCHEMA},
        )


@dataclass
class ViewerPolicies:
    viewer: Viewer
    snapshot: GovernanceSnapshot
    masks: list[dict]
    rows: dict[Key, list[dict]]
    masked: set[Key]
    opaque: dict[Key, str]
    blocked_schemas: set[str]

    @property
    def subject_to_policies(self) -> bool:
        """Whether any masking or row policy applies to this viewer."""
        return bool(self.masks or self.rows)

    @property
    def unrestricted(self) -> bool:
        return not (self.masks or self.rows or self.blocked_schemas)

    def governed_base_tables(self) -> set[Key]:
        """Base tables whose scans must be accounted for in a plan."""
        cat = self.snapshot.catalog
        out: set[Key] = set(self.rows)
        for key in self.masked | set(self.rows):
            out |= set(cat.closure(key))
        for schema in self.blocked_schemas:
            out |= {k for k in cat.tables if k[0] == schema}
        return out

    def reaches_rls(self, key: Key) -> bool:
        catalog = self.snapshot.catalog
        return any(k in self.rows for k in {*catalog.closure(key), *catalog.views_in(key)})

    def worked_out(self, key: Key) -> tuple[str, list[dict]] | None:
        """How to work ``key`` out from the rows this viewer may see, and the policies of its own to apply after.

        For a built table that a policy cannot follow, because the table has
        added the rows up without the column the policy reads. None when a
        filter on the table will do, or when its query is not known.
        """
        if not any(p.get("deny") or p.get("same_for_all") for p in self.rows.get(key, ())) or key not in self.snapshot.queries:
            return None
        return self.snapshot.queries[key], [p for p in self.rows[key] if not p.get("inherited_from")]


# ---------------------------------------------------------------------------
# Computing a snapshot
# ---------------------------------------------------------------------------


_cache: dict[tuple, tuple[str, GovernanceSnapshot]] = {}
_cache_lock = threading.Lock()


def _fingerprint_part(conn: duckdb.DuckDBPyConnection, sql: str) -> str:
    try:
        row = conn.execute(sql).fetchone()
        return str(row[0]) if row else ""
    except duckdb.Error:
        return "-"


def fingerprint(conn: duckdb.DuckDBPyConnection, project_dir: Path | None) -> str:
    parts = [
        _fingerprint_part(conn, "SELECT current_database()"),
        _fingerprint_part(conn, "SELECT md5(string_agg(CAST(p AS VARCHAR), '|' ORDER BY id)) FROM _havn.masking_policies p"),
        _fingerprint_part(conn, "SELECT md5(string_agg(CAST(p AS VARCHAR), '|' ORDER BY id)) FROM _havn.row_policies p"),
        _fingerprint_part(conn, "SELECT md5(string_agg(model_path || coalesce(content_hash, '') || CAST(built_at AS VARCHAR), '|' ORDER BY model_path)) FROM _havn.model_lineage"),
        _fingerprint_part(conn, "SELECT md5(string_agg(schema_name || '.' || view_name || sql, '|' ORDER BY schema_name, view_name)) FROM duckdb_views() WHERE database_name = current_database() AND NOT internal"),
        _fingerprint_part(conn, "SELECT md5(string_agg(schema_name || '.' || table_name || sql, '|' ORDER BY schema_name, table_name)) FROM duckdb_tables() WHERE database_name = current_database()"),
        _fingerprint_part(conn, "SELECT md5(string_agg(function_name || coalesce(macro_definition, ''), '|' ORDER BY function_name)) FROM duckdb_functions() WHERE function_type IN ('macro', 'table_macro') AND NOT internal"),
    ]
    if project_dir is not None:
        parts.append(_directive_fingerprint(project_dir))
    return hashlib.sha256("\x1f".join(parts).encode()).hexdigest()


def _sql_files(project_dir: Path) -> list[Path]:
    files: list[Path] = []
    transform = project_dir / "transform"
    if transform.is_dir():
        files.extend(transform.rglob("*.sql"))
    packages = project_dir / "havn_packages"
    if packages.is_dir():
        files.extend(packages.rglob("*.sql"))
    return sorted(files)


def _directive_fingerprint(project_dir: Path) -> str:
    h = hashlib.sha256()
    for f in _sql_files(project_dir):
        try:
            st = f.stat()
        except OSError:
            continue
        h.update(f"{f}:{st.st_mtime_ns}:{st.st_size}\n".encode())
    return h.hexdigest()


def project_models(project_dir: Path | None) -> dict[str, Any]:
    if project_dir is None:
        return {}
    try:
        from havn.engine.transform import discover_all_models

        return {m.full_name.lower(): m for m in discover_all_models(project_dir)}
    except Exception as e:
        logger.debug("Governance could not discover models: %s", e)
        return {}


_pinned: ContextVar[dict[tuple[str, str], str] | None] = ContextVar("havn_governance_pinned", default=None)


@contextmanager
def pinned() -> Iterator[None]:
    """Read the rules once for everything inside.

    A page that runs twenty queries would otherwise fingerprint the catalog
    twenty times. Only for work that reads: a change made inside is not seen
    until the block ends.
    """
    if _pinned.get() is not None:
        yield
        return
    token = _pinned.set({})
    try:
        yield
    finally:
        _pinned.reset(token)


#: How long one reading of the rules may serve the request that made it.
REQUEST_PIN_S = 2.0

_request_pin: ContextVar[dict[tuple[str, str, str], tuple[float, str]] | None] = ContextVar(
    "havn_governance_request_pin", default=None)


@contextmanager
def pinned_for_request() -> Iterator[None]:
    """Read the rules once for an answer that only reads.

    Unlike :func:`pinned` it lapses on its own, since a response can go on for
    as long as somebody listens, and it is kept per warehouse file: a page
    that compares two branches reads the rules of each.
    """
    token = _request_pin.set({})
    try:
        yield
    finally:
        _request_pin.reset(token)


def current_fingerprint(conn: duckdb.DuckDBPyConnection, project_dir: Path | None) -> str:
    """The fingerprint, read once inside :func:`pinned`."""
    return _current_fingerprint(conn, project_dir, _fingerprint_part(conn, "SELECT current_database()"))


def _current_fingerprint(conn: duckdb.DuckDBPyConnection, project_dir: Path | None, database: str) -> str:
    held = _pinned.get()
    if held is None:
        return _for_request(conn, project_dir, database)
    key = (str(project_dir) if project_dir else "", database)
    if key not in held:
        held[key] = fingerprint(conn, project_dir)
    return held[key]


def _for_request(conn: duckdb.DuckDBPyConnection, project_dir: Path | None, database: str) -> str:
    held = _request_pin.get()
    file = "" if held is None else _fingerprint_part(
        conn, "SELECT path FROM duckdb_databases() WHERE database_name = current_database()")
    if file in ("", "-", "None"):  # in memory, where two warehouses can go by one name
        return fingerprint(conn, project_dir)
    key = (str(project_dir) if project_dir else "", database, file)
    hit = held.get(key)
    if hit is None or time.monotonic() - hit[0] > REQUEST_PIN_S:
        hit = held[key] = (time.monotonic(), fingerprint(conn, project_dir))
    return hit[1]


def get_snapshot(
    conn: duckdb.DuckDBPyConnection,
    project_dir: Path | None = None,
    *,
    simple_view: bool = False,
    on_page: bool = False,
) -> GovernanceSnapshot:
    """The (cached) governance snapshot for this warehouse and project.

    ``simple_view`` leaves out the masks made in the simple view, and with
    them everything inherited from one (:class:`~.viewer.Viewer`). ``on_page``
    keeps the ones that hide a column from everybody, for every role: on the
    simple view's pages, and in a link whoever it is read as.
    """
    database = _fingerprint_part(conn, "SELECT current_database()")
    fp = _current_fingerprint(conn, project_dir, database)
    cache_key = (str(project_dir) if project_dir else "", database, simple_view, on_page)
    with _cache_lock:
        hit = _cache.get(cache_key)
        if hit is not None and hit[0] == fp:
            return hit[1]
    snapshot = compute_snapshot(conn, project_dir, simple_view=simple_view, on_page=on_page)
    with _cache_lock:
        if len(_cache) > 16:
            _cache.clear()
        _cache[cache_key] = (fp, snapshot)
    return snapshot


def clear_cache() -> None:
    with _cache_lock:
        _cache.clear()


def _masks_in_force(conn: duckdb.DuckDBPyConnection, simple_view: bool, on_page: bool) -> tuple[list[dict], set[Key]]:
    """The masks somebody has made that hold here, and the tables about persons one hides a column of from everybody."""
    masks = load_policies(conn)
    own = [p for p in masks if p["origin"] == SIMPLE_VIEW]
    if not own or not (simple_view or on_page):
        return masks, set()
    from havn.engine.ai.gate import hidden_from_everybody, is_about_people

    nobody = hidden_from_everybody(conn, own) if on_page else []
    ids = {p["id"] for p in nobody}
    kept = [] if simple_view else [p for p in own if p["id"] not in ids]
    for_all = [
        {**p, "exempted_roles": [], "exempted_users": [],
         "method": STAND_IN if p["method"] == "redact" else p["method"]}
        for p in nobody
    ]
    tables = {(p["schema_name"].lower(), p["table_name"].lower()) for p in nobody}
    others = [p for p in masks if p["origin"] != SIMPLE_VIEW]
    return kept + for_all + others, {key for key in tables if is_about_people(conn, *key)}


def compute_snapshot(conn: duckdb.DuckDBPyConnection, project_dir: Path | None, *, simple_view: bool = False,
                     on_page: bool = False) -> GovernanceSnapshot:
    catalog = CatalogInfo.load(conn)
    masks, about_people = _masks_in_force(conn, simple_view, on_page)
    row_policies = load_row_policies(conn)
    models = project_models(project_dir)
    origins = Origins(conn, catalog, models)
    queries = origins.queries() if row_policies else {}
    below = Inheritance(masks, row_policies, origins.lineage, models, on_page)
    below.follow(origins.parents_first())

    def present(policies: list[dict]) -> list[dict]:
        return [p for p in policies if catalog.exists((p["schema_name"], p["table_name"]))]

    return GovernanceSnapshot(
        catalog=catalog,
        masks=masks + present(below.inherited_masks),
        row_policies=list(row_policies) + present(below.inherited_rows),
        classifications=below.classifications(),
        opaque=below.opaque,
        lineage=origins.lineage,
        declassified=below.declassified,
        notes=below.notes,
        about_people=about_people,
        queries=queries,
    )


def mask_reach(snapshot: GovernanceSnapshot, policy: dict) -> dict[str, list[str]]:
    """Where a masking policy works beyond its own column.

    ``covers``: the columns in models built on it that are masked with it.
    ``closed``: relations made from its table whose columns could not be
    traced, so those the mask holds for are refused them.
    """
    start = f"{policy['schema_name']}.{policy['table_name']}.{policy['column_name']}".lower()
    inherited = [p for p in snapshot.masks if p.get("inherited_from")]
    found: set[str] = {start}
    grew = True
    while grew:
        grew = False
        for p in inherited:
            name = f"{p['schema_name']}.{p['table_name']}.{p['column_name']}".lower()
            if name not in found and any(str(origin).lower() in found for origin in p["inherited_from"]):
                found.add(name)
                grew = True
    table = (policy["schema_name"].lower(), policy["table_name"].lower())
    closed = [key for key in snapshot.opaque if key != table and table in snapshot.behind(key)]
    return {"covers": sorted(found - {start}), "closed": sorted(f"{s}.{t}" for s, t in closed)}


def describe(snapshot: GovernanceSnapshot) -> dict:
    """A JSON-friendly summary for the UI and CLI."""
    tables = []
    for (s, t), cols in sorted(snapshot.classifications.items()):
        tables.append({
            "relation": f"{s}.{t}",
            "columns": [{"column": c, **info} for c, info in sorted(cols.items())],
        })
    rows = []
    for p in snapshot.row_policies:
        rows.append({
            "id": p["id"],
            "relation": f"{p['schema_name']}.{p['table_name']}",
            "name": p.get("name", ""),
            "filter_sql": p["filter_sql"],
            "inherited_from": p.get("inherited_from"),
            "source_policy_id": p.get("source_policy_id"),
            "deny": (nothing := snapshot.shows_nothing(p)),
            "deny_reason": p.get("deny_reason") if nothing else None,
            "worked_out": bool(p.get("deny")) and not nothing,
            "applies_to_roles": p.get("applies_to_roles", []),
            "applies_to_users": p.get("applies_to_users", []),
            "exempted_roles": p.get("exempted_roles", []),
            "exempted_users": p.get("exempted_users", []),
            "enabled": p.get("enabled", True),
        })
    return {
        "classifications": tables,
        "row_policies": rows,
        "opaque": [{"relation": f"{s}.{t}", "reason": r} for (s, t), r in sorted(snapshot.opaque.items())],
        "notes": snapshot.notes,
        "inherited_masks": [p for p in snapshot.masks if str(p["id"]).startswith("inherited:")],
    }


def dumps(value: Any) -> str:
    return json.dumps(value, default=str)
