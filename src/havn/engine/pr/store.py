"""Pull request records: the PRs under .havn/prs/ and the build results in the warehouse."""

from __future__ import annotations

import datetime
import json
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

import duckdb

from havn.clock import stamp, to_store
from havn.textio import read_project_text

logger = logging.getLogger("havn.pr")


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------


@dataclass
class PRComment:
    id: str
    author: str
    body: str
    created_at: str
    comment_type: str = "human"  # "human" or "ai_review"
    file: str | None = None      # optional file anchor
    line: int | None = None      # optional line anchor
    commit: str | None = None    # what the branch was at, for the line to be found in

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "author": self.author,
            "body": self.body,
            "created_at": self.created_at,
            "comment_type": self.comment_type,
            "file": self.file,
            "line": self.line,
            "commit": self.commit,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "PRComment":
        return cls(
            id=data["id"],
            author=data.get("author", ""),
            body=data.get("body", ""),
            created_at=data.get("created_at", ""),
            comment_type=data.get("comment_type", "human"),
            file=data.get("file"),
            line=data.get("line"),
            commit=data.get("commit"),
        )


@dataclass
class PullRequest:
    id: str
    title: str
    description: str
    base_ref: str                    # usually "main"
    head_ref: str                    # the PR branch
    author: str
    status: str = "open"             # open / merged / closed
    created_at: str = ""
    updated_at: str = ""
    comments: list[PRComment] = field(default_factory=list)
    approvers: list[str] = field(default_factory=list)
    # reviewer -> the head commit they approved. An approval vouches for that
    # code only; a later commit on the branch needs a fresh look.
    approved_shas: dict[str, str] = field(default_factory=dict)
    change_requesters: list[str] = field(default_factory=list)
    require_approval: bool = True
    merged_by: str | None = None
    merged_at: str | None = None
    merge_commit: str | None = None
    closed_by: str | None = None
    closed_at: str | None = None
    undone_by: str | None = None
    undone_at: str | None = None
    undo_commit: str | None = None

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "title": self.title,
            "description": self.description,
            "base_ref": self.base_ref,
            "head_ref": self.head_ref,
            "author": self.author,
            "status": self.status,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "comments": [c.to_dict() for c in self.comments],
            "approvers": self.approvers,
            "approved_shas": self.approved_shas,
            "change_requesters": self.change_requesters,
            "require_approval": self.require_approval,
            "merged_by": self.merged_by,
            "merged_at": self.merged_at,
            "merge_commit": self.merge_commit,
            "closed_by": self.closed_by,
            "closed_at": self.closed_at,
            "undone_by": self.undone_by,
            "undone_at": self.undone_at,
            "undo_commit": self.undo_commit,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "PullRequest":
        return cls(
            id=data["id"],
            title=data.get("title", ""),
            description=data.get("description", ""),
            base_ref=data.get("base_ref", "main"),
            head_ref=data.get("head_ref", ""),
            author=data.get("author", ""),
            status=data.get("status", "open"),
            created_at=data.get("created_at", ""),
            updated_at=data.get("updated_at", ""),
            comments=[PRComment.from_dict(c) for c in data.get("comments", [])],
            approvers=data.get("approvers", []),
            approved_shas=data.get("approved_shas", {}) or {},
            change_requesters=data.get("change_requesters", []),
            require_approval=data.get("require_approval", True),
            merged_by=data.get("merged_by"),
            merged_at=data.get("merged_at"),
            merge_commit=data.get("merge_commit"),
            closed_by=data.get("closed_by"),
            closed_at=data.get("closed_at"),
            undone_by=data.get("undone_by"),
            undone_at=data.get("undone_at"),
            undo_commit=data.get("undo_commit"),
        )


# ---------------------------------------------------------------------------
# File helpers
# ---------------------------------------------------------------------------


_VALID_PR_ID = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}$")


class InvalidPrId(ValueError):
    """An id no pull request can have."""


def _validate_pr_id(pr_id: str) -> None:
    if not pr_id or not _VALID_PR_ID.match(pr_id):
        raise InvalidPrId(f"Invalid PR id: {pr_id!r}")


def _pr_dir(project_dir: Path) -> Path:
    return project_dir / ".havn" / "prs"


def _pr_path(project_dir: Path, pr_id: str) -> Path:
    _validate_pr_id(pr_id)
    return _pr_dir(project_dir) / f"{pr_id}.json"


