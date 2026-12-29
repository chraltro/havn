"""An answer by e-mail in the morning, to whoever asked for it, when a job has loaded its numbers.

Who gets what is kept in ``.havn/wizard/morning.json``. The numbers are read
with the rights the person has that morning, and they leave through the mail
server in ``reports.smtp`` of project.yml.
"""

from __future__ import annotations

import html
import json
import logging
import threading
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

from havn.engine.wizard import answers
from havn.engine.wizard.sessions import private_dir

logger = logging.getLogger("havn.wizard.morning")

#: A job that runs every hour sends with its first run after this hour.
FROM_HOUR = 5
_guard = threading.Lock()


def _path(project_dir: Path) -> Path:
    return Path(project_dir) / ".havn" / "wizard" / "morning.json"


def wanted(project_dir: Path) -> list[dict]:
    """``[{"user", "slug", "to", "locale", "sent", "problem"}]``."""
    try:
        found = json.loads(_path(project_dir).read_text(encoding="utf-8"))
        return [w for w in found if isinstance(w, dict) and w.get("slug") and w.get("to")]
    except (OSError, ValueError, TypeError):
        return []


def _keep(project_dir: Path, change) -> None:
    with _guard:
        private_dir(_path(project_dir).parent)
        _path(project_dir).write_text(json.dumps(change(wanted(project_dir)), ensure_ascii=False), encoding="utf-8")


def one(project_dir: Path, user: str, slug: str) -> dict | None:
    return next((w for w in wanted(project_dir) if w["user"] == user and w["slug"] == slug), None)


def ask_for(project_dir: Path, user: str, slug: str, to: str, locale: str) -> None:
    new = {"user": user, "slug": slug, "to": to, "locale": locale, "sent": None, "problem": None}
    _keep(project_dir, lambda all_: [*(w for w in all_ if (w["user"], w["slug"]) != (user, slug)), new])


def stop(project_dir: Path, user: str, slug: str) -> None:
    _keep(project_dir, lambda all_: [w for w in all_ if (w["user"], w["slug"]) != (user, slug)])


def _note(project_dir: Path, wish: dict, **said: Any) -> None:
    same = (wish["user"], wish["slug"])
    _keep(project_dir, lambda all_: [{**w, **said} if (w["user"], w["slug"]) == same else w for w in all_])


def by_itself(project_dir: Path, answer: dict) -> bool:
    """Whether something loads the numbers of ``answer`` without anybody asking."""
    from havn.engine.orchestration import discover_jobs

    return any(j.name in _jobs(answer) and j.enabled and (j.schedules or j.cron) for j in discover_jobs(project_dir, problems=[]))


def _jobs(answer: dict) -> list[str]:
    job = answer.get("job")
    return [job] if isinstance(job, str) else list(job or [])


def is_set_up(config: Any) -> bool:
    smtp = getattr(getattr(config, "reports", None), "smtp", None)
    return bool(smtp is not None and smtp.host and (smtp.from_address or smtp.username))


