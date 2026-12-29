"""Merging a pull request: the gates, the merge itself, and the state files it ignores."""

from __future__ import annotations

import logging
import shutil
import tempfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import duckdb

from havn.engine.git import (
    _git_root,
    _run_git,
    _validate_branch_name,
    current_branch,
    git_checkout_branch,
    is_dirty,
    is_git_repo,
    last_commit_hash,
    signed_by,
)

from .lifecycle import _same_person, get_pr, pr_head_sha, project_prefix, same_code
from .store import PullRequest, _now_iso, _pr_dir, _pr_path, _save_pr

logger = logging.getLogger("havn.pr")


def independent_approvers(project_dir: Path, pr: PullRequest, head_sha: str | None) -> list[str]:
    """Approvals that count: by someone other than the author, of this exact code.

    ``approve_pr`` refuses self-approval, but PR files written before that
    rule (or edited by hand) can still list the author, so merge and the
    review gate filter here too.

    An approval counts only for the code it was given on (``same_code``). Without
    that, an author could collect an approval and then push anything to the
    branch and merge it -- the merge took the branch tip, not what was
    reviewed. Approvals recorded before this pinning existed carry no commit
    and so no longer count; the reviewer approves again.
    """
    return [
        a for a in pr.approvers
        if not _same_person(a, pr.author) and same_code(project_dir, pr.approved_shas.get(a), head_sha)
    ]


def stale_approvers(project_dir: Path, pr: PullRequest, head_sha: str | None) -> list[str]:
    """Independent approvals given on other code than the branch has now."""
    current = set(independent_approvers(project_dir, pr, head_sha))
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
    ".havn/prs/", ".havn/serve.json", ".havn/serve.key", ".havn/pr-build/", ".havn/deploy/",
    # Branch warehouses and their records (engine/branches.py): data, never code.
    ".havn/branches/",
    # The copy of the tables a merge takes first.
    "_snapshots/",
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
    inside = project_prefix(project_dir)
    return tuple(f"{inside}{path}" for path in (*MERGE_IGNORED_PATHS, *extra))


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


@contextmanager
def records_aside(project_dir: Path) -> Iterator[None]:
    """Take pull request records that are not committed out of git's way, and put them back.

    They are written by every comment and approval, so there is almost always
    one, and git refuses to switch to a branch that has another version of it.
    """
    folder = f":(top){project_prefix(project_dir)}.havn/prs"
    status = _run_git(project_dir, "status", "--porcelain", "-z", "--no-renames", "--untracked-files=all", "--", folder)
    names = [entry[3:] for entry in status.stdout.split("\0") if entry]
    if not names:
        yield
        return
    root = _git_root(project_dir)
    kept = {root / name: (root / name).read_bytes() if (root / name).exists() else None for name in names}
    # On disk as well until they are back: a comment is nowhere else.
    aside = Path(tempfile.mkdtemp(prefix="havn-prs-"))
    for path, content in kept.items():
        if content is not None:
            (aside / path.name).write_bytes(content)
            path.unlink()
    _run_git(project_dir, "reset", "--quiet", "HEAD", "--", folder)
    _run_git(project_dir, "checkout", "HEAD", "--", folder)
    try:
        yield
    finally:
        _pr_dir(project_dir).mkdir(parents=True, exist_ok=True)
        for path, content in kept.items():
            if content is None:
                path.unlink(missing_ok=True)
            else:
                path.write_bytes(content)
        shutil.rmtree(aside, ignore_errors=True)


def _on_base_branch(project_dir: Path, pr: PullRequest, work: Callable[[], dict], *, stay: bool = False) -> dict:
    """Do ``work`` with the base branch checked out. What it gives, or ``{error}``.

    Goes back to the branch that was, unless ``stay`` and the work was done.
    """
    original_branch = current_branch(project_dir)
    checkout = git_checkout_branch(project_dir, pr.base_ref)
    if not checkout.get("success"):
        return {"error": f"Could not checkout {pr.base_ref}: {checkout.get('error', '')}"}
    done: dict = {"error": "stopped"}
    try:
        done = work()
        return done
    finally:
        if (not stay or "error" in done) and original_branch and original_branch != pr.base_ref:
            back = git_checkout_branch(project_dir, original_branch)
            if not back.get("success"):
                logger.warning("Could not go back to %s after the merge: %s", original_branch, back.get("error"))


def _commit_record(project_dir: Path, pr: PullRequest, author: str | None) -> None:
    """Save the pull request's record and commit it to the branch that is checked out.

    With who approved it and the commit it became, which nobody then has to
    remember to commit. Never fails what was done: the record is on disk
    either way, and a project may tell git to ignore it.
    """
    _save_pr(project_dir, pr)
    record = str(_pr_path(project_dir, pr.id).relative_to(project_dir))
    if _run_git(project_dir, "add", "--", record, here=True).returncode:
        return
    told = _run_git(
        project_dir, *signed_by(project_dir, author), "commit", "--quiet", "-m",
        f"Record of pull request {pr.id}: {pr.title}", "--", record, here=True)
    if told.returncode:
        logger.debug("The record of %s was not committed: %s", pr.id, told.stderr.strip() or told.stdout.strip())
        _run_git(project_dir, "reset", "--quiet", "--", record, here=True)


