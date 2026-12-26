"""What a page was last given, kept for as long as nothing it was read from has changed.

A stored page is good for one state of the warehouse file, of the masking and
row rules, of the project's definitions, and for one viewer. A change to any
of them gives a new key, so nothing has to be cleared by hand. The rules are
read from the catalog on every request and never from what is stored.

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

from havn.engine.governance import catalog
from havn.engine.governed_query import QueryIdentity

#: A view over a file outside the warehouse can change without the warehouse doing so.
MAX_AGE_S = 600.0
MAX_ENTRIES = 256

#: What the pages read from the project, besides the transforms the rules already cover.
_DEFINITIONS = ("project.yml", ".env", "metrics", "simple", ".havn/wizard/checks")

_lock = threading.Lock()
_stored: OrderedDict[str, tuple[float, Any]] = OrderedDict()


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
    warehouse = _warehouse_state(conn)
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
    if key is None:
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


def enabled() -> bool:
    return os.environ.get("HAVN_PAGE_CACHE", "1") != "0"
