"""What a saved answer is made of: its models and sources, and everything behind them."""

from __future__ import annotations

from pathlib import Path

from havn.engine.transform.discovery import discover_all_models


def _reads(project_dir: Path, answer: dict) -> dict[str, list[str]]:
    """Every table the answer is made of, however far back, and what each of them reads."""
    reads = {m.full_name.lower(): [d.lower() for d in m.depends_on] for m in discover_all_models(project_dir)}
    seen: set[str] = set()
    left = [
        *(str(m).lower() for m in answer.get("models") or []),
        *(str(s).lower() for s in answer.get("sources") or []),
    ]
    while left:
        if (name := left.pop()) not in seen:
            seen.add(name)
            left += reads.get(name, [])
    return {name: reads.get(name, []) for name in seen}


def tables(project_dir: Path, answer: dict) -> set[str]:
    return set(_reads(project_dir, answer))


def joined(project_dir: Path, answer: dict) -> set[str]:
    """The answer's models, and every model behind them that puts tables together. An empty column in one that reads
    a single table may be one the answer has no use for."""
    own = {str(m).lower() for m in answer.get("models") or []}
    return own | {name for name, reads in _reads(project_dir, answer).items() if len(reads) > 1}
