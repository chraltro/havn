"""What people see of a table: the answers, metrics, dashboards, reports and exports that read it.

Lineage between models stops at the last one. These are the readers after it,
found where each is defined, so that a change to a model can be weighed before
it is made.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable
from pathlib import Path
from typing import Any

logger = logging.getLogger("havn.models")

#: In the order they are shown: what a person looks at first.
KINDS = ("dashboard", "report", "answer", "metric", "export", "notebook", "exposure")

_NAME = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*)\"?\.\"?([A-Za-z_][A-Za-z0-9_]*)\b")


def downstream_of(models: Iterable, names: Iterable[str]) -> list[str]:
    """Every model made from ``names``, nearest first."""
    children: dict[str, list[str]] = {}
    for m in models:
        for dep in m.depends_on or []:
            children.setdefault(dep.lower(), []).append(m.full_name)
    seen, out = {n.lower() for n in names}, []
    queue = [c for n in sorted(seen) for c in children.get(n, [])]
    while queue:
        name = queue.pop(0)
        if name.lower() in seen:
            continue
        seen.add(name.lower())
        out.append(name)
        queue.extend(children.get(name.lower(), []))
    return out


def _named_in(path: Path) -> set[str]:
    from havn.textio import read_project_text

    try:
        return {f"{a}.{b}".lower() for a, b in _NAME.findall(read_project_text(path))}
    except (OSError, UnicodeDecodeError):
        return set()


def readers(project_dir: Path, config, conn, *, reports: bool = True) -> list[dict[str, Any]]:
    """Everything in the project that reads tables: ``{kind, name, tables, ...}`` with a path, an id or a slug to open it by."""
    from havn.engine.dashboards.tiles import models_behind
    from havn.engine.semantic import load_metrics
    from havn.engine.wizard.answers import list_answers
    from havn.engine.wizard.copy import pick

    metrics, _ = load_metrics(project_dir)
    out: list[dict[str, Any]] = [
        {"kind": "metric", "name": m.label or m.name, "id": m.name, "path": f"metrics/{m.source_path}", "tables": {m.model.lower()}}
        for m in metrics.values()
    ]
    for a in list_answers(project_dir):
        spec = a.get("spec") if isinstance(a.get("spec"), dict) else {}
        tables = {str(t).lower() for t in a.get("models") or []}
        tables |= {metrics[m].model.lower() for m in spec.get("metrics") or [] if m in metrics}
        out.append({"kind": "answer", "name": str(pick(a.get("title"), "en") or a["slug"]), "id": a["slug"], "tables": tables})
    if conn is not None:
        out += _boards(project_dir, conn, metrics, models_behind, reports)
    for folder, pattern, kind in (("export", "*", "export"), ("notebooks", "*.dpnb", "notebook")):
        root = project_dir / folder
        for path in sorted(root.rglob(pattern)) if root.is_dir() else []:
            if path.is_file() and path.suffix in (".py", ".sql", ".dpnb") and "__pycache__" not in path.parts:
                out.append({"kind": kind, "name": path.relative_to(root).as_posix(),
                            "path": path.relative_to(project_dir).as_posix(), "tables": _named_in(path)})
    out += [{"kind": "exposure", "name": e.name, "url": e.url or None, "tables": {d.lower() for d in e.depends_on}}
            for e in config.exposures]
    return out


def _boards(project_dir: Path, conn, metrics: dict, models_behind, reports: bool) -> list[dict[str, Any]]:
    from havn.engine.dashboards.store import list_dashboards
    from havn.engine.reports import list_reports

    out, read = [], {}
    try:
        for d in list_dashboards(conn):
            read[d["id"]] = models_behind(d["widgets"], project_dir, metrics)
            out.append({"kind": "dashboard", "name": d["name"], "id": d["id"], "tables": read[d["id"]]})
        if reports:
            out += [{"kind": "report", "name": r["name"], "id": r["id"], "tables": read.get(r["dashboard_id"], set())}
                    for r in list_reports(conn)]
    except Exception as e:  # noqa: BLE001 - a warehouse from before there were dashboards has none
        logger.debug("Dashboards could not be read: %s", e)
    return out


def used_by(project_dir: Path, config, conn, names: Iterable[str], *, models: list | None = None,
            reports: bool = True) -> dict[str, Any]:
    """Who sees it when ``names`` change: the readers of them and of every model made from them.

    ``{"downstream": [model], "uses": [{kind, name, through, ...}]}``, where
    ``through`` is the model further down that is read, None when it is one of
    ``names`` itself.
    """
    from havn.engine.transform.discovery import discover_all_models

    models = discover_all_models(project_dir, config) if models is None else models
    asked = {n.lower() for n in names}
    downstream = downstream_of(models, asked)
    further = [d.lower() for d in downstream]
    uses = []
    for reader in readers(project_dir, config, conn, reports=reports):
        tables = reader.pop("tables")
        through = None if tables & asked else next((d for d in further if d in tables), "")
        if through != "":
            uses.append({**reader, "through": through})
    uses.sort(key=lambda u: (KINDS.index(u["kind"]), u["name"].lower()))
    return {"downstream": downstream, "uses": uses}


_WORDS = {"dashboard": "dashboard", "report": "report", "answer": "saved answer", "metric": "metric",
          "export": "export", "notebook": "notebook", "exposure": "declared use"}


def in_words(uses: list[dict[str, Any]]) -> str:
    """"2 dashboards, 1 metric", or an empty string for none."""
    counted = [(k, sum(u["kind"] == k for u in uses)) for k in KINDS]
    return ", ".join(f"{n} {_WORDS[k]}{'' if n == 1 else 's'}" for k, n in counted if n)
