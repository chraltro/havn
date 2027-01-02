"""Users who may only use the simple view.

Connecting a source needs an admin of the workspace, and an admin's token can
also run scripts on the server through the engineer view. The attribute
``simple_only`` takes that part away: the server answers such a user on the
paths below and nowhere else. A path that is not listed is refused, so a new
endpoint is closed to them until someone lists it here.
"""

from __future__ import annotations

from havn.engine.no_python import is_no_python
from havn.engine.people import has_permission

ATTRIBUTE = "simple_only"

_PATHS = frozenset({
    "/simple", "/favicon.svg", "/favicon.ico", "/apple-touch-icon.png", "/logo.svg",
    "/api/auth/login", "/api/auth/me", "/api/auth/status", "/api/health", "/odata", "/api/judgements",
    # That the numbers are from a backup somebody went back to is told to everybody.
    "/api/backup/restored",
})
_PREFIXES = (
    "/simple/", "/assets/", "/api/simple/", "/api/wizard/",
    # The simple view sends its users on to Power BI, Tableau and Excel. These
    # only read, through the query layer, and havn's own tables stay closed
    # to such a user there (Viewer.sees_internal).
    "/api/bi/", "/odata/",
    # The rows that wait for a judgement are a page of the simple view too. Each of these asks for its own permission,
    # and only names rows and columns: none takes SQL.
    "/api/judgements/",
    # Someone signed in may open a public dashboard link, as anyone else can. The
    # routes themselves refuse such a user a link that needs an account.
    "/api/published/",
)


def is_simple_only(user: dict | None) -> bool:
    """Whether ``user`` is locked to the simple view. ``"true"`` typed as text counts: it was meant to lock."""
    value = ((user or {}).get("attributes") or {}).get(ATTRIBUTE)
    return str(value).strip().lower() in ("true", "1")


def simple_only_may_open(path: str) -> bool:
    return path in _PATHS or path.startswith(_PREFIXES)


#: The dashboard setting an engineer turns on to show a dashboard to those locked to the simple view.
SHOWN_SETTING = "show_in_simple"


def may_open_dashboard(d: dict, user: dict | None) -> bool:
    """Whether ``user`` sees ``d`` here. Someone locked to the simple view gets the dashboards that hold an
    answer, were made here or were set to show here, and not what engineers keep for themselves."""
    if d["is_template"]:
        return False
    settings = d["settings"]
    return not is_simple_only(user) or bool(settings.get("simple")) or settings.get(SHOWN_SETTING) is True or any(
        (w.get("source") or "sql") == "answer" for w in d["widgets"])


#: Connecting a system stores a password or a key for it on the server.
CONNECT_PERMISSIONS = ("write", "execute", "manage_secrets", "manage_users")


def may_connect(user: dict | None) -> bool:
    """Whether ``user`` may connect systems, and change every source. Others may upload files of their own."""
    return all(has_permission((user or {}).get("role", ""), p) for p in CONNECT_PERMISSIONS) and not is_no_python(user or {})


def is_own_file(entry: dict | None, user: dict | None) -> bool:
    """Whether the source ``entry`` is a file that ``user`` uploaded, and may replace or take away again."""
    user = user or {}
    return bool(entry) and entry.get("connector") == "spreadsheet" and bool(entry.get("added_by")) and \
        entry["added_by"] == user.get("username") and all(has_permission(user.get("role", ""), p) for p in ("write", "execute"))
