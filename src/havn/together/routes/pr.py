"""Pull request API routes."""

from __future__ import annotations

import logging
import threading

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from havn.engine.database import ensure_meta_table
from havn.engine.git import is_dirty, run_git
from havn.engine.transform.discovery import build_dag, discover_all_models
from havn.engine.write_queue import cursor_for
from havn.server.deps import (
    DETAILS_KEPT_BACK,
    DbConn,
    DbConnReadOnly,
    actor_of,
    applies_rules_to,
    counts_withheld_from,
    details_withheld_from,
    get_auth_enabled,
    get_project_dir,
    get_shared_conn,
    require_permission,
)
from havn.server.routes.files import kept_from
from havn.server.routes.git import author_of, follow_checkout
from havn.together.pr import (
    add_comment,
    approve_pr,
    build_pr,
    build_review_prompt,
    can_merge,
    close_pr,
    compute_lineage_impact,
    create_pr,
    get_latest_build,
    get_pr,
    independent_approvers,
    keep_review,
    list_prs,
    merge_ignored_paths,
    merge_pr,
    pr_changed_files,
    pr_changed_lines,
    pr_head_sha,
    pr_state_status,
    request_changes,
    same_code,
    stale_approval_message,
    stale_approvers,
    undo_merge,
    update_pr,
)
from havn.together.pr.diffing import SAMPLES

logger = logging.getLogger("havn.server")
router = APIRouter(tags=["pr"])


# --- Pydantic models ---


class CreatePrRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=250)
    description: str = Field(default="", max_length=10000)
    base_ref: str = Field(..., min_length=1, max_length=250)
    head_ref: str = Field(..., min_length=1, max_length=250)
    author: str = Field(default="local", max_length=100)
    require_approval: bool = True


class UpdatePrRequest(BaseModel):
    title: str | None = Field(default=None, max_length=250)
    description: str | None = Field(default=None, max_length=10000)
    require_approval: bool | None = None


class CommentRequest(BaseModel):
    body: str = Field(..., min_length=1, max_length=10000)
    author: str = Field(default="local", max_length=100)
    comment_type: str = Field(default="human", pattern="^(human|ai_review)$")
    file: str | None = Field(default=None, max_length=500)
    line: int | None = None


class ReviewerActionRequest(BaseModel):
    reviewer: str = Field(default="local", max_length=100)
    reason: str = Field(default="", max_length=2000)


class AiReviewRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=60000)
    author: str = Field(default="AI review", max_length=100)


class MergeRequest(BaseModel):
    user: str = Field(default="local", max_length=100)


class CloseRequest(BaseModel):
    user: str = Field(default="local", max_length=100)


# --- Helpers ---


def _pr_to_dict(pr) -> dict:
    """The PR record, plus which approvals count for the branch's current commit.

    ``approvers`` lists everyone who ever approved; only ``current_approvers``
    vouch for the code as it is now. Clients that counted ``approvers``
    offered Merge for a change the server then refused.
    """
    data = pr.to_dict()
    head = pr_head_sha(get_project_dir(), pr)
    data["current_approvers"] = independent_approvers(get_project_dir(), pr, head)
    data["stale_approvers"] = stale_approvers(get_project_dir(), pr, head)
    return data


# --- PR lifecycle ---


# --- State status (registered before /api/prs/{pr_id} so it isn't shadowed) ---


@router.get("/api/prs/state-status")
def pr_state_status_endpoint(request: Request):
    require_permission(request, "read")

    project_dir = get_project_dir()
    return pr_state_status(project_dir)


@router.get("/api/prs")
def list_prs_endpoint(
    request: Request,
    status: str | None = None,
):
    require_permission(request, "read")

    project_dir = get_project_dir()
    prs = list_prs(project_dir, status=status)
    return [_pr_to_dict(p) for p in prs]


