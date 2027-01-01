"""Rows that wait for somebody to say something about them, for both views (:mod:`havn.engine.judgements`)."""

from __future__ import annotations

from typing import Any

import duckdb
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from havn.clock import stamp
from havn.engine import judgements
from havn.engine.dashboards.windows import workspace_today
from havn.engine.governance.viewer import on_page
from havn.engine.governed_query import GovernedQueryError, QueryIdentity, run_governed_query
from havn.engine.ingest_sources import project_sources
from havn.engine.judgements import Rule, RulesError
from havn.engine.people import has_permission
from havn.engine.transform.presence import tables_in
from havn.engine.transform.quality import run_assertions, save_assertions
from havn.engine.utils import quote_relation
from havn.engine.wizard import row_advice, warehouse
from havn.engine.wizard.config import load_wizard_config, model_name
from havn.engine.wizard.flows.new_source import source_label
from havn.engine.wizard.numbers import money
from havn.engine.wizard.saved import answers
from havn.server.deps import (
    DbConn,
    DbConnReadOnly,
    audit,
    discover_models_cached,
    get_auth_enabled,
    get_config,
    get_project_dir,
    require_permission,
)
from havn.server.routes.simple.base import locale_of
from havn.server.wizard_runtime import ServerRuntime

router = APIRouter()

#: The rows of one list. More than this and it is the list that is wrong.
MOST_ROWS = 2_000


class Judged(BaseModel):
    flags: list[str] = Field(min_length=1, max_length=500)
    #: ``advised`` is fine too, each row for the reason the language model gave.
    answer: str = Field(pattern="^(fine|wrong|open|advised)$")
    reason: str = Field(default="", max_length=1_000)


class AfterLoads(BaseModel):
    on: bool


class RuleLike(BaseModel):
    #: The row it is made from, and the columns in which others are like it.
    flag: str = Field(max_length=1_000)
    same: list[str] = Field(default_factory=list, max_length=20)
    month_of: str | None = Field(default=None, max_length=200)
    reason: str = Field(min_length=1, max_length=1_000)


def _lists(conn) -> list[Any]:
    """The models whose rows wait for a judgement, and are built."""
    there = tables_in(conn)
    return [m for m in discover_models_cached(get_project_dir() / "transform")
            if judgements.check_of(m) and m.full_name.lower() in there]


def _model_or_404(conn, name: str) -> Any:
    found = next((m for m in _lists(conn) if m.full_name == name), None)
    if found is None:
        raise HTTPException(404, f"{name} has no rows to judge")
    return found


def _reading(conn, user: dict, model: Any) -> dict:
    """``user`` as the one who reads the rows of ``model``, in either view.

    What is hidden from the language model only is not hidden from people, and the simple view's pages show it. So
    somebody the engineer view keeps a column from reads the rows as they do there. A coding agent does not.
    """
    if user.get("agent") or not answers.is_limited(conn, get_project_dir(), [model.full_name], user):
        return user
    return on_page(user)


def _standing(conn, model: Any, columns: list[str]) -> dict[str, dict]:
    try:
        return judgements.standing(conn, model, columns, limit=MOST_ROWS)
    except RulesError as e:
        raise HTTPException(409, str(e)) from None
    except duckdb.Error as e:
        said = str(e).splitlines()[0]
        raise HTTPException(409, f"The rules in {judgements.RULES_FILE} do not fit {model.full_name}: {said}") from None


def _shown_rule(rule: Rule | None, masked: set[str]) -> dict | None:
    """What a rule says of a row. Its condition can say what a masked column holds."""
    if rule is None:
        return None
    return {"reason": rule.reason, "by": rule.by, "since": rule.since, "when": None if masked else rule.when}


