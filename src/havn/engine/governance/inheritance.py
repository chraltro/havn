"""How masks, classifications and row policies follow the data into what is made from it."""

from __future__ import annotations

from typing import Any

from sqlglot import exp

from havn.engine.masking import SIMPLE_VIEW
from havn.engine.row_policies import filter_columns, parse_filter

from .relations import Key, key_of

# Strongest first: when a column derives from several masked columns with
# different methods, it takes the strongest.
_METHOD_STRENGTH = [
    "null", "redact", "stand_in", "hash", "consistent_hash", "credit_card", "partial",
    "email", "phone", "first_initial", "ip_address", "truncate", "range",
    "date_shift", "noise",
]


def _method_rank(method: str) -> int:
    try:
        return _METHOD_STRENGTH.index(method)
    except ValueError:
        return len(_METHOD_STRENGTH)


#: The methods that still hide a value after something was done to it (``Tracer.value``). ``salary || '0000'`` in
#: steps of 10000 is the salary itself.
_FITS = {
    "joined": frozenset({"redact", "hash", "consistent_hash", "first_initial"}),
    "summed": frozenset({"redact", "hash", "consistent_hash", "noise"}),
}
_ALWAYS_THE_SAME = {"noise": "null", "date_shift": "null"}


def _cover(policy: dict, entry: dict, origins: list[list[str]]) -> dict:
    """``policy`` as it holds for a column made of masked ones: as it is when the column holds their value.

    A column worked out from them (``salary > 900000``) shows the same in every row, the empty ones too.
    Any other way, each row answers the question the author asked. The stand-ins of the simple view's pages
    are left as they are: there what each comes to must stay right, and who may write such a model is asked
    when it is saved (:mod:`.authoring`).
    """
    if policy["method"] in ("null", "stand_in"):
        return policy
    held = entry.get("value")
    if held is None and entry.get("passthrough"):
        held = {"of": [entry["passthrough"]], "done": []}
    if held is not None and sorted(held["of"]) and all(s in origins for s in held["of"]) and all(s in held["of"] for s in origins) \
            and all(policy["method"] in _FITS.get(done, (policy["method"],)) for done in held["done"]):
        return policy
    return {**policy, "method": _ALWAYS_THE_SAME.get(policy["method"], "redact"), "method_config": {"always": True}}


def merge_masks(sources: list[dict], key: Key, column: str, origins: list[list[str]], entry: dict) -> dict:
    """One inherited masking policy from the policies of a column's sources."""
    strongest = _cover(min(sources, key=lambda p: (_method_rank(p["method"]), str(p["id"]))), entry, origins)
    each = []
    for p in sources:
        each += p.get("exempt_from_each") or [(list(p.get("exempted_roles") or []), list(p.get("exempted_users") or []))]
    exempt, people = (set.intersection(*(set(one[i]) for one in each)) for i in (0, 1))
    return {
        "id": f"inherited:{key[0]}.{key[1]}.{column}",
        "schema_name": key[0],
        "table_name": key[1],
        "column_name": column,
        "method": strongest["method"],
        "method_config": strongest.get("method_config"),
        "condition_column": None,
        "condition_value": None,
        "exempted_roles": sorted(exempt),
        "exempted_users": sorted(people),
        "exempt_from_each": each,
        "origin": strongest.get("origin") if len({p.get("origin") for p in sources}) == 1 else None,
        "inherited_from": [f"{t}.{c}" for t, c in origins],
        "source_policy_ids": sorted({str(p.get("source_policy_ids", [p["id"]])[0]) for p in sources}),
    }


def _rename_filter(filter_sql: str, mapping: dict[str, str]) -> str:
    node = parse_filter(filter_sql).copy()
    outer = None

    def transform(n: exp.Expression) -> exp.Expression:
        if isinstance(n, exp.Column) and not n.table:
            new = mapping.get(n.name.lower())
            if new and n.find_ancestor(exp.Select) is outer:
                return exp.column(new, quoted=True)
        return n

    return node.transform(transform).sql(dialect="duckdb")


