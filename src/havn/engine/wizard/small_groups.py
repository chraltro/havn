"""Numbers about so few persons that they say something about each of them.

In a department of two, "one absence" is nearly a name. So when an answer
rests on a table about persons (:func:`havn.engine.ai.gate.people_may_see` has
what that is), the number of a group of fewer people than the workspace has
decided (``smallest_group``) is not shown. An answer about anything else is
left alone: a customer with two invoices is no secret.

People are counted by a hidden column that says who somebody is, in the rows
the answer opens behind a number. Without one the rows themselves are counted.
"""

from __future__ import annotations

import copy
import logging
import re
from pathlib import Path
from typing import Any

logger = logging.getLogger("havn.wizard")

#: Where an answer carries the rule on its way through the readers.
RULE = "_small_groups"
_WHO = re.compile(r"name|navn|fodsel|fnr|birth|ssn|person|national_id|employee|ansatt|e_?mail|e_?post", re.IGNORECASE)


def guard(conn, project_dir: Path | None, answer: dict, user: dict) -> dict:
    """``answer`` with the rule on it when it is about persons, and as it was when it is not.

    An administrator who has asked for the hidden values of a page sees the small groups too.
    """
    from havn.engine.wizard import answers, house

    if project_dir is None or RULE in answer or not user.get("on_page"):
        return answer
    limit = house.load(project_dir)["smallest_group"]
    if limit < 2:
        return answer
    from havn.engine.wizard.hidden import page_snapshot

    snapshot = page_snapshot(conn, project_dir)
    if not snapshot.about_people:
        return answer
    behind: set = set()
    for relation in answers.relations_behind(answer):
        behind |= snapshot.behind(tuple(relation.split(".", 1))) if "." in relation else set()
    if not behind & snapshot.about_people:
        return answer
    hidden: dict[str, list[str]] = {}
    for p in snapshot.masks:
        hidden.setdefault(f"{p['schema_name']}.{p['table_name']}".lower(), []).append(p["column_name"].lower())
    out = {**answer, RULE: {"limit": limit, "hidden": hidden}}
    if out.get("comparison"):
        # Who moved a number is told by name, and the names of a comparison are not counted one by one.
        out["comparison"] = {k: v for k, v in out["comparison"].items() if k != "by"}
    return out


def _counted(answer: dict, metrics: dict, spec, hidden: dict[str, list[str]]) -> tuple[Any, list[str]] | None:
    """A query for the people in each group ``spec`` reads, and the names of the groups' columns."""
    import sqlglot
    from sqlglot import exp

    from havn.engine.ai.spec import QuerySpec, compile_spec

    model = str(metrics[spec.metrics[0]].model).lower()
    # A column that is stars tells the rows apart, and is no group of its own.
    shown = [d for d in spec.dimensions if d.lower() not in hidden.get(model, [])]
    keys = [*([spec.grain] if spec.grain else []), *shown]
    drill = answer.get("drill") or {}
    sql = str(drill.get("sql") or "")
    own = QuerySpec.from_dict(answer["spec"])
    asked = copy.copy(spec)
    asked.metrics, asked.order_by, asked.limit = spec.metrics[:1], [], None
    if not sql:
        who = next((c for c in hidden.get(model, []) if _WHO.search(c)), None)
        if who is None or who not in {str(d).lower() for d in metrics[spec.metrics[0]].dimensions}:
            return None
        asked.dimensions, asked.grain = list(dict.fromkeys([*shown, who])), spec.grain
        inside = sqlglot.parse_one(compile_spec(asked, metrics), read="duckdb").subquery("k")
        picked = [exp.column(k, "k", quoted=True) for k in keys]
        return exp.select(*picked, exp.func("COUNT", exp.Distinct(expressions=[exp.column(who, "k", quoted=True)]))).from_(
            inside).group_by(*(exp.Literal.number(i + 1) for i in range(len(picked)))), keys
    params = [str(p) for p in drill.get("params") or []]
    grain = spec.grain or own.grain
    if "period" in params and spec.grain and own.grain and spec.grain != own.grain:
        # The rows are found by the answer's own step of time, which a year or a quarter is put together from.
        return None
    asked.grain = grain if spec.grain or "period" in params else None
    asked.dimensions = list(dict.fromkeys([*spec.dimensions, *(p for p in params if p != "period")]))
    groups = sqlglot.parse_one(compile_spec(asked, metrics), read="duckdb").subquery("k")
    rows = sqlglot.parse_one(sql, read="duckdb")
    if not isinstance(rows, exp.Select):
        return None
    tables = {f"{t.db}.{t.name}".lower() for t in rows.find_all(exp.Table)}
    who = next((c for t in sorted(tables) for c in hidden.get(t, []) if _WHO.search(c)), None)

    def value(node):
        if not isinstance(node, exp.Placeholder):
            return node
        return exp.column(grain if node.name == "period" else node.name, "k", quoted=True)

    rows = rows.transform(value)
    rows.set("order", None)
    rows.set("limit", None)
    plain = not any(rows.args.get(a) for a in ("group", "distinct", "with", "with_"))
    if who and plain:
        rows.set("expressions", [exp.alias_(exp.column(who, quoted=True), "who")])
        people = exp.func("COUNT", exp.Distinct(expressions=[exp.column("who", "r")]))
    else:
        people = exp.func("COUNT", exp.Star())
    picked = [exp.column(k, "k", quoted=True) for k in keys]
    query = exp.select(*picked, people).from_(groups).join(exp.Lateral(this=rows.subquery(), alias=exp.TableAlias(this=exp.to_identifier("r"))),
                                                           join_type="cross")
    return (query.group_by(*(exp.Literal.number(i + 1) for i in range(len(picked)))) if picked else query), keys


