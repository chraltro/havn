"""Masks and row rules as a file, ``access.yml``, so that a change to them can be reviewed like any other.

The warehouse decides what holds. The file is written from it with ``havn access export`` and read back with
``havn access apply``, which says what it will change first. Nothing reads the file by itself, and what stands in the
warehouse and not in the file is left alone unless it is asked for: the simple view adds masks on its own.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import duckdb

FILE = "access.yml"
_HEAD = """# Who sees what: masks on columns, and rules for rows.
# Written by `havn access export`. `havn access apply` makes the warehouse say the same.
"""


class AccessFileError(ValueError):
    """The file cannot be used."""


def _exempt(policy: dict) -> dict:
    return {k: v for k, v in (("roles", policy["exempted_roles"]), ("people", policy["exempted_users"])) if v}


def _mask_out(p: dict) -> dict:
    out: dict[str, Any] = {"column": f"{p['schema_name']}.{p['table_name']}.{p['column_name']}", "method": p["method"]}
    if p["method_config"]:
        out["config"] = p["method_config"]
    if p["condition_column"]:
        out["when"] = {"column": p["condition_column"], "is": p["condition_value"]}
    out["exempt"] = _exempt(p)
    if p["origin"]:
        out["set_in"] = p["origin"]
    return out


def _rule_out(p: dict) -> dict:
    out: dict[str, Any] = {"table": f"{p['schema_name']}.{p['table_name']}", "filter": p["filter_sql"]}
    for key in ("name", "description"):
        if p[key]:
            out[key] = p[key]
    who = {k: v for k, v in (("roles", p["applies_to_roles"]), ("people", p["applies_to_users"])) if v}
    if who:
        out["applies_to"] = who
    out["exempt"] = _exempt(p)
    if not p["follow_lineage"]:
        out["follow_lineage"] = False
    if not p["enabled"]:
        out["enabled"] = False
    return out


def held(conn: duckdb.DuckDBPyConnection) -> dict[str, list[dict]]:
    """What the warehouse holds, as the file writes it."""
    from havn.engine.masking import load_policies
    from havn.engine.row_policies import load_row_policies

    return {"masks": sorted((_mask_out(p) for p in load_policies(conn)), key=lambda m: m["column"]),
            "rows": sorted((_rule_out(p) for p in load_row_policies(conn)), key=lambda r: r["table"])}


def text_of(conn: duckdb.DuckDBPyConnection) -> str:
    import yaml

    return _HEAD + yaml.safe_dump(held(conn), sort_keys=False, allow_unicode=True)


def _names(value: Any, where: str) -> tuple[list[str], list[str]]:
    if value is None:
        return [], []
    if not isinstance(value, dict) or set(value) - {"roles", "people"}:
        raise AccessFileError(f"{where}: write roles and people, each with a list")
    lists = []
    for key in ("roles", "people"):
        given = value.get(key) or []
        if not isinstance(given, list) or not all(isinstance(v, str) for v in given):
            raise AccessFileError(f"{where}: {key} must be a list of names")
        lists.append(given)
    return lists[0], lists[1]


def _entry(raw: Any, where: str, needed: tuple[str, str], others: set[str], parts: int) -> list[str]:
    """The names in ``needed[0]``, once the entry has what it must and nothing that is not known."""
    if not isinstance(raw, dict):
        raise AccessFileError(f"{where} is not an entry with fields")
    unknown = set(raw) - others - set(needed)
    if unknown:
        raise AccessFileError(f"{where}: unknown field {', '.join(sorted(map(str, unknown)))}")
    for key in needed:
        if not isinstance(raw.get(key), str) or not raw[key].strip():
            raise AccessFileError(f"{where}: {key} is missing")
    names = raw[needed[0]].split(".")
    if len(names) != parts or not all(names):
        raise AccessFileError(f"{where}: {needed[0]} is written {'schema.table.column' if parts == 3 else 'schema.table'}")
    # A rule that says nothing of who is left out must not leave out the administrators by itself, or fail to.
    if "exempt" not in raw:
        raise AccessFileError(f"{where}: exempt is missing. Write `exempt: {{roles: [admin]}}`, or `exempt: {{}}` for nobody")
    return names


def read(text: str) -> dict[str, list[dict]]:
    """The masks and row rules of a file, with the fields the engine uses. Raises :class:`AccessFileError`."""
    import yaml

    from havn.masking_methods import MASKING_METHOD_NAMES

    try:
        data = yaml.safe_load(text) or {}
    except yaml.YAMLError as e:
        raise AccessFileError(f"The file is not valid YAML: {e}") from e
    if not isinstance(data, dict) or set(data) - {"masks", "rows"}:
        raise AccessFileError("The file has two lists, masks and rows, and nothing else")
    masks, rows = [], []
    for i, raw in enumerate(data.get("masks") or [], 1):
        where = f"Mask {i}"
        if isinstance(raw, dict) and raw.get("method", "") is None:
            raw = {**raw, "method": "null"}  # `method: null` without quotes is YAML for nothing
        schema, table, column = _entry(raw, where, ("column", "method"), {"config", "when", "exempt", "set_in"}, 3)
        if raw["method"] not in MASKING_METHOD_NAMES:
            raise AccessFileError(f"{where}: unknown method {raw['method']}. Use one of {', '.join(MASKING_METHOD_NAMES)}")
        when = raw.get("when") or {}
        if when and (not isinstance(when, dict) or set(when) != {"column", "is"}):
            raise AccessFileError(f"{where}: when has two fields, column and is")
        if raw.get("set_in") not in (None, "simple_view"):
            raise AccessFileError(f"{where}: set_in can only be simple_view")
        roles, people = _names(raw["exempt"], f"{where}, exempt")
        masks.append({"schema_name": schema, "table_name": table, "column_name": column, "method": raw["method"],
                      "method_config": raw.get("config") or None, "condition_column": when.get("column"),
                      "condition_value": None if not when else str(when["is"]), "exempted_roles": roles,
                      "exempted_users": people, "origin": raw.get("set_in")})
    for i, raw in enumerate(data.get("rows") or [], 1):
        where = f"Row rule {i}"
        schema, table = _entry(raw, where, ("table", "filter"),
                               {"name", "description", "applies_to", "exempt", "follow_lineage", "enabled"}, 2)
        roles, people = _names(raw["exempt"], f"{where}, exempt")
        to_roles, to_people = _names(raw.get("applies_to"), f"{where}, applies_to")
        for key in ("follow_lineage", "enabled"):
            if not isinstance(raw.get(key, True), bool):
                raise AccessFileError(f"{where}: {key} is true or false")
        rows.append({"schema_name": schema.lower(), "table_name": table.lower(), "filter_sql": raw["filter"].strip(),
                     "name": str(raw.get("name") or ""), "description": str(raw.get("description") or ""),
                     "applies_to_roles": to_roles, "applies_to_users": to_people, "exempted_roles": roles,
                     "exempted_users": people, "follow_lineage": raw.get("follow_lineage", True),
                     "enabled": raw.get("enabled", True)})
    return {"masks": masks, "rows": rows}


def _mask_key(p: dict) -> tuple:
    return (*(p[k].lower() for k in ("schema_name", "table_name", "column_name")), p["condition_column"], p["condition_value"], p["origin"])


def _rule_key(p: dict) -> tuple:
    return p["schema_name"].lower(), p["table_name"].lower(), p["name"] or p["filter_sql"]


def changes(conn: duckdb.DuckDBPyConnection, wanted: dict[str, list[dict]]) -> dict[str, list[tuple[str, Any, Any]]]:
    """``{"new", "changed", "extra"}``: lists of ``(kind, what the warehouse has, what the file says)``."""
    from havn.engine.masking import load_policies
    from havn.engine.row_policies import load_row_policies

    found: dict[str, list[tuple[str, Any, Any]]] = {"new": [], "changed": [], "extra": []}
    for kind, have, key in (("mask", load_policies(conn), _mask_key), ("row", load_row_policies(conn), _rule_key)):
        left: dict[tuple, list[dict]] = {}
        for p in have:
            left.setdefault(key(p), []).append(p)
        for want in wanted["masks" if kind == "mask" else "rows"]:
            same = left.get(key(want))
            if not same:
                found["new"].append((kind, None, want))
                continue
            now = same.pop(0)
            if any((now[f] or None) != (v or None) for f, v in want.items() if not f.endswith("_name")):
                found["changed"].append((kind, now, want))
        found["extra"] += [(kind, p, None) for rest in left.values() for p in rest]
    return found


def said(kind: str, policy: dict) -> str:
    """One mask or rule in one line."""
    who = policy["exempted_roles"] + policy["exempted_users"]
    exempt = f"exempt: {', '.join(who) or 'nobody'}"
    if kind == "row":
        return f"{policy['schema_name']}.{policy['table_name']} rows where {policy['filter_sql']}, {exempt}"
    when = f" when {policy['condition_column']} is {policy['condition_value']}" if policy["condition_column"] else ""
    return f"{policy['schema_name']}.{policy['table_name']}.{policy['column_name']} {policy['method']}{when}, {exempt}"


def apply(conn: duckdb.DuckDBPyConnection, found: dict[str, list[tuple[str, Any, Any]]], *, remove: bool, by: str | None) -> None:
    """Make the warehouse say what the file says, all of it or nothing."""
    from havn.engine.masking import create_policy, delete_policy, update_policy
    from havn.engine.row_policies import create_row_policy, delete_row_policy, update_row_policy

    conn.execute("BEGIN")
    try:
        for kind, _now, want in found["new"]:
            if kind == "mask":
                create_policy(conn, **want)
            else:
                create_row_policy(conn, **want, created_by=by)
        for kind, now, want in found["changed"]:
            fields = {k: v for k, v in want.items() if k != "origin" and not k.endswith("_name")}
            (update_policy if kind == "mask" else update_row_policy)(conn, now["id"], **fields)
        for kind, now, _want in found["extra"] if remove else []:
            (delete_policy if kind == "mask" else delete_row_policy)(conn, now["id"])
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise


def default_path(project_dir: Path) -> Path:
    return Path(project_dir) / FILE