class Inheritance:
    """Carries masks, classifications and row policies from each relation to the ones made from it.

    :meth:`follow` is given every relation, each one after those it reads.
    """

    def __init__(self, masks: list[dict], row_policies: list[dict], lineage: dict[Key, dict], models: dict[str, Any],
                 on_page: bool) -> None:
        self.lineage, self.on_page = lineage, on_page
        self.declassified = {key_of(name): dict(m.declassified) for name, m in models.items() if m.declassified}
        self.pii = {key_of(name): list(m.pii) for name, m in models.items() if m.pii}
        #: What holds for each column and relation: said there, or carried from what it reads.
        self.masks: dict[tuple[str, str, str], dict] = {
            (p["schema_name"].lower(), p["table_name"].lower(), p["column_name"].lower()): p for p in masks
        }
        self.classes: dict[tuple[str, str, str], dict] = {
            at: {"classification": "pii", "source": "policy", "method": p["method"], "from": [], "policy_id": p["id"]}
            for at, p in self.masks.items()
        }
        self.rows: dict[Key, list[dict]] = {}
        for p in row_policies:
            self.rows.setdefault((p["schema_name"].lower(), p["table_name"].lower()), []).append(p)
        self.inherited_masks: list[dict] = []
        self.inherited_rows: list[dict] = []
        self.opaque: dict[Key, str] = {}
        self.notes: list[dict] = []

    def follow(self, order: list[Key]) -> None:
        for key in order:
            for column in self.pii.get(key, []):
                self.classes.setdefault((*key, column), {
                    "classification": "pii", "source": "directive", "method": None, "from": [],
                })
            record = self.lineage.get(key)
            if record is not None:
                self._close_untraced(key, record)
                for column, entry in (record.get("columns") or {}).items():
                    self._carry_to_column(key, column, entry)
                self._carry_rows(key, record)

    def _note(self, key: Key, kind: str, message: str, **more: Any) -> None:
        self.notes.append({"relation": f"{key[0]}.{key[1]}", "kind": kind, "message": message, **more})

    # -- columns -------------------------------------------------------------

    def _close_untraced(self, key: Key, record: dict) -> None:
        """Close a relation whose columns cannot be followed back to the masked ones it reads."""
        declass = self.declassified.get(key, {})
        if "*" in declass:
            return
        if not record.get("traced", True):
            if record.get("_reads_anything"):
                masked, classified = bool(self.masks or self.rows), bool(self.classes)
            else:
                reads = set(record.get("_reads_keys", []))
                masked, classified = (any(at[:2] in reads for at in found) for found in (self.masks, self.classes))
            if masked:
                self.opaque[key] = (
                    f"the column lineage of {key[0]}.{key[1]} could not be traced, so the "
                    "masking of the columns it reads cannot follow it"
                )
            if masked or classified:
                self._note(key, "untraced", "column lineage could not be traced; classifications do not follow it")
        unseen = sorted({str(t) for col, entry in (record.get("columns") or {}).items() if col not in declass
                         for t, _c in entry.get("sources", []) if tuple(str(t).split(".", 1)) in self.opaque})
        if unseen:
            self.opaque.setdefault(key, f"it is made from {unseen[0]}, whose column lineage could not be traced")

    def _carry_to_column(self, key: Key, column: str, entry: dict) -> None:
        sources = [(table, col, (*str(table).partition(".")[::2], str(col).lower()))
                   for table, col in entry.get("sources", [])]
        declass = self.declassified.get(key, {})
        if column in declass or "*" in declass:
            origin = [f"{t}.{c}" for t, c in entry.get("sources", []) if (*t.partition(".")[::2], c) in self.classes]
            if origin:
                self._note(key, "declassified", declass.get(column) or declass.get("*") or "",
                           column=column, **{"from": origin})
            return
        at = (*key, column)
        # How many people there are is no hidden value. Only the simple view reads it so.
        tells = not (self.on_page and entry.get("count"))
        masked = [([t, c], self.masks[s]) for t, c, s in sources
                  if s in self.masks and (tells or self.masks[s].get("origin") != SIMPLE_VIEW)]
        if masked and at not in self.masks:
            self.masks[at] = merge_masks([p for _, p in masked], key, column, [origin for origin, _ in masked], entry)
            self.inherited_masks.append(self.masks[at])
        if at not in self.classes and any(s in self.classes for _, _, s in sources):
            origins = [origin for origin, _ in masked]
            behind = list(dict.fromkeys(f"{t}.{c}" for t, c, s in sources if [t, c] in origins or s in self.classes))
            self.classes[at] = {
                "classification": "pii",
                "source": "inherited",
                "method": self.masks[at]["method"] if at in self.masks else None,
                "from": behind,
            }

    def classifications(self) -> dict[Key, dict[str, dict]]:
        out: dict[Key, dict[str, dict]] = {}
        for at, info in self.classes.items():
            mask = self.masks.get(at)
            out.setdefault(at[:2], {})[at[2]] = {
                **info, "method": mask["method"] if mask else info["method"], "masked": mask is not None}
        return out

    # -- rows ----------------------------------------------------------------

    def _carry_rows(self, key: Key, record: dict) -> None:
        reads = record.get("_reads_keys", [])
        declass = self.declassified.get(key, {})
        if "*rows" in declass:
            if any(self.rows.get(r) for r in reads):
                self._note(key, "rows_declassified", declass["*rows"])
            return
        seen_ids: set[str] = set()
        for up in reads:
            for p in self.rows.get(up, []):
                if not p.get("follow_lineage", True) or p["id"] in seen_ids:
                    continue
                seen_ids.add(p["id"])
                inherited = _row_policy_below(p, up, key, record)
                self.rows.setdefault(key, []).append(inherited)
                self.inherited_rows.append(inherited)


def _row_policy_below(policy: dict, up: Key, key: Key, record: dict) -> dict:
    """``policy`` of ``up`` as it holds for ``key``, which reads it.

    With the same filter when the columns of the filter are passed through
    unchanged, and otherwise with one that lets nothing through.
    """
    needed = filter_columns(policy["filter_sql"])
    mapping: dict[str, str] = {}
    for col, entry in (record.get("columns") or {}).items():
        through = entry.get("passthrough")
        if through and str(through[0]).lower() == f"{up[0]}.{up[1]}" and str(through[1]).lower() in needed:
            mapping.setdefault(str(through[1]).lower(), col)
    base_id = policy.get("source_policy_id", policy["id"])
    out = {
        **policy,
        "id": f"inherited:{base_id}@{key[0]}.{key[1]}",
        "source_policy_id": base_id,
        "schema_name": key[0],
        "table_name": key[1],
        "inherited_from": f"{up[0]}.{up[1]}",
    }
    if not needed:
        # Nothing of the rows is asked, as in a filter that is false: a table that only looks
        # something up in the other one has rows left when it is worked out again.
        return {**out, "deny": bool(policy.get("deny")), "same_for_all": True}
    missing = sorted(c for c in needed if c not in mapping)
    if missing:
        return {**out, "filter_sql": "FALSE", "deny": True, "deny_reason": (
            f"{key[0]}.{key[1]} reads {up[0]}.{up[1]} but does not pass {', '.join(missing)} through unchanged")}
    try:
        return {**out, "filter_sql": _rename_filter(policy["filter_sql"], mapping), "deny": False}
    except Exception:
        return {**out, "filter_sql": "FALSE", "deny": True}
