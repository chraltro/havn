"""Settings for the backup every night."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from havn.server.deps import clear_config_cache, get_project_dir, log_audit_shared, require_permission
from havn.together import nightly_backup

router = APIRouter()


class NightlySettings(BaseModel):
    nightly: bool
    at: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    keep: int = Field(ge=1, le=365)


@router.get("/api/backup/nightly")
def nightly_status(request: Request) -> dict:
    """The nightly backup: on or off, when, how many are kept, and why the last one was skipped."""
    require_permission(request, "read")

    return nightly_backup.status()


@router.put("/api/backup/nightly")
def set_nightly(request: Request, body: NightlySettings) -> dict:
    """Change the nightly backup, in ``backup:`` in project.yml. Administrators."""
    user = require_permission(request, "manage_users")
    if user.get("agent"):
        raise HTTPException(403, "An administrator changes this")
    from havn import yamlio

    try:
        with yamlio.edit_yaml(get_project_dir() / "project.yml") as raw:
            section = yamlio.ensure_map(raw, "backup")
            for name, value in body.model_dump().items():
                yamlio.set_value(section, name, value)
    except yamlio.YamlLoadError as e:
        raise HTTPException(400, f"project.yml cannot be read, so nothing was changed: {e}")
    clear_config_cache()
    log_audit_shared(
        user=user["username"], action="config_change", resource="backup",
        detail=f"nightly at {body.at}, {body.keep} kept" if body.nightly else "nightly off",
        ip_address=request.client.host if request.client else None,
    )
    return nightly_backup.status()