def letter(conn, project_dir: Path, config: Any, slug: str, user: dict, locale: str, *, loaded: bool = True):
    """The e-mail about the answer, as ``user`` may see it now."""
    from havn.engine.dashboards.windows import workspace_today
    from havn.engine.reports import RenderedReport, _header_text
    from havn.engine.semantic import load_metrics
    from havn.engine.wizard import money, openings, small_groups, within
    from havn.engine.wizard.copy import pick, t
    from havn.engine.wizard.flows.new_report import report_company

    metrics, _ = load_metrics(project_dir)
    answer = small_groups.guard(conn, project_dir, answers.load_answer(project_dir, slug), user)
    answer = within.put_on(conn, answer, metrics, user, locale, today=workspace_today(config))
    head = answers.headline(conn, answer, metrics, user, answers.read_answer(conn, answer, metrics, user, locale), locale, project_dir=project_dir)
    title = str(pick(answer.get("title"), locale) or "")
    time = (answer.get("over") or {}).get("label")
    if head["opening"]:
        lines = openings.text(head["opening"])
        row = head["opening"]["rows"][0]
        subject = f"{row['label']}: {row['text']}"
    elif head["value"] is None:
        subject, lines = title, [t("morning.nothing", locale)]
    else:
        value = openings.amount(head["value"], money.first(answer, metrics, locale, project_dir), locale)
        when = openings.when(head, locale)
        subject = f"{title}: {value}"
        lines = [", ".join(filter(None, [value, when])), head.get("than_usual"), head.get("left")]
    lines = [x for x in lines if x]
    if not loaded:
        lines.insert(0, t("morning.not_loaded", locale))
    base = str(getattr(config.reports, "base_url", None) or "").rstrip("/")
    link = f"{base}/simple/a/{quote(slug)}" if base else None
    name = ", ".join(filter(None, [title, time[:1].lower() + time[1:] if time else None]))
    company = report_company(project_dir, getattr(config, "name", None) or Path(project_dir).name)
    said = "".join(f"<p style=\"margin:0 0 8px\">{html.escape(x)}</p>" for x in lines)
    return RenderedReport(
        subject=_header_text(subject)[:250],
        text="\n".join(filter(None, [company, name, "", *lines, "", link, t("morning.stop", locale)])),
        html=f"<div style=\"font:16px/1.5 sans-serif;max-width:560px\"><p style=\"color:#555;margin:0\">{html.escape(company)}</p>"
             f"<h1 style=\"font-size:20px;margin:0 0 16px\">{html.escape(name)}</h1>{said}"
             + (f"<p style=\"margin:16px 0\"><a href=\"{html.escape(link, quote=True)}\">{t('morning.open', locale)}</a></p>" if link else "")
             + f"<p style=\"color:#555;font-size:13px\">{t('morning.stop', locale)}</p></div>")


def _reader(conn, username: str) -> dict | None:
    """The account a morning mail reads as; None when it is gone."""
    from havn.engine.auth import has_any_users, has_permission, list_users

    if not has_any_users(conn):
        return {"username": username, "role": "admin"}
    found = next((u for u in list_users(conn) if u["username"] == username), None)
    return found if found and has_permission(found["role"], "write") else None


def after_job(job: Any, trigger: str, result: Any, conn, project_dir: Path) -> None:
    """Send what is asked for of the numbers ``job`` loads, once a day. Never raises: the load has gone as it went."""
    if trigger not in ("scheduled", "catchup") or result.status == "cancelled" or not (wishes := wanted(project_dir)):
        return
    try:
        from havn.config import load_project
        from havn.engine.dashboards.windows import workspace_today
        from havn.engine.schedule_time import load_zone
        from havn.engine.wizard.flows.new_question import DEFAULT_TIMEZONE, workspace_timezone

        config = load_project(project_dir)
        today = workspace_today(config).isoformat()
        if not is_set_up(config) or datetime.now(load_zone(workspace_timezone(config) or DEFAULT_TIMEZONE)).hour < FROM_HOUR:
            return
        ready = []
        for wish in wishes:
            if wish.get("sent") == today:
                continue
            try:
                answer = answers.load_answer(project_dir, wish["slug"])
            except KeyError:
                continue  # Deleted, and it may be put back.
            if job.name not in _jobs(answer) or (user := _reader(conn, wish["user"])) is None:
                continue
            try:
                ready.append((wish, letter(conn, project_dir, config, wish["slug"], user, wish.get("locale") or "nb", loaded=result.status == "success")))
            except Exception as e:  # noqa: BLE001 - the others are sent
                # The type only: a message can quote a value.
                logger.warning("The morning mail about %s could not be written: %s", wish["slug"], type(e).__name__)
        if ready:
            # A mail server that is slow to answer does not hold the job.
            _aside(_send, project_dir, config, ready, today)
    except Exception as e:  # noqa: BLE001
        logger.warning("No morning mail was sent: %s", type(e).__name__)


def _aside(work, *args: Any) -> None:
    threading.Thread(target=work, args=args, name="havn-morning-mail").start()


def _send(project_dir: Path, config: Any, ready: list[tuple[dict, Any]], today: str) -> None:
    for wish, mail in ready:
        problem = post(mail, wish["to"], config)
        if problem:
            logger.warning("The morning mail about %s was not sent: %s", wish["slug"], problem)
        _note(project_dir, wish, problem=problem, **({} if problem else {"sent": today}))


def post(mail: Any, to: str, config: Any) -> str | None:
    """Send ``mail``, and say what went wrong when it was not taken."""
    from havn.engine.reports import send_email

    try:
        send_email(mail, [to], config.reports.smtp)
    except Exception as e:  # noqa: BLE001 - told to whoever asked, and written in the log
        return (str(e) or type(e).__name__)[:300]
    return None
