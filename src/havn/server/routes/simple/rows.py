"""The rows behind a number, and how it was made."""

from __future__ import annotations

import logging
from datetime import date
from functools import partial
from typing import Any

from fastapi import APIRouter, HTTPException, Request

from havn.engine import account_names
from havn.engine.account_names import in_text
from havn.engine.ai.catalog import lineage_for
from havn.engine.ai.spec import spec_of
from havn.engine.transform.discovery import discover_all_models
from havn.engine.utils import or_without
from havn.engine.wizard import warehouse
from havn.engine.wizard.copy import pick, t
from havn.engine.wizard.flows.new_source import source_label
from havn.engine.wizard.flows.question.result import table_payload
from havn.engine.wizard.numbers import (
    money,
    repeated_lines,
    row_details,
    rows_behind,
    small_groups,
    vouchers,
    yesterday,
)
from havn.engine.wizard.plans import same_name
from havn.engine.wizard.plans.plan import column_labels, real_steps
from havn.engine.wizard.saved import answers
from havn.engine.wizard.sources import tables
from havn.server.deps import DbConnReadOnly, counts_withheld_from, get_config, get_project_dir
from havn.server.deps import require_simple_permission as _require_permission
from havn.server.routes.simple.answers import as_asked, line_of, page_of
from havn.server.routes.simple.base import (
    answer_or_404,
    as_json,
    locale_of,
    metrics_here,
    over_time_of,
    read_for,
    require_enabled,
    stamp_of,
    table_of,
)

logger = logging.getLogger("havn.server.simple")

router = APIRouter()


def _drill_params(a: dict, request: Request) -> dict:
    allowed = [str(p) for p in (a.get("drill") or {}).get("params") or []]
    given = dict(request.query_params)
    given.pop("locale", None)
    given.pop("reveal", None)
    given.pop("skip", None)
    given.pop("of", None)
    given.pop("time", None)
    # A query string has no null: ``null=customer_name`` says that the row's own cell is empty.
    empty = request.query_params.getlist("null")
    given.pop("null", None)
    given.update({p: None for p in empty})
    unknown = sorted(set(given) - set(allowed))
    if unknown:
        raise HTTPException(400, f"Unknown drill parameter: {', '.join(unknown)}")
    missing = [p for p in allowed if p not in given]
    if missing:
        raise HTTPException(400, f"Missing drill parameter: {', '.join(missing)}")
    return {p: _as_day(given[p]) if p == "period" else given[p] for p in allowed}


def _as_day(value: str | None) -> date | str | None:
    """A period as the date it is: the month before it is worked out from a date and not from a text."""
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return value


def _skipped(request: Request) -> int:
    """How many of the rows the page has already."""
    given = request.query_params.get("skip") or "0"
    if not given.isdigit() or len(given) > 9:
        raise HTTPException(400, "Invalid skip")
    return int(given)


def _descriptions(models) -> dict[str, str]:
    return {m.full_name.lower(): getattr(m, "description", None) or "" for m in models}


def _chain(conn, a: dict, locale: str, user: dict) -> list[dict]:
    """The answer's lineage, labelled for a person: sources by the source's name, models by @description."""
    from havn.engine.ingest_sources import project_sources

    project_dir = get_project_dir()
    models = discover_all_models(project_dir, get_config())
    by_name = {m.full_name.lower(): m for m in models}
    gold = [m for m in a.get("models") or [] if m.startswith("gold.")]
    if not gold:
        return []
    table_label = {}
    for name, entry in project_sources(project_dir).items():
        for table in entry.get("tables") or []:
            table_label[f"landing.{table}".lower()] = source_label(name, entry, locale)
    nodes: dict[str, dict] = {}
    for g in gold:
        for node in lineage_for(g, models)["nodes"]:
            nodes.setdefault(node["name"], node)
    out = []
    withheld = counts_withheld_from(user, conn)
    short = tables.on_the_way(project_dir, list(nodes), locale)
    said = tables.in_words(project_dir, list(nodes), locale, _descriptions(models), tidied=True)
    for (name, node), words, brief in zip(nodes.items(), said, short):
        schema, _, table = name.partition(".")
        if node["kind"] == "model":
            m = by_name.get(name)
            label = (getattr(m, "description", None) or name) if m else name
        else:
            label = table_label.get(name, name)
        counted = warehouse.table_exists(conn, schema, table) and not withheld(name)
        count = warehouse.row_count(conn, schema, table) if counted else None
        out.append({"name": name, "kind": node["kind"], "label": label, "words": words, "short": brief, "from": [d for d in node["depends_on"] if d in nodes], "row_count": count,
                    "last_built_at": stamp_of(warehouse.last_built(conn, name)) if node["kind"] == "model" else None})
    return out


