"""What has moved in the answers since the reader last looked."""

from __future__ import annotations

import logging
from datetime import timezone
from functools import partial
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request

from havn.engine.currency import project_currency
from havn.engine.dashboards.store import all_or_nothing
from havn.engine.wizard import warehouse
from havn.engine.wizard.copy import pick
from havn.engine.wizard.numbers import money, small_groups
from havn.engine.wizard.saved import answers, moved_since
from havn.engine.wizard.sources import who_sees
from havn.server.deps import DbConn, get_project_dir, require_simple_permission
from havn.server.routes.simple.base import (
    answer_or_404,
    headline_of,
    locale_of,
    metrics_here,
    over_time_of,
    read_for,
    require_enabled,
    table_of,
)

logger = logging.getLogger("havn.server")
router = APIRouter()


@router.get("/api/simple/moved")
def what_moved(
    request: Request, conn: DbConn, answer: Annotated[list[str], Query(min_length=1, max_length=40)], new: bool = False,
) -> dict:
    """Which figures of these answers are not what this person saw last, before and after. ``new``: since the last call only."""
    require_enabled()
    user = require_simple_permission(request, "read")
    if user.get("viewed_by"):
        # What a person saw last is theirs, and somebody looking as them must not move it.
        return {"moved": []}
    warehouse.forget_seen_numbers(conn, [a["slug"] for a in answers.list_answers(get_project_dir())], but_keep=True)
    username, locale, metrics = str(user.get("username") or "local"), locale_of(request), metrics_here()
    currency = money.symbol(project_currency(get_project_dir()))
    out = []
    for slug in dict.fromkeys(answer):
        try:
            a = answer_or_404(slug)
            a = over_time_of(conn, small_groups.guard(conn, get_project_dir(), a, user), metrics, user, locale)
            got = answers.read_answer(conn, a, metrics, user, locale, partial(read_for, locale=locale))
            table = table_of(got, a, locale)
            now = moved_since.numbers(a, table, headline_of(conn, a, metrics, user, got, locale))
            if now and now["measure"] == moved_since.OPENING:
                now["language"] = locale
            if now and (rights := who_sees.rights(conn, get_project_dir(), a, user)):
                now["rights"] = rights
            unit = money.first(a, metrics, locale, get_project_dir())
            least = moved_since.LEAST_MONEY if unit == currency else moved_since.LEAST
            # The same person may have the page open twice.
            look = partial(moved_since.look, conn, username, slug, now, only_new=new, least=least)
            found = all_or_nothing(conn, look) if now else None
        except HTTPException:
            continue
        except Exception:  # noqa: BLE001 - the answer itself says what is wrong with it
            logger.warning("Could not compare the numbers of %s", slug, exc_info=True)
            continue
        if found:
            columns = {moved_since.OPENING: {"name": moved_since.OPENING, "type": "DOUBLE"},
                       **{c["name"]: c for c in table["columns"]}}
            out.append({
                "slug": slug, "title": pick(a.get("title"), locale), "unit": unit,
                "since": found["since"].replace(tzinfo=timezone.utc).isoformat(timespec="seconds"),
                "columns": [columns[name] for name in now["split"]], "measure": columns[now["measure"]],
                "total": found["total"], "rows": found["rows"], "more": found["more"],
            })
    return {"moved": out}
