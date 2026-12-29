"""The review prompt handed to an AI agent for a pull request."""

from __future__ import annotations

import re
from pathlib import Path

from .lifecycle import pr_changed_lines
from .store import PullRequest


# ---------------------------------------------------------------------------
# Review prompt
# ---------------------------------------------------------------------------


def _rows(entry: dict, side: str) -> str:
    """A table's row count; None is one that is kept from the reader."""
    rows = entry.get(side, 0)
    return "unknown number of" if rows is None else str(rows)


_STATUS = {"A": "new", "D": "removed", "R": "renamed", "C": "copied"}
#: Files whose lines are code or text. The lines of the others may be the data itself.
_CODE = (".sql", ".py", ".yml", ".yaml", ".md", ".toml", ".jinja", ".j2")
_ROOM = 60_000


def _named(change: dict) -> str:
    kind = _STATUS.get(change["status"])
    before = f", was {change['old_path']}" if change.get("old_path") else ""
    return f"{change['path']} ({kind}{before})" if kind else change["path"]


def _lines_of(changes: list[dict]) -> list[str]:
    """The changed lines, as a unified diff for each file, for as many files as there is room for."""
    out: list[str] = []
    room = _ROOM
    for change in changes:
        why = None
        if change.get("withheld"):
            why = "kept from the person who asks for this review"
        elif not change["path"].lower().endswith(_CODE):
            why = "not code, so its lines are left out"
        elif change.get("binary") or not change["patch"]:
            why = "no lines to show"
        elif len(change["patch"]) > room:
            why = "left out, since the changes are long"
        out += ["", f"### {change['path']}"]
        if why:
            out.append(f"({why})")
            continue
        room -= len(change["patch"])
        # A fence longer than any in the file.
        fence = "`" * max(3, 1 + max((len(run) for run in re.findall(r"`+", change["patch"])), default=0))
        out += [f"{fence}diff", change["patch"].rstrip("\n"), fence]
        if change.get("cut"):
            out.append("(the rest is left out)")
    return ["", "## Changed lines", *out] if out else []


def build_review_prompt(
    project_dir: Path,
    pr: PullRequest,
    build: dict | None = None,
    changes: list[dict] | None = None,
) -> str:
    """Construct a plain-text prompt for the developer's own agent.

    The server does NOT call any LLM. It just returns this text; the web UI
    (via the existing agent sidebar WebSocket) or the CLI (piping to stdout)
    sends it to whichever agent the developer uses.

    ``changes`` is the files with their lines (``lifecycle.pr_changed_lines``).
    """
    lines: list[str] = []
    lines.append(
        f"You are reviewing a pull request for a havn data platform project."
    )
    lines.append(
        "Look for SQL correctness, missing assertions or contracts, row-count"
        " anomalies, schema regressions, and lineage impact issues. Suggest"
        " specific file:line fixes where possible."
    )
    lines.append("")
    lines.append(f"# Pull request {pr.id}: {pr.title}")
    lines.append(f"Author: {pr.author}")
    lines.append(f"Branch: {pr.head_ref} -> {pr.base_ref}")
    if pr.description:
        lines.append("")
        lines.append("## Description")
        lines.append(pr.description)

    # Changed files
    changes = pr_changed_lines(project_dir, pr) if changes is None else changes
    lines.append("")
    lines.append("## Files changed")
    lines += [f"- {_named(c)}" for c in changes] or ["(no files detected)"]
    lines += _lines_of([c for c in changes if ".havn/prs/" not in c["path"]])

    # Data impact
    if build and build.get("data_diff"):
        lines.append("")
        lines.append("## Data impact")
        modified = []
        added = []
        removed = []
        for fqn, d in build["data_diff"].items():
            status = d.get("status")
            if status == "modified":
                modified.append((fqn, d))
            elif status == "added":
                added.append((fqn, d))
            elif status == "removed":
                removed.append((fqn, d))
        if added:
            lines.append("### New tables")
            for fqn, d in added:
                lines.append(f"- {fqn} ({_rows(d, 'pr_rows')} rows)")
        if removed:
            lines.append("### Removed tables")
            for fqn, d in removed:
                lines.append(f"- {fqn} (was {_rows(d, 'main_rows')} rows)")
        if modified:
            lines.append("### Modified tables")
            for fqn, d in modified:
                if d.get("pr_rows", 0) is None:
                    lines.append(f"- {fqn}")
                    continue
                delta = (d.get("pr_rows", 0) or 0) - (d.get("main_rows", 0) or 0)
                sign = "+" if delta >= 0 else ""
                lines.append(
                    f"- {fqn}: {d.get('main_rows', 0)} -> {d.get('pr_rows', 0)} "
                    f"({sign}{delta}), +{d.get('added_rows', 0)}/-{d.get('removed_rows', 0)} rows"
                    + (f", {d['modified_rows']} changed" if d.get("modified_rows") else "")
                )
                if d.get("changed_columns"):
                    lines.append("    changed in " + ", ".join(f"{c['column']} ({c['rows']} rows)" for c in d["changed_columns"][:10]))
                for sc in d.get("schema_changes") or []:
                    if sc.get("type") == "added":
                        lines.append(f"    + column {sc['column']} ({sc.get('data_type', '?')})")
                    elif sc.get("type") == "removed":
                        lines.append(f"    - column {sc['column']}")
                    elif sc.get("type") == "type_changed":
                        lines.append(
                            f"    ~ column {sc['column']}: {sc.get('from')} -> {sc.get('to')}"
                        )
        if not (added or removed or modified):
            lines.append("(no data changes detected)")
    else:
        lines.append("")
        lines.append("## Data impact")
        lines.append("(no build run yet — run `havn pr build` first for data diff)")

    # Lineage impact
    if build and build.get("lineage_impact"):
        li = build["lineage_impact"]
        lines.append("")
        lines.append("## Lineage impact")
        if li.get("changed"):
            lines.append(f"Changed models: {', '.join(li['changed'])}")
        if li.get("impacted"):
            lines.append(f"Downstream impacted: {', '.join(li['impacted'])}")
        if not li.get("changed") and not li.get("impacted"):
            lines.append("(none)")

    if pr.comments:
        lines.append("")
        lines.append("## Existing comments")
        for c in pr.comments:
            prefix = "[AI]" if c.comment_type == "ai_review" else "[review]"
            lines.append(f"{prefix} {c.author}: {c.body}")

    lines.append("")
    lines.append(
        "Start every finding on a line of its own with the file and the line in the new"
        " version, like `transform/gold/sales.sql:12: what is wrong`, so that it can be"
        " kept at that line of the change."
    )
    lines.append(
        "Respond with specific, actionable feedback. Do not just praise the"
        " changes — flag any risks, missing tests, or assumptions you would"
        " challenge in code review."
    )
    return "\n".join(lines)
