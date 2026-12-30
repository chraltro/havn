"""Answers by e-mail in the morning."""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from havn.engine.audit import log_audit
from havn.engine.reports import ReportError, validate_recipients
from havn.engine.wizard.copy import pick
from havn.engine.wizard.meetings import mail_account, morning_mail
from havn.engine.wizard.saved import answers
from havn.server.deps import DbConn, get_config, get_project_dir
from havn.server.deps import require_simple_permission as _require_permission
from havn.server.routes.simple.base import answer_or_404, has_all, locale_of, require_enabled

logger = logging.getLogger("havn.server.simple")

router = APIRouter()


class MorningRequest(BaseModel):
    to: str = Field(min_length=3, max_length=254)


def _morning(slug: str, answer: dict | None, user: dict) -> dict:
    config, project_dir = get_config(), get_project_dir()
    mine = [w for w in morning_mail.wanted(project_dir) if w["user"] == str(user.get("username") or "local")]
    on = next((w for w in mine if w["slug"] == slug), None)
    # Somebody who has not had one before is offered the address there is reason to think is theirs.
    likely = str(user.get("username") or "")
    last = mine[-1]["to"] if mine else likely if "@" in likely else mail_account.state(config).get("address") if has_all(user, "manage_users") else None
    return {"mail": morning_mail.is_set_up(config), "by_itself": morning_mail.by_itself(project_dir, answer),
            "on": {k: on.get(k) for k in ("to", "sent", "problem")} if on else None, "last": last}


def _mailed(slug: str, request: Request) -> tuple[dict, dict | None]:
    """The user, and the answer with this slug or None for yesterday's sales."""
    require_enabled()
    user = _require_permission(request, "write")
    if slug != morning_mail.YESTERDAY:
        return user, answer_or_404(slug)
    if not morning_mail.sells_by_the_day(get_project_dir()):
        raise HTTPException(404, "Answer not found")
    return user, None


def _send_now(slug: str, to: str, request: Request, conn, user: dict) -> str:
    """Send it to ``to`` as it is now, and give the address as it was read."""
    config = get_config()
    if not morning_mail.is_set_up(config):
        raise HTTPException(409, "Email is not set up here")
    try:
        (to,) = validate_recipients({"email": [to]}, config.reports.allowed_recipient_domains)["email"]
    except (ReportError, ValueError) as e:
        raise HTTPException(400, str(e)) from None
    problem = morning_mail.post(morning_mail.letter(conn, get_project_dir(), config, slug, user, locale_of(request)),
                                to, config)
    if problem:
        logger.warning("The first morning mail about %s was not sent: %s", slug, problem)
        raise HTTPException(502, "The mail server did not take the e-mail")
    return to


@router.get("/api/simple/answers/{slug}/morning")
def get_morning(slug: str, request: Request) -> dict:
    """Whether the person asking gets this answer by e-mail in the morning, and whether anybody can. ``@yesterday`` is yesterday's sales."""
    user, answer = _mailed(slug, request)
    return _morning(slug, answer, user)


@router.put("/api/simple/answers/{slug}/morning")
def ask_for_morning(slug: str, body: MorningRequest, request: Request, conn: DbConn) -> dict:
    """Send the answer to this address every morning. One is sent at once, which shows whether it arrives."""
    user, answer = _mailed(slug, request)
    to, name = _send_now(slug, body.to, request, conn, user), str(user.get("username") or "local")
    morning_mail.ask_for(get_project_dir(), name, slug, to, locale_of(request))
    log_audit(conn, user=name, action="answer_mailed", resource=f"answer:{slug}", detail=f"every morning to {to}",
              ip_address=request.client.host if request.client else None)
    return _morning(slug, answer, user)


@router.post("/api/simple/answers/{slug}/morning/now")
def send_morning_now(slug: str, body: MorningRequest, request: Request, conn: DbConn) -> dict:
    """Send the answer to this address once, as it would come in the morning."""
    user, _ = _mailed(slug, request)
    to = _send_now(slug, body.to, request, conn, user)
    log_audit(conn, user=str(user.get("username") or "local"), action="answer_mailed", resource=f"answer:{slug}", detail=f"once to {to}",
              ip_address=request.client.host if request.client else None)
    return {"to": to}


@router.delete("/api/simple/answers/{slug}/morning")
def stop_morning(slug: str, request: Request) -> dict:
    require_enabled()
    user = _require_permission(request, "write")

    if slug != morning_mail.YESTERDAY and not answers.valid_slug(slug):
        raise HTTPException(404, "Answer not found")
    morning_mail.stop(get_project_dir(), str(user.get("username") or "local"), slug)
    return {"on": None}


@router.get("/api/simple/morning")
def list_morning(request: Request) -> dict:
    """What the person asking gets by e-mail in the morning."""
    require_enabled()
    user = _require_permission(request, "read")
    from havn.engine.wizard.copy import t

    titles = {a["slug"]: pick(a.get("title"), locale_of(request)) for a in answers.list_answers(get_project_dir())}
    if morning_mail.sells_by_the_day(get_project_dir()):
        titles[morning_mail.YESTERDAY] = t("morning.sales_shop", locale_of(request))
    return {"set_up": morning_mail.is_set_up(get_config()) and has_all(user, "write"),
            "yesterday": morning_mail.YESTERDAY in titles,
            "mail": [{"slug": w["slug"], "title": titles[w["slug"]], "to": w["to"], "sent": w.get("sent"), "problem": w.get("problem")}
                     for w in morning_mail.wanted(get_project_dir()) if w["user"] == str(user.get("username") or "local") and w["slug"] in titles]}
