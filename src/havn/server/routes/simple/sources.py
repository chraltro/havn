"""The tables of the connected sources: their names, how often they are loaded, and who sees which columns."""

from __future__ import annotations

from functools import partial
from typing import Any, Literal

import duckdb
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from havn.engine import clash
from havn.engine.ai.gate import set_visibility
from havn.engine.audit import log_audit
from havn.engine.wizard import library, warehouse
from havn.engine.wizard.access import is_own_file, may_connect
from havn.engine.wizard.flows import spreadsheet
from havn.engine.wizard.flows.new_source import (
    apply_pack_visibility,
    column_review_tables,
    label_of_table,
    source_label,
)
from havn.engine.wizard.saved import answers
from havn.engine.wizard.sources import loading_times, own_totals
from havn.engine.wizard.sources.what_came_in import table_contents
from havn.engine.wizard.steps import FieldErrors, validate_answer
from havn.server.deps import DbConn, DbConnReadOnly, counts_withheld_from, get_config, get_project_dir
from havn.server.deps import require_simple_permission as _require_permission
from havn.server.routes.simple.base import as_json, has_all, locale_of, name_of_person, require_enabled

router = APIRouter()


def _source_tables(conn, name: str) -> tuple[dict, list[dict]]:
    from havn.engine.ingest_sources import project_sources

    entry = project_sources(get_project_dir()).get(name)
    if entry is None:
        return {}, _loose_table(conn, name)
    loaded = [{"schema": "landing", "name": t, "row_count": warehouse.row_count(conn, "landing", t)}
              for t in entry.get("tables") or [] if warehouse.table_exists(conn, "landing", t)]
    return entry, loaded


def _loose_table(conn, name: str) -> list[dict]:
    """A landing or bronze table named ``schema.table`` that no source of the wizard's made."""

    from havn.engine.wizard.sources.tables import source_tables

    found = next((t for t in source_tables(conn, get_project_dir())
                  if not t["source"] and f"{t['schema']}.{t['name']}".lower() == name.lower()), None)
    if found is None:
        raise HTTPException(404, "Source not found")
    try:
        rows = warehouse.row_count(conn, found["schema"], found["name"])
    except duckdb.Error:  # a view of something that is gone
        raise HTTPException(409, "The table cannot be read") from None
    return [{"schema": found["schema"], "name": found["name"], "row_count": rows}]


def _visibility_props(conn, name: str, locale: str) -> tuple[dict, dict]:
    from havn.engine.ai.gate import hidden_columns
    from havn.engine.wizard.copy import t

    entry, loaded = _source_tables(conn, name)
    tables = column_review_tables(conn, loaded, locale, entry)
    for table in tables:
        hidden = hidden_columns(conn, table["schema"], table["name"], get_project_dir())
        for col in table["columns"]:
            why = hidden.get(col["name"].lower())
            if why != "undecided":
                col.pop("undecided", None)  # as the list of sources counts
            if why in ("masked", "behind"):
                # Not decided here: by a policy of an engineer's, or by the column it is made of.
                col.update(visible=False, fixed=True, reason=t(f"reason.{why}", locale), reason_code=why)
            elif why is None:
                col["visible"] = True
    props = {"tables": tables,
             "labels": {"visible": t("visibility.visible", locale), "hidden": t("visibility.hidden", locale)}}
    return entry, props


@router.get("/api/simple/tables")
def list_tables(request: Request, conn: DbConnReadOnly) -> dict:
    """Every table a question can read: its source, and how many columns have no choice yet."""
    require_enabled()
    user = _require_permission(request, "read")
    from havn.engine.ingest_sources import project_sources
    from havn.engine.wizard.sources.tables import plain_name, source_tables

    known, locale = project_sources(get_project_dir()), locale_of(request)
    return {"tables": [{**t, "label": source_label(t["source"], known[t["source"]], locale) if t["source"] in known else plain_name(f"{t['schema']}.{t['name']}")}
                       for t in source_tables(conn, get_project_dir())], "can_decide": has_all(user, "manage_users")}


class SourceNameRequest(BaseModel):
    #: Empty: the name it came with.
    label: str = Field("", max_length=200)
    was: dict[str, Any] | None = None


@router.put("/api/simple/sources/{name}/name")
def rename_source(name: str, body: SourceNameRequest, request: Request, conn: DbConn) -> dict:
    """What the source is called on every page."""
    require_enabled()
    user = _require_permission(request, "manage_users")
    from havn.engine.wizard.flows.new_source import connections, rename_connection, source_label

    project_dir, locale = get_project_dir(), locale_of(request)
    if name not in connections(project_dir):
        raise HTTPException(404, "Source not found")
    with clash.saving(f"source/{name}", name_of_person(user), body.was, lambda: {"label": source_label(name, connections(project_dir)[name], locale)},
                      {"label": body.label}):
        problem = rename_connection(project_dir, name, body.label, locale)
    if problem:
        raise HTTPException(409, problem)
    label = source_label(name, connections(project_dir)[name], locale)
    log_audit(conn, user=str(user.get("username") or "local"), action="source_renamed", resource=f"source:{name}", detail=label,
              ip_address=request.client.host if request.client else None)
    return {"label": label}


