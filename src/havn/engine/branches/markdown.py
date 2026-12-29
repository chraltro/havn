"""A branch diff as the Markdown comment CI posts on a pull request."""

from __future__ import annotations

from typing import Any

from havn.engine.diff_words import before_and_after, say_changed


MARKDOWN_MARKER = "<!-- havn-data-diff -->"
# GitHub rejects issue comments over 65,536 characters.
MARKDOWN_LIMIT = 60_000


# ---------------------------------------------------------------------------
# Markdown
# ---------------------------------------------------------------------------


def _cell(value: Any, limit: int = 60) -> str:
    if value is None:
        return "∅"
    text = str(value).replace("\r", " ").replace("\n", " ").replace("|", "\\|")
    text = text.replace("<", "&lt;").replace(">", "&gt;")
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _rows_table(rows: list[dict], max_rows: int) -> list[str]:
    if not rows:
        return []
    cols = list(rows[0].keys())
    lines = [
        "| " + " | ".join(_cell(c, 40) for c in cols) + " |",
        "| " + " | ".join("---" for _ in cols) + " |",
    ]
    for row in rows[:max_rows]:
        lines.append("| " + " | ".join(_cell(row.get(c)) for c in cols) + " |")
    return lines


def _num(n: Any) -> str:
    return "–" if n is None else f"{int(n):,}"


def _moved(entry: dict, kind: str, sign: str) -> str:
    """How many rows were added, removed or modified; None is a number that is kept from the reader."""
    rows = entry.get(kind, 0)
    return "–" if rows is None else f"{sign}{rows:,}" if rows else "0"


def _schema_label(changes: list[dict]) -> str:
    if not changes:
        return "–"
    adds = sum(1 for c in changes if c["change"] == "added")
    drops = sum(1 for c in changes if c["change"] == "removed")
    types = sum(1 for c in changes if c["change"] == "type_changed")
    parts = []
    if adds:
        parts.append(f"+{adds} col")
    if drops:
        parts.append(f"−{drops} col")
    if types:
        parts.append(f"~{types} type")
    return ", ".join(parts)


_STATUS_LABEL = {
    "added": "new",
    "changed": "changed",
    "unchanged": "unchanged",
    "removed": "removed",
    "not_built": "not built",
    "error": "error",
}


def format_markdown(report: dict, *, max_samples: int = 5) -> str:
    """The data diff as a GitHub pull-request comment.

    Starts with :data:`MARKDOWN_MARKER` so CI can find and update its own
    comment instead of adding one per push. Kept under GitHub's comment size
    limit by dropping sample rows (then shrinking them) when it would not fit.
    """
    for samples in (max_samples, 2, 0):
        text = _format_markdown(report, max_samples=samples)
        if len(text) <= MARKDOWN_LIMIT:
            return text
    return text[:MARKDOWN_LIMIT] + "\n\n_(truncated)_\n"


def _format_markdown(report: dict, *, max_samples: int) -> str:
    branch = report.get("branch") or "?"
    base = report.get("base") or "base"
    lines = [MARKDOWN_MARKER, f"## havn data diff: `{branch}` vs `{base}`", ""]
    s = report.get("summary", {})
    entries = report.get("models", [])
    shown = [e for e in entries if e["status"] != "unchanged"]
    unchanged = [e for e in entries if e["status"] == "unchanged"]
    commit = (report.get("commit") or "")[:7]

    facts = []
    for key, label in (
        ("changed", "changed"), ("added", "new"), ("removed", "removed"),
        ("not_built", "not built"), ("error", "failed to diff"),
    ):
        if s.get(key):
            facts.append(f"{s[key]} {label}")
    if s.get("unchanged"):
        facts.append(f"{s['unchanged']} rebuilt with identical data")
    summary = ", ".join(facts) if facts else "no models differ from the base"
    lines.append(summary + (f" · commit `{commit}`" if commit else ""))
    lines.append("")

    if not shown:
        lines.append("No data changes: every model this branch builds matches the base.")
    else:
        lines.append("| Model | Status | Rows (base → branch) | Added | Removed | Modified | Schema |")
        lines.append("|---|---|---|---:|---:|---:|---|")
        for e in shown:
            rows = f"{_num(e.get('before'))} → {_num(e.get('after'))}"
            lines.append(
                f"| `{e['model']}` | {_STATUS_LABEL.get(e['status'], e['status'])} | {rows} "
                f"| {_moved(e, 'added', '+')} "
                f"| {_moved(e, 'removed', '−')} "
                f"| {_moved(e, 'modified', '~')} "
                f"| {_schema_label(e.get('schema_changes') or [])} |"
            )

        for e in shown:
            details: list[str] = []
            if e["status"] == "error":
                details.append(f"Diff failed: `{_cell(e.get('error'), 300)}`")
            elif e["status"] == "not_built":
                details.append("Planned for this branch but not built yet. Run `havn branch build`.")
            elif e["status"] == "removed":
                details.append(f"No longer defined on this branch; the base holds {_num(e.get('before'))} rows.")
            for sc in e.get("schema_changes") or []:
                if sc["change"] == "added":
                    details.append(f"- added column `{sc['column']}` ({sc.get('new_type')})")
                elif sc["change"] == "removed":
                    details.append(f"- removed column `{sc['column']}` ({sc.get('old_type')})")
                else:
                    details.append(
                        f"- `{sc['column']}`: {sc.get('old_type')} → {sc.get('new_type')}"
                    )
            if e.get("changed_columns"):
                details.append(f"- changed in {_cell(say_changed(e['changed_columns'], 10), 600)}")
            if e.get("key_problem"):
                details.append(f"- {_cell(e['key_problem'], 300)}, so a changed row counts as one removed and one added")
            samples: list[str] = []
            if max_samples:
                for key, label, total in (
                    ("sample_added", "Added", e.get("added")),
                    ("sample_removed", "Removed", e.get("removed")),
                    ("sample_modified", "Modified", e.get("modified")),
                ):
                    rows = e.get(key) or []
                    if key == "sample_modified":
                        rows = before_and_after(rows, e.get("sample_before") or [])
                    if not rows:
                        continue
                    n = min(len(rows), max_samples)
                    noun = "row" if total == 1 else "rows"
                    samples.append(f"**{label}** ({_num(total)} {noun}, showing {n})")
                    samples.append("")
                    samples.extend(_rows_table(rows, max_samples))
                    samples.append("")
            if not details and not samples:
                continue
            lines.extend(["", f"### `{e['model']}`", ""])
            lines.extend(details)
            if samples:
                if details:
                    lines.append("")
                key_note = f" (key: {', '.join(e['primary_key'])})" if e.get("primary_key") else ""
                lines.append(f"<details><summary>Sample rows{key_note}</summary>")
                lines.append("")
                lines.extend(samples)
                lines.append("</details>")

    if unchanged:
        names = ", ".join(f"`{e['model']}`" for e in unchanged[:20])
        more = f" and {len(unchanged) - 20} more" if len(unchanged) > 20 else ""
        lines.extend(["", f"<sub>Rebuilt with identical data: {names}{more}.</sub>"])
    lines.extend([
        "",
        f"<sub>Built by `havn branch build` into a branch warehouse; models it did not "
        f"change were read from `{base}`.</sub>",
        "",
    ])
    return "\n".join(lines)
