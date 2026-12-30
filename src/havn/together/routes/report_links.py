"""Making a link to a prepared report, and taking it back."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from havn.engine import links
from havn.engine.wizard.meetings import meeting
from havn.server.deps import DbConn, audit, get_config, get_project_dir, require_simple_permission
from havn.server.routes.simple.reports import report_or_404
from havn.together import report_links

router = APIRouter()


class ReportLink(BaseModel):
    days: int = 30
    #: Show the names a language model may not see.
    names: bool = False


@router.post("/api/simple/reports/{report_id}/links")
def create_link(report_id: str, body: ReportLink, request: Request, conn: DbConn) -> dict:
    """A link to the frozen report. The key is in this response and nowhere else."""
    return make_report_link(report_id, body.days, body.names, request, conn, require_simple_permission(request, "write"))


def check_days(days: int) -> None:
    """Refuse a link where links are off, or for longer than they may last."""
    sharing = links.choices()
    if not sharing["enabled"]:
        raise HTTPException(403, "Public links are disabled for this project (sharing.public_links)")
    if days not in sharing["days"]:
        raise HTTPException(400, f"A link lasts {', '.join(map(str, sharing['days']))} days")


def report_to_share(conn, report_id: str, user: dict) -> dict:
    """The report, when it is prepared and ``user`` may see all of it."""
    report = report_or_404(conn, report_id)
    if report["content"] is None:
        raise HTTPException(409, "Prepare the report before you share it")
    if meeting.withheld(conn, get_project_dir(), report, user):
        raise HTTPException(403, "The report holds figures you do not have access to, so you cannot share it")
    return report


def make_report_link(report_id: str, days: int, names: bool, request: Request, conn, user: dict, sent_to: str | None = None) -> dict:
    report_or_404(conn, report_id)
    check_days(days)
    report_to_share(conn, report_id, user)
    link, key = report_links.create_link(conn, report_id, days=days, created_by=str(user.get("username") or "local"), names=names, sent_to=sent_to)
    audit(conn, request, user, "meeting_report_share", f"meeting_report={report_id}",
           f"link={link['id']} names={'shown' if names else 'hidden'} expires={link['expires_at']}")
    base = getattr(getattr(get_config(), "reports", None), "base_url", None)
    path = f"/r/{key}"
    return {"link": link, "path": path, "url": base.rstrip("/") + path if base else None}


@router.delete("/api/simple/reports/{report_id}/links/{link_id}")
def revoke_link(report_id: str, link_id: str, request: Request, conn: DbConn) -> dict:
    user = require_simple_permission(request, "write")

    link = report_links.revoke_link(conn, report_id, link_id, str(user.get("username") or "local"))
    if link is None:
        raise HTTPException(404, "Link not found")
    audit(conn, request, user, "meeting_report_unshare", f"meeting_report={report_id}", f"link={link_id}")
    return {"link": link}