def _rows(conn, user: dict, model: Any) -> dict:
    """The rows as ``user`` may see them, each with what is said about it."""
    columns = judgements.columns_of(judgements.check_of(model)) or []
    try:
        got = run_governed_query(conn, f"SELECT * FROM {quote_relation(model.full_name)}",
                                 QueryIdentity.from_user(user, source="judgements"), row_cap=MOST_ROWS)
    except GovernedQueryError as e:
        raise HTTPException(e.status_code, str(e)) from None
    masked = {c.lower() for c in got.get("masked") or {}}
    if columns[0].lower() in masked:
        raise HTTPException(403, "You do not have access to the column that names the rows")
    about = _standing(conn, model, columns)
    key = next(i for i, c in enumerate(got["columns"]) if c.lower() == columns[0].lower())
    # What it was judged on says what a masked column held.
    kept_back = bool(masked & {c.lower() for c in columns[1:]})
    rows = []
    for cells in got["rows"]:
        at = about.get(str(cells[key]))
        if at is None:
            continue
        said = at["judgement"]
        rows.append({
            "flag": str(cells[key]), "cells": cells, "open": at["open"],
            # It was to be put right, and nothing has happened to it.
            "still": bool(at["open"] and said and said["answer"] == "wrong" and said["held"] == at["held"]),
            "judgement": said and {k: said[k] for k in ("answer", "reason", "by", "at")},
            "was": None if not said or kept_back or said["held"] == at["held"] else _values(said["held"]),
            "rule": _shown_rule(at["rule"], masked),
        })
    units = money.of_rows(got["columns"], got["column_types"], get_project_dir())
    shown = [{"name": c, "type": kind, "unit": units.get(c.lower())}
             for c, kind in zip(got["columns"], got["column_types"])]
    return {"columns": shown, "key": columns[0], "judged_on": columns[1:], "rows": rows,
            "truncated": bool(got.get("truncated")), "masked": bool(masked)}


def _cases(body: dict, rows: list[dict]) -> int:
    """How many things there are to look at in ``rows``: those that belong together are one."""
    at = next((i for i, c in enumerate(body["columns"]) if c["name"].lower() == judgements.CASE), None)
    return len({r["flag"] if at is None or r["cells"][at] is None else ("case", r["cells"][at]) for r in rows})


def _put_right(conn, user: dict, model: Any, body: dict) -> list[dict]:
    """The rows that were to be put right and are gone.

    They were kept as they are, so only one who sees all of them does.
    """
    if not _can_judge(user) or body["masked"] or answers.is_limited(conn, get_project_dir(), [model.full_name], user):
        return []
    names = [c["name"] for c in body["columns"]]
    return [{"flag": r["flag"], "cells": [r["row"].get(n) for n in names], "judgement": r["judgement"]}
            for r in judgements.put_right(conn, model)]


def _loaded_from(user: dict, model: Any, locale: str) -> dict | None:
    """The one source the list is made from.

    For somebody who can load it again to see whether the rows were put right.
    """
    may_load = has_permission(user.get("role", "viewer"), "execute") and _can_judge(user)
    if not may_load or not load_wizard_config(get_config()).enabled:
        return None
    above, seen = {m.full_name.lower(): m for m in discover_models_cached(get_project_dir() / "transform")}, set()
    left = [model.full_name.lower()]
    while left:
        name = left.pop()
        if name not in seen:
            seen.add(name)
            left += [d.lower() for d in (above[name].depends_on if name in above else [])]
    found = {n: e for n, e in project_sources(get_project_dir()).items()
             if any(f"landing.{t}".lower() in seen for t in e.get("tables") or [])}
    if len(found) != 1:
        return None
    [(name, entry)] = found.items()
    return {"name": name, "label": source_label(name, entry, locale)}


def _can_judge(user: dict) -> bool:
    return has_permission(user.get("role", "viewer"), "write") and not user.get("viewed_by")


def _given(conn, model: Any, body: dict) -> dict[str, dict]:
    """What the language model says of the rows in ``body`` that wait."""
    return row_advice.given(conn, model.full_name, _standing(conn, model, [body["key"], *body["judged_on"]]))


