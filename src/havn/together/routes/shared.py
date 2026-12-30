"""What a link shows whoever opens it: a prepared report, an answer or a dashboard. Nobody signs in here."""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Request, Response

from havn.engine import logo, looks, people
from havn.server.deps import DbConnReadOnly, get_project_dir
from havn.server.routes.simple.base import company_name, locale_of, require_enabled
from havn.server.routes.simple.reports import as_excel, moved_since
from havn.together import report_links
from havn.together.links import sharing_config
from havn.together.routes.links import open_share, report_copy
from havn.together.routes.sharing import no_store, write_cursor
from havn.together.sharing import ShareError, check_rate_limit, record_view, resolve_share

logger = logging.getLogger("havn.server.simple")
router = APIRouter()


@router.get("/api/simple/shared/{key}")
def shared_report(key: str, request: Request, response: Response, conn: DbConnReadOnly) -> dict:
    """What a link shows: a report, an answer or a dashboard. Needs no login and does not look at one."""
    require_enabled()
    return _open_shared(key, request, response, conn)


@router.get("/api/simple/shared/{key}/excel")
def shared_report_as_excel(key: str, request: Request, response: Response, conn: DbConnReadOnly) -> Response:
    """The report a link shows, as the same reader sees it, in Excel. Needs no login and does not look at one."""
    require_enabled()
    page = _open_shared(key, request, response, conn)
    if page["kind"] != "report":
        raise HTTPException(404, "Link not found", headers=dict(response.headers))
    return as_excel(page)


def _taken_back(conn, link: dict | None) -> dict | None:
    """What the reader of a link somebody took back is told: by whom, with a person's name only where the link showed names."""
    if not link:
        return None
    by = None
    if link.get("names"):
        by = str((people.person(conn, link["revoked_by"]) or {}).get("display_name") or "").strip()
    return {"said": "This link has been revoked", "by": by or company_name()}


def _open_shared(key: str, request: Request, response: Response, conn) -> dict:
    no_store(response)
    headers = dict(response.headers)
    client = request.client.host if request.client else "unknown"
    if not sharing_config().public_links:
        raise HTTPException(403, "Public links are disabled for this project", headers=headers)
    link = report = share = refused = None
    try:
        link, report = report_links.open_link(conn, key)
    except report_links.LinkError as e:
        refused = HTTPException(e.status_code, _taken_back(conn, e.link) or str(e), headers=headers)
        if e.status_code == 404:
            try:
                share = resolve_share(conn, key)
                link, refused = share.share, None
            except ShareError as err:
                refused = HTTPException(err.status_code, _taken_back(conn, err.share) or str(err), headers=headers)
    # Keys that open nothing share one budget per client, so trying them is slow.
    if not check_rate_limit(link["id"] if link else "meeting-report", client):
        raise HTTPException(429, "Too many requests. Try again in a minute.", headers=headers)
    if refused:
        raise refused
    # The sender's own look says nothing of whether it has been read.
    cur = None if request.query_params.get("own") else write_cursor()
    try:
        if cur:
            (record_view if share else report_links.record_view)(cur, link["id"])
    except Exception:  # noqa: BLE001 - a counter must not stop a reader
        logger.debug("Failed to record a report view", exc_info=True)
    finally:
        if cur:
            cur.close()
    if share:
        try:
            return open_share(conn, share, locale_of(request))
        except (ShareError, HTTPException) as e:
            raise HTTPException(e.status_code, "Link not found" if e.status_code == 404 else "The page could not be shown",
                                headers=headers)
    page, hidden = report_copy(conn, report, link["names"])
    return {"kind": "report", **page, "logo": logo.load(get_project_dir()), "look": looks.company(get_project_dir()),
            "starred": bool(hidden), "expires_at": link["expires_at"], "newer_data": moved_since(conn, report)}
