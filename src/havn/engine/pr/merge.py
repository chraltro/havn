"""Merging a pull request: the gates, the merge itself, and the state files it ignores."""

from __future__ import annotations

import logging
from pathlib import Path

import duckdb

from havn.engine.git import (
    _run_git,
    _validate_branch_name,
    current_branch,
    git_checkout_branch,
    is_dirty,
    is_git_repo,
    last_commit_hash,
)

from .lifecycle import _same_person, get_pr, pr_head_sha
from .store import PullRequest, _now_iso, _save_pr

logger = logging.getLogger("havn.pr")


def independent_approvers(pr: PullRequest, head_sha: str | None) -> list[str]:
    """Approvals that count: by someone other than the author, of this exact code.

    ``approve_pr`` refuses self-approval, but PR files written before that
    rule (or edited by hand) can still list the author, so merge and the
    review gate filter here too.

    An approval counts only for the head commit it was given on. Without
    that, an author could collect an approval and then push anything to the
    branch and merge it -- the merge took the branch tip, not what was
    reviewed. Approvals recorded before this pinning existed carry no commit
    and so no longer count; the reviewer approves again.
    """
    return [
        a for a in pr.approvers
        if not _same_person(a, pr.author) and head_sha and pr.approved_shas.get(a) == head_sha
    ]


def stale_approvers(pr: PullRequest, head_sha: str | None) -> list[str]:
    """Independent approvals given on an earlier commit than the branch's current tip."""
    current = set(independent_approvers(pr, head_sha))
    return [a for a in pr.approvers if not _same_person(a, pr.author) and a not in current]


def stale_approval_message(pr: PullRequest, stale: list[str]) -> str:
    """Why approvals that exist do not count, in words that fit the case."""
    legacy = [a for a in stale if a not in pr.approved_shas]
    moved = [a for a in stale if a in pr.approved_shas]
    parts = []
    if moved:
        parts.append(f"the branch has new commits since {', '.join(moved)} approved it")
    if legacy:
        parts.append(
            f"{', '.join(legacy)} approved before approvals were tied to a commit"
        )
    return "; ".join(parts) + ". It needs approving again."


# ---------------------------------------------------------------------------
# Merge
# ---------------------------------------------------------------------------


# Paths whose uncommitted changes do not block a merge: the PR records
# themselves, which the review flow writes as it goes, and havn's own runtime
# files (the `havn serve` lockfile, PR build and deploy worktrees), which exist whenever
# the web UI is running and are never committed.
MERGE_IGNORED_PATHS = (
    ".havn/prs/", ".havn/serve.json", ".havn/pr-build/", ".havn/deploy/",
    # Branch warehouses and their records (engine/branches.py): data, never code.
    ".havn/branches/",
    # The server adds missing lines to it (engine/local_state.py).
    ".havn/.gitignore",
)


def merge_ignored_paths(project_dir: Path) -> tuple[str, ...]:
    """MERGE_IGNORED_PATHS plus every environment's warehouse file.

    Warehouses are data, not code, and a project that adds a `prod`
    environment gets a `prod.duckdb` its .gitignore may not cover yet.
    """
    extra: list[str] = []
    try:
        from havn.config import load_project

        cfg = load_project(project_dir)
        paths = [cfg.database.path] + [
            (env.database or {}).get("path") for env in cfg.environments.values()
        ]
        root = project_dir.resolve()
        for p in filter(None, paths):
            full = (project_dir / p).resolve()
            if full.is_relative_to(root):
                rel = full.relative_to(root).as_posix()
                extra += [rel, f"{rel}.wal"]
        # Branch warehouses wherever branches.path puts them: everything up
        # to the {branch} placeholder is a prefix only branch files share.
        # Only a directory prefix: a bare "b" from "b{branch}.duckdb" would
        # also match every committed path that starts with a b.
        prefix = (cfg.branches.path or "").replace("\\", "/").split("{branch}")[0]
        if cfg.branches.enabled and prefix.endswith("/") and not Path(prefix).is_absolute():
            extra.append(prefix)
    except Exception as e:
        logger.debug("merge ignore: could not read environments: %s", e)
    return MERGE_IGNORED_PATHS + tuple(extra)


