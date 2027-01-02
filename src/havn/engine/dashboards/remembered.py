"""What a page was last given, kept for as long as nothing it was read from has changed.

A stored page is good for one state of the warehouse file, of the masking and
row rules, of the project's definitions, and for one viewer. A change to any
of them gives a new key, so nothing has to be cleared by hand. The rules are
read from the catalog on every request and never from what is stored.

The file also changes when nothing a page shows has: a checkpoint, the
scheduler's heartbeat every half minute, a token at sign-in. So when the file
has changed, its tables are read through once and hashed, and the pages are
kept under what is in the tables. A warehouse too large for that is kept
under the state of its file, and its pages are worked out again after any
write.

A warehouse that is not a file here (in memory, or attached from elsewhere)
has no state to read, and nothing is stored for it.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any, Callable

import duckdb

from havn.engine.client_gone import gone
from havn.engine.governance import catalog
from havn.engine.governed_query import QueryIdentity
from havn.engine.utils import quote_identifier

#: A view over a file outside the warehouse can change without the warehouse doing so.
MAX_AGE_S = 600.0
MAX_ENTRIES = 256

#: What the pages read from the project, besides the transforms the rules already cover.
_DEFINITIONS = ("project.yml", ".env", "metrics", "relations.yml", "simple", ".havn/wizard/checks", ".havn/wizard/connections.json")

#: Above this many rows the tables are not hashed.
MAX_ROWS = 5_000_000
MAX_TABLES = 500

#: Tables havn writes to on its own and that no kept page reads.
_OWN_NOTES = ("tokens", "users", "audit_log", "scheduler_state", "slow_queries", "ai_calls", "dashboard_cache",
              "dashboard_shares", "dashboard_steps", "numbers_seen")

_lock = threading.Lock()
_stored: OrderedDict[str, tuple[float, Any]] = OrderedDict()
#: A state of the file -> what was in its tables then.
_contents: OrderedDict[str, Any] = OrderedDict()


def _file_state(path: Path) -> tuple[int, int] | None:
    try:
        st = path.stat()
    except OSError:
        return None
    return st.st_size, st.st_mtime_ns


def _warehouse_state(conn: duckdb.DuckDBPyConnection) -> list | None:
    try:
        row = conn.execute(
            "SELECT path FROM duckdb_databases() WHERE database_name = current_database() AND type = 'duckdb'").fetchone()
    except duckdb.Error:
        return None
    if not row or not row[0]:
        return None
    path = Path(row[0])
    main = _file_state(path)
    if main is None:
        return None
    return [str(path), main, _file_state(path.with_name(path.name + ".wal"))]


def _hashed(conn: duckdb.DuckDBPyConnection) -> str | None:
    """A hash of every row of every table, or None when that is too much to read or cannot be read."""
    try:
        tables = conn.execute(
            "SELECT schema_name, table_name, estimated_size FROM duckdb_tables() "
            "WHERE database_name = current_database() AND NOT internal ORDER BY 1, 2").fetchall()
        tables = [t for t in tables if not (t[0] == "_havn" and t[1] in _OWN_NOTES)]
        if len(tables) > MAX_TABLES or sum(t[2] or 0 for t in tables) > MAX_ROWS:
            return None
        if not tables:
            return ""
        # A count and a sum beside the xor: two rows that are the same cancel out in an xor alone.
        rows = conn.execute(" UNION ALL ".join(
            f"SELECT {i} AS i, count(*), bit_xor(hash(t)), sum(hash(t)::HUGEINT) FROM {quote_identifier(s)}.{quote_identifier(n)} AS t"
            for i, (s, n, _) in enumerate(tables)) + " ORDER BY i").fetchall()
    except duckdb.Error:
        return None
    text = json.dumps([[s, n, *map(str, row[1:])] for (s, n, _), row in zip(tables, rows)])
    return hashlib.sha256(text.encode()).hexdigest()


def _pages_state(conn: duckdb.DuckDBPyConnection) -> Any | None:
    """What the pages are kept under: what is in the tables, or the state of the file when that is not read."""
    state = _warehouse_state(conn)
    if state is None:
        return None
    at = json.dumps(state)
    with _lock:
        if at in _contents:
            _contents.move_to_end(at)
            return _contents[at]
    contents = _hashed(conn)
    known = state if contents is None else [state[0], contents]
    with _lock:
        _contents[at] = known
        while len(_contents) > 8:
            _contents.popitem(last=False)
    return known


def _definitions_state(project_dir: Path) -> str:
    h = hashlib.sha256()
    for name in _DEFINITIONS:
        top = project_dir / name
        files = [top] if top.is_file() else sorted(p for p in top.rglob("*") if p.is_file()) if top.is_dir() else []
        for f in files:
            h.update(f"{f}:{_file_state(f)}\n".encode())
    return h.hexdigest()


def key_for(conn: duckdb.DuckDBPyConnection, project_dir: Path, identity: QueryIdentity, *parts: Any) -> str | None:
    """The key ``parts`` are stored under for this viewer now, or None when nothing can be stored."""
    warehouse = _pages_state(conn)
    if warehouse is None:
        return None
    viewer = identity.viewer(conn)
    text = json.dumps([warehouse, catalog.current_fingerprint(conn, project_dir), _definitions_state(project_dir),
                       viewer, list(parts)], sort_keys=True, default=str)
    return hashlib.sha256(text.encode()).hexdigest()


def get(key: str | None) -> Any | None:
    if key is None:
        return None
    with _lock:
        hit = _stored.get(key)
        if hit is None:
            return None
        if time.monotonic() - hit[0] > MAX_AGE_S:
            del _stored[key]
            return None
        _stored.move_to_end(key)
        return copy.deepcopy(hit[1])


def put(key: str | None, value: Any) -> None:
    # Queries stop when the one who asked has left, so a page made for nobody may have holes in it.
    if key is None or gone():
        return
    with _lock:
        _stored[key] = (time.monotonic(), copy.deepcopy(value))
        _stored.move_to_end(key)
        while len(_stored) > MAX_ENTRIES:
            _stored.popitem(last=False)


def remembered(key: str | None, build: Callable[[], Any]) -> Any:
    """What is stored under ``key``, built and stored when it is not there."""
    value = get(key)
    if value is None:
        value = build()
        put(key, value)
    return value


def clear() -> None:
    with _lock:
        _stored.clear()
        _contents.clear()


def enabled() -> bool:
    return os.environ.get("HAVN_PAGE_CACHE", "1") != "0"