@router.post("/api/prs")
def create_pr_endpoint(req: CreatePrRequest, request: Request):
    user = require_permission(request, "write")

    # Same rule as update_pr_endpoint: waiving review lets the change merge
    # unreviewed, so only an admin may do it. Without this, an editor could
    # skip the admin check by opening the PR with approval already off.
    if req.require_approval is False:
        require_permission(request, "manage_users")

    project_dir = get_project_dir()
    try:
        pr = create_pr(
            project_dir,
            title=req.title,
            description=req.description,
            base_ref=req.base_ref,
            head_ref=req.head_ref,
            author=actor_of(user, req.author),
            require_approval=req.require_approval,
        )
    except ValueError as e:
        raise HTTPException(400, str(e))
    return _pr_to_dict(pr)


@router.get("/api/prs/{pr_id}")
def get_pr_endpoint(pr_id: str, request: Request):
    require_permission(request, "read")

    project_dir = get_project_dir()
    pr = get_pr(project_dir, pr_id)
    if pr is None:
        raise HTTPException(404, f"There is no pull request {pr_id}")
    return _pr_to_dict(pr)


@router.patch("/api/prs/{pr_id}")
def update_pr_endpoint(pr_id: str, req: UpdatePrRequest, request: Request):
    require_permission(request, "write")

    # Turning approval off lets a change merge unreviewed, so with auth on only
    # an admin may do it (an author could otherwise waive their own review).
    if req.require_approval is False:
        require_permission(request, "manage_users")

    project_dir = get_project_dir()
    try:
        pr = update_pr(
            project_dir,
            pr_id,
            title=req.title,
            description=req.description,
            require_approval=req.require_approval,
        )
    except ValueError as e:
        raise HTTPException(400, str(e))
    return _pr_to_dict(pr)


@router.post("/api/prs/{pr_id}/close")
def close_pr_endpoint(pr_id: str, req: CloseRequest, request: Request):
    user = require_permission(request, "write")

    project_dir = get_project_dir()
    try:
        pr = close_pr(project_dir, pr_id, actor_of(user, req.user))
    except ValueError as e:
        raise HTTPException(400, str(e))
    return _pr_to_dict(pr)


# --- Comments / review ---


@router.get("/api/prs/{pr_id}/comments")
def list_comments_endpoint(pr_id: str, request: Request):
    require_permission(request, "read")

    project_dir = get_project_dir()
    pr = get_pr(project_dir, pr_id)
    if pr is None:
        raise HTTPException(404, f"There is no pull request {pr_id}")
    return [c.to_dict() for c in pr.comments]


def _comment_author(user: dict, req) -> str:
    """Who a comment is shown as.

    A human comment is by whoever is signed in. An AI review keeps its label
    (the agent's name), but with auth on it also names the account that
    posted it: the label was free text, so any writer could post a comment
    under any name, a colleague's included.
    """
    if req.comment_type != "ai_review":
        return actor_of(user, req.author)
    label = (req.author or "AI review").strip() or "AI review"
    if get_auth_enabled():
        return f"{label} via {user['username']}"
    return label


@router.post("/api/prs/{pr_id}/comments")
def add_comment_endpoint(pr_id: str, req: CommentRequest, request: Request):
    user = require_permission(request, "write")

    project_dir = get_project_dir()
    try:
        comment = add_comment(
            project_dir,
            pr_id,
            author=_comment_author(user, req),
            body=req.body,
            comment_type=req.comment_type,
            file=req.file,
            line=req.line,
        )
    except ValueError as e:
        raise HTTPException(400, str(e))
    return comment.to_dict()


@router.post("/api/prs/{pr_id}/ai-review")
def keep_ai_review_endpoint(pr_id: str, req: AiReviewRequest, request: Request):
    """Keep what a language model wrote about the change, each finding at the line it is about."""
    user = require_permission(request, "write")

    label = _comment_author(user, CommentRequest(body="-", author=req.author, comment_type="ai_review"))
    try:
        kept = keep_review(get_project_dir(), pr_id, author=label, text=req.text)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return [c.to_dict() for c in kept]


