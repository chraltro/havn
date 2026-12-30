"""The sources of a project, however they were added.

The simple view keeps a record of the sources somebody connected there. A
source that was made in the engineer view, or loaded by a script somebody
wrote, was unknown to it: not counted, and "never loaded".
"""

from __future__ import annotations

import re
from pathlib import Path

from havn.textio import read_project_text

_TABLE = re.compile(
    r"(?:CREATE\s+(?:OR\s+REPLACE\s+)?(?:TABLE|VIEW)\s+|INTO\s+)"
    r"(\w+\.\w+)",
    re.IGNORECASE,
)


def script_tables(project_dir: Path, suffixes: tuple[str, ...] = (".py", ".dpnb")) -> dict[str, list[str]]:
    """``{script: [schema.table]}`` for the ingest scripts, read from their text."""
    folder = Path(project_dir) / "ingest"
    if not folder.is_dir():
        return {}
    out: dict[str, list[str]] = {}
    for script in sorted((f for f in folder.iterdir() if f.suffix in suffixes), key=lambda f: f.name):
        if script.name.startswith("_"):
            continue
        try:
            text = read_project_text(script)
        except Exception:  # noqa: BLE001 - a file that cannot be read loads nothing we know of
            continue
        tables = dict.fromkeys(m.group(1).lower() for m in _TABLE.finditer(text))
        if not tables and script.name.startswith("connector_"):
            from havn.engine.connector import _tables_in

            # One that lists its tables and lets havn fill them.
            named, schema = _tables_in(text, here=True)
            tables = dict.fromkeys(f"{schema}.{t}".lower() for t in named)
        if tables:
            out[script.relative_to(project_dir).as_posix()] = list(tables)
    return out


def _label(script: str) -> str:
    from havn.engine.wizard.tables import plain_name

    return plain_name(Path(script).stem.removeprefix("connector_"))


def _connectors(project_dir: Path) -> dict[str, tuple[str, str]]:
    """``{the name in the script's file name: (connector, connection)}`` for the connections in ``project.yml`` that havn knows the tables of."""
    from havn.config import read_raw_project
    from havn.engine.connector import _sanitize_name
    from havn.engine.wizard import library

    file = Path(project_dir) / "project.yml"
    try:
        raw = read_raw_project(file) if file.is_file() else {}
    except Exception:  # noqa: BLE001 - the file is told of where it is edited
        return {}
    return {_sanitize_name(str(name)): (str(c["type"]), str(name)) for name, c in (raw.get("connections") or {}).items()
            if isinstance(c, dict) and library.source(str(c.get("type") or ""))}


def project_sources(project_dir: Path) -> dict[str, dict]:
    """``{name: entry}`` as :func:`~havn.engine.wizard.flows.new_source.connections` gives it, and the others.

    An entry with ``outside`` was not connected in the simple view. Its
    ``connector`` is known when it was made by one, from the command line or
    in the engineer view, so that its tables have the same names. It can be
    loaded and asked about there. Its login and its script are changed where
    it was made, until somebody chooses its tables in the simple view: with
    ``takes`` that can be done, and from then on it is one connected there.
    """
    from havn.engine.connector import is_as_made
    from havn.engine.wizard.flows.new_source import connections

    recorded = connections(project_dir)
    scripts = {str(e.get("script") or "") for e in recorded.values()}
    owned = {str(t).lower() for e in recorded.values() for t in e.get("tables") or []}
    out = dict(recorded)
    made_by = _connectors(project_dir)
    for script, tables in script_tables(project_dir, (".py",)).items():
        name = Path(script).stem.removeprefix("connector_")
        mine = [t.split(".", 1)[1] for t in tables if t.startswith("landing.") and t.split(".", 1)[1] not in owned]
        if script in scripts or not mine or name in out:
            continue
        owned |= set(mine)
        connector, connection = made_by.get(name) or (None, None)
        out[name] = {"connector": connector, "script": script, "tables": mine, "label": _label(script), "outside": True}
        if connection and connection not in recorded and script == f"ingest/connector_{name}.py" and is_as_made(project_dir, connection):
            out[name]["takes"] = connection
    return out
