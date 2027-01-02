"""The simple view's settings: mail, logo, the company's own rules and locked months."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from havn.clock import now_utc
from havn.engine import clash, locked_months, logo, people
from havn.engine.audit import log_audit
from havn.engine.currency import project_currency, set_currency
from havn.engine.dashboards.stills import PictureError
from havn.engine.git import is_git_repo
from havn.engine.governance.viewer import on_page
from havn.engine.no_python import is_no_python
from havn.engine.reports import ReportError, validate_recipients
from havn.engine.wizard import house, rules, warehouse
from havn.engine.wizard.access import is_simple_only
from havn.engine.wizard.config import provider_name
from havn.engine.wizard.meetings import mail_account
from havn.engine.wizard.sources import who_sees
from havn.server.deps import DbConn, clear_config_cache, get_auth_enabled, get_config, get_project_dir, get_shared_conn
from havn.server.deps import require_simple_permission as _require_permission
from havn.server.routes.simple.base import (
    company_name,
    has_all,
    locale_of,
    metrics_here,
    name_of_person,
    require_enabled,
    wizard_config,
)

router = APIRouter()

#: What a person may do here, and the role that is in the engineer view.
MAY = {"see": "viewer", "ask": "editor", "connect": "admin"}


@router.get("/api/simple/settings")
def simple_settings(request: Request, conn: DbConn) -> dict:
    """What the settings page shows. Anyone may open it; people and usage are for an administrator."""
    require_enabled()
    user = _require_permission(request, "read")

    if not has_all(user, "manage_users"):
        return {"can_manage": False, "logins": get_auth_enabled()}

    may = {role: what for what, role in MAY.items()}
    limited = {u["username"] for u in who_sees.limited(conn)}
    listed = [{"username": u["username"], "name": u["display_name"], "may": may.get(u["role"], "see"),
               "simple_only": is_simple_only(u),
               "code": not (is_simple_only(u) or is_no_python(u)),
               "limited": u["username"] in limited}
              for u in people.everybody(conn)]
    return {"can_manage": True, "logins": get_auth_enabled(), "people": listed,
            "model": provider_name(get_config()), "usage": simple_usage(request, conn)}


class MailRequest(BaseModel):
    kind: str = Field(max_length=20)
    address: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=500)
    host: str | None = Field(default=None, max_length=253)
    port: int | None = Field(default=None, ge=1, le=65535)


@router.get("/api/simple/settings/mail")
def get_mail(request: Request) -> dict:
    """The mail account e-mail is sent from, without its password."""
    require_enabled()
    _require_permission(request, "manage_users")

    return mail_account.state(get_config())


@router.put("/api/simple/settings/mail")
def set_mail(body: MailRequest, request: Request, conn: DbConn) -> dict:
    """Send e-mail from this account from now on. A trial goes to the account itself first, and nothing is kept when it is not taken."""
    require_enabled()
    user = _require_permission(request, "manage_users")

    try:
        (address,) = validate_recipients({"email": [body.address.strip()]})["email"]
        # Google shows an app password in groups with spaces between them.
        smtp = mail_account.account(body.kind, address, "".join(body.password.split()) if body.kind == "gmail" else body.password, body.host, body.port)
    except (ReportError, ValueError) as e:
        raise HTTPException(400, str(e)) from None
    if problem := mail_account.trial(smtp, address, company_name(), locale_of(request)):
        raise HTTPException(502, problem)
    try:
        mail_account.keep(get_project_dir(), smtp)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    clear_config_cache()
    log_audit(conn, user=str(user.get("username") or "local"), action="mail_account_set", resource="reports.smtp", detail=f"{address} at {smtp.host}",
              ip_address=request.client.host if request.client else None)
    return mail_account.state(get_config())


@router.post("/api/simple/settings/mail/trial")
def try_mail(request: Request) -> dict:
    """Send a trial to the account e-mail is sent from."""
    require_enabled()
    _require_permission(request, "manage_users")

    config = get_config()
    if not (now := mail_account.state(config))["set_up"]:
        raise HTTPException(409, "Email is not set up here")
    if problem := mail_account.trial(config.reports.smtp, now["address"], company_name(), locale_of(request)):
        raise HTTPException(502, problem)
    return {"to": now["address"]}


@router.delete("/api/simple/settings/mail")
def forget_mail(request: Request, conn: DbConn) -> dict:
    """Send no e-mail from here any more."""
    require_enabled()
    user = _require_permission(request, "manage_users")

    mail_account.forget(get_project_dir())
    clear_config_cache()
    log_audit(conn, user=str(user.get("username") or "local"), action="mail_account_removed", resource="reports.smtp",
              ip_address=request.client.host if request.client else None)
    return mail_account.state(get_config())


class LogoRequest(BaseModel):
    #: A PNG or a JPEG as a ``data:`` address. None takes the logo away.
    picture: str | None = Field(default=None, max_length=2_000_000)


@router.get("/api/simple/logo")
def get_logo(request: Request) -> dict:
    """The company's logo, for the pages that show it."""
    require_enabled()
    _require_permission(request, "read")

    return {"logo": logo.load(get_project_dir())}


