"""What has moved in the answers since the reader last looked."""

from __future__ import annotations

import logging
from datetime import timezone
from functools import partial
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request

from havn.server.deps import DbConn, _get_project_dir
from havn.server.deps import _require_simple_permission as _require_permission

logger = logging.getLogger("havn.server")
router = APIRouter()


@router.get("/api/simple/moved")
def what_moved(
    request: Request, conn: DbConn, answer: Annotated[list[str], Query(min_length=1, max_length=40)], new: bool = False,
) -> dict:
    """Which figures of these answers are not what this person saw last, before and after. ``new``: since the last call only."""
    from havn.engine.currency import project_currency
    from havn.engine.wizard import answers, money, moved, small_groups, warehouse, who_sees
    from havn.engine.wizard.copy import pick
    from havn.server.routes.simple import (
        _answer_or_404,
        _headline,
        _locale,
        _metrics,
        _over,
        _read,
        _require_enabled,
        _table,
    )

    _require_enabled()
    user = _require_permission(request, "read")
    if user.get("viewed_by"):
        # What a person saw last is theirs, and somebody looking as them must not move it.
        return {"moved": []}
    warehouse.forget_seen_numbers(conn, [a["slug"] for a in answers.list_answers(_get_project_dir())], but_keep=True)
    username, locale, metrics = str(user.get("username") or "local"), _locale(request), _metrics()
    currency = money.symbol(project_currency(_get_project_dir()))
    out = []
    for slug in dict.fromkeys(answer):
        try:
            a = _answer_or_404(slug)
            a = _over(conn, small_groups.guard(conn, _get_project_dir(), a, user), metrics, user, locale)
            got = answers.read_answer(conn, a, metrics, user, locale, partial(_read, locale=locale))
            table = _table(got, a, locale)
            now = moved.numbers(a, table, _headline(conn, a, metrics, user, got, locale))
            if now and (rights := who_sees.rights(conn, _get_project_dir(), a, user)):
                now["rights"] = rights
            unit = money.first(a, metrics, locale, _get_project_dir())
            least = moved.LEAST_MONEY if unit == currency else moved.LEAST
            found = moved.look(conn, username, slug, now, only_new=new, least=least) if now else None
        except HTTPException:
            continue
        except Exception:  # noqa: BLE001 - the answer itself says what is wrong with it
            logger.warning("Could not compare the numbers of %s", slug, exc_info=True)
            continue
        if found:
            columns = {moved.OPENING: {"name": moved.OPENING, "type": "DOUBLE"}, **{c["name"]: c for c in table["columns"]}}
            out.append({
                "slug": slug, "title": pick(a.get("title"), locale), "unit": unit,
                "since": found["since"].replace(tzinfo=timezone.utc).isoformat(timespec="seconds"),
                "columns": [columns[name] for name in now["split"]], "measure": columns[now["measure"]],
                "total": found["total"], "rows": found["rows"], "more": found["more"],
            })
    return {"moved": out}
