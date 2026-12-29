"""Sending e-mail through the mail server in ``reports.smtp`` of project.yml.

Reports and alerts use the same one. What goes wrong is told in words that
say what to change, never with the password.
"""

from __future__ import annotations

import re
import smtplib
import socket
import ssl
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from typing import Any

ADDRESS = re.compile(r"[^@\s<>,;\"]+@[^@\s<>,;\"]+\.[^@\s<>,;\"]+")


class MailError(ValueError):
    """The mail could not be sent, with what to do about it."""


def is_set_up(smtp: Any) -> bool:
    return bool(smtp is not None and getattr(smtp, "host", None) and (smtp.from_address or smtp.username))


def _filled(value: str | None, what: str) -> str | None:
    missing = re.search(r"\$\{(\w+)\}", value or "")
    if missing:
        raise MailError(f"{what} references ${{{missing[1]}}}, which is not set in .env")
    return value or None


def new_message(subject: str, to: list[str], smtp: Any) -> EmailMessage:
    """An e-mail from the project's sender, without its text."""
    if not getattr(smtp, "host", None):
        raise MailError("Email is not configured: set reports.smtp.host in project.yml, or fill in Settings, Alerts")
    sender = _filled(smtp.from_address or smtp.username, "reports.smtp.from")
    if not sender:
        raise MailError("Set reports.smtp.from in project.yml, the address the mail comes from")
    msg = EmailMessage()
    msg["Subject"] = " ".join(subject.split())[:250]
    msg["From"] = sender
    msg["To"] = ", ".join(to)
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain="havn.local")
    return msg


def send(msg: EmailMessage, smtp: Any) -> None:
    """Hand ``msg`` to the project's mail server."""
    host = _filled(smtp.host, "reports.smtp.host")
    username = _filled(smtp.username, "reports.smtp.username")
    password = _filled(smtp.password, "reports.smtp.password")
    timeout = smtp.timeout or 30
    port = smtp.port or (465 if smtp.ssl else 587)
    client = None
    try:
        if smtp.ssl:
            client = smtplib.SMTP_SSL(host, port, timeout=timeout, context=ssl.create_default_context())
        else:
            client = smtplib.SMTP(host, port, timeout=timeout)
        client.ehlo()
        if not smtp.ssl and smtp.starttls:
            client.starttls(context=ssl.create_default_context())
            client.ehlo()
        if username and password:
            client.login(username, password)
        client.send_message(msg)
    except (OSError, smtplib.SMTPException) as e:
        raise MailError(_said(e, host, port)) from e
    finally:
        if client is not None:
            try:
                client.quit()
            except Exception:
                pass


def _said(e: Exception, host: str | None, port: int) -> str:
    where = f"{host}, port {port}"
    if isinstance(e, smtplib.SMTPAuthenticationError):
        return f"{host} did not accept the user name or the password"
    if isinstance(e, smtplib.SMTPRecipientsRefused):
        return f"{host} does not take mail to {', '.join(e.recipients)}"
    if isinstance(e, smtplib.SMTPSenderRefused):
        return f"{host} does not take mail from {e.sender}"
    if isinstance(e, smtplib.SMTPNotSupportedError):
        return f"{where} does not offer what was asked for: {e}. Try another kind of encryption"
    if isinstance(e, ssl.SSLCertVerificationError):
        return f"The certificate of {host} cannot be trusted: {e.verify_message}"
    if isinstance(e, ssl.SSLError):
        return f"{where} does not speak this kind of encryption. Port 587 is usually STARTTLS, and 465 TLS"
    if isinstance(e, socket.gaierror):
        return f"There is no server called {host}"
    if isinstance(e, TimeoutError):
        return f"{where} did not answer"
    if isinstance(e, ConnectionRefusedError):
        return f"Nothing answers at {where}"
    return f"{where} said: {e}"