@router.put("/api/simple/logo")
def put_logo(body: LogoRequest, request: Request, conn: DbConn) -> dict:
    require_enabled()
    user = _require_permission(request, "manage_users")
    from havn.engine.wizard.copy import t

    try:
        kept = logo.save(get_project_dir(), body.picture)
    except PictureError as e:
        raise HTTPException(400, t(str(e), locale_of(request)))
    log_audit(conn, user=str(user.get("username") or "local"), action="logo_changed", resource="simple/logo", detail="set" if kept else "removed",
              ip_address=request.client.host if request.client else None)
    return {"logo": kept}


@router.get("/api/simple/rules")
def simple_rules(request: Request, conn: DbConn) -> dict:
    """What words mean here, which accounts a group holds, and what else is decided for every number. Anyone may read them."""
    require_enabled()
    user = _require_permission(request, "read")
    from havn.engine.dashboards.windows import workspace_today

    project_dir = get_project_dir()
    return {**rules.load(project_dir), "accounts": rules.accounts(conn, project_dir, on_page(user)),
            "can_change": has_all(user, "write"), "can_manage": has_all(user, "manage_users"), "house": house.load(project_dir),
            "currency": currency_here(), "in_git": is_git_repo(project_dir),
            "other_weeks": rules.other_weeks(project_dir, locale_of(request)),
            "locked": locked_months.described(conn, workspace_today(get_config()))}


class RulesRequest(BaseModel):
    words: list[dict[str, str]] = Field(max_length=200)
    groups: list[dict[str, str]] = Field(max_length=200)
    #: ``{"words", "groups"}`` as they were on the page. What others have changed since is kept, unless it is the same line.
    was: dict[str, list[dict[str, str]]] | None = None


@router.put("/api/simple/rules")
def save_rules(body: RulesRequest, request: Request):
    require_enabled()
    user = _require_permission(request, "write")

    from havn.engine.wizard.copy import t

    try:
        was, wanted = body.was, {"words": body.words, "groups": body.groups}
        mine = rules.changed(was, wanted) if was else {}
        with clash.saving("rules", name_of_person(user), {k: v[0] for k, v in mine.items()} if was else None,
                          lambda: rules.by_line(rules.load(get_project_dir()), mine),
                          {k: v[1] for k, v in mine.items()}):
            if was:
                wanted = rules.joined(was, wanted, rules.load(get_project_dir()))
            kept = rules.save(get_project_dir(), wanted["words"], wanted["groups"])
    except rules.RulesError as e:
        return JSONResponse(status_code=400, content={"field_errors": {at: t(key, locale_of(request), **values) for at, (key, values) in e.fields.items()}})
    cursor = get_shared_conn().cursor()
    try:
        log_audit(cursor, user=str(user.get("username") or "local"), action="rules_change", resource="simple/rules.yml",
                  detail=f"{len(kept['words'])} words, {len(kept['groups'])} groups")
    finally:
        cursor.close()
    return kept


class HouseRequest(BaseModel):
    #: A group of fewer people than this is not shown. 0 shows every group.
    smallest_group: int | None = None
    #: The day a week begins on, 0 for Monday.
    week_starts: int | None = None
    #: The month the financial year begins in, 1 for January.
    year_starts: int | None = None
    #: Every question shows how it will be calculated before it is.
    plan_first: bool | None = None
    #: The invoice a payment is counted against: the one it was posted on, or the customer's oldest.
    payments: str | None = Field(default=None, max_length=20)
    #: A saved answer is committed, where the project has a Git repository.
    commit_answers: bool | None = None
    #: What the page had in those of them that are changed.
    was: dict[str, Any] | None = None


