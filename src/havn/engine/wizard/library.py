"""The built-in library: sources the wizard knows and ready questions (playbooks).

Everything here is YAML shipped inside the package under ``library/`` and
read with ``importlib.resources``, so it works the same from a checkout, an
editable install and a wheel.
"""

from __future__ import annotations

import copy
import functools
from dataclasses import dataclass, field
from importlib import resources
from typing import Any

import yaml

#: The shared accounting shape: every provider's pack builds these views with
#: exactly these columns and DuckDB types.
ACCOUNTING_V1: dict[str, list[tuple[str, str]]] = {
    "bronze.acc_customer": [
        ("customer_id", "VARCHAR"), ("customer_name", "VARCHAR"), ("org_number", "VARCHAR"),
        ("email", "VARCHAR"), ("phone", "VARCHAR"), ("city", "VARCHAR"), ("is_active", "BOOLEAN"),
    ],
    "bronze.acc_invoice": [
        ("invoice_id", "VARCHAR"), ("invoice_number", "VARCHAR"), ("customer_id", "VARCHAR"),
        ("invoice_date", "DATE"), ("due_date", "DATE"), ("is_credit_note", "BOOLEAN"),
        ("currency", "VARCHAR"), ("amount_ex_vat", "DECIMAL(18,2)"),
        ("amount_inc_vat", "DECIMAL(18,2)"), ("amount_outstanding", "DECIMAL(18,2)"),
    ],
    "bronze.acc_ledger_account": [("account_number", "INTEGER"), ("account_name", "VARCHAR")],
    "bronze.acc_ledger_posting": [
        ("posting_id", "VARCHAR"), ("voucher_number", "VARCHAR"), ("posting_date", "DATE"),
        ("account_number", "INTEGER"), ("customer_id", "VARCHAR"), ("amount", "DECIMAL(18,2)"),
        ("description", "VARCHAR"),
    ],
}

PROVIDES = {"accounting.v1": ACCOUNTING_V1}


class LibraryError(ValueError):
    """A library file is malformed (a bug in havn, caught by the tests)."""


@dataclass(frozen=True)
class SourceDef:
    connector: str
    label: dict
    description: dict
    default_tables: list[str]
    guide: dict | None
    provides: str | None
    pack_files: list[dict] = field(default_factory=list)
    #: ``{"bronze.view": {"column": ["landing.table.column", ...]}}``
    pack_visibility: dict[str, dict[str, list[str]]] = field(default_factory=dict)
    #: The connector's params the form asks for, with their words. None: all of
    #: them, named as in the connector.
    fields: list[dict] | None = None
    #: What to say for a ``code`` in the connector's test result.
    errors: dict[str, dict] = field(default_factory=dict)

    def pack_reads(self) -> set[str]:
        """The landing tables the pack's views are built from."""
        origins = (o for cols in self.pack_visibility.values() for refs in cols.values() for o in refs)
        return {str(o).split(".")[1] for o in origins}


@dataclass(frozen=True)
class Playbook:
    id: str
    version: int
    provider: str | None
    requires: list[dict]
    examples: dict
    plan: dict

    def title(self) -> dict:
        return dict(self.plan.get("title") or {})


def _root():
    return resources.files("havn.engine.wizard").joinpath("library")


