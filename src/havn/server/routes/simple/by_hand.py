"""A number put together by hand."""

from __future__ import annotations

from functools import partial

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from havn.engine.dashboards import numbered
from havn.engine.governance.catalog import pinned
from havn.engine.governance.viewer import on_page
from havn.engine.wizard.flows.question.files import without_drafts
from havn.engine.wizard.flows.question.result import summed_columns
from havn.engine.wizard.numbers import small_groups
from havn.engine.wizard.plans import by_fields, by_hand
from havn.engine.wizard.saved import answers
from havn.server.deps import DbConnReadOnly, get_project_dir
from havn.server.deps import require_simple_permission as _require_permission
from havn.server.routes.simple.base import (
    MAX_TITLE,
    build_view,
    headline_of,
    loaded_tables_behind,
    locale_of,
    metrics_here,
    read_for,
    require_enabled,
    table_of,
)
from havn.server.wizard_runtime import ServerRuntime

router = APIRouter()


class ByHand(BaseModel):
    metric: str = Field(max_length=200)
    #: One of the number's dimensions, or nothing for the number as one.
    split: str | None = Field(default=None, max_length=200)
    #: The length of time it is shown per, or nothing for all of it added up.
    step: str | None = Field(default=None, max_length=10)
    #: The names of the split to keep; empty keeps them all.
    only: list[str | bool | int | float | None] = Field(default_factory=list, max_length=200)
    title: str = Field(default="", max_length=MAX_TITLE)
    #: The date to go by, for a number from a table of a source that has several.
    day: str | None = Field(default=None, max_length=200)


def _by_hand(conn, body: ByHand, user: dict, locale: str) -> tuple[dict, dict, tuple | None]:
    """``(answer, metrics, table and metric)``, the last for a number straight from a table of a source."""
    if not body.metric.startswith(by_fields.PREFIX):
        return _drafted(conn, body, user, locale, metrics := metrics_here()), metrics, None
    try:
        table, metric, words = by_fields.chosen(conn, get_project_dir(), user, body.metric, body.day, locale)
    except ValueError as e:
        raise HTTPException(400, str(e))
    metrics = {**metrics_here(), metric.name: metric}
    a = _drafted(conn, body.model_copy(update={"metric": metric.name}), user, locale, metrics)
    behind = [table.full, *dict.fromkeys(other.full for _, other in table.borrowed.values())]
    return {**a, "labels": {locale: words}, "models": behind, "sources": []}, metrics, (table, metric)


def _drafted(conn, body: ByHand, user: dict, locale: str, metrics: dict) -> dict:
    try:
        return by_hand.draft(conn, get_project_dir(), metrics, user, metric=body.metric, split=body.split or None,
                             step=body.step or None, only=body.only, title=" ".join(body.title.split()), locale=locale)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/api/simple/numbers")
def list_numbers(request: Request, conn: DbConnReadOnly) -> dict:
    """The numbers a figure can be put together from by hand, with what each can be split by and shown per."""
    require_enabled()
    user = _require_permission(request, "write")

    project_dir = get_project_dir()
    kept = without_drafts(project_dir, metrics_here())
    return {"numbers": by_hand.numbers(conn, project_dir, kept, user, locale_of(request))}


@router.get("/api/simple/numbers/fields")
def list_fields(request: Request, conn: DbConnReadOnly) -> dict:
    """The amounts and columns of the connected sources, as more numbers to choose between."""
    require_enabled()
    user = _require_permission(request, "write")

    with pinned():
        return {"numbers": by_fields.numbers(conn, get_project_dir(), on_page(user), locale_of(request))}


@router.post("/api/simple/numbers/preview")
def preview_number(body: ByHand, request: Request, conn: DbConnReadOnly) -> dict:
    """What the choices give, read as the one who chose: nothing is saved."""
    require_enabled()
    user = _require_permission(request, "write")

    locale = locale_of(request)
    with pinned():
        drafted, metrics, _ = _by_hand(conn, body, user, locale)
        a = {"slug": "", **drafted}
        a = small_groups.guard(conn, get_project_dir(), a, user)
        got = answers.read_answer(conn, a, metrics, user, locale, partial(read_for, locale=locale))
        whole = {**a, "spec": {k: v for k, v in a["spec"].items() if k != "filters"}}
        names = by_hand.names(conn, whole, metrics, user)
        said = numbered.names(names, locale=locale, column=body.split)
        table = table_of(got, a, locale, summed_columns(a, metrics))
        return {"headline": headline_of(conn, a, metrics, user, got, locale), "table": table,
                "names": names, "names_as": [said.get(n, n) for n in names]}


@router.post("/api/simple/numbers")
def save_number(body: ByHand, request: Request) -> dict:
    """Keep the figure as an answer like any other: it can go on a dashboard, in a report and be changed by an engineer."""
    require_enabled()
    user = _require_permission(request, "write")
    return {"slug": save_by_hand(body, user, locale_of(request))}


def save_by_hand(body: ByHand, user: dict, locale: str, title: dict | None = None, word: dict | None = None) -> str:
    """Write the figure as an answer and build what it reads. ``title`` and ``word`` for the number in both languages, when havn chose them."""
    # A build ends with a checkpoint, which waits for every open read: this one is closed first.
    with ServerRuntime().read_cursor() as conn:
        if conn is None:
            raise HTTPException(404, "Warehouse not found. Run a pipeline first.")
        a, _, fields = _by_hand(conn, body, user, locale)
    if title:
        a.update(title=title, followed=True)
    if not a["title"]:
        raise HTTPException(400, "The figure needs a name")
    if fields:
        try:
            metric = by_fields.keep(get_project_dir(), *fields, partial(build_view, locale=locale))
        except ValueError as e:
            raise HTTPException(409, str(e))
        a["spec"], a["models"] = {**a["spec"], "metrics": [metric.name]}, [metric.model]
        a["sources"] = sorted(loaded_tables_behind(metric.model))
        a |= by_fields.behind(fields[0], body.metric.partition(":")[2].partition(":")[2], metric, a, locale)
        if word:
            a["labels"] = {k: {**a["labels"].get(k, {}), metric.name: v} for k, v in word.items()}
    return by_hand.save(get_project_dir(), a, user["username"])
