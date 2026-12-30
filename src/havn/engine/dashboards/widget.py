"""Reading a widget as it is stored."""

from __future__ import annotations

from typing import Any


def config_of(widget: dict | None) -> dict[str, Any]:
    """The widget's own settings. Most widgets have a few, and an old one may have none at all."""
    return (widget or {}).get("config") or {}
