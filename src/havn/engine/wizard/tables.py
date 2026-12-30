"""Every table a question can be about, whose source it is, and whether its columns are decided."""

from __future__ import annotations

import re
from pathlib import Path

from havn.engine.wizard import library

#: Schemas the question flow reads.
SCHEMAS = ("landing", "bronze")


def owners(project_dir: Path) -> dict[str, str]:
    """``schema.table`` → the wizard's connection that made it. A table loaded some other way is absent."""
    from havn.engine.ingest_sources import project_sources

    out: dict[str, str] = {}
    for name, entry in project_sources(project_dir).items():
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


#: What a table of the shared shapes holds, by the end of its name, in every source that has it.
_HOLDS = ("shop_order_line", "order_line", "shop_order", "shop_product", "ledger_account", "ledger_posting", "customer", "invoice", "order", "product")


def _norwegian(text: str) -> bool:
    return bool(re.search(r"[æøåÆØÅ]|\b(og|fra|til|med|hver|som|av)\b", text))


def plain_name(name: str) -> str:
    """"Anleggsregister" for ``landing.sheet_anleggsregister``."""
    said = name.partition(".")[2] or name
    said = re.sub(r"_+", " ", said.removeprefix("sheet_")).strip()
    return said[:1].upper() + said[1:]


def on_the_way(project_dir: Path, names: list[str], locale: str) -> list[str]:
    """A few words for each table on the way from the sources to a number, no two of them alike."""
    from havn.engine.wizard.copy import t

    words = in_words(project_dir, names, locale, tidied=True)
    rough = {t(f"table.in_{s}", lo) for s in ("silver", "gold") for lo in ("nb", "en")}
    said = [plain_name(n) if w in rough else w for n, w in zip(names, words)]
    # A source's own table and the tidied one, which has the same name.
    said = [t("table.tidied", locale, what=w) if n.lower().startswith("bronze.") and w in said[:i] + said[i + 1:] else w
            for i, (n, w) in enumerate(zip(names, said))]
    return [plain_name(n) if said.count(w) > 1 else w for n, w in zip(names, said)]


def in_words(project_dir: Path, names: list[str], locale: str, descriptions: dict[str, str] | None = None, *, tidied: bool = False) -> list[str]:
    """What each table is, for somebody who has never seen its name: "Kontoplanen fra Tripletex".

    ``descriptions`` are the models' own, written for engineers in one
    language: they are used when it is the reader's. ``tidied`` says it of a
    table that is a source's own, made ready, where both are in one list.
    """
    from havn.engine.wizard.copy import t
    from havn.engine.ingest_sources import project_sources
    from havn.engine.wizard.flows.new_source import source_label

    known, whose = project_sources(project_dir), owners(project_dir)
    out = []
    for name in names:
        schema, _, table = name.lower().partition(".")
        owner = whose.get(name.lower())
        source = source_label(owner, known[owner], locale) if owner in known else None
        holds = next((h for h in _HOLDS if table == h or table.endswith(f"_{h}")), None) if schema in SCHEMAS else None
        said = t(f"table.{holds.removeprefix('shop_')}", locale) if holds else None
        words = t("table.from", locale, what=said, source=source) if said and source else said or source
        if words and tidied and schema == "bronze":
            words = t("table.tidied", locale, what=words)
        own = (descriptions or {}).get(name.lower()) or ""
        if not words and own and _norwegian(own) == (locale == "nb"):
            words = own
        out.append(words or (t(f"table.in_{schema}", locale) if schema in ("silver", "gold") else plain_name(name) if schema in SCHEMAS else name))
    return out
