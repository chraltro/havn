"""Whether the words, the checks and the rows of an answer are still about the calculation it has.

An answer's text says which accounts a number counts, and the text was written
with the models. When somebody changes a model in the engineer view the number
is new the next time it is built, and the words beside it are not.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date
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


def _planned(project_dir: Path, answer: dict) -> list[dict]:
    """The files of the plan in the answer's session, when that is the only answer the session made."""
    session = str(answer.get("session_id") or "")
    path = Path(project_dir) / ".havn" / "wizard" / "sessions" / f"{session}.json"
    if not session.isidentifier() or not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8")).get("data") or {}
    except (OSError, ValueError):
        return []
    if data.get("answer_slug") != answer.get("slug"):
        return []
    return [f for f in (data.get("plan") or {}).get("files") or [] if isinstance(f, dict)]


def _written(project_dir: Path, answer: dict) -> list[dict]:
    """The files as they were written with the answer. A dashboard makes several answers in one session, each with files of its own."""
    from havn.engine.changesets.store import ChangeSetError, get_change_set, proposed_files

    try:
        files = proposed_files(get_change_set(Path(project_dir), str(answer.get("change_set_id") or "")))
    except (ChangeSetError, OSError, ValueError, KeyError, TypeError):
        return []
    return [{"path": p, "content": content} for p, content in files.items() if content is not None]


def _kept(project_dir: Path) -> Path:
    return Path(project_dir) / ".havn" / "wizard" / "written_for.json"


def _load(project_dir: Path) -> dict[str, dict[str, str]]:
    try:
        found = json.loads(_kept(project_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def remember(project_dir: Path) -> None:
    """Keep what the answers calculate now, for those that say nothing of it themselves: a change from here on is seen.

    Whether such an answer was changed before this is not known, and not said.
    """
    from havn.engine.wizard.answers import list_answers
    from havn.yamlio import atomic_write_text

    kept = _load(project_dir)
    new = {str(a["slug"]): now(project_dir, a.get("models") or [], a) for a in list_answers(project_dir)
           if str(a["slug"]) not in kept and not _then(project_dir, a)}
    if new:
        _kept(project_dir).parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(_kept(project_dir), json.dumps(kept | new, indent=1))


def _then(project_dir: Path, answer: dict) -> dict[str, str]:
    """What the answer's words were written for. An answer from before this was kept has the plan in its session, or its files in the change set."""
    if found := _from_plan(project_dir, answer):
        return found
    # One that is not saved yet has no name to be remembered by.
    return dict(_load(project_dir).get(str(answer["slug"])) or {}) if answer.get("slug") and project_dir else {}


def _from_plan(project_dir: Path, answer: dict) -> dict[str, str]:
    from havn.engine.wizard.changes import _metric_entries
    from havn.engine.wizard.plan import model_name, sql_body

    if answer.get("written_for"):
        return dict(answer["written_for"])
    files = _planned(project_dir, answer) or _written(project_dir, answer)
    return {name: digest(sql_body(str(f.get("content") or ""))) for f in files if (name := model_name(str(f.get("path") or "")))} | {
        f"metric:{m['name']}": _measure(m.get("measure"), m.get("filters")) for f in files for m in _metric_entries(f) if m.get("name")}


def changed(project_dir: Path | None, answer: dict) -> list[str]:
    """The answer's models and numbers (``metric:NAME``) that calculate something else than when its words were written."""
    if project_dir is None:
        return []
    then = {k.lower(): v for k, v in _then(project_dir, answer).items()}
    if not then:
        return []
    return [m for m, d in now(project_dir, answer.get("models") or [], answer).items() if then.get(m.lower(), d) != d]


def aged(project_dir: Path, answer: dict, texts: list[Any], newest: date | None) -> int | None:
    """The year the answer's data has come to, when its words name the year they were written in as the last one.

    "This year is the latest year with postings, which is 2026" stays when January is booked, and the figure
    beside it is of 2027. An answer that is about 2026 has the year in its calculation, and its words stand.
    """
    from havn.engine.wizard.plan import sql_body

    written = str(answer.get("changed_at") or answer.get("created_at") or "")[:4]
    if newest is None or not written.isdigit() or newest.year <= int(written):
        return None
    year = re.compile(rf"(?<!\d){written}(?!\d)")
    if not any(year.search(str(t)) for t in texts):
        return None
    files = [Path(project_dir) / "transform" / f"{str(m).replace('.', '/', 1)}.sql" for m in answer.get("models") or []]
    counts = [json.dumps(answer.get("spec") or {}, default=str), *(sql_body(f.read_text(encoding="utf-8")) for f in files if f.is_file())]
    return None if any(year.search(c) for c in counts) else newest.year