class OftenRequest(BaseModel):
    selected: Literal["daily", "weekly", "hourly", "manual"]


@router.put("/api/simple/sources/{name}/often")
def set_source_often(name: str, request: Request, req: OftenRequest) -> dict:
    """How often the source is loaded by itself. The sources that are loaded together with it follow."""
    require_enabled()
    user = _require_permission(request, "execute")
    from havn.engine.ingest_sources import project_sources

    entry = project_sources(get_project_dir()).get(name)
    if entry is None:
        raise HTTPException(404, "Source not found")
    if not may_connect(user) and not is_own_file(entry, user):
        raise HTTPException(403, "Only an administrator can change this source")
    try:
        loading_times.change(get_project_dir(), get_config(), name, req.selected)
    except ValueError:
        raise HTTPException(409, "Another job loads this source. Change the time there") from None
    return loading_times.of_sources(get_project_dir())[name]


@router.get("/api/simple/sources/{name}/contents")
def get_source_contents(name: str, request: Request, conn: DbConnReadOnly) -> dict:
    """What came in from a source, table by table, to tick off against the system or the file it came from."""
    require_enabled()
    user = _require_permission(request, "read")

    entry, loaded = _source_tables(conn, name)
    if not entry:
        raise HTTPException(404, "Source not found")
    locale, withheld = locale_of(request), counts_withheld_from(user, conn)
    src = library.source(str(entry.get("connector") or ""))
    parts = {p["table"]: p for p in spreadsheet.parts_of(entry)}
    out = []
    for t in loaded:
        part = parts.get(t["name"]) or {}
        label = part.get("label") or (entry.get("label") if src and src.one_table else None) or label_of_table(src, t["name"], locale)
        if withheld(f"{t['schema']}.{t['name']}"):
            out.append({"schema": t["schema"], "name": t["name"], "label": label, "withheld": True})
            continue
        got = table_contents(conn, t["schema"], t["name"], partial(answers.read_rows, conn, user=user), file=entry.get("connector") == spreadsheet.CONNECTOR)
        for s in got.get("sums") or []:
            s["label"] = (part.get("columns") or {}).get(s["column"]) or s["column"]
            s["sum"] = as_json(s["sum"])
        out.append(
            {k: as_json(v) if k != "sums" else v for k, v in got.items()}
            | {"label": label}
            | _apart(conn, t, user, locale)
        )
    return {"tables": out}


def _apart(conn, table: dict, user: dict, locale: str) -> dict:
    """Where the table differs from what the source itself says, for somebody who may see it."""
    found = own_totals.differences(conn, get_project_dir(), f"{table['schema']}.{table['name']}", user, locale)
    if not found:
        return {}
    return {"apart": {**found, "rows": [{k: as_json(v) for k, v in row.items()} for row in found["rows"]]}}


@router.get("/api/simple/sources/{name}/visibility")
def get_visibility(name: str, request: Request, conn: DbConnReadOnly) -> dict:
    """The columns of a source's tables. ``name`` is the source's, or ``schema.table`` for a table without one."""
    require_enabled()
    _require_permission(request, "manage_users")
    _, props = _visibility_props(conn, name, locale_of(request))
    return props


class VisibilityRequest(BaseModel):
    decisions: dict[str, dict[str, Any]]
    #: By table, the hidden columns that people may still see on the simple view's pages.
    people: dict[str, list[str]] | None = None


@router.put("/api/simple/sources/{name}/visibility")
def put_visibility(name: str, body: VisibilityRequest, request: Request, conn: DbConn) -> dict:
    """Save decisions with the wizard step's validation; the pack's bronze views follow."""
    require_enabled()
    user = _require_permission(request, "manage_users")

    locale = locale_of(request)
    entry, props = _visibility_props(conn, name, locale)
    step = {"component": "column_review", "props": props, "actions": [{"id": "save", "kind": "primary"}]}
    try:
        values = validate_answer(step, "save", {"decisions": body.decisions, "people": body.people}, None, locale)
    except FieldErrors as e:
        return JSONResponse(status_code=400, content={"field_errors": e.errors})
    username = str(user.get("username") or "local")
    reasons = {f"{t['schema']}.{t['name']}": {c["name"]: c.get("reason_code") for c in t["columns"]}
               for t in props["tables"]}
    fixed = {f"{t['schema']}.{t['name']}": {c["name"] for c in t["columns"] if c.get("fixed")} for t in props["tables"]}
    for key, decisions in values["decisions"].items():
        schema, table = key.split(".", 1)
        decisions = {c: v for c, v in decisions.items() if c not in fixed[key]}
        set_visibility(conn, schema, table, decisions, username, reasons=reasons.get(key),
                       people=(values.get("people") or {}).get(key), project_dir=get_project_dir())
    src = library.source(entry.get("connector") or "")
    if src and src.pack_visibility:
        apply_pack_visibility(conn, src, username)
    if entry.get("views"):
        spreadsheet.apply_view_visibility(conn, entry, username)
    _, saved = _visibility_props(conn, name, locale)
    return saved
