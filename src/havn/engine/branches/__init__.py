"""A warehouse per git branch.

With ``branches: {enabled: true}`` in project.yml, checking out a git branch
also switches to that branch's data. On any branch other than the main one,
the warehouse resolves to a file of its own (``.havn/branches/<branch>.duckdb``
by default) that starts empty. Every model the branch has not built is read
from the *base* warehouse -- the ``base`` environment's, or the top-level
``database.path`` -- through defer (:mod:`havn.engine.defer`): the base is
attached read-only for the length of a run, and unbuilt references are
rewritten to it. So a branch warehouse is cheap to create, and only what the
branch changes is ever materialized in it.

The pieces:

- **Resolution** (:func:`resolve_branch`) runs inside ``load_project``, so
  every command and the server see the same warehouse. It reads ``.git/HEAD``
  directly rather than shelling out, because it runs on every config load.
  Explicit choices win over it: ``--env`` and ``.havn-env`` keep the
  environment they name. ``HAVN_BRANCH`` (or a command's ``--name``) forces a
  branch, which is how CI names the branch on a detached pull-request
  checkout.
- **Plan** (:func:`plan_branch`): ``state:modified+`` judged against the
  *base* warehouse's build state -- the models whose SQL or upstream differs
  from what the base last built, plus everything downstream.
- **Build** (:func:`build_branch`) builds the plan into the branch warehouse
  with defer to the base, and drops branch copies of models that no longer
  differ from the base so they fall through to it again.
- **Status** (:func:`branch_status`): what is materialized locally, what is
  deferred, and which local models are stale because the base rebuilt one of
  their deferred upstreams after them.
- **Diff** (:func:`diff_branch`): schema and row-level diff of every model the
  branch built against the same model in the base, through
  :func:`havn.engine.diff.diff_model`. :func:`format_markdown` renders it for
  a pull-request comment and ``havn branch diff --markdown``.
- **Housekeeping** (:func:`list_branch_warehouses`, :func:`clean_branches`,
  :func:`remove_branch_warehouse`).

Safety: nothing here writes to the base. Every base access is a read-only
ATTACH, and the delete paths refuse any file that is the base, an
environment's warehouse, or not a branch warehouse at all.
"""

from __future__ import annotations

from .git_head import GitHead, detect_main_branches, read_git_head
from .paths import (
    BranchError,
    ENV_VAR,
    base_warehouse_path,
    branch_slug,
    branch_warehouse_path,
    require_active,
    require_base,
    resolve_branch,
    write_branch_record,
)
from .diff import diff_branch, diff_has_changes
from .markdown import MARKDOWN_LIMIT, MARKDOWN_MARKER, format_markdown
from .origin import built_unlike, choose, numbers_from, on_its_own, shared_sentence
from .listing import clean_branches, list_branch_warehouses, remove_branch_warehouse
from .status import (
    base_attached,
    branch_status,
    branch_summary,
    build_branch,
    plan_branch,
)

__all__ = [
    "BranchError",
    "ENV_VAR",
    "GitHead",
    "MARKDOWN_LIMIT",
    "MARKDOWN_MARKER",
    "base_attached",
    "base_warehouse_path",
    "branch_slug",
    "branch_status",
    "branch_summary",
    "branch_warehouse_path",
    "build_branch",
    "built_unlike",
    "choose",
    "clean_branches",
    "detect_main_branches",
    "diff_branch",
    "diff_has_changes",
    "format_markdown",
    "list_branch_warehouses",
    "numbers_from",
    "on_its_own",
    "plan_branch",
    "read_git_head",
    "remove_branch_warehouse",
    "require_active",
    "require_base",
    "resolve_branch",
    "shared_sentence",
    "write_branch_record",
]
