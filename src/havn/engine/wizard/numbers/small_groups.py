"""Numbers about so few persons that they say something about each of them.

In a department of two, "one absence" is nearly a name. So when an answer
rests on a table about persons (:func:`havn.engine.ai.gate.people_may_see` has
what that is), the number of a group of fewer people than the workspace has
decided (``smallest_group``) is not shown. An answer about anything else is
left alone: a customer with two invoices is no secret. So is what was earned on
a customer's jobs, whoever did the work (:mod:`.work_done`).

People are counted in the tables about them, also behind a number that is read
from a table with one row per department (:mod:`.persons`). When it cannot be
told how many they are, no number is shown.

One rule for three ways in. A number is not shown for a group that is too
small, nor for a filter that leaves out some of the small groups and keeps the
others, as the total with and without them tells it. Rows are opened only when
each of them is about enough people, however many the number itself is about.
"""

from __future__ import annotations

import copy
import logging
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import sqlglot
from sqlglot import exp

from havn.engine.ai.spec import QuerySpec
from havn.engine.governance.relations import called_functions
from havn.engine.governance.rewrite import only_rows_of, split_explain
from havn.engine.governance.viewer import viewer_from_user
from havn.engine.semantic import load_metrics
from havn.engine.utils import error_place, quote_identifier
from havn.engine.wizard import house
from havn.engine.wizard.access import is_simple_only
from havn.engine.wizard.numbers import missing_budget, persons, work_done
from havn.engine.wizard.numbers.hidden import page_snapshot
from havn.engine.wizard.plans.reconcile import values

logger = logging.getLogger("havn.wizard")

#: Where an answer carries the rule on its way through the readers.
RULE = "_small_groups"


def guard(conn, project_dir: Path | None, answer: dict, user: dict) -> dict:
    """``answer`` with the rule on it when it is about persons, and as it was when it is not.

    An administrator who has asked for the hidden values of a page sees the small groups too.
    """
    from havn.engine.wizard.saved import answers

    if project_dir is None or RULE in answer or not user.get("on_page"):
        return answer
    limit = house.load(project_dir)["smallest_group"]
    if limit < 2:
        return answer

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
    out = {**answer, RULE: {"limit": limit, "hidden": hidden, "known": persons.behind(conn, project_dir, snapshot, behind),
                          "work": work_done.behind(conn, project_dir, snapshot, behind),
                          "reader": user, "project_dir": project_dir}}
    if out.get("comparison"):
        # Who moved a number is told by name, and the names of a comparison are not counted one by one.
        out["comparison"] = {k: v for k, v in out["comparison"].items() if k != "by"}
    return out


#: The ways in for other programs. What is asked for there is put together by the program, so no group can be counted.
FEEDS = ("odata", "postgres")
REFUSED = ("This table holds numbers about people. They are kept to havn's own pages for you, "
           "where groups of few people are not shown. An administrator can give you access.")


def kept_in(conn, project_dir: Path | None, viewer: dict | Any) -> Callable[[tuple[str, str]], bool]:
    """Whether a relation, as ``(schema, table)``, is left out of the feeds for ``viewer``: one that rests on a table about people.

    That is so for somebody who has the simple view only. Whoever has the engineer view reads the rows there.
    """
    if project_dir is None or not is_simple_only({"attributes": viewer_from_user(viewer).attributes}) or house.load(project_dir)["smallest_group"] < 2:
        return lambda key: False
    snapshot = page_snapshot(conn, project_dir)
    known: dict[tuple[str, str], bool] = {}

    def kept(key: tuple[str, str]) -> bool:
        key = (key[0].lower(), key[1].lower())
        if key not in known:
            known[key] = bool(snapshot.about_people and snapshot.behind(key) & snapshot.about_people)
        return known[key]

    return kept


def refused_in_feed(conn, project_dir: Path | None, viewer: dict | Any, sql: str) -> bool:
    """Whether ``sql``, sent by another program, reads a table :func:`kept_in` leaves out."""
    kept = kept_in(conn, project_dir, viewer)
    if project_dir is None or not (about := page_snapshot(conn, project_dir).about_people) or not kept(next(iter(about))):
        return False
    catalog = page_snapshot(conn, project_dir).catalog
    try:
        tree = sqlglot.parse_one(split_explain(sql)[1], read="duckdb")
        catalog.canonicalize(tree)
    except Exception:  # noqa: BLE001 - what cannot be read may name one of them
        return True
    read = set(catalog.reference_counts(tree))
    for name in called_functions(tree):
        read |= set(catalog.macro_closure(name))
    return any(kept(key) for key in read)


