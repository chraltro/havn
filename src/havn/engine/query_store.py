"""The SQL a person ran and the queries they saved, one file for each person.

``.havn/queries/`` is local state and never in git. A file is named by a hash
of the username, so that any username is a safe name, and only the user who
runs the server can read it. Passwords and tokens are taken out of the text
before it is kept.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import logging
import os
import threading
from pathlib import Path
from typing import Any

from havn.engine.secrets import redact

logger = logging.getLogger("havn.queries")

KEEP_DAYS = 14
KEEP_RUNS = 500
MAX_SAVED = 500
MAX_NAME = 120
_MAX_ERROR = 500
_lock = threading.Lock()


def _file(project_dir: Path, username: str) -> Path:
    digest = hashlib.sha256(username.encode("utf-8")).hexdigest()[:32]
    return Path(project_dir) / ".havn" / "queries" / f"{digest}.json"


def _read(path: Path) -> dict[str, list[dict]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return {k: [e for e in data.get(k) or [] if isinstance(e, dict) and e.get("sql")] for k in ("history", "saved")}
    except FileNotFoundError:
        return {"history": [], "saved": []}
    except (OSError, ValueError, AttributeError) as e:
        logger.warning("%s could not be read: %s", path.name, e)
        return {"history": [], "saved": []}


def _write(path: Path, data: dict | list) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(tmp, path)


def _now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="milliseconds")


def _recent(history: list[dict]) -> list[dict]:
    oldest = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=KEEP_DAYS)).isoformat()
    seen: set[str] = set()
    out = []
    for entry in sorted(history, key=lambda e: str(e.get("ts") or ""), reverse=True):
        if str(entry.get("ts") or "") < oldest or entry["sql"] in seen:
            continue
        seen.add(entry["sql"])
        out.append(entry)
    return out[:KEEP_RUNS]


def load(project_dir: Path, username: str) -> dict[str, Any]:
    """``{history, saved, days}``, the newest run first and saved queries by name."""
    data = _read(_file(project_dir, username))
    return {
        "history": _recent(data["history"]),
        "saved": sorted(data["saved"], key=lambda e: str(e.get("name", "")).casefold()),
        "days": KEEP_DAYS,
    }


def of_everybody(project_dir: Path, usernames: list[str]) -> list[dict]:
    """What each of ``usernames`` ran, with ``who``, the newest first. Text that was only kept, and never run, is left out."""
    ran = [
        {**entry, "who": who}
        for who in usernames
        for entry in _recent(_read(_file(project_dir, who))["history"])
        if entry.get("status") != "kept"
    ]
    return sorted(ran, key=lambda e: str(e.get("ts") or ""), reverse=True)[:KEEP_RUNS]


def remember(project_dir: Path, username: str, entries: list[dict]) -> None:
    """Add runs. The same text again replaces the earlier one."""
    kept = []
    for e in entries:
        entry = {"sql": redact(e["sql"]), "ts": e.get("ts") or _now(), "status": e.get("status") or "kept"}
        entry.update({k: e[k] for k in ("params", "duration_ms", "rows") if e.get(k) not in (None, {})})
        if e.get("error"):
            entry["error"] = redact(str(e["error"]))[:_MAX_ERROR]
        kept.append(entry)
    path = _file(project_dir, username)
    with _lock:
        data = _read(path)
        data["history"] = _recent(kept + data["history"])
        _write(path, data)


def clear(project_dir: Path, username: str) -> None:
    path = _file(project_dir, username)
    with _lock:
        data = _read(path)
        if data["history"]:
            _write(path, {**data, "history": []})


def save(project_dir: Path, username: str, name: str, sql: str, *, replace: bool = False) -> dict:
    """Keep a query under a name.

    Raises:
        ValueError: the name is empty, too long, or used and ``replace`` is off,
            or the query holds a password or a token.
    """
    name = " ".join(name.split())
    if not name or len(name) > MAX_NAME:
        raise ValueError(f"Give the query a name of at most {MAX_NAME} characters.")
    if redact(sql) != sql:
        raise ValueError("The query holds a password or a token. Take it out, and save it then.")
    path = _file(project_dir, username)
    with _lock:
        data = _read(path)
        others = [e for e in data["saved"] if str(e.get("name", "")).casefold() != name.casefold()]
        if len(others) < len(data["saved"]) and not replace:
            raise ValueError(f"There is already a query named {name}.")
        if len(others) >= MAX_SAVED:
            raise ValueError(f"There is room for {MAX_SAVED} saved queries. Delete one first.")
        entry = {"name": name, "sql": sql, "saved_at": _now()}
        _write(path, {**data, "saved": [*others, entry]})
    return entry


def forget(project_dir: Path, username: str, name: str) -> bool:
    path = _file(project_dir, username)
    with _lock:
        data = _read(path)
        left = [e for e in data["saved"] if e.get("name") != name]
        if len(left) == len(data["saved"]):
            return False
        _write(path, {**data, "saved": left})
    return True


# --- What a person asked on the Ask page ---

MAX_CONVERSATIONS = 50
MAX_TURNS = 40
#: What is kept of an answer: how it was reached, and never the numbers. Those are read again, as
#: the person may read them on the day.
_KEPT = ("status", "spec", "sql", "chart", "metrics", "models", "lineage", "explanation", "clarification",
         "closest_metrics", "suggested_metric", "exploratory_available")


def _asked_file(project_dir: Path, username: str) -> Path:
    return _file(project_dir, username).with_suffix(".asked.json")


def _read_asked(path: Path) -> list[dict]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        oldest = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=KEEP_DAYS)).isoformat()
        return [c for c in data if isinstance(c, dict) and c.get("turns") and str(c.get("at") or "") >= oldest]
    except FileNotFoundError:
        return []
    except (OSError, ValueError, TypeError) as e:
        logger.warning("%s could not be read: %s", path.name, e)
        return []


def conversations(project_dir: Path, username: str) -> list[dict]:
    """``[{id, at, turns: [{question, answer}]}]``, the one that was used last first."""
    return _read_asked(_asked_file(project_dir, username))


def remember_turn(project_dir: Path, username: str, conversation: str, question: str, answer: dict) -> None:
    """Add a question and how it was answered to a conversation, which then is the newest."""
    kept = json.loads(json.dumps({k: answer[k] for k in _KEPT if answer.get(k)}, default=str))
    if (sql := (answer.get("exploratory") or {}).get("sql")):
        kept["exploratory"] = {"sql": sql}
    turn = {"question": redact(question), "answer": kept}
    path = _asked_file(project_dir, username)
    with _lock:
        all_ = _read_asked(path)
        turns = next((c["turns"] for c in all_ if c.get("id") == conversation), [])
        this = {"id": conversation, "at": _now(), "turns": [*turns, turn][-MAX_TURNS:]}
        _write(path, [this, *(c for c in all_ if c.get("id") != conversation)][:MAX_CONVERSATIONS])


def forget_conversations(project_dir: Path, username: str) -> None:
    with _lock:
        _asked_file(project_dir, username).unlink(missing_ok=True)


def remove_person(project_dir: Path, username: str) -> None:
    """What a deleted user left, so that a new one with the same name does not get it."""
    with _lock:
        _file(project_dir, username).unlink(missing_ok=True)
        _asked_file(project_dir, username).unlink(missing_ok=True)