def can_merge(project_dir: Path, pr: PullRequest) -> dict:
    """Non-destructive virtual merge check via ``git merge-tree``.

    Uses the modern 2-arg form on git >= 2.38 (returns non-zero on conflict).
    Falls back to the 3-arg form on older git (emits ``<<<<<<<`` markers in
    stdout on conflict but always returns 0). Does not touch the working tree.

    Returns ``{can_merge, reason}``.
    """
    if not is_git_repo(project_dir):
        return {"can_merge": False, "reason": "Not a git repository"}
    if not _validate_branch_name(pr.base_ref) or not _validate_branch_name(pr.head_ref):
        return {"can_merge": False, "reason": "Invalid branch ref"}

    base_res = _run_git(project_dir, "rev-parse", pr.base_ref)
    head_res = _run_git(project_dir, "rev-parse", pr.head_ref)
    if base_res.returncode != 0 or head_res.returncode != 0:
        return {"can_merge": False, "reason": "Could not resolve base or head ref"}
    base_sha = base_res.stdout.strip()
    head_sha = head_res.stdout.strip()
    if not base_sha or not head_sha:
        return {"can_merge": False, "reason": "Empty commit SHA"}

    # Try modern 2-arg form first (git >= 2.38). A usage error or "unknown
    # option" comes back as non-zero with a stderr mentioning "usage" — fall
    # back to the 3-arg form in that case.
    result = _run_git(project_dir, "merge-tree", base_sha, head_sha, timeout=30)
    stderr_lower = (result.stderr or "").lower()
    old_git = (
        result.returncode != 0
        and ("usage" in stderr_lower or "unknown option" in stderr_lower)
    )

    if not old_git:
        if result.returncode != 0:
            reason = result.stderr.strip() or result.stdout.strip() or "merge conflict"
            return {"can_merge": False, "reason": reason}
        if "<<<<<<<" in result.stdout or "CONFLICT" in result.stdout:
            return {"can_merge": False, "reason": "merge conflict detected"}
        return {"can_merge": True, "reason": None}

    # Legacy 3-arg form: git merge-tree <merge-base> <branch1> <branch2>
    mb_res = _run_git(project_dir, "merge-base", base_sha, head_sha)
    if mb_res.returncode != 0 or not mb_res.stdout.strip():
        return {"can_merge": False, "reason": "Could not find merge base"}
    merge_base = mb_res.stdout.strip()
    legacy_res = _run_git(
        project_dir, "merge-tree", merge_base, base_sha, head_sha, timeout=30
    )
    # The 3-arg form always exits 0; conflicts show as <<<<<<< markers
    if "<<<<<<<" in legacy_res.stdout or "changed in both" in legacy_res.stdout:
        return {"can_merge": False, "reason": "merge conflict detected"}
    return {"can_merge": True, "reason": None}


