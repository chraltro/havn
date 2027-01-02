"""The built-in library: sources the wizard knows and ready questions (playbooks).

Everything here is YAML shipped inside the package under ``library/`` and
read with ``importlib.resources``, so it works the same from a checkout, an
editable install and a wheel.
"""

from __future__ import annotations

import copy
import functools
import hashlib
import importlib.util
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from typing import Any

import yaml

from havn.engine.wizard.copy import pick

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

#: The shared webshop shape. ``invoice_number`` is the key to ``bronze.acc_invoice``.
WEBSHOP_V1: dict[str, list[tuple[str, str]]] = {
    "bronze.shop_order": [
        ("order_id", "VARCHAR"), ("order_number", "VARCHAR"), ("order_date", "DATE"),
        ("invoice_number", "VARCHAR"), ("customer_name", "VARCHAR"), ("org_number", "VARCHAR"),
        ("amount_ex_vat", "DECIMAL(18,2)"), ("shipping_cost", "DECIMAL(18,2)"),
    ],
    "bronze.shop_order_line": [
        ("order_id", "VARCHAR"), ("line_number", "INTEGER"), ("product_id", "VARCHAR"),
        ("product", "VARCHAR"), ("product_group", "VARCHAR"), ("quantity", "INTEGER"),
        ("list_price", "DECIMAL(18,2)"), ("discount_amount", "DECIMAL(18,2)"),
        ("line_amount", "DECIMAL(18,2)"), ("unit_cost", "DECIMAL(18,2)"), ("campaign", "VARCHAR"),
    ],
    "bronze.shop_product": [
        ("product_id", "VARCHAR"), ("product", "VARCHAR"), ("product_group", "VARCHAR"),
        ("list_price", "DECIMAL(18,2)"), ("unit_cost", "DECIMAL(18,2)"),
    ],
}

PROVIDES = {"accounting.v1": ACCOUNTING_V1, "webshop.v1": WEBSHOP_V1}

#: Columns a provider adds at the end of a view when its source has the data,
#: and leaves out when it does not. A column that is always empty would make a
#: ready question look answerable; one that is missing keeps it from being offered.
OPTIONAL: dict[str, list[tuple[str, str]]] = {
    # The day an invoice was settled in full, and the day the last money for it came in.
    "bronze.acc_invoice": [("paid_date", "DATE"), ("last_payment_date", "DATE")],
    # Marks the balances from before the first posting. Without it, a sum of
    # postings is a change and not a balance.
    "bronze.acc_ledger_posting": [("is_opening_balance", "BOOLEAN")],
}


class LibraryError(ValueError):
    """A library file is malformed (a bug in havn, caught by the tests)."""


#: The landing tables a pack file reads.
_LANDING = re.compile(r"\blanding\.(\w+)")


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
    #: What people call it, lower case, for the text a user types.
    aliases: list[str] = field(default_factory=list)
    #: What the table step calls each table: ``{name: {"label", "description"}}``. Empty: whatever the system has.
    tables: dict[str, dict] = field(default_factory=dict)
    #: Whether a project may have several, each with a name the user gives it.
    many: bool = False
    #: Its table gets the connection's name. When it has several, that stands in front of the name of each.
    one_table: bool = False
    #: The Python package the server needs for it: ``{"module", "package"}``.
    requires: dict | None = None
    #: Params the form does not ask for, with the value the simple view uses.
    config: dict = field(default_factory=dict)
    #: A second way to sign in, which the form offers under the first: ``{"label", "back", "fields", "config"}``.
    other_login: dict | None = None
    #: The currency of its amounts, for accounts that are kept in one.
    currency: str | None = None
    #: How its books lead to a voucher (:mod:`.numbers.vouchers`): the table of ``postings``, SQL for the ``voucher``
    #: and the ``invoice`` as they are written in the shared shape, the voucher's ``id`` and the ``address`` that opens it.
    #: And for what one is held against (:mod:`.numbers.held_against`): the ``supplier``, the ``customer``, the number
    #: of the ``bill`` and the ``vat``.
    vouchers: dict = field(default_factory=dict)
    #: Its rows are invented, for trying havn out.
    sample: bool = False

    def missing_package(self) -> str | None:
        """The package to install before this source works, or None."""
        if not self.requires:
            return None
        try:
            found = importlib.util.find_spec(self.requires["module"]) is not None
        except ModuleNotFoundError:  # its parent package is missing too
            found = False
        return None if found else str(self.requires["package"])

    def files_for(self, tables: list[str]) -> list[dict]:
        """The pack's files that ``tables`` are enough for."""
        have = {str(t).lower() for t in tables}
        return [f for f in self.pack_files if set(_LANDING.findall(f["content"].lower())) <= have]


