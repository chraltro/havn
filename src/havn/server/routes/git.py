"""Git operations endpoints."""

from __future__ import annotations

import logging
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from havn.server.deps import PageLimit, _get_auth_enabled, _get_project_dir, _require_permission

router = APIRouter()
logger = logging.getLogger("havn.server")


# --- Pydantic models ---


class StageRequest(BaseModel):
    files: list[str] = Field(..., min_length=1)


class UnstageRequest(BaseModel):
    files: list[str] = Field(..., min_length=1)


class CommitRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=5000)


class UndoRequest(BaseModel):
    commit: str = Field(..., min_length=4, max_length=64)


class PullRequest(BaseModel):
    remote: str = "origin"
    branch: str | None = None


class PushRequest(BaseModel):
    remote: str = "origin"
    branch: str | None = None


class CreateBranchRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=250)
    checkout: bool = True


class CheckoutRequest(BaseModel):
    branch: str = Field(..., min_length=1, max_length=250)


class StashRequest(BaseModel):
    message: str | None = None


class DiscardRequest(BaseModel):
    files: list[str] = Field(..., min_length=1)


# --- Read endpoints ---


def _mark_masked(project_dir: Path, files: list[dict]) -> None:
    """``masked`` on each file that a masked table was loaded from: it holds the values the mask hides."""
    from havn.engine.governance.catalog import get_snapshot
    from havn.engine.governance.raw_files import CODE_SUFFIXES, raw_files
    from havn.engine.governance.viewer import Viewer
    from havn.server.routes.files import _reading

    data = [f for f in files if f["status"] != "D" and Path(f["path"]).suffix.lower() not in CODE_SUFFIXES]
    if not data:
        return
    try:
        with _reading() as conn:
            if conn is None:
                return
            # Whoever reads the repository is nobody a mask leaves out.
            behind = {str(p) for p in raw_files(get_snapshot(conn, project_dir).for_viewer(Viewer("", "")), project_dir)}
    except Exception:  # noqa: BLE001 - the list of changes is shown without the notes
        logger.debug("The files behind masked tables could not be read", exc_info=True)
        return
    for f in data:
        if str((project_dir / f["path"]).resolve()) in behind:
            f["masked"] = True


@router.get("/api/git/status")
def get_git_status(request: Request) -> dict:
    """Get git status for the project (branch, dirty, changed files)."""
    _require_permission(request, "read")
    try:
        from havn.engine.git import (
            changed_files,
            current_branch,
            git_status_detailed,
            is_dirty,
            is_git_repo,
            last_commit_hash,
            last_commit_message,
        )

        project_dir = _get_project_dir()
        if not is_git_repo(project_dir):
            return {"is_git_repo": False}
        files = git_status_detailed(project_dir)
        _mark_masked(project_dir, files)

        return {
            "is_git_repo": True,
            "branch": current_branch(project_dir),
            "dirty": is_dirty(project_dir),
            "changed_files": changed_files(project_dir),
            "files": files,
            "last_commit": last_commit_hash(project_dir),
            "last_message": last_commit_message(project_dir),
        }
    except Exception:
        return {"is_git_repo": False}


@router.get("/api/git/log")
def get_git_log(request: Request, limit: PageLimit = 20) -> list[dict]:
    """Get commit history."""
    _require_permission(request, "read")
    from havn.engine.git import git_log, is_git_repo

    project_dir = _get_project_dir()
    if not is_git_repo(project_dir):
        return []
    return git_log(project_dir, limit=limit)


@router.get("/api/git/diff")
def get_git_diff(request: Request, file: str | None = None, staged: bool = False) -> dict:
    """The lines that were changed, in one file or in all of them; a new file is all new lines."""
    user = _require_permission(request, "read")
    from havn.engine.git import is_git_repo
    from havn.engine.git_changes import file_change, read_changes
    from havn.server.routes.files import kept_from

    project_dir = _get_project_dir()
    if not is_git_repo(project_dir):
        return {"diff": "", "files": []}
    withheld = kept_from(user, project_dir)
    if file is not None:
        change = file_change(project_dir, file, staged=staged, withheld=withheld)
        files = [change] if change else []
    else:
        files = read_changes(project_dir, "diff", *(["--cached"] if staged else []), withheld=withheld)
    return {"diff": "".join(f"--- {f['old_path'] or f['path']}\n+++ {f['path']}\n{f['patch']}" for f in files), "files": files}