def _advised(conn, user: dict, model: Any, body: dict) -> dict:
    """``body`` with what the language model says of each row that waits, for one who can judge them.

    A text rests on rows the reader has to see all of. One who does not gets the row without it.
    """
    given = _given(conn, model, body) if _can_judge(user) and not body["masked"] else {}
    if given and row_advice.kept_from(conn, model, given, user, get_project_dir()):
        given = {}
    read: dict[str, dict | None] = {}

    def look(sql: str) -> dict | None:
        if sql not in read:
            try:
                got = run_governed_query(conn, sql, QueryIdentity.from_user(user, source="judgements"), row_cap=200)
            except GovernedQueryError:
                got = {"masked": True}
            read[sql] = None if got.get("masked") else got
        return read[sql]

    rows = []
    for row in body["rows"]:
        at = given.get(row["flag"])
        text = at and row_advice.for_reader(at, row["cells"], look)
        rows.append({**row, "advice": {"answer": at["answer"], "by": at["by"], "text": text,
                                       "reason": row_advice.as_reason(at)} if text else None})
    return {**body, "rows": rows}


def _asks(user: dict, body: dict) -> dict | None:
    """Who can be asked to look into the rows that wait, how many of them are new to it, and if it does so by itself."""
    new = sum(r["open"] and not r.get("advice") for r in body["rows"])
    if not _can_judge(user) or not load_wizard_config(get_config()).enabled:
        return None
    if not row_advice.available(get_config(), ServerRuntime().provider):
        return None
    return {"who": model_name(get_config()), "rows": min(new, row_advice.MOST),
            "after_loads": body["model"] in row_advice.asked_for(get_project_dir())}


def check_can_look(name: str, user: dict) -> None:
    """404 unless ``name`` is a list ``user`` can read. Whether they may judge is checked with the flow's permission."""
    with ServerRuntime().read_cursor() as conn:
        if conn is None:
            raise HTTPException(404, f"{name} has no rows to judge")
        model = _model_or_404(conn, name)
        _rows(conn, _reading(conn, user, model), model)


def waiting(conn, user: dict) -> list[dict]:
    """The lists with something in them for ``user`` to look at, for the front page.

    A row that looks fine to the language model does not disturb anybody there. It waits in the list.
    """
    if not _can_judge(user):
        return []
    out = []
    for model in _lists(conn):
        try:
            body = _rows(conn, user, model)
            given = _given(conn, model, body)
        except HTTPException:
            continue
        fine = {flag for flag, at in given.items() if at["answer"] == "fine"}
        if left := _cases(body, [r for r in body["rows"] if r["open"] and r["flag"] not in fine]):
            out.append({"model": model.full_name, "about": model.description, "open": left})
    return out


def _values(held: str) -> str:
    return held.removeprefix("[").removesuffix("]")


def _asked(conn, request: Request, name: str, permission: str) -> tuple[dict, Any]:
    """Who asks, and for which list."""
    user, model = require_permission(request, permission), _model_or_404(conn, name)
    return _reading(conn, user, model), model


@router.get("/api/judgements")
def lists(request: Request, conn: DbConnReadOnly) -> list[dict]:
    """The lists of rows to judge, and how many wait in each. One that ``user`` may not read is left out."""
    return _counted(conn, require_permission(request, "read"))


def _counted(conn, user: dict) -> list[dict]:
    out = []
    for model in _lists(conn):
        named = {"model": model.full_name, "about": model.description}
        try:
            rows = _rows(conn, _reading(conn, user, model), model)["rows"]
        except HTTPException as e:
            if e.status_code == 409:
                out.append({**named, "open": None, "rows": None, "problem": e.detail})
            continue
        out.append({**named, "open": sum(r["open"] for r in rows), "rows": len(rows)})
    return out


@router.get("/api/judgements/{name}")
def one_list(request: Request, name: str, conn: DbConnReadOnly) -> dict:
    user, model = _asked(conn, request, name, "read")
    body = {"model": model.full_name, "about": model.description, "can_judge": _can_judge(user),
            **_advised(conn, user, model, _rows(conn, user, model))}
    return {**body, "asks": _asks(user, body), "put_right": _put_right(conn, user, model, body),
            "source": _loaded_from(user, model, locale_of(request)),
            "looked_at": stamp(warehouse.last_built(conn, model.full_name))}