def _counted(conn, rule: dict, query: str, params: dict | None = None) -> list[tuple]:
    """The rows of ``query``, a count of persons, over what the reader may see: a group is as small as it is on that reader's page."""
    return values(conn, only_rows_of(conn, query, rule["reader"], rule["project_dir"]), params)


def _people(conn, answer: dict, metrics: dict, spec, rule: dict, metric: str) -> tuple[dict[tuple, int], list[str]] | None:
    """How many persons are in each group ``spec`` reads ``metric`` for, and the names of the groups' columns.

    None when nobody is behind that number. Raises :class:`.persons.Unknown` when it cannot be told.
    """
    from havn.engine.ai.spec import compile_spec

    known = rule["known"]
    # A column that is stars tells the rows apart, and is no group of its own.
    hidden = rule["hidden"].get(str(metrics[metric].model).lower(), [])
    keys = [*([spec.grain] if spec.grain else []), *(d for d in spec.dimensions if d.lower() not in hidden)]
    asked = copy.copy(spec)
    asked.metrics, asked.order_by, asked.limit = [metric], [], None
    asked.dimensions = keys[1:] if spec.grain else keys

    def by_key(query: str) -> dict[tuple, int]:
        return {tuple(str(v) for v in row[:-1]): int(row[-1]) for row in _counted(conn, rule, query)}

    people: dict[tuple, int] | None = None
    try:
        tree, anybody = persons.followed(compile_spec(asked, metrics), known)
        if not anybody:
            return None
        people = by_key(f"SELECT {''.join(quote_identifier(k) + ', ' for k in keys)}{persons.count(known, 'g')} FROM ({tree.sql(dialect='duckdb')}) AS g")
    except persons.Unknown:
        if metric != spec.metrics[0]:
            raise
    if metric == spec.metrics[0]:
        # The rows behind a number can be fewer than those its group is counted in, such as the ones who were ill.
        try:
            rows = by_key(_by_rows(answer, metrics, spec, asked, keys, known))
        except persons.Unknown:
            if people is None:
                raise
        else:
            people = rows if people is None else {k: min(n, rows.get(k) or n) for k, n in people.items()}
    return people or {}, keys


def _by_rows(answer: dict, metrics: dict, spec, asked, keys: list[str], known: Any) -> str:
    """The query for :func:`_people` from the rows behind each number, for a table that does not say how it is made."""

    from havn.engine.ai.spec import QuerySpec, compile_spec

    drill, own = answer.get("drill") or {}, QuerySpec.from_dict(answer["spec"])
    params, grain = [str(p) for p in drill.get("params") or []], spec.grain or own.grain
    if not drill.get("sql") or ("period" in params and spec.grain and own.grain and spec.grain != own.grain):
        # The rows are found by the answer's own step of time, which a year or a quarter is put together from.
        raise persons.Unknown("no rows behind the number")
    asked.grain = grain if spec.grain or "period" in params else None
    asked.dimensions = list(dict.fromkeys([*spec.dimensions, *(p for p in params if p != "period")]))
    rows, anybody = persons.followed(str(drill["sql"]), known)
    if not anybody:
        raise persons.Unknown("nobody in the rows")

    def value(node):
        return exp.column(grain if node.name == "period" else node.name, "k", quoted=True) if isinstance(node, exp.Placeholder) else node

    rows = rows.transform(value)
    rows.set("order", None)
    rows.set("limit", None)
    groups = sqlglot.parse_one(compile_spec(asked, metrics), read="duckdb").sql(dialect="duckdb")
    by = f" GROUP BY {', '.join(str(i + 1) for i in range(len(keys)))}" if keys else ""
    picked = "".join(f"k.{quote_identifier(k)}, " for k in keys)
    return f"SELECT {picked}{persons.count(known, 'r', over=True)} FROM ({groups}) AS k CROSS JOIN LATERAL ({rows.sql(dialect='duckdb')}) AS r{by}"