@router.get("/api/git/commits/{commit}")
def get_git_commit(commit: str, request: Request) -> dict:
    """One commit: its message, who made it, and the lines it changed."""
    user = _require_permission(request, "read")
    from havn.engine.git_changes import commit_changes
    from havn.server.routes.files import kept_from

    project_dir = _get_project_dir()
    found = commit_changes(project_dir, commit, withheld=kept_from(user, project_dir))
    if found is None:
        raise HTTPException(404, "There is no such commit")
    return found


@router.post("/api/git/undo")
def post_git_undo(request: Request, req: UndoRequest) -> dict:
    """Take a commit back with a new commit, in the name of the person who is signed in."""
    user = _require_permission(request, "write")
    from havn.engine.git_changes import undo_commit

    done = undo_commit(_get_project_dir(), req.commit, author=_author(user))
    if not done["success"]:
        raise HTTPException(400, done["error"])
    return done


@router.get("/api/git/branches")
def get_git_branches(request: Request) -> list[dict]:
    """List branches."""
    _require_permission(request, "read")
    from havn.engine.git import git_branches, is_git_repo

    project_dir = _get_project_dir()
    if not is_git_repo(project_dir):
        return []
    return git_branches(project_dir)


@router.get("/api/git/stash")
def get_git_stash_list(request: Request) -> list[dict]:
    """List stashes."""
    _require_permission(request, "read")
    from havn.engine.git import git_stash_list, is_git_repo

    project_dir = _get_project_dir()
    if not is_git_repo(project_dir):
        return []
    return git_stash_list(project_dir)


@router.get("/api/git/remote")
def get_git_remote(request: Request) -> dict:
    """Get remote URL."""
    _require_permission(request, "read")
    from havn.engine.git import git_remote_url, is_git_repo

    project_dir = _get_project_dir()
    if not is_git_repo(project_dir):
        return {"url": None}
    return {"url": git_remote_url(project_dir)}


# --- Write endpoints ---


class InitRequest(BaseModel):
    initial_branch: str = "main"


@router.post("/api/git/init")
def post_git_init(request: Request, req: InitRequest) -> dict:
    """Make the project a git repository and commit what is in it.

    Secrets, warehouses and the ``data/`` folder are left out of the commit.
    """
    user = _require_permission(request, "write")
    from havn.engine.git import start_history

    result = start_history(_get_project_dir(), author=_author(user), initial_branch=req.initial_branch)
    if not result.get("success"):
        raise HTTPException(400, result.get("error", "git init failed"))
    return result


@router.post("/api/git/stage")
def post_git_stage(request: Request, req: StageRequest) -> dict:
    """Stage files."""
    _require_permission(request, "write")
    from havn.engine.git import git_stage, is_git_repo

    project_dir = _get_project_dir()
    if not is_git_repo(project_dir):
        raise HTTPException(400, "Not a git repository")
    success = git_stage(project_dir, req.files)
    if not success:
        raise HTTPException(500, "Failed to stage files")
    return {"status": "staged", "files": req.files}


@router.post("/api/git/unstage")
def post_git_unstage(request: Request, req: UnstageRequest) -> dict:
    """Unstage files."""
    _require_permission(request, "write")
    from havn.engine.git import git_unstage, is_git_repo

    project_dir = _get_project_dir()
    if not is_git_repo(project_dir):
        raise HTTPException(400, "Not a git repository")
    success = git_unstage(project_dir, req.files)
    if not success:
        raise HTTPException(500, "Failed to unstage files")
    return {"status": "unstaged", "files": req.files}


def _author(user: dict) -> str | None:
    """The name a commit gets; None when sign-in is off, and git's own identity is the person's."""
    return (user.get("display_name") or user.get("username")) if _get_auth_enabled() else None


@router.post("/api/git/commit")
def post_git_commit(request: Request, req: CommitRequest) -> dict:
    """Create a commit, in the name of the person who is signed in."""
    user = _require_permission(request, "write")
    from havn.engine.git import git_commit, is_git_repo

    project_dir = _get_project_dir()
    if not is_git_repo(project_dir):
        raise HTTPException(400, "Not a git repository")
    result = git_commit(project_dir, req.message, author=_author(user))
    if result is None:
        raise HTTPException(500, "Failed to create commit. Are there staged changes?")
    return result


@router.post("/api/git/pull")
def post_git_pull(request: Request, req: PullRequest) -> dict:
    """Pull from remote."""
    user = _require_permission(request, "write")
    from havn.engine.git import git_pull, is_git_repo

    project_dir = _get_project_dir()
    if not is_git_repo(project_dir):
        raise HTTPException(400, "Not a git repository")
    return git_pull(project_dir, remote=req.remote, branch=req.branch, author=_author(user))


