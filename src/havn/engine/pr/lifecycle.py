"""Creating, updating, commenting on and reviewing pull requests."""

from __future__ import annotations

import json
import logging
import re
import uuid
from collections.abc import Callable
from pathlib import Path

from havn.engine.git import _run_git, _validate_branch_name, is_git_repo, project_prefix
from havn.textio import read_project_text

from .store import (
    PRComment,
    PullRequest,
    _load_pr,
    _now_iso,
    _pr_dir,
    _save_pr,
)

logger = logging.getLogger("havn.pr")


# ---------------------------------------------------------------------------
# CRUD lifecycle
# ---------------------------------------------------------------------------


def create_pr(
    project_dir: Path,
    title: str,
    description: str,
    base_ref: str,
    head_ref: str,
    author: str,
    require_approval: bool = True,
) -> PullRequest:
    """Create a new PR and persist it under .havn/prs/."""
    if not title or not title.strip():
        raise ValueError("The pull request needs a title")
    if not _validate_branch_name(base_ref):
        raise ValueError(f"Invalid base_ref: {base_ref}")
    if not _validate_branch_name(head_ref):
        raise ValueError(f"Invalid head_ref: {head_ref}")
    if base_ref == head_ref:
        raise ValueError("base_ref and head_ref must differ")
    if is_git_repo(project_dir):
        for ref in (head_ref, base_ref):
            if _run_git(project_dir, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}").returncode:
                raise ValueError(f"There is no branch '{ref}' here")

    now = _now_iso()
    pr_id = f"pr-{uuid.uuid4().hex[:8]}"
    pr = PullRequest(
        id=pr_id,
        title=title.strip(),
        description=description or "",
        base_ref=base_ref,
        head_ref=head_ref,
        author=author or "unknown",
        status="open",
        created_at=now,
        updated_at=now,
        require_approval=require_approval,
    )
    _save_pr(project_dir, pr)
    logger.info("Created PR %s (%s -> %s)", pr_id, head_ref, base_ref)
    return pr


def get_pr(project_dir: Path, pr_id: str) -> PullRequest | None:
    return _load_pr(project_dir, pr_id)


def list_prs(project_dir: Path, status: str | None = None) -> list[PullRequest]:
    """List PRs optionally filtered by status."""
    pr_dir = _pr_dir(project_dir)
    if not pr_dir.exists():
        return []
    results: list[PullRequest] = []
    for json_file in sorted(pr_dir.glob("*.json")):
        try:
            data = json.loads(read_project_text(json_file))
            pr = PullRequest.from_dict(data)
            if status is None or pr.status == status:
                results.append(pr)
        except Exception as e:
            logger.debug("Skipping malformed PR file %s: %s", json_file.name, e)
    # newest first
    results.sort(key=lambda p: p.created_at, reverse=True)
    return results


def update_pr(
    project_dir: Path,
    pr_id: str,
    *,
    title: str | None = None,
    description: str | None = None,
    require_approval: bool | None = None,
) -> PullRequest:
    pr = _load_pr(project_dir, pr_id)
    if pr is None:
        raise ValueError(f"There is no pull request {pr_id}")
    if pr.status != "open":
        raise ValueError(f"Cannot update a pull request that is {pr.status}")
    if title is not None:
        pr.title = title.strip() or pr.title
    if description is not None:
        pr.description = description
    if require_approval is not None:
        pr.require_approval = require_approval
    _save_pr(project_dir, pr)
    return pr


def close_pr(project_dir: Path, pr_id: str, user: str) -> PullRequest:
    pr = _load_pr(project_dir, pr_id)
    if pr is None:
        raise ValueError(f"There is no pull request {pr_id}")
    if pr.status == "merged":
        raise ValueError("A merged pull request cannot be closed")
    pr.status = "closed"
    pr.closed_by = user
    pr.closed_at = _now_iso()
    _save_pr(project_dir, pr)
    return pr


# ---------------------------------------------------------------------------
# Comments / review
# ---------------------------------------------------------------------------


def add_comment(
    project_dir: Path,
    pr_id: str,
    author: str,
    body: str,
    comment_type: str = "human",
    file: str | None = None,
    line: int | None = None,
) -> PRComment:
    pr = _load_pr(project_dir, pr_id)
    if pr is None:
        raise ValueError(f"There is no pull request {pr_id}")
    if not body or not body.strip():
        raise ValueError("Comment body required")
    comment = PRComment(
        id=f"c-{uuid.uuid4().hex[:8]}",
        author=author or "unknown",
        body=body.strip(),
        created_at=_now_iso(),
        comment_type=comment_type if comment_type in ("human", "ai_review") else "human",
        file=file,
        line=line,
        commit=pr_head_sha(project_dir, pr) if file else None,
    )
    pr.comments.append(comment)
    _save_pr(project_dir, pr)
    return comment


#: Where a finding starts: ``transform/gold/a.sql:12: text``, also in a list, in bold or as code.
_FINDING = re.compile(r"^[\s>*#\-\d.)]*[`*\[]*(?P<file>[\w./\-]+\.\w+):(?:L|line )?(?P<line>\d+)(?:-\d+)?[`*\]]*(?:\([^)]*\))?[`*]*\s*[:,.\-]*\s*", re.I)