@router.get("/api/simple/answers/{slug}/drill")
def drill_answer(slug: str, request: Request, conn: DbConnReadOnly) -> dict:
    require_enabled()
    user = _require_permission(request, "read")
    return drill_payload(conn, answer_or_404(slug), as_asked(request, user, slug), request)


def _who_and_what(conn, got: dict, a: dict, user: dict, locale: str) -> dict[str, str]:
    """Adds the customer and the text to the rows of ``got``, as far as ``user`` may see them. Without them the rows still show."""
    def read(sql: str) -> dict | None:
        try:
            return read_for(conn, sql, user, locale, limit=20_000)
        except HTTPException:
            return None

    return row_details.tell(got, warehouse.source_columns(conn), read, column_labels(a, locale), locale)


def _as_named(a: dict, locale: str) -> dict[str, str]:
    """What the answer calls each of its numbers, by the column its rows have for it."""
    labels, drill = column_labels(a, locale), a["drill"]
    names = [(x.get("measure_column") or drill.get("measure_column"), x.get("metric")) for x in drill.get("also") or []]
    names.append((drill.get("measure_column"), (spec_of(a).metrics or [None])[0]))
    if drill.get("aggregate") != "sum":
        # The rows an average is of have one number each, and none of them is the average.
        return {}
    # A column more than one number is worked out from is none of them.
    used = [str(column).lower() for column, _ in names]
    return {str(column).lower(): labels[str(metric).lower()] for column, metric in names if used.count(str(column).lower()) == 1 and str(metric).lower() in labels}


def _how_made(drill: dict, got: dict) -> dict | None:
    """How the number comes from the rows: ``{"how", "column", "per"}``, for the sentence over them."""
    names = [c.lower() for c in got["columns"]]
    column, per, how = str(drill.get("measure_column") or "").lower(), str(drill.get("denominator_column") or "").lower(), str(drill.get("aggregate") or "")

    def only_ones(name: str) -> bool:
        return name in names and bool(got["rows"]) and all(r[names.index(name)] == 1 for r in got["rows"])

    if got["value"] is None or got.get("skipped"):
        return None
    if how == "ratio":
        how = "share" if (drill.get("scale") or 1) != 1 else "avg" if only_ones(per) else "ratio"
    elif how == "sum" and only_ones(column) and got["value"] == got["row_count"]:
        how = "count"
    if how != "count" and column not in names or how in ("ratio", "share") and per not in names:
        return None
    return {"how": how, "column": got["columns"][names.index(column)] if column in names else None,
            "per": got["columns"][names.index(per)] if how in ("ratio", "share") else None}


def drill_payload(conn, a: dict, user: dict, request: Request) -> dict:
    """The rows behind one number of ``a``: a confirmed answer, or the one a wizard session shows."""

    if not (a.get("drill") or {}).get("sql"):
        raise HTTPException(404, "This answer has no drill")
    locale = locale_of(request)
    a = over_time_of(conn, a, metrics_here(), user, locale, request.query_params.get("time"))
    named = _as_named(a, locale)
    if of := request.query_params.get("of"):
        try:
            a = answers.drill_of(a, of)
        except KeyError:
            raise HTTPException(400, "Unknown number")
    drill = a["drill"]
    params = _drill_params(a, request)
    a = small_groups.guard(conn, get_project_dir(), a, user)
    if limit := small_groups.few_behind(conn, a, params):
        raise HTTPException(403, t("few.rows", locale, limit=limit))
    skip = _skipped(request)

    def read(answer: dict) -> dict:
        return rows_behind.read(partial(read_for, conn, user=user, locale=locale), answer, params, locale, skip=skip,
                           today=lambda: answers.standing(conn, get_project_dir(), a, user)["as_of"])

    under, saved = rows_behind.under(conn, get_project_dir(), a, partial(read_for, conn, user=user, locale=locale),
                                     params,
                                locale)
    if under and not small_groups.few_behind(conn, {**a, "drill": under}, params):
        a, drill, saved = {**a, "drill": under}, under, False
    # Several numbers can share their rows. One that is 0 keeps them all: they are why it is 0.
    own = rows_behind.its_own(drill) if len(answers.opens(a)) > 1 else None
    got = read({**a, "drill": own}) if own else None
    if not got or not got["rows"]:
        got = read(a)
    out = table_of(got, a, locale, [str(drill["measure_column"])] if drill.get("aggregate") == "sum" else [],
                   {**_who_and_what(conn, got, a, user, locale), **named},
                 money.of_rows(got["columns"], got["column_types"], get_project_dir()))
    out["made"] = _how_made(drill, got)
    out["aggregate_value"] = as_json(got["value"])
    out["saved"] = saved
    out["repeated"] = repeated_lines.in_rows(got["columns"], got["rows"], locale, got.get("masked") or [])
    out["opening"] = got["opening"]
    out["ages"] = got["ages"]
    out["leads"] = leads_to_vouchers(conn, got, user, locale)
    if not skip and drill.get("aggregate") == "sum" and not got.get("few"):
        found = _beside(conn, a, of or spec_of(a).metrics[0], params, got["value"], user)
        if len(found.get("parts") or []) > len(got["parts"]):
            got["parts"] = found["parts"]
    called = {**column_labels(a, locale), **{c["name"]: c.get("label") for c in out["columns"] if c.get("label")}}
    english = account_names.names([p.get("label") for p in got["parts"]], locale, "account_name")
    out["parts"] = [{**p, "label": called.get(p["name"]) if "name" in p else english.get(p.get("label"), p.get("label"))} for p in got["parts"]]
    if skip:
        return {**out, "chain": []}
    out["chain"] = _chain(conn, a, locale, user)
    out["sql"] = line_of(a, of or spec_of(a).metrics[0])
    out["how"] = [
        in_text(step, locale)
        for step in real_steps(pick(a.get("steps"), locale)) or [pick(a.get("summary"), locale)]
        if step
    ]
    out["loaded"] = answers.loaded_checks(conn, get_project_dir(), a, user, locale)
    out["loaded_at"] = stamp_of(yesterday.loaded_at(conn, get_project_dir(), a.get("sources") or []))
    out["about"] = same_name.told(get_project_dir(), a, params, of or spec_of(a).metrics[0], locale,
                                  lambda other: page_of(conn, answer_or_404(other["slug"]), user, locale))
    if rows_behind.of_the_group(partial(read_for, conn, user=user, locale=locale), a, metrics_here(), got):
        # Its rows have nothing to do with how it came to be. How it is worked out does.
        out.update(rows=[], row_count=0, chain=[], made=None, truncated=False, parts=[], opening=None, ages=None, repeated=None,
                   leads=[], steps=out.pop("how"))
    return out