@router.put("/api/simple/settings/house")
def save_house(body: HouseRequest, request: Request):
    """What the workspace has decided about its numbers. An administrator chooses, but for what is one of the rules."""
    require_enabled()
    rule = body.model_fields_set <= {"week_starts", "year_starts", "payments", "was"}
    user = _require_permission(request, "write" if rule else "manage_users")

    from havn.engine.wizard.copy import t

    changes = body.model_dump(exclude_unset=True, exclude={"was"})
    asked = dict(changes)
    if not changes:
        # A setting there is no longer changes nothing.
        return house.load(get_project_dir())
    before = house.load(get_project_dir())["payments"]
    if changes.get("payments", before) != before:
        changes["payments_changed"] = {"at": now_utc(),
                                       "by": str(user.get("display_name") or user.get("username") or "local").strip(), "before": before}
    try:
        with clash.saving("house", name_of_person(user), body.was, lambda: house.load(get_project_dir()), asked):
            kept = house.save(get_project_dir(), changes)
    except house.HouseError as e:
        return JSONResponse(status_code=400,
                            content={"field_errors": {str(e).partition(".")[2]: t(str(e), locale_of(request))}})
    cursor = get_shared_conn().cursor()
    try:
        log_audit(cursor, user=str(user.get("username") or "local"), action="numbers_settings_change", resource="simple/settings.yml",
                  detail=", ".join(f"{k}={v}" for k, v in changes.items())[:2000])
    finally:
        cursor.close()
    return kept


class CurrencyRequest(BaseModel):
    #: Empty takes the setting away.
    currency: str = Field(pattern=r"^([A-Z]{3})?$")


@router.put("/api/simple/settings/currency")
def save_currency(body: CurrencyRequest, request: Request) -> dict:
    """Say which currency the amounts are in, in project.yml: for every answer, dashboard and report."""
    require_enabled()
    user = _require_permission(request, "write")
    set_currency(get_project_dir(), body.currency)
    clear_config_cache()
    cursor = get_shared_conn().cursor()
    try:
        log_audit(cursor, user=str(user.get("username") or "local"), action="numbers_settings_change",
                  resource="project.yml", detail=f"currency={body.currency or 'none'}")
    finally:
        cursor.close()
    return currency_here()


def currency_here() -> dict:
    """``set`` in project.yml, and ``used``: it, or that of the accounts."""
    config = get_config()
    return {"set": config.currency, "used": project_currency(get_project_dir(), config)}


class LockRequest(BaseModel):
    #: The last locked month, YYYY-MM. None locks nothing.
    month: str | None = Field(default=None, max_length=7)


@router.put("/api/simple/settings/locked")
def lock_months(body: LockRequest, request: Request):
    """Let the figures of the months up to one of them stand still in answers, dashboards and reports."""
    require_enabled()
    user = _require_permission(request, "write")

    from havn.engine.dashboards.windows import workspace_today
    from havn.engine.wizard.copy import t

    today, who = workspace_today(get_config()), str(user.get("username") or "local")
    cursor = get_shared_conn().cursor()
    try:
        if body.month is not None and body.month not in locked_months.described(cursor, today)["months"]:
            return JSONResponse(status_code=400,
                                content={"field_errors": {"locked_month": t("house.locked_month", locale_of(request))}})
        locked_months.lock(cursor, get_project_dir(), metrics_here(), body.month, who)
        log_audit(cursor, user=who, action="months_lock" if body.month else "months_unlock", resource="answers", detail=body.month or "")
        return locked_months.described(cursor, today)
    finally:
        cursor.close()


@router.get("/api/simple/usage")
def simple_usage(request: Request, conn: DbConn) -> dict:
    require_enabled()
    _require_permission(request, "manage_users")

    cap = wizard_config().monthly_token_cap
    used = warehouse.month_tokens(conn)
    return {
        "month": warehouse.month_start().strftime("%Y-%m"),
        "models": warehouse.usage_by(conn),
        "tokens": used,
        "questions": warehouse.month_questions(conn),
        "cap": cap,
        "cap_reached": bool(cap and used >= cap),
    }