def keep_review(project_dir: Path, pr_id: str, author: str, text: str) -> list[PRComment]:
    """Keep a language model's review on the change: what names a changed file and a line there, the rest as one comment."""
    pr = _load_pr(project_dir, pr_id)
    if pr is None:
        raise ValueError(f"There is no pull request {pr_id}")
    if not text.strip():
        raise ValueError("The review is empty")
    changed = pr_changed_files(project_dir, pr)
    general: list[str] = []
    findings: list[tuple[str, int, list[str]]] = []
    into = general
    for row in text.strip().splitlines():
        found = _FINDING.match(row)
        path = found and next((f for f in changed if f == found["file"] or f.endswith(f"/{found['file']}")), None)
        if found and path:
            into = [row[found.end():].removeprefix("**").strip()]
            findings.append((path, int(found["line"]), into))
        elif row.startswith("#") and into is not general:
            into = general
            into.append(row)
        else:
            into.append(row)
    head, now = pr_head_sha(project_dir, pr), _now_iso()
    kept = [
        PRComment(id=f"c-{uuid.uuid4().hex[:8]}", author=author, body=body, created_at=now, comment_type="ai_review",
                  file=file, line=line, commit=head)
        for file, line, body in [
            *([(None, None, "\n".join(general).strip())]), *((f, n, "\n".join(b).strip()) for f, n, b in findings)]
        if body
    ]
    pr.comments.extend(kept)
    _save_pr(project_dir, pr)
    return kept


def _same_person(a: str | None, b: str | None) -> bool:
    return bool(a) and bool(b) and a.strip().lower() == b.strip().lower()


def pr_changed_files(project_dir: Path, pr: PullRequest) -> list[str]:
    """The files a change touches, before or after it merged.

    An open change diffs base...head. Once merged, head is part of base and
    that diff is empty, so the merged change's page said it changed nothing;
    the merge commit against its first parent is what it brought in.
    """
    from havn.engine.git import diff_files_between

    if pr.status == "merged" and pr.merge_commit:
        return diff_files_between(project_dir, f"{pr.merge_commit}^1", pr.merge_commit)
    return diff_files_between(project_dir, pr.base_ref, pr.head_ref)


def pr_changed_lines(project_dir: Path, pr: PullRequest, withheld: Callable[[Path], bool] | None = None) -> list[dict]:
    """The same files as ``pr_changed_files``, each with its lines (``git_changes.read_changes``)."""
    from havn.engine.git_changes import read_changes

    if pr.status == "merged" and pr.merge_commit:
        return read_changes(project_dir, "diff", f"{pr.merge_commit}^1", pr.merge_commit, withheld=withheld)
    if _run_git(project_dir, "merge-base", pr.base_ref, pr.head_ref).returncode:
        return read_changes(project_dir, "diff", pr.base_ref, pr.head_ref, withheld=withheld)
    return read_changes(project_dir, "diff", f"{pr.base_ref}...{pr.head_ref}", withheld=withheld)


def same_code(project_dir: Path, a: str | None, b: str | None) -> bool:
    """Whether two commits have the same files, not counting the pull requests' own records.

    A pull request is shared by committing its record to the branch it is
    about, so every comment and approval that is shared moves the branch.
    """
    if not a or not b:
        return False
    if a == b:
        return True
    records = f":(top,exclude){project_prefix(project_dir)}.havn/prs"
    return _run_git(project_dir, "diff", "--quiet", a, b, "--", ":(top)", records).returncode == 0


def pr_head_sha(project_dir: Path, pr: PullRequest) -> str | None:
    """The commit the PR's branch points at now, or None if it cannot be resolved."""
    res = _run_git(project_dir, "rev-parse", "--verify", "--quiet", f"{pr.head_ref}^{{commit}}")
    sha = res.stdout.strip() if res.returncode == 0 else ""
    return sha or None


def approve_pr(project_dir: Path, pr_id: str, reviewer: str) -> PullRequest:
    pr = _load_pr(project_dir, pr_id)
    if pr is None:
        raise ValueError(f"There is no pull request {pr_id}")
    if pr.status != "open":
        raise ValueError(f"Cannot approve a pull request that is {pr.status}")
    reviewer = reviewer or "unknown"
    if _same_person(reviewer, pr.author):
        raise ValueError(
            "You opened this change, so someone else has to approve it. "
            "To merge without review, turn off 'requires approval' for this change."
        )
    head_sha = pr_head_sha(project_dir, pr)
    if head_sha is None:
        raise ValueError(f"Branch '{pr.head_ref}' could not be resolved, so there is nothing to approve")
    if reviewer not in pr.approvers:
        pr.approvers.append(reviewer)
    pr.approved_shas[reviewer] = head_sha
    # Remove from change_requesters if they previously requested changes
    pr.change_requesters = [r for r in pr.change_requesters if r != reviewer]
    _save_pr(project_dir, pr)
    return pr


def request_changes(project_dir: Path, pr_id: str, reviewer: str, reason: str = "") -> PullRequest:
    pr = _load_pr(project_dir, pr_id)
    if pr is None:
        raise ValueError(f"There is no pull request {pr_id}")
    if pr.status != "open":
        raise ValueError(f"Cannot request changes on a pull request that is {pr.status}")
    reviewer = reviewer or "unknown"
    if reviewer not in pr.change_requesters:
        pr.change_requesters.append(reviewer)
    # Clear any prior approval from this reviewer
    pr.approvers = [r for r in pr.approvers if r != reviewer]
    pr.approved_shas.pop(reviewer, None)
    if reason.strip():
        pr.comments.append(PRComment(
            id=f"c-{uuid.uuid4().hex[:8]}",
            author=reviewer,
            body=f"Requested changes: {reason.strip()}",
            created_at=_now_iso(),
        ))
    _save_pr(project_dir, pr)
    return pr
