"""What a flow may ask of its surroundings.

Flows live in the engine and must not import the server, yet the warehouse
work they start has to go through the server's own paths: the shared write
connection, the run gate, the run history, the server's verification. A
:class:`Runtime` is that seam. ``havn.server.wizard_runtime`` implements it
for ``havn serve``; tests implement it with plain connections.
"""

from __future__ import annotations

from contextlib import AbstractContextManager
from pathlib import Path
from typing import Any, Callable


class GateBusyError(RuntimeError):
    """The run gate stayed busy for longer than a flow is willing to wait."""


class Runtime:
    """Base class; every method is overridden by an implementation."""

    project_dir: Path

    def config(self) -> Any:
        """The loaded project configuration (``ProjectConfig``)."""
        raise NotImplementedError

    def write_cursor(self) -> AbstractContextManager:
        """A cursor on the server's shared write connection."""
        raise NotImplementedError

    def read_cursor(self) -> AbstractContextManager:
        """A read cursor, or None (inside the context) without a warehouse."""
        raise NotImplementedError

    def provider(self, tier: str):
        """The language model provider for ``router`` or ``builder``."""
        from havn.engine.wizard.config import provider_for

        return provider_for(tier, self.config())

    def run_script(self, rel_path: str, user: dict) -> dict | None:
        """Run an ingest script through the run gate and wait for it.

        Returns None at once when the run gate is busy (the job retries), else
        ``{"status": "success"|"error", "error": str|None, "failed": [...]}``.
        """
        raise NotImplementedError

    def run_transform(self, targets: list[str]) -> dict | None:
        """Build exactly ``targets`` through the run gate and wait for it.

        Returns None when the gate is busy, else the shape of :meth:`run_script`
        with the failed model names.
        """
        raise NotImplementedError

    def run_exclusive(self, label: str, body: Callable[[], dict]) -> dict | None:
        """Run ``body()`` through the run gate, so no load or build runs meanwhile, and wait for it.

        Returns None when the gate is busy, else what ``body`` returned, or the
        error shape of :meth:`run_script` when it raised.
        """
        raise NotImplementedError

    def verify(self, cs_id: str, role: str):
        """Verify change set ``cs_id`` and return it with its report."""
        raise NotImplementedError

    def invalidate(self) -> None:
        """Drop cached project state after files changed (models, config)."""
