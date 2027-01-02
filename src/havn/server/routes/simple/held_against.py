"""What a row on the list of odd postings is odd beside: the other months, bills or payments."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request

from havn.engine.account_names import said
from havn.engine.utils import or_without
from havn.engine.wizard import warehouse
from havn.engine.wizard.flows.question.result import table_payload
from havn.engine.wizard.numbers import held_against, money, vouchers
from havn.server.deps import DbConnReadOnly, get_project_dir
from havn.server.deps import require_simple_permission as _require_permission
from havn.server.routes.simple.base import books_kept_back, locale_of, require_enabled
from havn.server.routes.simple.rows import reader_for, logger

router = APIRouter()

#: The postings of one account or supplier that are read to find those around the one in question.
MOST_READ = 20_000
MOST_FLAGS = 50


@router.get("/api/simple/vouchers/beside")
def get_beside(request: Request, conn: DbConnReadOnly, flag: Annotated[list[str], Query()],
               voucher: str | None = None) -> dict:
    """``{"lines", "months", "others"}`` for the rows with these ids, which belong together.

    Each is null where there is nothing to show.
    """
    require_enabled()
    user, locale = _require_permission(request, "read"), locale_of(request)
    if len(flag) > MOST_FLAGS or any(len(x) > 200 for x in [*flag, voucher or ""]):
        raise HTTPException(400, "Unknown voucher")
    nothing = {"lines": [], "months": None, "others": None}
    known = warehouse.source_columns(conn).get(vouchers.POSTINGS, set())
    if books_kept_back(conn, user) or vouchers.VOUCHER not in known:
        return nothing
    project_dir = get_project_dir()
    own, read = vouchers.of_source(project_dir), reader_for(conn, user, locale, MOST_READ)
    found = or_without(nothing, lambda: held_against.beside(flag, voucher, own, read), logger,
                       "What a voucher is odd beside could not be read")
    months, others = found["months"], found["others"]
    if months:
        number, name = months["account"].split(" ")[0], said(months["account"], locale)
        unit = money.of_rows(months.pop("columns"), months.pop("column_types"), project_dir).get("amount")
        found["months"] = {**months, "account": name if name.startswith(number) else f"{number} {name}", "unit": unit,
                           "rows": [[day, float(amount)] for day, amount in months["rows"]]}
    if others:
        got = others["got"]
        found["others"] = {"about": others["about"], "table": table_payload(
            got, {}, None, locale, ["amount"], money.of_rows(got["columns"], got["column_types"], project_dir))}
    return found
