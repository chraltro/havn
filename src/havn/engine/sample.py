"""Turn the sample project into an empty one: `havn clear` and "Start fresh"."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from havn.templates import PROJECT_YML_EMPTY_TEMPLATE, SAMPLE_CLEARED_DIRS, SAMPLE_JOBS_AND_TESTS, yaml_dq

#: Taken away whole: the state havn keeps, and what the project has written.
STATE_DIRS = (".havn", "_snapshots", "output")


def clear_sample(project_dir: Path, config: Any) -> list[str]:
    """Delete the warehouse, the sample's files and the state; return what went, relative to the project."""
    gone: list[str] = []

    def remove(path: Path) -> None:
        if path.is_dir():
            shutil.rmtree(path)
        elif path.exists():
            path.unlink()
        else:
            return
        gone.append(path.relative_to(project_dir).as_posix() if path.is_relative_to(project_dir) else str(path))

    db = config.database
    if db.backend == "duckdb":
        warehouse = [project_dir / db.path, Path(f"{project_dir / db.path}.wal")]
    else:
        # Of a DuckLake warehouse only what lies on this machine.
        catalog, data = db.catalog or "", db.data_path or ""
        warehouse = []
        if catalog and not catalog.startswith(("postgres:", "s3://")):
            warehouse += [project_dir / catalog, Path(f"{project_dir / catalog}.wal")]
        if data and not data.startswith("s3://"):
            warehouse.append(project_dir / data)
    for path in warehouse:
        remove(path)
    for name in STATE_DIRS:
        remove(project_dir / name)
    # Jobs and tests of somebody's own may lie beside the sample's, so these go one by one.
    for name in sorted(SAMPLE_JOBS_AND_TESTS):
        remove(project_dir / name)
    for name in SAMPLE_CLEARED_DIRS:
        if (project_dir / name).exists():
            remove(project_dir / name)
            (project_dir / name).mkdir(parents=True)
    for layer in ("bronze", "silver", "gold"):
        (project_dir / "transform" / layer).mkdir(parents=True, exist_ok=True)
    (project_dir / "project.yml").write_text(
        PROJECT_YML_EMPTY_TEMPLATE.format(name=yaml_dq(config.name)), encoding="utf-8")
    return gone
