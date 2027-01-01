"""The sources behind a report whose last load failed: what stands in the way of preparing it.

The figures of such a report are of an earlier load, or of half of one. Frozen and sent, they would say that the
books were other than they are, and a version that puts another right is the last place for that.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from havn.engine.wizard import warehouse
from havn.engine.wizard.flows.new_source import source_label
from havn.engine.wizard.meetings import report_tiles
from havn.engine.wizard.meetings.meeting import stamp_for
from havn.engine.wizard.saved import answers, behind


def _reads(conn, project_dir: Path, slug: str) -> set[str]:
    """Every table behind one part of a report, lower case."""
    if report_tiles.is_tile(slug):
        models = report_tiles.relations(conn, project_dir, slug)
        return set(models) | behind.tables(project_dir, {"models": models})
    try:
        answer = answers.load_answer(project_dir, slug)
    except KeyError:
        return set()
    return {str(s).lower() for s in answer.get("sources") or []} | behind.tables(project_dir, answer)


def sources(conn, project_dir: Path, report: dict, locale: str) -> list[dict[str, Any]]:
    """``{"label", "at", "loaded_at"}`` of each: what it is called, when the load failed and when one last worked."""
    from havn.engine.ingest_sources import project_sources

    read: set[str] = set()
    for slug in report["answers"]:
        read |= _reads(conn, project_dir, slug)
    out = []
    for name, entry in sorted(project_sources(project_dir).items()):
        if not read & {f"landing.{t}".lower() for t in entry.get("tables") or []}:
            continue
        loaded, ran, status = warehouse.last_sync(conn, str(entry.get("script") or ""))
        if status is not None and status != "success":
            out.append({"label": source_label(name, entry, locale), "at": stamp_for(ran),
                        "loaded_at": stamp_for(loaded)})
    return out
