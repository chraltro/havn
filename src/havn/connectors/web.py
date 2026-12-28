"""Opening an address with a key in the headers."""

from __future__ import annotations

from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

#: Sent along to another host. Everything else can hold a key.
_ANYWHERE = {"accept", "accept-encoding", "accept-language", "content-type", "user-agent"}


def _origin(url: str) -> tuple[str, str | None, int | None]:
    parts = urlsplit(url)
    return parts.scheme, parts.hostname, parts.port or {"http": 80, "https": 443}.get(parts.scheme)


class _KeyStaysHome(HTTPRedirectHandler):
    """urllib repeats every header, the key too, at whatever address a redirect names."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None:
            old, to = _origin(req.full_url), _origin(newurl)
            upgraded = old[1] == to[1] and old[0::2] == ("http", 80) and to[0::2] == ("https", 443)
            if old != to and not upgraded:
                new.headers = {k: v for k, v in new.headers.items() if k.lower() in _ANYWHERE}
        return new


def retry_after(headers: Any, attempt: int) -> float:
    """Seconds to wait after a refusal: what the service asks for, or 1, 2, 4... At most two minutes."""
    asked = (headers.get("Retry-After") or "").strip()
    try:
        wait = float(asked)
    except ValueError:
        wait = 2.0 ** attempt
        try:
            wait = (parsedate_to_datetime(asked) - datetime.now(timezone.utc)).total_seconds()
        except (TypeError, ValueError):
            pass
    return round(min(max(wait, 0.0), 120.0), 1)


def open_url(request: Request, timeout: float) -> Any:
    """``urllib.request.urlopen``, except that the headers stay with the host they were given for."""
    return build_opener(_KeyStaysHome).open(request, timeout=timeout)