def merge_pr(
    project_dir: Path,
    pr_id: str,
    user: str,
    conn: duckdb.DuckDBPyConnection,
) -> dict:
    """Merge the PR into its base branch with a pre-merge version snapshot.

    Refuses to merge if:
    - PR is not open
    - Approval is required and no one has approved
    - Any reviewer has requested changes
    - git merge-tree reports conflicts
    - Working tree is dirty (would block the checkout)
    """
    from havn.engine.versioning import create_version

    pr = get_pr(project_dir, pr_id)
    if pr is None:
        return {"success": False, "error": f"PR '{pr_id}' not found"}
    if pr.status != "open":
        return {"success": False, "error": f"Cannot merge {pr.status} PR"}
    head_sha = pr_head_sha(project_dir, pr)
    if head_sha is None:
        return {"success": False, "error": f"Branch '{pr.head_ref}' could not be resolved"}
    if pr.require_approval and not independent_approvers(pr, head_sha):
        stale = stale_approvers(pr, head_sha)
        if stale:
            msg = stale_approval_message(pr, stale)
            return {"success": False, "error": msg[0].upper() + msg[1:]}
        return {
            "success": False,
            "error": "PR requires at least one approval from someone other than its author",
        }
    if pr.change_requesters:
        return {
            "success": False,
            "error": f"Reviewers have requested changes: {', '.join(pr.change_requesters)}",
        }
    # PR metadata under .havn/prs/ is rewritten by every create, approve and
    # comment, and `havn serve` holds .havn/serve.json, so counting either
    # would refuse every merge made from the UI.
    if is_dirty(project_dir, ignore=merge_ignored_paths(project_dir)):
        return {
            "success": False,
            "error": "Working tree has uncommitted changes — commit or stash before merging",
        }

    mc = can_merge(project_dir, pr)
    if not mc["can_merge"]:
        return {"success": False, "error": f"Cannot merge: {mc['reason']}"}

    # Pre-merge snapshot for rollback
    try:
        create_version(
            conn,
            project_dir,
            description=f"Pre-merge snapshot for PR {pr_id}",
            trigger="pr_merge",
        )
    except Exception as e:
        logger.debug("Pre-merge snapshot skipped: %s", e)

    # Remember the current branch so we can restore it on failure
    original_branch = current_branch(project_dir)
    checkout = git_checkout_branch(project_dir, pr.base_ref)
    if not checkout.get("success"):
        return {
            "success": False,
            "error": f"Could not checkout {pr.base_ref}: {checkout.get('error', '')}",
        }

    merge_res = _run_git(
        project_dir,
        "merge",
        "--no-ff",
        "-m",
        f"Merge PR {pr_id}: {pr.title}",
        # The approved commit, not the branch name: a push between the check
        # above and this line would otherwise be merged unreviewed.
        head_sha,
        timeout=60,
    )
    if merge_res.returncode != 0:
        # Abort the failed merge only if git is actually in a merging state.
        # A non-merge failure (lock file, permission error, etc.) has nothing
        # to abort, and calling `merge --abort` on a clean tree logs a noisy
        # "There is no merge in progress" error that masks the real failure.
        if (project_dir / ".git" / "MERGE_HEAD").exists():
            _run_git(project_dir, "merge", "--abort")
        if original_branch and original_branch != pr.base_ref:
            git_checkout_branch(project_dir, original_branch)
        return {
            "success": False,
            "error": merge_res.stderr.strip() or "git merge failed",
        }

    merge_commit = last_commit_hash(project_dir)
    pr.status = "merged"
    pr.merged_by = user or "unknown"
    pr.merged_at = _now_iso()
    pr.merge_commit = merge_commit
    _save_pr(project_dir, pr)

    # Restore the original branch the user was on, so the merge doesn't
    # silently leave them on base_ref
    if original_branch and original_branch != pr.base_ref:
        try:
            git_checkout_branch(project_dir, original_branch)
        except Exception as e:
            logger.debug("Could not restore original branch %s: %s", original_branch, e)

    return {
        "success": True,
        "merge_commit": merge_commit,
        "base_ref": pr.base_ref,
        "head_ref": pr.head_ref,
    }


# ---------------------------------------------------------------------------
# State status (.havn/prs/ dirty check)
# ---------------------------------------------------------------------------


def pr_state_status(project_dir: Path) -> dict:
    """Report whether .havn/prs/ has unpushed changes the user should share."""
    if not is_git_repo(project_dir):
        return {"dirty": False, "unpushed_count": 0, "is_git_repo": False}
    # Any modification to .havn/prs/ shows up in git status
    dirty = False
    unpushed = 0
    status = _run_git(project_dir, "status", "--porcelain", ".havn/prs")
    if status.returncode == 0:
        lines = [ln for ln in status.stdout.splitlines() if ln.strip()]
        dirty = len(lines) > 0
    # Count commits ahead of the remote-tracked branch that touch .havn/prs
    upstream = _run_git(project_dir, "rev-parse", "--abbrev-ref", "@{u}")
    if upstream.returncode == 0 and upstream.stdout.strip():
        log = _run_git(
            project_dir,
            "log",
            "--oneline",
            "@{u}..HEAD",
            "--",
            ".havn/prs",
        )
        if log.returncode == 0:
            unpushed = len([ln for ln in log.stdout.splitlines() if ln.strip()])
    return {"dirty": dirty, "unpushed_count": unpushed, "is_git_repo": True}
