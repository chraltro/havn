"""Who a governed read is for."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class Viewer:
    """The identity masking and row policies are evaluated against.

    ``attributes`` are the admin-managed key/value pairs stored with the user
    (``{"region": "north"}``), read by row-policy filters via ``havn_attr``.
    """

    username: str
    role: str
    attributes: dict[str, Any] = field(default_factory=dict, hash=False, compare=False)
    #: Set by the simple view's own routes and jobs only: the masks made there
    #: (``origin`` ``simple_view``) say what a language model may see, not what
    #: the people reading its pages may. A surface that does not say so masks.
    simple_view: bool = False
    #: A person reads it on a page of the simple view, or somebody has a link. A
    #: column that is hidden from everybody there is masked, and no role is exempt.
    on_page: bool = False
    #: A coding agent is reading: no role is exempt from a mask.
    agent: bool = False
    #: Whoever it is read for, where that is somebody else: their row policies hold too.
    behalf: "Viewer | None" = None

    @property
    def is_admin(self) -> bool:
        """Whether havn's own tables (users, tokens, the log of who did what) are open. Never to an agent."""
        return self.role == "admin" and not self.agent

    @property
    def sees_internal(self) -> bool:
        """Whether a query may read havn's own tables. An account locked to the simple view may not:
        its lock keeps it to the simple view's pages, and a door for outside tools must not give it more."""
        from havn.engine.wizard.access import is_simple_only

        return self.is_admin and not is_simple_only({"attributes": self.attributes})

    def cache_key(self) -> tuple:
        """Everything that can change what this viewer sees."""
        attrs = tuple(sorted((str(k), repr(v)) for k, v in (self.attributes or {}).items()))
        return (self.username, self.role, attrs, self.simple_view, self.on_page, self.agent,
                self.behalf.cache_key() if self.behalf else None)


def on_page(user: dict) -> dict:
    """``user`` as somebody reading the simple view's pages: with what is hidden from everybody there masked."""
    return {**user, "simple_view": True, "on_page": True}


def unmasked(user: dict) -> dict:
    """``user`` with every mask made in the simple view off, for what havn works out itself and for an
    administrator who has asked to see the hidden values. Nothing read this way may reach a page unchecked."""
    return {**user, "simple_view": True, "on_page": False}


#: Set for the CLI of a coding agent that havn starts, and so for every ``havn`` command the agent runs.
AGENT_ENV = "HAVN_AGENT"
#: The server that agent belongs to, and what its commands sign in with there:
#: a credential that can read, as the person using the sidebar, for as long as
#: one answer takes (server/agent_access.py).
AGENT_URL_ENV = "HAVN_AGENT_URL"
AGENT_TOKEN_ENV = "HAVN_AGENT_TOKEN"
#: What those commands, and the MCP server, send with a query to the running
#: server. It can only take away, so anybody may send it.
AGENT_HEADER = "X-Havn-Agent"


def run_by_agent() -> bool:
    import os

    return bool(os.environ.get(AGENT_ENV))


def viewer_from_user(user: dict | Viewer | None) -> Viewer:
    """Build a Viewer from the dict ``_require_permission`` returns."""
    if isinstance(user, Viewer):
        return user
    if not user:
        return Viewer(username="anonymous", role="viewer", attributes={})
    attrs = user.get("attributes") or {}
    if not isinstance(attrs, dict):
        attrs = {}
    return Viewer(
        username=str(user.get("username") or "anonymous"),
        role=str(user.get("role") or "viewer"),
        attributes=dict(attrs),
        simple_view=user.get("simple_view") is True,
        on_page=user.get("on_page") is True,
        agent=user.get("agent") is True,
        behalf=viewer_from_user(user["behalf"]) if user.get("behalf") else None,
    )
