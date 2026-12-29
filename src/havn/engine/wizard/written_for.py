"""Whether the words, the checks and the rows of an answer are still about the calculation it has.

An answer's text says which accounts a number counts, and the text was written
with the models. When somebody changes a model in the engineer view the number
is new the next time it is built, and the words beside it are not.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any


def digest(sql: str) -> str:
    """The same for two texts that calculate the same: comments, line breaks and case do not count."""
    import sqlglot

    try:
        text = sqlglot.parse_one(sql, read="duckdb").sql(dialect="duckdb", comments=False, normalize=True)
    except sqlglot.errors.SqlglotError:
        text = " ".join(sql.split())
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _model(path: Path) -> str | None:
    from havn.engine.wizard.plan import sql_body

    return digest(sql_body(path.read_text(encoding="utf-8"))) if path.is_file() else None


def _measure(measure: Any, filters: Any) -> str:
    return digest("SELECT " + ", ".join([str(measure), *(f"({f})" for f in filters or [])]))


def _measures(project_dir: Path, answer: dict) -> dict[str, str]:
    """The digest of what each of the answer's numbers adds up, as it is on disk. A number may be changed there and no model with it."""
    from havn.engine.semantic import load_metrics

    known = load_metrics(Path(project_dir))[0]
    named = [str(m) for m in (answer.get("spec") or {}).get("metrics") or []]
    return {f"metric:{m}": _measure(known[m].measure, known[m].filters) for m in named if m in known}


def now(project_dir: Path, models: list[str], answer: dict | None = None) -> dict[str, str]:
    """The digest of each of an answer's models, and of its numbers, as they are on disk."""
    found = {str(m): _model(Path(project_dir) / "transform" / f"{str(m).replace('.', '/', 1)}.sql") for m in models}
    return {m: d for m, d in found.items() if d} | (_measures(project_dir, answer) if answer else {})


def _then(project_dir: Path, answer: dict) -> dict[str, str]:
    """What the answer's words were written for. An answer from before this was kept has the plan in its session."""
    from havn.engine.wizard.changes import _metric_entries
    from havn.engine.wizard.plan import model_name, sql_body

    if answer.get("written_for"):
        return dict(answer["written_for"])
    session = str(answer.get("session_id") or "")
    if not session.isidentifier():
        return {}
    path = Path(project_dir) / ".havn" / "wizard" / "sessions" / f"{session}.json"
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8")).get("data") or {}
    except (OSError, ValueError):
        return {}
    if data.get("answer_slug") != answer.get("slug"):
        return {}
    files = (data.get("plan") or {}).get("files") or []
    files = [f for f in files if isinstance(f, dict)]
    return {name: digest(sql_body(str(f.get("content") or ""))) for f in files if (name := model_name(str(f.get("path") or "")))} | {
        f"metric:{m['name']}": _measure(m.get("measure"), m.get("filters")) for f in files for m in _metric_entries(f) if m.get("name")}


def changed(project_dir: Path, answer: dict) -> list[str]:
    """The answer's models and numbers (``metric:NAME``) that calculate something else than when its words were written."""
    then = {k.lower(): v for k, v in _then(project_dir, answer).items()}
    if not then:
        return []
    return [m for m, d in now(project_dir, answer.get("models") or [], answer).items() if then.get(m.lower(), d) != d]