def _merge_and_return(
    project_dir: Path, pr: PullRequest, head_sha: str, author: str | None, user: str, *, stay: bool = False,
) -> dict:
    """Merge the approved commit into the base branch, in the name of ``author``. ``{merge_commit}`` or ``{error}``."""
    def merge() -> dict:
        merge_res = _run_git(
            project_dir,
            *signed_by(project_dir, author),
            "merge",
            "--no-ff",
            "-m",
            f"Merge pull request {pr.id}: {pr.title}",
            # The approved commit, not the branch name: a push between the check
            # and this line would otherwise be merged unreviewed.
            head_sha,
            timeout=60,
        )
        if merge_res.returncode != 0:
            # Abort the failed merge only if git is actually in a merging state.
            # A non-merge failure (lock file, permission error, etc.) has nothing
            # to abort, and calling `merge --abort` on a clean tree logs a noisy
            # "There is no merge in progress" error that masks the real failure.
            if _run_git(project_dir, "rev-parse", "--verify", "--quiet", "MERGE_HEAD").returncode == 0:
                _run_git(project_dir, "merge", "--abort")
            return {"error": merge_res.stderr.strip() or "git merge failed"}
        pr.status, pr.merged_by, pr.merged_at = "merged", user or "unknown", _now_iso()
        pr.merge_commit = last_commit_hash(project_dir)
        _commit_record(project_dir, pr, author)
        return {"merge_commit": pr.merge_commit}

    return _on_base_branch(project_dir, pr, merge, stay=stay)


def merge_pr(
    project_dir: Path,
    pr_id: str,
    user: str,
    conn: duckdb.DuckDBPyConnection,
    author: str | None = None,
    *,
    to_base: bool = False,
) -> dict:
    """Merge the PR into its base branch with a pre-merge version snapshot.

    ``author`` is the name the merge commit gets: the signed-in person's.
    The project then stands on the base branch when it stood on the merged
    one, or with ``to_base`` whichever it stood on: a server is not left on
    a branch that is done.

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
        return {"success": False, "error": f"There is no pull request {pr_id}"}
    if pr.status != "open":
        return {"success": False, "error": f"Cannot merge a pull request that is {pr.status}"}
    head_sha = pr_head_sha(project_dir, pr)
    if head_sha is None:
        return {"success": False, "error": f"Branch '{pr.head_ref}' could not be resolved"}
    if pr.require_approval and not independent_approvers(project_dir, pr, head_sha):
        stale = stale_approvers(project_dir, pr, head_sha)
        if stale:
            msg = stale_approval_message(pr, stale)
            return {"success": False, "error": msg[0].upper() + msg[1:]}
        return {
            "success": False,
            "error": "The pull request needs at least one approval from someone other than its author",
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
            description=f"Pre-merge snapshot for pull request {pr_id}",
            trigger="pr_merge",
        )
    except Exception as e:
        logger.debug("Pre-merge snapshot skipped: %s", e)

    with records_aside(project_dir):
        merged = _merge_and_return(
            project_dir, pr, head_sha, author, user, stay=to_base or current_branch(project_dir) == pr.head_ref)
    if "error" in merged:
        return {"success": False, **merged}
    merge_commit = merged["merge_commit"]
    # Once more: the records that were moved aside are back, this one as it was.
    _save_pr(project_dir, pr, again=True)

    return {
        "success": True,
        "merge_commit": merge_commit,
        "base_ref": pr.base_ref,
        "head_ref": pr.head_ref,
    }


def undo_merge(project_dir: Path, pr_id: str, user: str, author: str | None = None) -> dict:
    """Take a merged change back out of its base branch, with a commit that reverts the merge.

    Changes the code, as the merge did. ``{success, commit, base_ref}`` or ``{success, error}``.
    """
    from havn.engine.git_changes import undo_commit

    pr = get_pr(project_dir, pr_id)
    if pr is None:
        return {"success": False, "error": f"There is no pull request {pr_id}"}
    if pr.status != "merged" or not pr.merge_commit:
        return {"success": False, "error": "This pull request is not merged, so there is nothing to undo"}
    if pr.undo_commit:
        return {"success": False, "error": f"{pr.undone_by} has undone this merge already"}
    if is_dirty(project_dir, ignore=merge_ignored_paths(project_dir)):
        return {"success": False, "error": "There are changes that are not committed. Commit or stash them first"}

    def undo() -> dict:
        made = undo_commit(project_dir, pr.merge_commit or "", author)
        if made.get("success"):
            pr.undone_by, pr.undone_at, pr.undo_commit = user or "unknown", _now_iso(), made["hash"]
            _commit_record(project_dir, pr, author)
        return made

    with records_aside(project_dir):
        done = _on_base_branch(project_dir, pr, undo)
    if not done.get("success"):
        return {"success": False, "error": done.get("error") or "Git could not undo it"}
    _save_pr(project_dir, pr, again=True)
    return {"success": True, "commit": done["hash"], "base_ref": pr.base_ref}


# ---------------------------------------------------------------------------
# State status (.havn/prs/ dirty check)
# ---------------------------------------------------------------------------


def pr_state_status(project_dir: Path) -> dict:
    """Report whether .havn/prs/ has unpushed changes the user should share."""
    if not is_git_repo(project_dir):
        return {"dirty": False, "unpushed_count": 0, "is_git_repo": False, "has_remote": False}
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
    return {
        "dirty": dirty, "unpushed_count": unpushed, "is_git_repo": True,
        "has_remote": bool(_run_git(project_dir, "remote").stdout.strip()),
    }