def too_small(people: dict[tuple, int], limit: int, within: int = 0) -> set[tuple]:
    """The groups to leave out: those of fewer than ``limit``, and as many of the next that what is missing cannot be
    worked out from the total. Groups share a total when their first ``within`` keys are the same."""
    out: set[tuple] = set()
    totals: dict[tuple, list[tuple]] = {}
    for key in people:
        totals.setdefault(key[:within], []).append(key)
    for group in totals.values():
        group.sort(key=lambda k: people[k])
        gone = 0
        for key in group:
            if people[key] < limit or 0 < gone < limit:
                out.add(key)
                gone += people[key]
    return out


def hide(conn, answer: dict, metrics: dict, spec, got: dict, locale: str = "en") -> dict:
    """``got``, the rows ``spec`` gave, without the numbers of groups that are too small, and with none for a plan nobody made.

    ``few`` has the rows' places, and ``few_text`` what stands there instead.
    """
    from havn.engine.wizard import missing
    from havn.engine.wizard.reconcile import values

    got = missing.blank(answer, metrics, got)
    rule = answer.get(RULE)
    if not rule or not got["rows"]:
        return got
    try:
        counted = _counted(answer, metrics, spec, rule["hidden"])
        if counted is None:
            return got
        query, keys = counted
        people = {tuple(str(v) for v in row[:-1]): int(row[-1]) for row in values(conn, query.sql(dialect="duckdb"))}
    except Exception as e:  # noqa: BLE001 - said to the engineer: how many people there are cannot be told
        logger.warning("People could not be counted behind %s: %s", answer.get("slug"), type(e).__name__)
        return got
    names = [c.lower() for c in got["columns"]]
    if any(k.lower() not in names for k in keys):
        return got
    at = [names.index(k.lower()) for k in keys]
    numbers = [i for i, c in enumerate(names) if c in {m.lower() for m in spec.metrics}]
    small = too_small(people, rule["limit"], 1 if spec.grain else 0)
    few = [n for n, row in enumerate(got["rows"]) if tuple(str(row[i]) for i in at) in small]
    if not few:
        return got
    gone = set(few)
    rows = [[None if n in gone and i in numbers else v for i, v in enumerate(row)] for n, row in enumerate(got["rows"])]
    from havn.engine.wizard.copy import t

    return {**got, "rows": rows, "few": few, "few_text": t("few.cell", locale)}


def note(answer: dict, locale: str) -> str:
    """The sentence beside a chart that some of the groups are left out of."""
    from havn.engine.wizard.copy import t

    return t("few.note", locale, limit=answer[RULE]["limit"])


def few_behind(conn, answer: dict, params: dict) -> int | None:
    """The smallest group allowed, when the rows behind one number are about fewer people than that. Else None."""
    import sqlglot
    from sqlglot import exp

    from havn.engine.wizard.reconcile import values

    rule, sql = answer.get(RULE), str((answer.get("drill") or {}).get("sql") or "")
    if not rule or not sql:
        return None
    try:
        rows = sqlglot.parse_one(sql, read="duckdb")
        tables = {f"{t.db}.{t.name}".lower() for t in rows.find_all(exp.Table)}
        who = next((c for t in sorted(tables) for c in rule["hidden"].get(t, []) if _WHO.search(c)), None)
        if who and str(who) in {str(p).lower() for p in (answer.get("drill") or {}).get("params") or []}:
            # The rows of one person who is stars: the group is that person's own.
            return None
        rows.set("order", None)
        plain = not any(rows.args.get(a) for a in ("group", "distinct", "with", "with_"))
        if who and plain:
            rows.set("expressions", [exp.alias_(exp.column(who, quoted=True), "who")])
        people = f"COUNT({'DISTINCT who' if who and plain else '*'})"
        found = values(conn, f"SELECT {people} FROM ({rows.sql(dialect='duckdb')}) AS r", params)[0][0]
    except Exception as e:  # noqa: BLE001
        logger.warning("People could not be counted behind %s: %s", answer.get("slug"), type(e).__name__)
        return None
    return rule["limit"] if 0 < found < rule["limit"] else None
