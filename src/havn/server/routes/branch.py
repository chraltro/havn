"""Branch warehouse routes: the current branch's data, its build and its diff."""

from __future__ import annotations

import logging
import threading

import duckdb
from fastapi import APIRouter, Body, HTTPException, Request
from pydantic import BaseModel, Field

from havn.engine.branches import (
    BranchError,
    branch_status,
    branch_summary,
    build_branch,
    choose,
    diff_branch,
    format_markdown,
    list_branch_warehouses,
    numbers_from,
)
from havn.engine.defer import DeferError
from havn.engine.main_code import NoMainCode
from havn.server.deps import (
    DETAILS_KEPT_BACK,
    branch_sync_state,
    clear_config_cache,
    code_that_starts,
    counts_withheld_from,
    get_auth_enabled,
    get_backend,
    get_config,
    get_project_dir,
    get_write_queue,
    relation_is_governed,
    require_permission,
    reset_shared_conn,
    switch_blocker,
    sync_branch_warehouse,
)
from havn.server.routes.models import samples_withheld_from

logger = logging.getLogger("havn.server")

router = APIRouter()

# One branch build at a time per server: two would race on the same file.
_build_lock = threading.Lock()


class BranchBuildRequest(BaseModel):
    force: bool = False
    prune: bool = True
    plan: bool = False


class BranchDiffRequest(BaseModel):
    models: list[str] | None = Field(default=None, max_length=500)
    full: bool = False


def branch_payload(config) -> dict:
    """What every branch response carries: the resolution and the server's sync state."""
    return {**branch_summary(config), "server": branch_sync_state(), "sign_in": get_auth_enabled(),
            "starts": what_starts()}


def _cursor_or_memory():
    """A cursor on the branch warehouse, or an empty connection before it exists."""
    if get_backend().exists():
        return get_write_queue().cursor()
    return duckdb.connect()


@router.get("/api/branch")
def get_branch(request: Request) -> dict:
    """The checked-out branch and its warehouse. Cheap: the UI polls it."""
    require_permission(request, "read")
    sync_branch_warehouse(force=True)
    return branch_payload(get_config())


@router.get("/api/branch/numbers")
def get_branch_numbers(request: Request) -> dict:
    """Which branch the tables come from, and which of them the main branch would build otherwise."""
    user = require_permission(request, "read")

    config = get_config()
    conn = _cursor_or_memory()
    try:
        info = numbers_from(config, conn)
    finally:
        conn.close()
    if user.get("agent"):
        for table in info["unlike_built"]:
            table["by"] = None
    return {**info, "warehouse": config.database.path, "sign_in": get_auth_enabled(), "starts": what_starts()}


def what_starts() -> dict:
    """What a job that starts by itself would run: ``{branch, error}``, ``branch`` None for the folder as it is."""
    try:
        code = code_that_starts()
    except NoMainCode as e:
        return {"branch": None, "error": str(e)}
    return {"branch": code.branch if code.from_main else None, "error": None}


class BranchChoice(BaseModel):
    enabled: bool


@router.put("/api/branch/own-warehouse")
def put_branch_choice(request: Request, req: BranchChoice) -> dict:
    """Give each branch a warehouse of its own from now on, or keep one for all."""
    require_permission(request, "write")

    blocker = switch_blocker(1)
    if blocker:
        raise HTTPException(409, f"Wait until it is finished: {blocker}")
    before = get_config().database.path
    try:
        choose(get_project_dir(), req.enabled)
    except (OSError, ValueError) as e:
        raise HTTPException(400, f"project.yml could not be changed: {e}") from e
    clear_config_cache()
    config = get_config()
    if config.database.path != before:
        reset_shared_conn()
    return branch_payload(config)


@router.get("/api/branch/status")
def get_branch_status(request: Request) -> dict:
    """What is built on the branch, what is read from the base, what is stale."""
    require_permission(request, "read")

    config = get_config()
    if not config.branch.active:
        return branch_payload(config)
    conn = _cursor_or_memory()
    try:
        info = branch_status(conn, config)
    finally:
        conn.close()
    return {**info, "server": branch_sync_state()}


@router.post("/api/branch/build")
def post_branch_build(
    request: Request,
    req: BranchBuildRequest = Body(default_factory=BranchBuildRequest),
) -> dict:
    """Build what the branch changed, deferring everything else to the base."""
    require_permission(request, "execute")

    config = get_config()
    if not config.branch.active:
        raise HTTPException(400, f"Not on a branch warehouse: {config.branch.reason}")
    if not _build_lock.acquire(blocking=False):
        raise HTTPException(409, "A branch build is already running")
    try:
        cursor = get_write_queue().cursor()
        try:
            result = build_branch(
                cursor, config, force=req.force, prune=req.prune, dry_run=req.plan,
            )
        finally:
            cursor.close()
    except (BranchError, DeferError) as e:
        raise HTTPException(400, str(e)) from e
    finally:
        _build_lock.release()
    return result


@router.post("/api/branch/diff")
def post_branch_diff(
    request: Request,
    req: BranchDiffRequest = Body(default_factory=BranchDiffRequest),
) -> dict:
    """Row-level and schema diff of the branch's models against the base."""
    user = require_permission(request, "read")

    config = get_config()
    if not config.branch.active:
        raise HTTPException(400, f"Not on a branch warehouse: {config.branch.reason}")
    conn = _cursor_or_memory()
    try:
        report = diff_branch(conn, config, models=req.models, full=req.full)
        # Sample rows are raw model output (the diff runs ungoverned), so,
        # like /api/diff, they are withheld from a user that masking or row
        # policies apply to on that model -- in the JSON and the markdown.
        uncounted = counts_withheld_from(user, conn)
        for entry in report.get("models", []):
            withheld = samples_withheld_from(user, conn, entry.get("model"), relation_is_governed)
            entry["samples_withheld"] = withheld
            if withheld:
                entry["sample_added"] = []
                entry["sample_removed"] = []
                entry["sample_modified"] = []
                entry["sample_before"] = []
                if entry.get("error"):
                    entry["error"] = DETAILS_KEPT_BACK
            entry["counts_withheld"] = uncounted(entry.get("model"))
            if entry["counts_withheld"]:
                entry.update(before=None, after=None, added=None, removed=None, modified=None, changed_columns=[], key_problem=None)
    except (BranchError, DeferError) as e:
        raise HTTPException(400, str(e)) from e
    finally:
        conn.close()
    return {**report, "markdown": format_markdown(report)}


@router.get("/api/branch/list")
def get_branch_list(request: Request) -> list[dict]:
    """Branch warehouses on disk and the git state of each branch."""
    require_permission(request, "read")

    return list_branch_warehouses(get_config())
