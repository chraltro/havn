"""The addresses of the simple view, one file per subject."""

from __future__ import annotations

from fastapi import APIRouter

from havn.server.routes.simple import (
    answers,
    by_hand,
    dashboards,
    exports,
    home,
    morning,
    moved,
    notes,
    reports,
    rows,
    settings,
    sources,
)

router = APIRouter()
for part in (
    answers,
    home,
    rows,
    morning,
    by_hand,
    sources,
    settings,
    notes,
    dashboards,
    exports,
    moved,
    reports,
):
    router.include_router(part.router)
