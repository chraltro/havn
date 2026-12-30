"""An administrator looks at a page of the simple view as somebody else sees it.

The browser says so in a header, with the administrator's own token. The page
is then read with the other person's role and attributes, or with a role alone.
Only what a reader's page reads is open, so nothing can be started or changed
on the way, and an address that is not listed is refused. An administrator
could read all of it already: the header can only take away.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from urllib.parse import unquote

from havn.engine.audit import log_audit
from havn.engine.database import ensure_meta_table
from havn.engine.wizard.access import is_simple_only
from havn.together.auth import list_users

logger = logging.getLogger("havn.server")

HEADER = "X-Havn-View-As"
#: What somebody who may not is told, and what the page says to an address that is not listed here.
NOT_YOURS = "Only an administrator can see havn as somebody else"
CLOSED = "You are looking at havn as somebody else sees it. Nothing can be changed here."

_ROLES = ("viewer", "editor")
_READABLE = re.compile(
    r"/api/auth/(me|status)|/api/health"
    r"|/api/simple/(config|home|moved|dashboards|reports)"
    r"|/api/simple/answers/[^/]+(/drill|/refresh)?"
    r"|/api/simple/dashboards/[^/]+(/refresh)?"
    r"|/api/simple/reports/(?!new$)[^/]+"
)
#: One line in the audit log per administrator and person for as long as this, and not one per request.
_LOG_AGAIN_AFTER_S = 600
_logged: dict[tuple[str, str], float] = {}
_lock = threading.Lock()


def asked(request) -> str:
    """Whom the request wants to be seen as: ``role:viewer`` or ``user:kari``, or "". Written as in an address, since a
    header holds no letter outside Latin-1."""
    return unquote(request.headers.get(HEADER, "")).strip()


def may_open(method: str, path: str) -> bool:
    return method in ("GET", "HEAD") and _READABLE.fullmatch(path) is not None


def may_ask(user: dict | None) -> bool:
    """Whether ``user`` may see pages as somebody else. Not a program or an agent signed in for them."""
    return bool(user) and user.get("role") == "admin" and not user.get("agent") and not is_simple_only(user)


def user_for(said: str, admin: dict, conn) -> dict | None:
    """The user to read as, marked with who is looking. None when there is nobody like that."""
    kind, _, name = said.partition(":")
    if kind == "role" and name in _ROLES:
        # Not the name of a person, so no rule that is for one person is met.
        found: dict | None = {"username": f"role:{name}", "role": name, "display_name": "", "attributes": {}}
    elif kind == "user":
        ensure_meta_table(conn)
        found = next(({k: u[k] for k in ("username", "role", "display_name", "attributes")}
                      for u in list_users(conn) if u["username"] == name), None)
    else:
        found = None
    if found is None:
        return None
    _log(admin["username"], said, conn)
    return {**found, "viewed_by": admin["username"]}


def _log(admin: str, said: str, conn) -> None:
    now = time.monotonic()
    with _lock:
        before = _logged.get((admin, said))
        if before is not None and now - before < _LOG_AGAIN_AFTER_S:
            return
        _logged[(admin, said)] = now
    try:
        log_audit(conn, user=admin, action="view_as", resource=said, detail="read pages of the simple view")
    except Exception:  # noqa: BLE001 - looking must not fail because the log did
        logger.warning("Could not log that %s looked as %s", admin, said, exc_info=True)
