"""The vouchers that made a figure in a meeting report another than it was when the report was prepared."""

from __future__ import annotations

from functools import partial
from typing import Any

from fastapi import APIRouter, HTTPException, Request

from havn.clock import as_date
from havn.engine import meeting_store as store
from havn.engine.utils import or_without
from havn.engine.wizard import warehouse
from havn.engine.wizard.copy import t
from havn.engine.wizard.flows.question.result import table_payload
from havn.engine.wizard.meetings import behind_then, meeting
from havn.engine.wizard.numbers import money, row_details
from havn.engine.wizard.plans.plan import column_labels
from havn.engine.wizard.saved import answers
from havn.server.deps import DbConnReadOnly, get_project_dir
from havn.server.deps import require_simple_permission as _require_permission
from havn.server.routes.simple.base import as_json, locale_of, metrics_here, read_for, require_enabled
from havn.server.routes.simple.reports import report_or_404
from havn.server.routes.simple.rows import leads_to_vouchers, logger

router = APIRouter()

#: The columns that are the same whatever the figure is split by.
_OWN = ("voucher_date", "amount_before", "amount_now", "amount_change")


@router.get("/api/simple/reports/{report_id}/vouchers")
def moved_by(report_id: str, request: Request, conn: DbConnReadOnly, since: int, until: int | None = None) -> dict:
    """``{"sections": {slug: what moved it}}`` from version ``since`` to ``until``, or to the numbers of today.

    A figure that is the same, or that nobody kept the vouchers of, is left out.
    """
    require_enabled()
    user, locale = _require_permission(request, "read"), locale_of(request)
    report = report_or_404(conn, report_id)
    was = _version(conn, report, since)
    there = _version(conn, report, until) if until else None
    if there and there["content"]["period"] != was["content"]["period"]:
        return {"sections": {}}
    may_see = _open_to(conn, {**report, **was}, user)
    before = {slug: x for slug, x in store.vouchers_of(conn, report_id, since).items() if slug in may_see}
    after = (store.vouchers_of(conn, report_id, until) if until
             else _today(conn, {**report, **was}, set(before), user))
    out = {}
    for slug in before.keys() & after.keys():
        found = behind_then.apart(before[slug], after[slug])
        if found and (found["rows"] or found["rest"]):
            out[slug] = _as_table(conn, slug, found, user, locale)
    return {"sections": out}


def _version(conn, report: dict, number: int) -> dict:
    found = store.get_version(conn, report["id"], number)
    if found is None:
        raise HTTPException(404, "Report not found")
    return found


def _answer(slug: str) -> dict:
    return or_without({}, lambda: answers.load_answer(get_project_dir(), slug), logger, "An answer is gone")


def _open_to(conn, report: dict, user: dict) -> set[str]:
    """The parts whose vouchers ``user`` may see.

    Whoever a policy limits would otherwise see through it what the one who prepared the report could read.
    """
    whole = {s["slug"] for s in report["content"]["sections"] if not s.get("limited")}
    project_dir = get_project_dir()
    return {slug for slug in whole - meeting.withheld(conn, project_dir, report, user)
            if (answer := _answer(slug)) and not behind_then.kept_back(conn, project_dir, answer, user)}


def _today(conn, report: dict, slugs: set[str], user: dict) -> dict[str, dict]:
    """What the figures in a prepared report are made of now, in the period it is about."""
    period = report["content"]["period"]
    report = {**report, "period_kind": period["kind"], "period_start": as_date(period["start"]),
              "period_end": as_date(period["end"])}
    parts = [s for s in report["content"]["sections"] if s["slug"] in slugs]
    return behind_then.of_report(conn, get_project_dir(), report, parts, metrics_here(), user, today=True)


def _read(conn, user: dict, locale: str, sql: str) -> dict | None:
    return or_without(None, lambda: read_for(conn, sql, user, locale, limit=20_000),
                      logger, "Who a voucher is about could not be told")


def _as_table(conn, slug: str, found: dict, user: dict, locale: str) -> dict[str, Any]:
    """The vouchers as a table: number, date, whose it is and what it says, and the amount before, now and between."""
    labels, split = column_labels(_answer(slug), locale), found["split"]
    kinds = ["VARCHAR"] * (1 + len(split)) + ["DATE"] + ["DECIMAL(18,2)"] * 3
    got = {"columns": [found["by"], *split, *_OWN],
           "column_types": kinds, "rows": found["rows"], "row_count": found["count"],
           "truncated": found["count"] > len(found["rows"])}
    words = row_details.tell(got, warehouse.source_columns(conn),
                             partial(_read, conn, user, locale),
                             labels, locale)
    own = {name: t(f"moved.{name}", locale) for name in _OWN}
    units = money.of_rows(got["columns"], got["column_types"], get_project_dir())
    return {**table_payload(got, {**words, **labels, **own}, None, locale, ["amount_change"], units),
            "rest": as_json(found["rest"]), "split": split, "leads": leads_to_vouchers(conn, got, user, locale)}