def _beside(conn, a: dict, metric: str, params: dict, value: Any, user: dict) -> dict:
    try:
        return rows_behind.beside(lambda sql: answers.read_rows(conn, sql, user), a, metrics_here(), metric, params,
                                  value)
    except Exception:  # noqa: BLE001 - the rows stand without it
        logger.debug("What %s is made of is not known for answer %s", metric, a.get("slug"), exc_info=True)
        return {}


def _reader(conn, user: dict, locale: str, limit: int = vouchers.MOST_POSTINGS) -> vouchers.Read:
    def read(sql: str, params: dict) -> dict | None:
        try:
            return read_for(conn, sql, user, locale, params=params, limit=limit)
        except HTTPException:
            return None

    return read


def _books_kept_back(conn, user: dict) -> bool:
    """The ledger can be a table about people.

    Then its rows are opened from a figure or not at all, as groups are counted there.
    """
    schema, _, table = vouchers.POSTINGS.partition(".")
    return small_groups.kept_in(conn, get_project_dir(), user)((schema, table))


def leads_to_vouchers(conn, got: dict, user: dict, locale: str) -> list[str]:
    """The columns of ``got`` whose values open a voucher for this reader."""
    seen = [c for c in got["columns"] if c not in set(got.get("masked") or [])]
    if not {c.lower() for c in seen} & {vouchers.VOUCHER, vouchers.INVOICE} or _books_kept_back(conn, user):
        return []
    own, read = vouchers.of_source(get_project_dir()), _reader(conn, user, locale)
    return or_without([], lambda: vouchers.leads(seen, warehouse.source_columns(conn), own, read),
                      logger, "Whether the rows lead to vouchers could not be told")


@router.get("/api/simple/vouchers")
def get_vouchers(request: Request, conn: DbConnReadOnly, by: str, value: str) -> dict:
    """The whole voucher behind a voucher's number, or those behind an invoice's.

    With every posting, and where the document is opened.
    """
    require_enabled()
    user, locale = _require_permission(request, "read"), locale_of(request)
    if by not in (vouchers.VOUCHER, vouchers.INVOICE) or not 0 < len(value) <= 100:
        raise HTTPException(400, "Unknown voucher")
    own = vouchers.of_source(get_project_dir())
    found = (
        None
        if _books_kept_back(conn, user)
        else vouchers.find(by, value, warehouse.source_columns(conn), own, _reader(conn, user, locale))
    )
    if found is None:
        raise HTTPException(403, t("voucher.refused", locale))
    return {
        "more": found["more"],
        "source": pick(own["label"], locale) if own else None,
        "vouchers": [
            {
                "number": v["number"],
                "day": as_json(v["day"]),
                "address": v["address"],
                "table": table_payload(
                    v["got"],
                    {},
                    None,
                    locale,
                    ["amount"],
                    money.of_rows(v["got"]["columns"], v["got"]["column_types"], get_project_dir()),
                ),
            }
            for v in found["vouchers"]
        ],
    }
