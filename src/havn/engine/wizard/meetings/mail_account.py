"""The mail account e-mail is sent from, filled in on a form instead of in project.yml by hand.

It becomes ``reports.smtp`` of project.yml, which every e-mail havn sends goes
through, with the password in ``.env`` under :data:`PASSWORD`. Nothing is kept
before a trial has gone out through it.
"""

from __future__ import annotations

import html
import logging
import smtplib
import socket
import ssl
from pathlib import Path
from typing import Any

from havn.config import SmtpConfig
from havn.engine.secrets import delete_secret, set_secret
from havn.engine.utils import error_place
from havn.engine.wizard.meetings.morning_mail import is_set_up

logger = logging.getLogger("havn.wizard.mailing")

PASSWORD = "HAVN_MAIL_PASSWORD"
#: The mail server of each kind of account. ``other`` says its own.
KINDS: dict[str, tuple[str, int] | None] = {"gmail": ("smtp.gmail.com", 587), "microsoft": ("smtp.office365.com", 587), "other": None}
#: Mail to a program on this machine does not travel, so it needs no lock on the way.
_HERE = {"localhost", "127.0.0.1", "::1"}
_TIMEOUT = 15
_KEYS = ("host", "port", "username", "password", "from", "starttls", "ssl")


def account(kind: str, address: str, password: str, host: str | None = None, port: int | None = None):
    """The settings of an account, with its password in them. Raises ValueError with a sentence for what is missing."""
    if kind not in KINDS:
        raise ValueError("Not a kind of mail account")
    host, port = KINDS[kind] or (" ".join(str(host or "").split()), port or 587)
    if not host or any(c in host for c in " /@$"):
        raise ValueError("The mail server needs an address")
    return SmtpConfig(host=host, port=port, username=address, password=password, from_address=address, ssl=port == 465,
                      starttls=port != 465 and host.lower() not in _HERE, timeout=_TIMEOUT)


def state(config: Any) -> dict:
    """What is set up, as the form has it, without the password."""
    if not is_set_up(config):
        return {"set_up": False}
    smtp = config.reports.smtp
    kind = next((k for k, v in KINDS.items() if v and v[0] == str(smtp.host).lower()), "other")
    return {"set_up": True, "kind": kind, "address": smtp.from_address or smtp.username, "host": smtp.host, "port": smtp.port}


def keep(project_dir: Path, smtp: Any) -> None:
    """Every e-mail goes through ``smtp`` from now on. The rest of project.yml stays as it is."""
    from havn import yamlio

    set_secret(project_dir, PASSWORD, smtp.password)
    values = {"host": smtp.host, "port": smtp.port, "username": smtp.username, "password": f"${{{PASSWORD}}}", "from": smtp.from_address,
              "starttls": smtp.starttls, "ssl": smtp.ssl}
    with yamlio.edit_yaml(Path(project_dir) / "project.yml") as raw:
        kept = yamlio.ensure_map(yamlio.ensure_map(raw, "reports"), "smtp")
        for key in _KEYS:
            yamlio.set_value(kept, key, values[key])


def forget(project_dir: Path) -> None:
    """No e-mail is sent from here any more."""
    from havn import yamlio

    with yamlio.edit_yaml(Path(project_dir) / "project.yml") as raw:
        yamlio.delete_key(raw, "reports", "smtp")
    delete_secret(project_dir, PASSWORD)


def trial(smtp: Any, to: str, company: str, locale: str) -> str | None:
    """Send a trial to ``to``. What went wrong, in one of the sentences below, or None when it was taken."""
    from havn.engine.reports import RenderedReport, header_text, send_email
    from havn.engine.wizard.copy import t

    said = t("mail.trial", locale, company=company)
    try:
        send_email(RenderedReport(subject=header_text(t("mail.trial_subject", locale, company=company))[:250],
                                  text=said, html=f"<p>{html.escape(said)}</p>"), [to], smtp)
    except Exception as e:  # noqa: BLE001 - told to whoever asked
        # The type only: a mail server can repeat what it was sent.
        logger.warning("A trial e-mail was not sent: %s", error_place(e))
        return problem(e)
    return None


def problem(e: Exception) -> str:
    """What went wrong with an e-mail, for somebody who can do something about it."""
    if isinstance(e, smtplib.SMTPAuthenticationError):
        return "The mail server did not take the address and the password"
    if isinstance(e, (smtplib.SMTPRecipientsRefused, smtplib.SMTPSenderRefused)):
        return "The mail server did not take the e-mail address"
    if isinstance(e, socket.gaierror):
        return "There is no mail server at that address"
    if isinstance(e, (ssl.SSLError, smtplib.SMTPNotSupportedError)):
        return "The mail server does not offer a secure connection there"
    if isinstance(e, (smtplib.SMTPConnectError, smtplib.SMTPServerDisconnected, OSError)) and not isinstance(e, smtplib.SMTPResponseException):
        return "The mail server did not answer"
    return "The mail server did not take the e-mail"