@router.post("/api/git/push")
def post_git_push(request: Request, req: PushRequest) -> dict:
    """Push to remote."""
    _require_permission(request, "write")
    from havn.engine.git import git_push, is_git_repo

    project_dir = _get_project_dir()
    if not is_git_repo(project_dir):
        raise HTTPException(400, "Not a git repository")
    return git_push(project_dir, remote=req.remote, branch=req.branch)


@router.post("/api/git/branch")
def post_git_create_branch(request: Request, req: CreateBranchRequest) -> dict:
    """Create a new branch."""
    _require_permission(request, "write")
    from havn.engine.git import git_create_branch, is_git_repo

    project_dir = _get_project_dir()
    if not is_git_repo(project_dir):
        raise HTTPException(400, "Not a git repository")
    success = git_create_branch(project_dir, req.name, checkout=req.checkout)
    if not success:
        raise HTTPException(400, f"Failed to create branch: {req.name}")
    out = {"status": "created", "name": req.name, "checked_out": req.checkout}
    if req.checkout:
        out["warehouse"] = _follow_checkout()
    return out


@router.post("/api/git/checkout")
def post_git_checkout(request: Request, req: CheckoutRequest) -> dict:
    """Checkout a branch."""
    _require_permission(request, "write")
    from havn.engine.git import git_checkout_branch, is_git_repo

    project_dir = _get_project_dir()
    if not is_git_repo(project_dir):
        raise HTTPException(400, "Not a git repository")
    result = git_checkout_branch(project_dir, req.branch)
    if not result["success"]:
        raise HTTPException(400, result.get("error", "Failed to checkout branch"))
    return {"status": "checked_out", "branch": req.branch, "warehouse": _follow_checkout()}


def _follow_checkout() -> dict:
    """Move onto the new branch's warehouse now rather than on the next poll.

    With branch warehouses off this changes nothing. When something else is
    using the connection the switch is reported as pending and happens on a
    later request (see deps.sync_branch_warehouse).
    """
    from havn.server.deps import sync_branch_warehouse

    try:
        return sync_branch_warehouse(force=True)
    except Exception as e:
        logger.warning("Could not follow the checkout to its warehouse: %s", e)
        return {"error": str(e)}


@router.delete("/api/git/branch")
def delete_git_branch(request: Request, name: str) -> dict:
    """Delete a branch."""
    _require_permission(request, "write")
    from havn.engine.git import git_delete_branch, is_git_repo

    project_dir = _get_project_dir()
    if not is_git_repo(project_dir):
        raise HTTPException(400, "Not a git repository")
    result = git_delete_branch(project_dir, name)
    if not result["success"]:
        raise HTTPException(400, result.get("error", "Failed to delete branch"))
    return {"status": "deleted", "name": name}


@router.post("/api/git/stash")
def post_git_stash(request: Request, req: StashRequest) -> dict:
    """Stash changes."""
    _require_permission(request, "write")
    from havn.engine.git import git_stash, is_git_repo

    project_dir = _get_project_dir()
    if not is_git_repo(project_dir):
        raise HTTPException(400, "Not a git repository")
    result = git_stash(project_dir, message=req.message)
    if not result["success"]:
        raise HTTPException(500, "Failed to stash changes")
    return result


@router.post("/api/git/stash/pop")
def post_git_stash_pop(request: Request) -> dict:
    """Pop the latest stash."""
    _require_permission(request, "write")
    from havn.engine.git import git_stash_pop, is_git_repo

    project_dir = _get_project_dir()
    if not is_git_repo(project_dir):
        raise HTTPException(400, "Not a git repository")
    result = git_stash_pop(project_dir)
    if not result["success"]:
        raise HTTPException(400, result.get("error", "Failed to pop stash"))
    return result


@router.post("/api/git/discard")
def post_git_discard(request: Request, req: DiscardRequest) -> dict:
    """Discard working directory changes for specific files."""
    _require_permission(request, "write")
    from havn.engine.git import git_discard_changes, is_git_repo

    project_dir = _get_project_dir()
    if not is_git_repo(project_dir):
        raise HTTPException(400, "Not a git repository")
    success = git_discard_changes(project_dir, req.files)
    if not success:
        raise HTTPException(500, "Failed to discard changes")
    return {"status": "discarded", "files": req.files}