def too_small(people: dict[tuple, int], limit: int, within: int = 0) -> set[tuple]:
    """The groups to leave out: those of fewer than ``limit`` persons, though not of none, and as many of the next that
    what is missing cannot be worked out from the total. Groups share a total when their first ``within`` keys are the same."""
    out: set[tuple] = set()
    totals: dict[tuple, list[tuple]] = {}
    for key in people:
        totals.setdefault(key[:within], []).append(key)
    for group in totals.values():
        group.sort(key=lambda k: people[k])
        gone = 0
        for key in group:
            if 0 < people[key] < limit or 0 < gone < limit:
                out.add(key)
                gone += people[key]
    return out


#: Functions that give the value of one row: the most days anybody was ill is one person's.
_OF_ONE = ("Max", "Min", "ArgMax", "ArgMin", "AnyValue", "First", "Last", "Mode", "ArrayAgg", "GroupConcat", "Quantile", "QuantileCont",
           "QuantileDisc", "PercentileCont", "PercentileDisc")
_OF_ONE_BY_NAME = ("list", "histogram", "top_k", "last_value", "first_value", "nth_value", "arbitrary")


def _is_of_one(measure: str) -> bool:
    """Whether a number is somebody's own, however many it was picked from."""
    try:
        tree = sqlglot.parse_one(f"SELECT {measure}", read="duckdb")
    except Exception:  # noqa: BLE001 - it is counted as any other
        return False
    return any(type(f).__name__ in _OF_ONE or (isinstance(f, exp.Anonymous) and f.name.lower() in _OF_ONE_BY_NAME) for f in tree.find_all(exp.Func))


def _few_by_metric(conn, answer: dict, metrics: dict, spec) -> Iterator[tuple[set[tuple], dict[tuple, int], list[str]]]:
    """``(the groups to leave out, persons by group, the groups' columns)`` for each table a number of ``spec`` is read from."""
    limit = answer[RULE]["limit"]
    seen: set[str] = set()
    for metric in spec.metrics:
        of_one = _is_of_one(str(metrics[metric].measure))
        if not of_one and _about_the_work(answer[RULE], metrics[metric], spec):
            continue
        if (model := str(metrics[metric].model).lower()) in seen and not of_one:
            continue
        seen.add(model)
        if found := _people(conn, answer, metrics, spec, answer[RULE], metric):
            people, keys = found
            by_time = 1 if spec.grain else 0
            small = {k for k, n in people.items() if n} if of_one else too_small(people, limit, by_time)
            told = _told_by_the_filter(conn, answer, metrics, spec, metric) | _told_by_stars(conn, answer, metrics, spec, metric)
            if None in told:
                small = {k for k, n in people.items() if n}
            else:
                small |= {k for k in people if k[:by_time] in told}
            yield small, people, keys


def _about_the_work(rule: dict, metric: Any, spec) -> bool:
    """Whether a number says something of a job, an order or a customer, and nothing of those who did the work."""
    work = rule.get("work")
    return bool(work) and work.is_about_it(metric, [*spec.dimensions, *(f.dimension for f in spec.filters)])


def _all_about_the_work(answer: dict, rule: dict) -> bool:
    if not rule.get("work"):
        return False
    spec, metrics = QuerySpec.from_dict(answer["spec"]), load_metrics(Path(rule["project_dir"]))[0]
    return all(m in metrics and _about_the_work(rule, metrics[m], spec) for m in spec.metrics)


def _told_by_the_filter(conn, answer: dict, metrics: dict, spec, metric: str) -> set:
    """The lengths of time where the filter keeps some of the small groups and leaves out others, each as the first keys of a group.

    47 days in all and 23 without the apprentices is 24 days for the apprentice. With all the small groups in, or none of
    them, the difference is always of enough people. ``{()}`` is the whole number, and ``{None}`` when it cannot be told.
    """
    if not spec.filters:
        return set()
    wide = copy.copy(spec)
    wide.dimensions, wide.filters = list(dict.fromkeys(f.dimension for f in spec.filters)), []
    kept = copy.copy(wide)
    kept.filters = list(spec.filters)
    # Its own rows are found by what the answer is split by, and these are split by something else.
    everybody = _people(conn, answer, metrics, wide, {**answer[RULE], "hidden": {}}, metric)
    if not everybody:
        return set()
    chosen = _people(conn, answer, metrics, kept, {**answer[RULE], "hidden": {}}, metric)
    people, inside = everybody[0], set((chosen or ({}, []))[0])
    by_time = 1 if spec.grain else 0
    small = too_small(people, answer[RULE]["limit"], by_time)
    out: set = set()
    for start in {k[:by_time] for k in small}:
        of_it = {k for k in small if k[:by_time] == start}
        if of_it & inside and of_it - inside:
            out.add(start)
    return out