@dataclass(frozen=True)
class Playbook:
    id: str
    version: int
    provider: str | None
    requires: list[dict]
    examples: dict
    plan: dict
    #: Where the question stands among the ready ones, lowest first.
    order: int = 1000
    #: What is said under its figure (:mod:`.numbers.own_words`): ``sql`` gives which of the ``texts``, and its value.
    sentences: list[dict] = field(default_factory=list)

    def title(self) -> dict:
        return dict(self.plan.get("title") or {})

    def models(self) -> set[str]:
        """The tables its files make."""
        made = [Path(str(f["path"])) for f in self.plan.get("files") or []]
        return {f"{p.parent.name}.{p.stem}".lower() for p in made if p.suffix == ".sql"}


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
            aliases=[str(a).lower() for a in raw.get("aliases") or []],
            tables=dict(raw.get("tables") or {}),
            many=bool(raw.get("many")),
            one_table=bool(raw.get("one_table")),
            requires=raw.get("requires"),
            config=dict(raw.get("config") or {}),
            other_login=raw.get("other_login"),
            currency=raw.get("currency"),
            vouchers=dict(raw.get("vouchers") or {}),
            sample=bool(raw.get("sample")),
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
        order=int(raw.get("order") or 1000), sentences=list(raw.get("sentences") or []),
    )


@functools.lru_cache(maxsize=1)
def _playbooks() -> dict[str, Playbook]:
    out: dict[str, Playbook] = {}
    for name, raw in _read("playbooks"):
        pb = parse_playbook(raw, name, f"library/playbooks/{name}")
        out[pb.id] = pb
    return dict(sorted(out.items(), key=lambda item: (item[1].order, item[0])))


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


def is_view(path: str) -> bool:
    """Whether a pack file is one of the views every source of its shape has, and not a model beside them."""
    return path.startswith("transform/bronze/")


def may_replace(entry: dict, on_disk: str) -> bool:
    """Whether a pack file may take the place of ``on_disk``: an earlier version of havn wrote it, unedited."""
    text = on_disk.replace("\r\n", "\n").replace("\r", "\n")
    return hashlib.sha256(text.encode("utf-8")).hexdigest() in (entry.get("replaces") or [])


def questions_without(src: SourceDef, table: str, beside: Iterable[SourceDef] = ()) -> list[dict]:
    """The titles of the ready questions ``src`` can answer, alone or with the sources ``beside`` it, but not without ``table``."""
    own = {view.lower(): {c.lower() for c in columns} for s in (*beside, src) for view, columns in s.pack_visibility.items()}
    lost = {f"bronze.{Path(f['path']).stem}" for f in src.pack_files if table.lower() in _LANDING.findall(f["content"].lower())}
    return [pb.plan["title"] for pb in sorted(playbooks().values(), key=lambda p: p.order)
            if lost & {str(r["table"]).lower() for r in pb.requires} and is_eligible(pb, own)]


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
    out = []
    for pb in pbs:
        examples = pb.examples.get(locale) or pb.examples.get("en") or []
        out.append({"id": pb.id, "title": pick(pb.plan.get("title"), locale), "description": "; ".join(examples)})
    return out