@router.post("/api/prs/{pr_id}/approve")
def approve_pr_endpoint(pr_id: str, req: ReviewerActionRequest, request: Request):
    user = require_permission(request, "write")

    project_dir = get_project_dir()
    try:
        pr = approve_pr(project_dir, pr_id, actor_of(user, req.reviewer))
    except ValueError as e:
        raise HTTPException(400, str(e))
    return _pr_to_dict(pr)


@router.post("/api/prs/{pr_id}/request-changes")
def request_changes_endpoint(pr_id: str, req: ReviewerActionRequest, request: Request):
    user = require_permission(request, "write")

    project_dir = get_project_dir()
    try:
        pr = request_changes(project_dir, pr_id, actor_of(user, req.reviewer), reason=req.reason)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return _pr_to_dict(pr)


# --- Build ---


@router.post("/api/prs/{pr_id}/build")
def build_pr_endpoint(pr_id: str, request: Request, conn: DbConn):
    require_permission(request, "execute")

    project_dir = get_project_dir()
    if get_pr(project_dir, pr_id) is None:
        raise HTTPException(404, f"There is no pull request {pr_id}")

    # Run build on a dedicated cursor in a background thread so the HTTP
    # request returns immediately and long transforms don't block API reads
    def _run():
        cursor = None
        try:
            cursor = cursor_for(get_shared_conn())
            build_pr(project_dir, pr_id, cursor)
        except Exception as e:
            logger.error("PR build '%s' failed: %s", pr_id, e)
        finally:
            if cursor is not None:
                try:
                    cursor.close()
                except Exception:
                    pass

    t = threading.Thread(target=_run, daemon=True)
    t.start()
    return {"status": "started", "pr_id": pr_id}


@router.get("/api/prs/{pr_id}/build")
def get_latest_build_endpoint(pr_id: str, request: Request, conn: DbConnReadOnly):
    user = require_permission(request, "read")

    ensure_meta_table(conn)
    build = get_latest_build(conn, pr_id)
    if build is None:
        return {"pr_id": pr_id, "status": "none"}
    return _build_shown_to(user, conn, build)


def _build_shown_to(user: dict, conn, build: dict | None) -> dict | None:
    """A build without the sizes, figures and error texts that are kept from ``user``."""
    if not build:
        return build
    governed, noted, withheld = applies_rules_to(user, conn), details_withheld_from(user, conn), counts_withheld_from(user, conn)
    if build.get("error") and governed:
        build["error"] = DETAILS_KEPT_BACK
    for name, table in (build.get("data_diff") or {}).items():
        # The branch may read a masked column that main does not, so what applies to the table today does not say it all.
        if governed or user.get("agent"):
            table["samples_withheld"] = any(table.pop(key, None) for key in SAMPLES)
        if withheld(name):
            table.update({k: None for k in ("main_rows", "pr_rows", "added_rows", "removed_rows", "modified_rows", "changed_columns", "key_problem") if k in table})
    for metric in build.get("metric_diff") or []:
        if noted(metric.get("model")):
            metric.update(base=None, pr=None, delta=None, delta_pct=None, series=None, error=DETAILS_KEPT_BACK)
    return build


# --- Merge ---


@router.post("/api/prs/{pr_id}/merge")
def merge_pr_endpoint(pr_id: str, req: MergeRequest, request: Request, conn: DbConn):
    user = require_permission(request, "execute")

    project_dir = get_project_dir()
    result = merge_pr(project_dir, pr_id, actor_of(user, req.user), conn, author=author_of(user), to_base=True)
    if not result.get("success"):
        raise HTTPException(400, result.get("error", "merge failed"))

    return {**result, "warehouse": follow_checkout()}


@router.post("/api/prs/{pr_id}/undo")
def undo_merge_endpoint(pr_id: str, req: MergeRequest, request: Request):
    """Take a merged change out of the base branch again, with a commit of its own."""
    user = require_permission(request, "execute")

    result = undo_merge(get_project_dir(), pr_id, actor_of(user, req.user), author=author_of(user))
    if not result["success"]:
        raise HTTPException(400, result["error"])
    return result


