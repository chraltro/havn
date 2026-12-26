"""Every table a question can be about, whose source it is, and whether its columns are decided."""

from __future__ import annotations

from pathlib import Path

from havn.engine.wizard import library

#: Schemas the question flow reads.
SCHEMAS = ("landing", "bronze")


def owners(project_dir: Path) -> dict[str, str]:
    """``schema.table`` → the wizard's connection that made it. A table loaded some other way is absent."""
    from havn.engine.wizard.flows.new_source import connections

    out: dict[str, str] = {}
    for name, entry in connections(project_dir).items():
        src = library.source(str(entry.get("connector") or ""))
        made = [f"landing.{t}" for t in entry.get("tables") or []] + [str(v) for v in entry.get("views") or []]
        for table in made + (list(src.pack_visibility) if src else []):
            out[table.lower()] = name
    return out


def source_tables(conn, project_dir: Path) -> list[dict]:
    """``{"schema", "name", "source", "columns", "undecided"}`` for every landing and bronze table,
    and for any other with columns to decide on.

    ``undecided`` counts the columns nobody has chosen for and that do not
    follow the columns they are made of. The language model is not shown
    those, which is worth telling someone.
    """
    from havn.engine.ai.gate import undecided_columns
    from havn.engine.wizard import warehouse

    owner, undecided = owners(project_dir), undecided_columns(conn, project_dir)
    out = []
    others = {relation.split(".", 1)[0] for relation in undecided} - set(SCHEMAS)
    for (schema, table), columns in warehouse.columns_in(conn, (*SCHEMAS, *sorted(others))).items():
        key = f"{schema}.{table}".lower()
        if schema.lower() in others and key not in undecided:
            continue
        out.append({"schema": schema, "name": table, "source": owner.get(key), "columns": len(columns),
                    "undecided": len(undecided.get(key, ()))})
    return out
