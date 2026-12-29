"""Pull request engine: PR lifecycle, build-in-worktree diff, review prompt.

PRs are stored as JSON files under ``.havn/prs/`` so their state travels with
the git repository. Build results and data diffs live in ``_havn.pr_builds``
because they're local to each developer's warehouse. All AI review runs
through the developer's own agent adapter via the web UI; no server-side keys.
"""

from __future__ import annotations

from .store import (
    PRComment,
    PullRequest,
    ensure_pr_builds_table,
    _load_pr as _load_pr,
    _pr_dir as _pr_dir,
    _pr_path as _pr_path,
    _save_pr as _save_pr,
)
from .diffing import _compute_lineage_impact as _compute_lineage_impact
from .build import (
    METRIC_SERIES_BUCKETS,
    build_pr,
    get_latest_build,
    mark_interrupted_builds,
    _build_lock as _build_lock,
    _worktree_cleanup as _worktree_cleanup,
)
from .merge import (
    MERGE_IGNORED_PATHS,
    can_merge,
    independent_approvers,
    merge_ignored_paths,
    merge_pr,
    pr_state_status,
    stale_approval_message,
    stale_approvers,
    undo_merge,
)
from .prompt import build_review_prompt
from .lifecycle import (
    add_comment,
    approve_pr,
    close_pr,
    create_pr,
    get_pr,
    keep_review,
    list_prs,
    pr_changed_files,
    pr_changed_lines,
    pr_head_sha,
    same_code,
    request_changes,
    update_pr,
)

__all__ = [
    "MERGE_IGNORED_PATHS",
    "METRIC_SERIES_BUCKETS",
    "PRComment",
    "PullRequest",
    "add_comment",
    "approve_pr",
    "build_pr",
    "build_review_prompt",
    "can_merge",
    "close_pr",
    "create_pr",
    "ensure_pr_builds_table",
    "get_latest_build",
    "get_pr",
    "independent_approvers",
    "keep_review",
    "list_prs",
    "mark_interrupted_builds",
    "merge_ignored_paths",
    "merge_pr",
    "pr_changed_files",
    "pr_changed_lines",
    "pr_head_sha",
    "same_code",
    "pr_state_status",
    "request_changes",
    "stale_approval_message",
    "stale_approvers",
    "undo_merge",
    "update_pr",
]