def _told_by_stars(conn, answer: dict, metrics: dict, spec, metric: str) -> set:
    """``{None}`` when lines that are told apart by a column of stars are about too few people each."""
    hidden = answer[RULE]["hidden"].get(str(metrics[metric].model).lower(), [])
    if not any(d.lower() in hidden for d in spec.dimensions):
        return set()
    found = _people(conn, answer, metrics, spec, {**answer[RULE], "hidden": {}}, metric)
    return {None} if found and any(0 < n < answer[RULE]["limit"] for n in found[0].values()) else set()


def hide(conn, answer: dict, metrics: dict, spec, got: dict, locale: str = "en") -> dict:
    """``got``, the rows ``spec`` gave, without the numbers of groups that are too small, and with none for a plan nobody made.

    ``few`` has the rows' places, and ``few_text`` what stands there instead.
    """
    got = missing_budget.blank(answer, metrics, got)
    rule = answer.get(RULE)
    if not rule or not got["rows"]:
        return got
    names = [c.lower() for c in got["columns"]]
    numbers = [i for i, c in enumerate(names) if c in {m.lower() for m in spec.metrics}]
    few: set[int] = set()
    try:
        for small, people, keys in _few_by_metric(conn, answer, metrics, spec):
            at = [names.index(k.lower()) for k in keys]
            few |= {n for n, row in enumerate(got["rows"]) if (key := tuple(str(row[i]) for i in at)) in small or key not in people}
    except Exception as e:  # noqa: BLE001 - who is behind a number that cannot be told may be one person
        logger.warning("People could not be counted behind %s: %s", answer.get("slug"), error_place(e))
        few = set(range(len(got["rows"])))
    if not few:
        return got
    rows = [[None if n in few and i in numbers else v for i, v in enumerate(row)] for n, row in enumerate(got["rows"])]
    from havn.engine.wizard.copy import t

    return {**got, "rows": rows, "few": sorted(few), "few_text": t("few.cell", locale)}


def keeps_back(conn, project_dir: Path | None, answer: dict, user: dict, metrics: dict | None = None) -> bool:
    """Whether a group of ``answer`` is too small for ``user``, or it cannot be told: no text about it may then have a number."""
    from havn.engine.wizard.saved.answers import answer_spec

    guarded = guard(conn, project_dir, answer, user)
    if RULE not in guarded:
        return False
    try:
        spec, metrics = answer_spec(guarded), metrics or load_metrics(Path(project_dir))[0]
        return any(small for small, _, _ in _few_by_metric(conn, guarded, metrics, spec))
    except Exception as e:  # noqa: BLE001
        logger.warning("People could not be counted behind %s: %s", answer.get("slug"), error_place(e))
        return True


def note(answer: dict, locale: str) -> str:
    """The sentence beside a chart that some of the groups are left out of."""
    from havn.engine.wizard.copy import t

    return t("few.note", locale, limit=answer[RULE]["limit"])


def few_behind(conn, answer: dict, params: dict) -> int | None:
    """The smallest group allowed, when a row behind one number is about fewer people than that, or it cannot be told. Else None.

    How many the number itself is about makes no difference: the rows of a total for forty are forty persons, one by one.
    """
    rule, drill = answer.get(RULE), answer.get("drill") or {}
    if not rule or not drill.get("sql") or _all_about_the_work(answer, rule):
        return None
    known = rule["known"]
    try:
        rows, anybody = persons.followed(str(drill["sql"]), known)
        if not anybody:
            return None
        rows.set("order", None)
        source = f"FROM ({rows.sql(dialect='duckdb')}) AS r"
        together = _counted(conn, rule, f"SELECT {persons.count(known, 'r', over=True)} {source}", params)[0][0]
        fewest = _counted(conn, rule, f"SELECT min(nullif({persons.count(known, 'r')}, 0)) {source}", params)[0][0]
    except Exception as e:  # noqa: BLE001
        logger.warning("People could not be counted behind %s: %s", answer.get("slug"), error_place(e))
        return rule["limit"]
    return rule["limit"] if 0 < together < rule["limit"] or (fewest is not None and fewest < rule["limit"]) else None
