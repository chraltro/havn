"""The review prompt handed to an AI agent for a pull request."""

from __future__ import annotations

from pathlib import Path

from havn.engine.git import diff_files_between

from .store import PullRequest


# ---------------------------------------------------------------------------
# Review prompt
# ---------------------------------------------------------------------------


def _rows(entry: dict, side: str) -> str:
    """A table's row count; None is one that is kept from the reader."""
    rows = entry.get(side, 0)
    return "unknown number of" if rows is None else str(rows)


def build_review_prompt(
    project_dir: Path,
    pr: PullRequest,
    build: dict | None = None,
) -> str:
    """Construct a plain-text prompt for the developer's own agent.

    The server does NOT call any LLM. It just returns this text; the web UI
    (via the existing agent sidebar WebSocket) or the CLI (piping to stdout)
    sends it to whichever agent the developer uses.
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
    lines.append(f"# PR {pr.id}: {pr.title}")
    lines.append(f"Author: {pr.author}")
    lines.append(f"Branch: {pr.head_ref} -> {pr.base_ref}")
    if pr.description:
        lines.append("")
        lines.append("## Description")
        lines.append(pr.description)

    # Changed files
    changed_files = diff_files_between(project_dir, pr.base_ref, pr.head_ref)
    lines.append("")
    lines.append("## Files changed")
    if changed_files:
        for f in changed_files:
            lines.append(f"- {f}")
    else:
        lines.append("(no files detected)")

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
                )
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