# --- Review prompt ---


@router.get("/api/prs/{pr_id}/review-prompt")
def review_prompt_endpoint(pr_id: str, request: Request, conn: DbConnReadOnly):
    user = require_permission(request, "read")

    project_dir = get_project_dir()
    pr = get_pr(project_dir, pr_id)
    if pr is None:
        raise HTTPException(404, f"There is no pull request {pr_id}")
    ensure_meta_table(conn)
    build = _build_shown_to(user, conn, get_latest_build(conn, pr_id))
    prompt = build_review_prompt(project_dir, pr, build=build, changes=pr_changed_lines(project_dir, pr, withheld=kept_from(user, project_dir)))
    return PlainTextResponse(prompt)


# --- Diff / lineage impact ---


@router.get("/api/prs/{pr_id}/diff")
def pr_diff_endpoint(pr_id: str, request: Request):
    """The files the change touches, and in ``changes`` the lines of each."""
    user = require_permission(request, "read")

    project_dir = get_project_dir()
    pr = get_pr(project_dir, pr_id)
    if pr is None:
        raise HTTPException(404, f"There is no pull request {pr_id}")
    files = pr_changed_files(project_dir, pr)
    changes = pr_changed_lines(project_dir, pr, withheld=kept_from(user, project_dir))
    return {"files": files, "changes": changes, "base_ref": pr.base_ref, "head_ref": pr.head_ref}


@router.get("/api/prs/{pr_id}/lineage-impact")
def pr_lineage_impact_endpoint(pr_id: str, request: Request):
    require_permission(request, "read")

    project_dir = get_project_dir()
    pr = get_pr(project_dir, pr_id)
    if pr is None:
        raise HTTPException(404, f"There is no pull request {pr_id}")
    files = pr_changed_files(project_dir, pr)
    # Packages are part of the DAG, so a package model that reads a changed
    # project model is part of the impact.
    dag = build_dag(discover_all_models(project_dir))
    return compute_lineage_impact(files, dag, project_dir)


# --- Ship: one review of a change, with its merge gate ---


