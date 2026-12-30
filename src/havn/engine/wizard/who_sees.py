"""Which rows of the sources one person sees, set on a page and kept as ordinary row policies.

A choice on the page is a policy on the table the source loads
(:mod:`havn.engine.row_policies`) that names that person alone, so it holds
wherever somebody reads: the pages here, the engineer view, exports, Excel and
Power BI. Nothing else is kept. What the page shows is read back from the
filters, and a policy of any other form is shown as made elsewhere.

A table limited to some of its rows takes the tables that belong to it along:
with the lifts of one department go the jobs on those lifts, and with the jobs
the hours on them.
"""

from __future__ import annotations

import hashlib
from collections import Counter
from collections.abc import Collection
from pathlib import Path
from typing import Any

import sqlglot
from sqlglot import exp

from havn.engine.wizard import warehouse

#: A column with more different values than this is no list to pick from.
MOST_VALUES = 300
#: The part of a column's values that must be in the other table for its rows to belong to rows there.
BELONGS = 0.9
_WORDS = ("VARCHAR", "BOOLEAN", "ENUM")


def _id(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _text(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


# ---------------------------------------------------------------------------
# Rules as filters
# ---------------------------------------------------------------------------


def as_filter(rule: dict, filters: dict[str, str]) -> str:
    """The filter ``rule`` stands for. ``filters`` has those of the tables another one follows."""
    if rule["rows"] == "none":
        return "false"
    if rule["rows"] == "some":
        return f"{_id(rule['column'])} IN ({', '.join(_text(v) for v in rule['values'])})"
    schema, table = rule["table"].split(".", 1)
    return (f"{_id(rule['column'])} IN (SELECT {_id(rule['key'])} FROM {_id(schema)}.{_id(table)} "
            f"WHERE {filters[rule['table']]})")


def as_rule(filter_sql: str) -> dict | None:
    """The rule a filter was made from, or None for one that was written some other way."""
    try:
        node = sqlglot.parse_one(f"SELECT 1 FROM t WHERE {filter_sql}", read="duckdb").args["where"].this
    except (sqlglot.errors.SqlglotError, KeyError, AttributeError):
        return None
    if isinstance(node, exp.Boolean) and not node.this:
        return {"rows": "none"}
    if not isinstance(node, exp.In) or not isinstance(node.this, exp.Column) or node.this.table:
        return None
    column, listed, inner = node.this.name, node.expressions, node.args.get("query")
    if listed and all(isinstance(v, exp.Literal) and v.is_string for v in listed):
        return {"rows": "some", "column": column, "values": [v.this for v in listed]}
    select = inner.this if isinstance(inner, exp.Subquery) else inner
    if isinstance(select, exp.Select) and len(select.expressions) == 1 and isinstance(select.expressions[0], exp.Column):
        table = select.find(exp.Table)
        rule = {"rows": "follows", "column": column, "key": select.expressions[0].name, "table": f"{table.db}.{table.name}".lower()}
        where = select.args.get("where")
        if where is not None and as_rule(where.this.sql(dialect="duckdb")) and as_filter(
                rule, {rule["table"]: where.this.sql(dialect="duckdb")}) == node.sql(dialect="duckdb"):
            return rule
    return None


def _only(policy: dict, username: str) -> bool:
    """Whether ``policy`` is about ``username`` and nobody else, as those made on the page are."""
    return (policy["applies_to_users"] == [username] and not policy["applies_to_roles"] and not policy["exempted_users"]
            and policy["enabled"] and policy["follow_lineage"])


def rules_of(conn, username: str, role: str) -> tuple[dict[str, dict], list[dict]]:
    """``{table: rule}`` with the policy's ``id`` and ``filter`` in each, and the policies made elsewhere that limit the person too."""
    from havn.engine.governance import Viewer
    from havn.engine.row_policies import load_row_policies, policy_applies

    viewer = Viewer(username=username, role=role)
    rules: dict[str, dict] = {}
    others: list[dict] = []
    for p in load_row_policies(conn):
        if not policy_applies(p, viewer):
            continue
        table = f"{p['schema_name']}.{p['table_name']}".lower()
        rule = as_rule(p["filter_sql"]) if _only(p, username) and table not in rules else None
        if rule is None:
            others.append({"id": p["id"], "table": table, "filter": p["filter_sql"]})
        else:
            rules[table] = {**rule, "id": p["id"], "filter": p["filter_sql"]}
    return rules, others


def limited(conn, besides: Collection[str] = ()) -> list[dict]:
    """The people a row policy limits. Those with one on a table in ``besides`` are left out."""
    from havn.engine.auth import list_users
    from havn.engine.governance import Viewer
    from havn.engine.row_policies import load_row_policies, policy_applies

    policies = load_row_policies(conn)
    if not policies:
        return []

    def on(person: dict) -> set[str]:
        viewer = Viewer(username=person["username"], role=person["role"])
        return {f"{p['schema_name']}.{p['table_name']}".lower() for p in policies if policy_applies(p, viewer)}

    return [u for u in list_users(conn) if (tables := on(u)) and not tables & {b.lower() for b in besides}]


def close(conn, tables: Collection[str], by: str) -> list[dict]:
    """Keep the new ``tables`` from the people who are limited elsewhere, until an administrator opens them.

    Whoever loads them sees them, and somebody with a limit on one of them already keeps it. Returns the people.
    """
    from havn.engine.row_policies import create_row_policy

    people = [u for u in limited(conn, tables) if u["username"] != by] if tables else []
    for u in people:
        for table in tables:
            schema, name = table.lower().split(".", 1)
            create_row_policy(conn, schema_name=schema, table_name=name, filter_sql="false", applies_to_users=[u["username"]], created_by=by)
    return people


# ---------------------------------------------------------------------------
# The tables
# ---------------------------------------------------------------------------


def tables(conn, project_dir: Path, locale: str) -> dict[str, dict]:
    """``{table: {"label", "columns": {column: label}}}`` for what every source loads.

    What is made from a table follows its policies, so a bronze view of one is
    not listed beside it.
    """
    from havn.engine.ingest_sources import project_sources
    from havn.engine.wizard import library
    from havn.engine.wizard.flows import spreadsheet
    from havn.engine.wizard.flows.new_source import _table_label, source_label
    from havn.engine.wizard.tables import plain_name

    sources = project_sources(project_dir)
    out: dict[str, dict] = {}
    for (schema, table), columns in sorted(warehouse.columns_in(conn, ("landing",)).items()):
        key = f"{schema}.{table}".lower()
        entry = next((e for e in sources.values() if table.lower() in [str(t).lower() for t in e.get("tables") or []]), None)
        part = next((p for p in spreadsheet.parts_of(entry or {}) if p["table"].lower() == table.lower()), {})
        label = part.get("label")
        if not label and entry is not None:
            src = library.source(str(entry.get("connector") or ""))
            own = source_label(table, entry, locale)
            label = own if len(entry.get("tables") or []) == 1 else f"{own}, {_table_label(src, table, locale)}"
        named = {str(k).lower(): v for k, v in (part.get("columns") or {}).items()}
        out[key] = {"label": label or plain_name(key), "columns": {c: named.get(c.lower()) or c for c in columns}}
    return out


def choices(conn, table: str, columns: dict[str, str]) -> list[dict]:
    """The columns of ``table`` somebody's rows can be told by, those with the fewest values first.

    A value that is spelled in several ways is one choice: ``BERGEN`` is ``Bergen``.
    """
    schema, name = table.split(".", 1)
    found = []
    for column, kind in warehouse.columns_of(conn, schema, name):
        if not kind.upper().startswith(_WORDS):
            continue
        rows = warehouse.most_common(conn, schema, name, column, MOST_VALUES * 2 + 1)
        spelled: dict[str, list[tuple[str, int]]] = {}
        for value, n in rows:
            spelled.setdefault(" ".join(value.split()).casefold(), []).append((value, n))
        spelled.pop("", None)
        if not 1 < len(spelled) <= MOST_VALUES or sum(n for v in spelled.values() for _, n in v) < 2 * len(spelled):
            continue
        values = [{"label": " ".join(v[0][0].split()), "spelled": [s for s, _ in v], "rows": sum(n for _, n in v)} for v in spelled.values()]
        found.append({"name": column, "label": columns.get(column, column), "values": sorted(values, key=lambda v: v["label"].casefold())})
    return sorted(found, key=lambda c: (len(c["values"]), c["label"]))


def belonging(conn, parent: str, columns: dict[str, dict]) -> dict[str, dict]:
    """``{table: rule}`` for the tables whose rows each belong to one row of ``parent``."""
    schema, name = parent.split(".", 1)
    kinds = dict(warehouse.columns_of(conn, schema, name))
    keys = [c for c in kinds if any(c.lower() == o.lower() or (c.lower() == "id" and _names(o, name))
                                    for t, info in columns.items() if t != parent for o in info["columns"])]
    keys = [c for c in keys if warehouse.is_unique(conn, schema, name, c)]
    out: dict[str, dict] = {}
    for table in columns:
        if table == parent:
            continue
        s, n = table.split(".", 1)
        for column, kind in warehouse.columns_of(conn, s, n):
            key = next((k for k in keys if kinds[k] == kind and (k.lower() == column.lower() or (k.lower() == "id" and _names(column, name)))), None)
            if key is None or table in out:
                continue
            both, there = warehouse.found_in(conn, (s, n, column), (schema, name, key))
            if there and both >= BELONGS * there:
                out[table] = {"rows": "follows", "table": parent, "column": column, "key": key}
    return out


def _names(column: str, table: str) -> bool:
    """Whether ``column`` is the key of a row in ``table``, as ``customer_id`` is in ``tripletex_customer``."""
    of = column.lower().removesuffix("_id")
    return of != column.lower() and table.lower().endswith((of, f"{of}s"))


# ---------------------------------------------------------------------------
# Deciding
# ---------------------------------------------------------------------------


def decide(conn, username: str, role: str, table: str, rule: dict, known: dict[str, dict], by: str) -> dict[str, dict]:
    """Set the rule for ``table`` and for those that follow it. Returns every rule the person has now.

    The tables that belong to it come along the first time it is limited to
    some rows. After that a table somebody has taken out stays out.
    """
    from havn.engine.row_policies import create_row_policy, delete_row_policy, update_row_policy

    had, _ = rules_of(conn, username, role)
    now = {t: {k: v for k, v in r.items() if k not in ("id", "filter")} for t, r in had.items()}
    first = (now.get(table) or {}).get("rows") != "some"
    if rule["rows"] == "all":
        now.pop(table, None)
    else:
        now[table] = rule

    left = [table]
    while left:
        parent = left.pop()
        followers = [t for t, r in now.items() if r.get("table") == parent]
        if parent not in now:
            for t in followers:
                del now[t]
                left.append(t)
        elif first and now[parent]["rows"] in ("some", "follows"):
            for t, follows in belonging(conn, parent, known).items():
                if t not in now and t != table:
                    now[t] = follows
                    left.append(t)

    filters: dict[str, str] = {}

    def written(t: str, seen: tuple = ()) -> str:
        if t in seen or t not in now:
            raise ValueError("The rules follow each other")
        if t not in filters:
            r = now[t]
            if r["rows"] == "follows":
                written(r["table"], (*seen, t))
            filters[t] = as_filter(r, filters)
        return filters[t]

    for t in now:
        written(t)
    for t, r in had.items():
        if t not in filters:
            delete_row_policy(conn, r["id"])
        elif filters[t] != r["filter"]:
            update_row_policy(conn, r["id"], filter_sql=filters[t])
    for t in filters.keys() - had.keys():
        schema, name = t.split(".", 1)
        create_row_policy(conn, schema_name=schema, table_name=name, filter_sql=filters[t], applies_to_users=[username], created_by=by)
    return rules_of(conn, username, role)[0]


def page(conn, project_dir: Path, person: dict, locale: str) -> dict[str, Any]:
    """What the page about one person shows: each table, its rule, and how many of its rows that leaves."""
    known = tables(conn, project_dir, locale)
    rules, others = rules_of(conn, person["username"], person["role"])
    limited = Counter(o["table"] for o in others)
    out = []
    for table, info in known.items():
        rule = rules.get(table) or {"rows": "all"}
        schema, name = table.split(".", 1)
        entry: dict[str, Any] = {"table": table, "label": info["label"], "rows": rule["rows"], "of": warehouse.row_count(conn, schema, name),
                                 "elsewhere": limited[table] > 0}
        if rule["rows"] == "some":
            spelled = {" ".join(v.split()).casefold(): " ".join(v.split()) for v in reversed(rule["values"])}
            entry.update(column=rule["column"], column_label=info["columns"].get(rule["column"], rule["column"]), values=list(spelled.values()))
        if rule["rows"] == "follows":
            entry.update(follows=(known.get(rule["table"]) or {}).get("label") or rule["table"],
                         column_label=info["columns"].get(rule["column"], rule["column"]))
        if rule["rows"] in ("some", "follows"):
            entry["sees"] = warehouse.row_count(conn, schema, name, rule["filter"])
        out.append(entry)
    label = {t: i["label"] for t, i in known.items()}
    from havn.engine.wizard.tables import plain_name

    return {"tables": sorted(out, key=lambda t: t["label"].casefold()),
            "others": [{**o, "label": label.get(o["table"]) or plain_name(o["table"])} for o in others]}


# ---------------------------------------------------------------------------
# What the reader is told
# ---------------------------------------------------------------------------


def _limits(conn, project_dir: Path, answer: dict, user: dict) -> tuple[Any, dict[tuple[str, str], list[dict]]]:
    """The person's policies, and the row policies on each of the tables behind ``answer``."""
    from havn.engine.wizard import answers

    policies = answers.policies_for(conn, project_dir, user)
    behind: set[tuple[str, ...]] = set()
    for name in answers.relations_behind(answer) if policies.rows else ():
        key = tuple(name.split(".", 1))
        if len(key) == 2:
            behind |= {key, *policies.snapshot.catalog.closure(key)}
    return policies, {k: policies.rows[k] for k in sorted(behind) if policies.rows.get(k)}


def rights(conn, project_dir: Path, answer: dict, user: dict) -> str | None:
    """A mark of which rows behind ``answer`` the person sees, another one when somebody changes it. None for every row."""
    _, limits = _limits(conn, project_dir, answer, user)
    rules = sorted({f"{'.'.join(k)} {p['filter_sql']}" for k, found in limits.items() for p in found})
    return hashlib.sha256("\n".join(rules).encode()).hexdigest()[:16] if rules else None


def said(conn, project_dir: Path | None, answer: dict, user: dict, locale: str, empty: bool) -> str | None:
    """A sentence to somebody who sees only a part of the rows behind ``answer``, and so might take a part for the whole.

    None for everybody else. ``empty``: there is no number to show them.
    """
    from havn.engine.wizard.copy import t

    if project_dir is None:
        return None
    policies, limits = _limits(conn, project_dir, answer, user)
    if not limits:
        return None
    if empty:
        return t("yours.nothing", locale)
    known = tables(conn, project_dir, locale)
    own = {k: [p for p in found if not p.get("inherited_from")] for k, found in limits.items()}
    without = [known[name]["label"] for k, found in own.items() if any(as_rule(p["filter_sql"]) == {"rows": "none"} for p in found)
               and (name := ".".join(k)) in known]
    if without:
        return t("yours.without", locale, tables=", ".join(without))
    by = []
    for p in (p for found in policies.rows.values() for p in found if not p.get("inherited_from")):
        table, rule = f"{p['schema_name']}.{p['table_name']}".lower(), as_rule(p["filter_sql"])
        if table in known and rule and rule["rows"] == "some":
            values = ", ".join(dict.fromkeys(" ".join(v.split()) for v in rule["values"]))
            by.append(f"{known[table]['columns'].get(rule['column'], rule['column'])}: {values}")
    if len(set(by)) == 1 and len(by[0]) <= 80:
        return t("yours.part_of", locale, by=by[0])
    return t("yours.part", locale)

