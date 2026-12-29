"""What a data diff found, in words and rows to print."""

from __future__ import annotations


def say_changed(columns: list[dict], most: int = 4) -> str:
    """"salary_cost (1,174), name (3)": the columns that changed, and in how many rows."""
    named = [f"{c['column']} ({c['rows']:,})" for c in columns[:most]]
    return ", ".join([*named, *([f"{len(columns) - most} more"] if len(columns) > most else [])])


def before_and_after(rows: list[dict], before: list[dict]) -> list[dict]:
    """Changed rows to print: what a column held before stands beside what it holds now."""
    out = []
    for i, row in enumerate(rows):
        was = before[i] if i < len(before) else {}
        out.append({k: v for c in row for k, v in ([(f"{c} (before)", was[c])] if c in was else []) + [(c, row[c])]})
    return out
