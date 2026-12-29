"""A table that is missing because the project's own model for it has not been built."""

from __future__ import annotations

import re
from pathlib import Path

#: DuckDB's guess goes with it: the nearest name is often the raw table the model reads.
_NO_TABLE = re.compile(
    r'Table with name "?(?:\w+\.)?(\w+)"? does not exist(?: because schema "[^"]*" does not exist)?[.!](?:[ \n]*Did you mean "[^"]*"\??)?')


def not_built_yet(message: str, sql: str, inside: Path | None) -> str:
    """``message`` about ``sql`` with what to build first, when the table it misses is a model of the project.

    ``inside`` is the project's folder or anything under its ``transform`` folder.
    """
    if inside is None or not (missing := _NO_TABLE.search(message)):
        return message
    name = missing.group(1)
    read = re.search(rf'(?<![\w.])"?(\w+)"?\s*\.\s*"?{name}"?(?!\w)', sql, re.IGNORECASE)
    folder = next((p for p in (inside, *inside.parents) if p.name == "transform"), inside / "transform")
    if not read or not _has_model(folder, read.group(1), name):
        return message
    full = f"{read.group(1)}.{name}".lower()
    said = (f"{full} is a model in this project that is not built yet. Build it first: "
            f"\"Build + upstream\" in the editor, or havn transform {full}")
    return message[:missing.start()] + said + message[missing.end():]


def _has_model(folder: Path, schema: str, name: str) -> bool:
    wanted = {f"{name}.sql".lower(), f"{name}.py".lower()}
    try:
        return any(p.name.lower() in wanted and schema.lower() in (part.lower() for part in p.relative_to(folder).parts[:-1])
                   for p in folder.rglob("*") if p.suffix in (".sql", ".py"))
    except OSError:
        return False
