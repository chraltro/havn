"""A load tells the live models that read its tables.

An ingest script writes rows as it likes: a connector's sync, an ``INSERT``, a
whole table put in place of the old one. When it has ended, the rows without a
sequence in each table a live model reads are given one, and the source is
announced. A script that calls ``advance_source`` itself has left nothing to do.

A table that was replaced comes with new rows only, as far as its sequence
tells. A model that merges on a key takes them in. One that appends would hold
every row twice, so for that one nothing is announced.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path

import duckdb

from havn.engine.packages import packages_dir
from havn.engine.transform import discover_all_models
from havn.textio import read_project_text

from .graph import LiveGraph
from .sources import advance_source, has_seq_column
from .state import source_watermarks

logger = logging.getLogger("havn.live")

_MAY_BE_LIVE = re.compile(r"\blive\s*=")


def _any_live(project_dir: Path) -> bool:
    """Whether a model file mentions ``live=`` at all, since most projects have none and every load asks."""
    folders = (project_dir / "transform", packages_dir(project_dir))
    for path in (p for folder in folders for p in folder.rglob("*") if p.suffix in (".sql", ".py")):
        try:
            if _MAY_BE_LIVE.search(read_project_text(path)):
                return True
        except (OSError, ValueError):
            continue
    return False


def _announce(conn: duckdb.DuckDBPyConnection, graph: LiveGraph, source: str) -> int:
    replaced = not has_seq_column(conn, source) and source_watermarks(conn, [source]).get(source, 0) > 0
    appends = [name for name in graph.consumers[source] if graph.models[name].incremental_strategy == "append"]
    if replaced and appends:
        logger.warning("%s was replaced by the load, and %s appends what it reads. It was not refreshed, since every "
                       "row would be there twice.", source, ", ".join(appends))
        return 0
    advance = advance_source(conn, source)
    return advance.rows if advance else 0


def announce_loaded(conn: duckdb.DuckDBPyConnection, project_dir: Path | None) -> dict[str, int]:
    """Announce the tables that got rows. Gives ``{"schema.table": rows}`` for each, and never fails the load."""
    told: dict[str, int] = {}
    try:
        if project_dir is None or not _any_live(project_dir):
            return told
        graph = LiveGraph.build(discover_all_models(project_dir))
        for source in sorted(set(graph.consumers) - set(graph.models)):
            try:
                rows = _announce(conn, graph, source)
            except ValueError:  # not loaded yet, or a name a live source cannot have
                continue
            if rows:
                told[source] = rows
    except Exception:  # noqa: BLE001 - the rows are in place, and stay there
        logger.warning("The live models could not be told about the load", exc_info=True)
    return told
