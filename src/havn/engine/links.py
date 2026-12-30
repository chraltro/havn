"""The links that show an answer, a dashboard or a report to somebody without havn.

havn by itself makes none: it answers only on its own computer. A part that
does (:mod:`havn.parts`) has a class of its own in place of :class:`NoLinks`,
and is told here when what a link shows is deleted or put back.
"""
from __future__ import annotations

from typing import Any

from havn import parts


class NoLinks:
    def choices(self) -> dict:
        """Whether links can be made here, and for how many days: ``{"enabled", "days"}``."""
        return {"enabled": False, "days": []}

    def on(self) -> bool:
        """Whether this workspace has links at all."""
        return False

    def to_answer(self, conn: Any, slug: str) -> list[dict]:
        """The links to an answer that work, each with its ``view_count``."""
        return []

    def to_report(self, conn: Any, report_id: str) -> list[dict]:
        """Every link there has been to a prepared report, the newest first."""
        return []

    def run_as(self, conn: Any, dashboard_id: str) -> list[tuple[str | None, str]]:
        """``(role, what the link is called)`` for each link that reads a dashboard as somebody else than its reader."""
        return []

    def stop(self, conn: Any, slug: str, by: str) -> list[str]:
        """An answer is deleted: its links open nothing. Returns those that worked until now, for :meth:`revive`."""
        return []

    def revive(self, conn: Any, ids: list[str]) -> None:
        """The answer was put back, and the links :meth:`stop` returned work again."""

    def dashboard_deleted(self, conn: Any, dashboard_id: str) -> None:
        """The dashboard is gone, and what is known of its links goes too."""

    def report_deleted(self, conn: Any, report_id: str) -> None:
        """The same for a prepared report."""


_NONE = NoLinks()


def _asked() -> NoLinks:
    return parts.the("links") or _NONE


def choices() -> dict:
    return _asked().choices()


def on() -> bool:
    return _asked().on()


def to_answer(conn: Any, slug: str) -> list[dict]:
    return _asked().to_answer(conn, slug)


def to_report(conn: Any, report_id: str) -> list[dict]:
    return _asked().to_report(conn, report_id)


def run_as(conn: Any, dashboard_id: str) -> list[tuple[str | None, str]]:
    return _asked().run_as(conn, dashboard_id)


def stop(conn: Any, slug: str, by: str) -> list[str]:
    return _asked().stop(conn, slug, by)


def revive(conn: Any, ids: list[str]) -> None:
    _asked().revive(conn, ids)


def dashboard_deleted(conn: Any, dashboard_id: str) -> None:
    _asked().dashboard_deleted(conn, dashboard_id)


def report_deleted(conn: Any, report_id: str) -> None:
    _asked().report_deleted(conn, report_id)
