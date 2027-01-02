"""The addresses of the simple view, one file per subject."""

from __future__ import annotations

from fastapi import APIRouter

from havn.server.routes.simple import (
    answers,
    by_hand,
    cash,
    dashboards,
    exports,
    held_against,
    home,
    matching,
    morning,
    moved,
    notes,
    report_vouchers,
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
    matching,
    cash,
    by_hand,
    sources,
    settings,
    notes,
    dashboards,
    exports,
    moved,
    reports,
    report_vouchers,
    held_against,
):
    router.include_router(part.router)
