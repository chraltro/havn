"""Pull request engine: PR lifecycle, build-in-worktree diff, review prompt.

PRs are stored as JSON files under ``.havn/prs/`` so their state travels with
the git repository. Build results and data diffs live in ``_havn.pr_builds``
because they're local to each developer's warehouse. All AI review runs
through the developer's own agent adapter via the web UI; no server-side keys.
"""

from __future__ import annotations

from .build import (
    METRIC_SERIES_BUCKETS,
    build_pr,
    get_latest_build,
    mark_interrupted_builds,
)
from .build import (
    build_lock as build_lock,
)
from .build import (
    worktree_cleanup as worktree_cleanup,
)
from .diffing import compute_lineage_impact as compute_lineage_impact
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
    request_changes,
    same_code,
    update_pr,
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
from .store import PRComment, PullRequest
from .store import (
    folder_of_prs as folder_of_prs,
)
from .store import (
    load_pr as load_pr,
)
from .store import (
    pr_path as pr_path,
)
from .store import (
    save_pr as save_pr,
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