@router.get("/api/prs/{pr_id}/review")
def pr_review_endpoint(pr_id: str, request: Request, conn: DbConnReadOnly):
    """Everything the Ship page shows for one change, in one call.

    Combines the PR, its changed files, the lineage impact (with the edges
    between the affected models so the page can draw them), the latest build
    and its data diff, and a gate: the checks ``merge_pr`` enforces, marked
    ``required``, plus whether a build of the branch's current head passed.
    """
    user = require_permission(request, "read")

    project_dir = get_project_dir()
    pr = get_pr(project_dir, pr_id)
    if pr is None:
        raise HTTPException(404, f"There is no pull request {pr_id}")

    files = pr_changed_files(project_dir, pr)
    models = discover_all_models(project_dir)
    by_name = {m.full_name: m for m in models}

    ensure_meta_table(conn)
    build = _build_shown_to(user, conn, get_latest_build(conn, pr_id))

    # A finished build knows the PR branch's own DAG (new models included);
    # without one, compute the impact from the base checkout.
    impact = (build or {}).get("lineage_impact") or compute_lineage_impact(
        files, models, project_dir
    )
    changed = list(impact.get("changed") or [])
    impacted = list(impact.get("impacted") or [])
    upstream = sorted({
        dep
        for name in changed
        for dep in (by_name[name].depends_on if name in by_name else [])
        if dep not in changed and dep not in impacted
    })
    in_graph = set(changed) | set(impacted) | set(upstream)
    edges = sorted({
        (dep, m.full_name)
        for m in models
        if m.full_name in in_graph
        for dep in m.depends_on
        if dep in in_graph and m.full_name not in upstream
    })

    def rel(name: str) -> str | None:
        m = by_name.get(name)
        if m is None:
            return None
        try:
            return m.path.relative_to(project_dir).as_posix()
        except ValueError:
            return None

    nodes = (
        [{"name": n, "role": "upstream", "path": rel(n)} for n in upstream]
        + [{"name": n, "role": "changed", "path": rel(n)} for n in changed]
        + [{"name": n, "role": "impacted", "path": rel(n)} for n in impacted]
    )

    head_sha = None
    res = run_git(project_dir, "rev-parse", pr.head_ref)
    if res.returncode == 0:
        head_sha = res.stdout.strip() or None

    gate: list[dict] = []

    def check(key: str, label: str, state: str, detail: str, required: bool) -> None:
        gate.append({"key": key, "label": label, "state": state, "detail": detail, "required": required})

    # Build: advisory (merge does not require it) but shown first.
    if build is None:
        check("build", "Built and checked", "pending",
              "Not built yet. A build runs every model on the branch and its checks.", False)
    elif build.get("status") == "running":
        check("build", "Built and checked", "pending", "Build running…", False)
    elif build.get("status") == "error":
        check("build", "Built and checked", "fail", build.get("error") or "Build failed", False)
    elif head_sha and build.get("branch_head") and not same_code(project_dir, build["branch_head"], head_sha):
        check("build", "Built and checked", "warn",
              f"Built {build['branch_head'][:7]}; the branch is now at {head_sha[:7]}. Rebuild to check the latest commit.",
              False)
    else:
        check("build", "Built and checked", "pass",
              f"Every model built, and every unit test and error-level check passed ({build.get('duration_ms') or 0} ms).",
              False)

    if pr.status != "open":
        check("open", "Open", "fail", f"This pull request is {pr.status}.", True)

    if pr.change_requesters:
        check("changes", "No changes requested", "fail",
              f"Changes requested by {', '.join(pr.change_requesters)}.", True)
    else:
        check("changes", "No changes requested", "pass", "No reviewer has requested changes.", True)

    head_sha = pr_head_sha(project_dir, pr)
    approvals = independent_approvers(project_dir, pr, head_sha)
    stale = stale_approvers(project_dir, pr, head_sha)
    if not pr.require_approval:
        check("approval", "Approved", "pass", "This pull request does not require approval.", True)
    elif approvals:
        check("approval", "Approved", "pass", f"Approved by {', '.join(approvals)}.", True)
    elif stale:
        msg = stale_approval_message(pr, stale)
        check("approval", "Approved", "pending", msg[0].upper() + msg[1:], True)
    else:
        check("approval", "Approved", "pending",
              f"Needs an approval from someone other than {pr.author}.", True)

    mc = can_merge(project_dir, pr) if pr.status == "open" else {"can_merge": False, "reason": None}
    if pr.status == "open":
        if mc.get("can_merge"):
            check("conflicts", "Merges cleanly", "pass", f"No conflicts with {pr.base_ref}.", True)
        else:
            check("conflicts", "Merges cleanly", "fail", mc.get("reason") or "Cannot merge.", True)

    dirty = is_dirty(project_dir, ignore=merge_ignored_paths(project_dir))
    check("clean", "Working tree clean", "fail" if dirty else "pass",
          "Commit or stash local changes first; merging checks out the base branch."
          if dirty else "No uncommitted changes to the project's files.", True)

    ready = all(g["state"] == "pass" for g in gate if g["required"])

    return {
        "pr": pr.to_dict(),
        "files": files,
        "head_sha": head_sha,
        "impact": {"nodes": nodes, "edges": [list(e) for e in edges]},
        "build": build,
        "gate": gate,
        "ready": ready,
        "build_current": gate[0]["state"] == "pass",
        # What POST /api/prs/{id}/merge does, in order, and what it leaves to you.
        "plan": [
            "Keep a copy of the tables as they are now",
            f"Check out {pr.base_ref} and merge {pr.head_ref} with --no-ff",
            f"Mark the pull request merged, and commit its record. The server then stands on {pr.base_ref}. The merge can be undone here afterwards",
        ],
        "after_merge": "Merging changes the code, not the data: deploy "
                       f"{pr.base_ref} to an environment to rebuild the changed models there.",
    }