def _read(kind: str) -> list[tuple[str, dict]]:
    folder = _root().joinpath(kind)
    out = []
    for entry in sorted(folder.iterdir(), key=lambda e: e.name):
        if entry.name.endswith(".yml"):
            raw = yaml.safe_load(entry.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise LibraryError(f"library/{kind}/{entry.name}: not a mapping")
            out.append((entry.name, raw))
    return out


def _need(raw: dict, keys: tuple[str, ...], where: str) -> None:
    missing = [k for k in keys if k not in raw]
    if missing:
        raise LibraryError(f"{where}: missing {', '.join(missing)}")


@functools.lru_cache(maxsize=1)
def _sources() -> dict[str, SourceDef]:
    out: dict[str, SourceDef] = {}
    for name, raw in _read("sources"):
        where = f"library/sources/{name}"
        _need(raw, ("connector", "label", "description", "default_tables"), where)
        pack = raw.get("pack") or {}
        provides = raw.get("provides")
        if provides is not None and provides not in PROVIDES:
            raise LibraryError(f"{where}: unknown shape {provides!r}")
        out[raw["connector"]] = SourceDef(
            connector=raw["connector"],
            label=raw["label"],
            description=raw["description"],
            default_tables=list(raw["default_tables"]),
            guide=raw.get("guide"),
            provides=provides,
            pack_files=list(pack.get("files") or []),
            pack_visibility=dict(pack.get("visibility") or {}),
            fields=raw.get("fields"),
            errors=dict(raw.get("errors") or {}),
        )
    return out


def parse_playbook(raw: dict, file_name: str, where: str) -> Playbook:
    """One playbook file; the built-in library and the registry share the format."""
    _need(raw, ("id", "version", "requires", "examples", "plan"), where)
    if str(raw["id"]) + ".yml" != file_name:
        raise LibraryError(f"{where}: id {raw['id']!r} does not match the file name")
    if not isinstance(raw["plan"], dict) or not isinstance(raw["requires"], list):
        raise LibraryError(f"{where}: plan must be a mapping and requires a list")
    return Playbook(
        id=str(raw["id"]), version=int(raw["version"]), provider=raw.get("provider"),
        requires=list(raw["requires"]), examples=dict(raw["examples"] or {}), plan=dict(raw["plan"]),
    )


@functools.lru_cache(maxsize=1)
def _playbooks() -> dict[str, Playbook]:
    out: dict[str, Playbook] = {}
    for name, raw in _read("playbooks"):
        pb = parse_playbook(raw, name, f"library/playbooks/{name}")
        out[pb.id] = pb
    return out


def sources() -> dict[str, SourceDef]:
    return dict(_sources())


def source(connector: str) -> SourceDef | None:
    return _sources().get(connector)


def playbooks() -> dict[str, Playbook]:
    return dict(_playbooks())


def playbook(playbook_id: str) -> Playbook | None:
    return _playbooks().get(playbook_id)


def plan_of(pb: Playbook) -> dict:
    """A copy of the playbook's plan, safe to hand to a flow."""
    return copy.deepcopy(pb.plan)


def is_eligible(pb: Playbook, columns: dict[str, set[str]]) -> bool:
    """Whether every table and column ``pb`` requires is in ``columns``.

    ``columns`` maps ``schema.table`` (lower case) to its lower-cased column names.
    """
    for req in pb.requires:
        have = columns.get(str(req["table"]).lower())
        if have is None:
            return False
        if any(str(c).lower() not in have for c in req.get("columns") or []):
            return False
    return True


def eligible_playbooks(columns: dict[str, set[str]]) -> list[Playbook]:
    return [pb for pb in _playbooks().values() if is_eligible(pb, columns)]


def same_content(a: str, b: str) -> bool:
    """Byte-equal after normalising line endings: how a playbook file may be reused."""
    norm = lambda s: s.replace("\r\n", "\n").replace("\r", "\n")  # noqa: E731
    return norm(a) == norm(b)


def pack_visibility(src: SourceDef, landing: dict[str, dict[str, bool]]) -> dict[str, dict[str, bool]]:
    """Bronze visibility from the landing decisions: visible only if every source column is.

    ``landing`` maps ``landing.table`` to ``{column: visible}``. A bronze
    column the pack does not list gets no row, so it stays hidden.
    """
    out: dict[str, dict[str, bool]] = {}
    for view, cols in src.pack_visibility.items():
        decisions: dict[str, bool] = {}
        for col, origins in cols.items():
            ok = bool(origins)
            for origin in origins:
                schema, table, column = str(origin).split(".")
                if landing.get(f"{schema}.{table}", {}).get(column.lower()) is not True:
                    ok = False
                    break
            decisions[col] = ok
        out[view] = decisions
    return out


def clear_cache() -> None:
    """Tests: re-read the library."""
    _sources.cache_clear()
    _playbooks.cache_clear()


def describe_for_router(pbs: list[Playbook], locale: str) -> list[dict[str, Any]]:
    """What ``route_question`` sees of each playbook: id, title, example phrasings."""
    from havn.engine.wizard.copy import pick

    out = []
    for pb in pbs:
        examples = pb.examples.get(locale) or pb.examples.get("en") or []
        out.append({"id": pb.id, "title": pick(pb.plan.get("title"), locale), "description": "; ".join(examples)})
    return out
