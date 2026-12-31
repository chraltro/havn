"""What people have written of the tables and columns, for every place that tells a language model of them.

A model says it itself, with ``@description`` and ``@col``. A table that is
loaded has it in ``sources.yml``. These are texts of the project, never values
from the warehouse.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable

#: Where many tables are listed at once: the beginning of each text, and of all the columns' texts together.
SHORT, ALL_COLUMNS = 160, 24_000


@dataclass(frozen=True)
class Described:
    about: str = ""
    #: By the name in small letters.
    columns: dict[str, str] = field(default_factory=dict)


_NOTHING = Described()


def known(models: Iterable[Any], sources: Iterable[Any] = ()) -> dict[str, Described]:
    """``{"schema.table": Described}`` for every table with something written of it. A model goes first."""
    out: dict[str, Described] = {}
    for source in sources:
        for table in source.tables:
            columns = {c.name: c.description for c in table.columns}
            _put(out, f"{source.schema}.{table.name}", table.description, columns)
    for model in models:
        _put(out, model.full_name, model.description, model.column_docs)
    return out


def _put(out: dict[str, Described], name: str, about: str, columns: dict[str, str]) -> None:
    texts = {c.lower(): " ".join(t.split()) for c, t in (columns or {}).items() if t and t.strip()}
    said = Described(" ".join((about or "").split()), texts)
    if said.about or said.columns:
        out[name.lower()] = said


def on_table(shown: dict, texts: dict[str, Described]) -> dict:
    """``shown``, a table as :func:`havn.engine.ai.gate.table_context` gives it, with what is written of it and its columns."""
    if (said := texts.get(shown["table"])) is None:
        return shown
    columns = [{**c, "description": text} if (text := said.columns.get(c["name"].lower())) else c
               for c in shown["columns"]]
    return {**shown, **({"description": said.about} if said.about else {}), "columns": columns}


def on_names(entries: list[dict], texts: dict[str, Described]) -> list[dict]:
    """``entries``, tables by the names of their columns, with the beginning of each text, until it gets too long."""
    out, left = [], ALL_COLUMNS
    for entry in entries:
        said = texts.get(entry["table"], _NOTHING)
        columns = {c: _short(said.columns[c.lower()]) for c in entry["columns"] if c.lower() in said.columns}
        left -= sum(len(c) + len(text) for c, text in columns.items())
        out.append({**entry, **({"description": _short(said.about)} if said.about else {}),
                    **({"column_descriptions": columns} if columns and left >= 0 else {})})
    return out


#: Stands in every prompt that is given tables.
READ = """

A "description" on a table or a column, and "column_descriptions" with the texts by the names of the columns, are
written by the people who made or know the data. Go by them before what a name suggests, when you choose tables and columns and
when you say what a number is."""


def _short(text: str) -> str:
    return text if len(text) <= SHORT else text[:SHORT].rsplit(" ", 1)[0] + " …"