def _who(user: dict) -> str | None:
    """Who says it. On a computer where nobody signs in there is one person, and no name."""
    return user.get("username") if get_auth_enabled() else None


def _check_again(conn, model: Any) -> None:
    """Home and the checks say what holds now, and not what held at the last build."""
    save_assertions(conn, model, [r for r in run_assertions(conn, model) if judgements.columns_of(r.expression)])


def _seen(conn, user: dict, model: Any, flags: list[str]) -> None:
    """Only a row that ``user`` can see can be judged by them."""
    seen = {r["flag"] for r in _rows(conn, user, model)["rows"]}
    if any(f not in seen for f in flags):
        raise HTTPException(404, "The row is no longer in the list")


def _as_advised(conn, user: dict, model: Any, flags: list[str]) -> list[str]:
    """Judge the rows the language model calls fine, each for its reason. It was a person who said so."""
    rows = {r["flag"]: r for r in _advised(conn, user, model, _rows(conn, user, model))["rows"]}
    if any((rows[f]["advice"] or {}).get("answer") != "fine" for f in flags):
        raise HTTPException(409, "The row has changed since the page was opened")
    done: list[str] = []
    for flag in flags:
        done += judgements.judge(conn, model, [flag], "fine", reason=rows[flag]["advice"]["reason"], by=_who(user))
    return done


@router.post("/api/judgements/{name}")
def judge(request: Request, name: str, req: Judged, conn: DbConn) -> dict:
    """Say of some rows that they are fine, that they are wrong, or that nobody has judged them after all."""
    user, model = _asked(conn, request, name, "write")
    _seen(conn, user, model, req.flags)
    if req.answer == "advised":
        done = _as_advised(conn, user, model, req.flags)
    else:
        done = judgements.judge(conn, model, req.flags, req.answer, reason=req.reason.strip(), by=_who(user))
    _check_again(conn, model)
    audit(conn, request, user, "rows_judged", model.full_name, f"{req.answer}: {', '.join(done)[:500]}")
    return one_list(request, name, conn)


@router.put("/api/judgements/{name}/after-loads")
def after_loads(request: Request, name: str, req: AfterLoads, conn: DbConn) -> dict:
    """Have the language model look into what is new after every scheduled load, as ``user``, or stop that."""
    user, model = _asked(conn, request, name, "write")
    _rows(conn, user, model)
    row_advice.ask_for(get_project_dir(), model.full_name, str(user.get("username") or "local") if req.on else None)
    audit(conn, request, user, "rows_looked_into_after_loads", model.full_name, "on" if req.on else "off")
    return one_list(request, name, conn)


@router.post("/api/judgements/{name}/rules")
def add_rule(request: Request, name: str, req: RuleLike, conn: DbConn) -> dict:
    """Say the same of every row like this one, also those that come later."""
    user, model = _asked(conn, request, name, "write")
    _seen(conn, user, model, [req.flag])
    try:
        when = judgements.rule_like(conn, model, req.flag, req.same, req.month_of)
        if when is None:
            raise HTTPException(404, "The row is no longer in the list")
        since = workspace_today(get_config()).isoformat()
        judgements.add_rule(get_project_dir(), Rule(model.full_name, when, req.reason.strip(), _who(user), since))
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    _check_again(conn, model)
    audit(conn, request, user, "rule_added", model.full_name, when)
    return one_list(request, name, conn)


@router.delete("/api/judgements/{name}/rules")
def remove_rule(request: Request, name: str, when: str, conn: DbConn) -> dict:
    user, model = _asked(conn, request, name, "write")
    try:
        gone = judgements.remove_rule(get_project_dir(), model.full_name, when)
    except RulesError as e:
        raise HTTPException(409, str(e)) from None
    if not gone:
        raise HTTPException(404, "The rule is no longer there")
    _check_again(conn, model)
    audit(conn, request, user, "rule_removed", model.full_name, when)
    return one_list(request, name, conn)
