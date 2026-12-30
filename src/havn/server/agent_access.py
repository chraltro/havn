"""What the sidebar's coding agent signs in to this server with.

A credential is made when the user sends a message and dies when the answer is
finished, kept in this process's memory alone. It stands for that user's own
session: a new password, a lost role or a removed account ends it too. It opens the
addresses listed here and no other, so a new endpoint is closed to the agent
until someone lists it, and what it reads is read as a coding agent: no role is
exempt from a mask, and havn's own tables stay shut.
"""

from __future__ import annotations

import re
import secrets
import threading
from functools import cache

from havn import parts
from havn.engine import people
from havn.engine.people import LOCAL_ADMIN, has_permission
from havn.engine.wizard.access import is_simple_only

PREFIX = "havn_agent_"

_lock = threading.Lock()
#: credential -> (the user's own token, their name); both "" / "local" without sign-in.
_live: dict[str, tuple[str, str]] = {}

#: What the agent may read. Not here, on purpose: users, tokens, secrets, the
#: audit log, share links (their address is the key), settings of the server,
#: files (it has the project), query plans (they carry values), and anything that
#: starts work.
_READABLE = (
    "/api/health",
    "/api/overview", "/api/environment", "/api/branch", "/api/branch/status",
    "/api/tables", "/api/tables/{s}/{t}", "/api/tables/{s}/{t}/sample", "/api/tables/{s}/{t}/profile",
    "/api/dag", "/api/dag/full", "/api/dag/orchestration",
    "/api/lineage", "/api/lineage/{m}", "/api/impact/{m}", "/api/rename/references",
    "/api/models", "/api/models/workbench", "/api/models/{m}/columns", "/api/models/{m}/explain",
    "/api/docs/markdown", "/api/docs/structured", "/api/macros", "/api/packages",
    "/api/seeds", "/api/sources", "/api/sources/freshness", "/api/exposures",
    "/api/semantic/metrics",
    "/api/history", "/api/history/runs", "/api/history/runs/{id}", "/api/history/runs/{id}/comparison",
    "/api/jobs", "/api/jobs/{j}", "/api/jobs/{j}/plan", "/api/jobs/{j}/history",
    "/api/job-runs", "/api/job-runs/{id}", "/api/step-preview/{s}/{t}",
    "/api/scheduler", "/api/scheduler/history", "/api/live/status",
    "/api/freshness", "/api/profiles", "/api/profiles/{m}", "/api/assertions", "/api/assertions/{m}",
    "/api/contracts", "/api/contracts/history", "/api/contracts/{m}/history", "/api/unit-tests",
    "/api/anomalies", "/api/anomalies/watched", "/api/anomalies/{m}", "/api/anomalies/{m}/history",
    "/api/perf/summary", "/api/perf/slowest", "/api/perf/trend", "/api/perf/regressions", "/api/perf/advice",
    "/api/perf/runs/{id}/critical-path",
    "/api/dashboards", "/api/dashboards/{d}",
    "/api/wiki", "/api/wiki/{slug}", "/api/wiki/search/{q}",
)
#: Questions that need a body: read-only SQL and metrics, both governed.
_ASKABLE = ("/api/query", "/api/query/explain", "/api/semantic/query")


def readable() -> tuple[str, ...]:
    """The addresses the agent may read, with those of the parts that are installed."""
    return _READABLE + tuple(address for part in parts.every() for address in part.agent_reads)


@cache
def _is_readable() -> re.Pattern[str]:
    return re.compile("|".join(re.sub(r"\{\w+\}", "[^/]+", re.escape(p).replace(r"\{", "{").replace(r"\}", "}"))
                               for p in readable()))


def may_open(method: str, path: str) -> bool:
    if method in ("GET", "HEAD"):
        return _is_readable().fullmatch(path) is not None
    return method == "POST" and path in _ASKABLE


def issue(user_token: str, user: dict) -> str:
    credential = PREFIX + secrets.token_urlsafe(32)
    with _lock:
        _live[credential] = (user_token, str(user.get("username") or ""))
    return credential


def revoke(credential: str) -> None:
    with _lock:
        _live.pop(credential, None)


def is_agent_credential(token: str) -> bool:
    return token.startswith(PREFIX)


def user_for(credential: str) -> dict | None:
    """The user behind a live credential, marked as an agent that may only read; None when it, or their session, has ended."""
    from havn.server import deps

    with _lock:
        known = _live.get(credential)
    if known is None:
        return None
    user_token, username = known
    if deps.get_auth_enabled():
        user = people.by_token(user_token) if user_token else None
    else:
        user = LOCAL_ADMIN
    if user is None or user.get("username") != username:
        return None
    if not has_permission(user.get("role", ""), "write") or is_simple_only(user):
        return None
    return {**user, "agent": True, "agent_session": True}


def bearer(request) -> str:
    """The agent credential a request carries, or ""."""
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    return token if scheme == "Bearer" and is_agent_credential(token) else ""