def _now_iso() -> str:
    """UTC ISO 8601 timestamp. Used for all PR timestamps so lexicographic
    sorting agrees with chronological ordering regardless of local timezone."""
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def _save_pr(project_dir: Path, pr: PullRequest, *, again: bool = False) -> None:
    """Write the record. ``again`` is one that was saved already and is to be the same to the letter."""
    _pr_dir(project_dir).mkdir(parents=True, exist_ok=True)
    if not again:
        pr.updated_at = _now_iso()
    _pr_path(project_dir, pr.id).write_text(json.dumps(pr.to_dict(), indent=2), encoding="utf-8")


def _load_pr(project_dir: Path, pr_id: str) -> PullRequest | None:
    path = _pr_path(project_dir, pr_id)
    if not path.exists():
        return None
    try:
        data = json.loads(read_project_text(path))
        return PullRequest.from_dict(data)
    except Exception as e:
        logger.warning("Failed to load PR %s: %s", pr_id, e)
        return None


# ---------------------------------------------------------------------------
# Metadata table
# ---------------------------------------------------------------------------


def ensure_pr_builds_table(conn: duckdb.DuckDBPyConnection) -> None:
    """Kept for compatibility; the table is defined in :mod:`havn.engine.migrations`."""
    from havn.engine.database import ensure_meta_table

    ensure_meta_table(conn)


def _save_build_record(conn: duckdb.DuckDBPyConnection, record: dict) -> None:
    ensure_pr_builds_table(conn)
    # Update in place when the record exists: Ship polls the latest build
    # while it runs, and a delete-then-insert let a poll land in between and
    # see no build at all.
    if conn.execute("SELECT 1 FROM _havn.pr_builds WHERE id = ?", [record["id"]]).fetchone():
        conn.execute(
            "UPDATE _havn.pr_builds SET branch_head = ?, status = ?, finished_at = ?, "
            "duration_ms = ?, data_diff = ?, lineage_impact = ?, contract_results = ?, "
            "error = ?, metric_diff = ? WHERE id = ?",
            [
                record.get("branch_head"),
                record.get("status", "running"),
                to_store(record.get("finished_at")),
                record.get("duration_ms"),
                json.dumps(record["data_diff"]) if record.get("data_diff") is not None else None,
                json.dumps(record["lineage_impact"]) if record.get("lineage_impact") is not None else None,
                json.dumps(record["contract_results"]) if record.get("contract_results") is not None else None,
                record.get("error"),
                json.dumps(record["metric_diff"]) if record.get("metric_diff") is not None else None,
                record["id"],
            ],
        )
        return
    conn.execute(
        "INSERT INTO _havn.pr_builds "
        "(id, pr_id, branch_head, status, started_at, finished_at, duration_ms, "
        " data_diff, lineage_impact, contract_results, error, metric_diff) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            record["id"],
            record["pr_id"],
            record.get("branch_head"),
            record.get("status", "running"),
            to_store(record.get("started_at")),
            to_store(record.get("finished_at")),
            record.get("duration_ms"),
            json.dumps(record["data_diff"]) if record.get("data_diff") is not None else None,
            json.dumps(record["lineage_impact"]) if record.get("lineage_impact") is not None else None,
            json.dumps(record["contract_results"]) if record.get("contract_results") is not None else None,
            record.get("error"),
            json.dumps(record["metric_diff"]) if record.get("metric_diff") is not None else None,
        ],
    )


def _fetch_build_record(
    conn: duckdb.DuckDBPyConnection, pr_id: str
) -> dict | None:
    ensure_pr_builds_table(conn)
    cols = (
        "id, pr_id, branch_head, status, started_at, finished_at, "
        "duration_ms, data_diff, lineage_impact, contract_results, error"
    )
    query = "FROM _havn.pr_builds WHERE pr_id = ? ORDER BY started_at DESC LIMIT 1"
    try:
        row = conn.execute(f"SELECT {cols}, metric_diff {query}", [pr_id]).fetchone()
    except duckdb.Error:
        # A warehouse from before metric_diff, opened read-only.
        row = conn.execute(f"SELECT {cols}, NULL {query}", [pr_id]).fetchone()
    if row is None:
        return None
    return {
        "id": row[0],
        "pr_id": row[1],
        "branch_head": row[2],
        "status": row[3],
        "started_at": stamp(row[4]),
        "finished_at": stamp(row[5]),
        "duration_ms": row[6],
        "data_diff": json.loads(row[7]) if isinstance(row[7], str) else row[7],
        "lineage_impact": json.loads(row[8]) if isinstance(row[8], str) else row[8],
        "contract_results": json.loads(row[9]) if isinstance(row[9], str) else row[9],
        "error": row[10],
        "metric_diff": json.loads(row[11]) if isinstance(row[11], str) else row[11],
    }
