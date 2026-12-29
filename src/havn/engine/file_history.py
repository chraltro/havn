"""Earlier versions of the project's files, kept on this server from the first save.

Every text that is saved from the page is kept with who and when, and so is the text that stood there before it when
something else had written it. ``.havn/versions/`` is local state and never in git, and only the user who runs the
server can read it. A text that holds a password or a token is listed, and not kept.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import logging
import os
import re
import shutil
import threading
from pathlib import Path
from typing import Any

from havn.engine.secrets import redact

logger = logging.getLogger("havn.file_history")

KEEP = 50
#: These are never thinned out: what somebody wants back is most often from the last hour.
NEWEST = 15
MAX_BYTES = 2_000_000
_ID = re.compile(r"^[0-9a-f]{12,40}$")
_NEVER = re.compile(r"(^|/)\.|(^|/)(secrets?|credentials?)(\.|/|$)|\.(pem|key|p12|pfx)$", re.IGNORECASE)
_lock = threading.Lock()


def _home(project_dir: Path, path: str) -> Path:
    return Path(project_dir) / ".havn" / "versions" / hashlib.sha256(path.encode("utf-8")).hexdigest()[:32]


def _read(home: Path) -> list[dict]:
    try:
        kept = json.loads((home / "index.json").read_text(encoding="utf-8"))["versions"]
        return [v for v in kept if isinstance(v, dict) and v.get("id")]
    except FileNotFoundError:
        return []
    except (OSError, ValueError, KeyError, TypeError) as e:
        logger.warning("%s could not be read: %s", home.name, e)
        return []


def _write(file: Path, text: str) -> None:
    tmp = file.with_name(f"{file.name}.{os.getpid()}.tmp")
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8", newline="") as f:
        f.write(text)
    os.replace(tmp, file)


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _when(at: str) -> float:
    try:
        return datetime.datetime.fromisoformat(at).timestamp()
    except ValueError:
        return 0.0


def _thinned(versions: list[dict]) -> list[dict]:
    """At most :data:`KEEP`: the newest and the first stay, and of the rest those that follow closest on another go first."""
    kept = sorted(versions, key=lambda v: v["at"], reverse=True)
    while len(kept) > KEEP:
        gaps = [(_when(kept[i - 1]["at"]) - _when(kept[i]["at"]), i) for i in range(NEWEST, len(kept) - 1)]
        kept.pop(min(gaps)[1])
    return kept


def _now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="milliseconds")


def _text_of(file: Path) -> str | None:
    try:
        return file.read_bytes().decode("utf-8") if file.stat().st_size <= MAX_BYTES else None
    except (OSError, UnicodeDecodeError):
        return None


def before(project_dir: Path, path: str) -> dict[str, Any] | None:
    """What stands in ``path`` now, to give to :func:`keep` once the file is written. None for a file that is not kept."""
    file = Path(project_dir) / path
    if _NEVER.search(path):
        return None
    text = _text_of(file)
    at = None
    if text is not None:
        at = datetime.datetime.fromtimestamp(file.stat().st_mtime, datetime.timezone.utc).isoformat(timespec="milliseconds")
    return {"text": text, "at": at}


def keep(project_dir: Path, path: str, was: dict[str, Any] | None, by: str | None, *, how: str = "saved") -> None:
    """Keep what ``path`` holds now, written by ``by``, and what it held before when nobody has kept that.

    Never raises: a file is saved whether or not its history can be.
    """
    if was is None:
        return
    try:
        text = None if how == "deleted" else _text_of(Path(project_dir) / path)
        if text is None and how != "deleted":
            return
        home = _home(project_dir, path)
        with _lock:
            versions = _read(home)
            newest = versions[0] if versions else None
            if was["text"] is not None and (newest is None or newest.get("hash") != _hash(was["text"])):
                versions.insert(0, _kept(home, was["text"], by=None, at=was["at"], how="outside"))
            if how == "deleted":
                versions.insert(0, {"id": os.urandom(8).hex(), "at": _now(), "by": by, "how": how})
            elif versions and versions[0].get("hash") == _hash(text or ""):
                return
            else:
                versions.insert(0, _kept(home, text or "", by=by, at=_now(), how=how))
            _save(home, path, versions)
    except Exception:
        logger.warning("The version of %s could not be kept", path, exc_info=True)


def _kept(home: Path, text: str, *, by: str | None, at: str, how: str) -> dict:
    home.mkdir(parents=True, exist_ok=True, mode=0o700)
    entry = {"id": os.urandom(8).hex(), "at": at, "by": by, "how": how, "hash": _hash(text), "lines": text.count("\n") + 1}
    if redact(text) != text:
        return {**entry, "withheld": True}
    _write(home / f"{entry['id']}.txt", text)
    return entry


def _save(home: Path, path: str, versions: list[dict]) -> None:
    home.mkdir(parents=True, exist_ok=True, mode=0o700)
    kept = _thinned(versions)
    _write(home / "index.json", json.dumps({"path": path, "versions": kept}, ensure_ascii=False))
    ids = {v["id"] for v in kept}
    for file in home.glob("*.txt"):
        if file.stem not in ids:
            file.unlink(missing_ok=True)


def moved(project_dir: Path, source: str, destination: str) -> None:
    """The versions go with a file that gets another name."""
    try:
        old, new = _home(project_dir, source), _home(project_dir, destination)
        with _lock:
            versions = _read(old)
            if not versions or _NEVER.search(destination):
                return
            new.mkdir(parents=True, exist_ok=True, mode=0o700)
            for v in versions:
                if (old / f"{v['id']}.txt").exists():
                    os.replace(old / f"{v['id']}.txt", new / f"{v['id']}.txt")
            _save(new, destination, versions + _read(new))
            shutil.rmtree(old, ignore_errors=True)
    except OSError:
        logger.warning("The versions of %s stay under its old name", source, exc_info=True)


def versions(project_dir: Path, path: str) -> list[dict]:
    """The versions of ``path``, the newest first: what was saved here, and the commits that changed it."""
    from havn.engine.git import file_log

    file = Path(project_dir) / path
    now = _hash(_text_of(file) or "") if file.is_file() else None
    kept = [{**{k: v.get(k) for k in ("id", "at", "by", "how", "lines")}, "withheld": bool(v.get("withheld")),
             "current": bool(v.get("hash")) and v.get("hash") == now} for v in _read(_home(project_dir, path))]
    commits = [
        {"id": c["hash"], "at": c["date"], "by": c["author"], "how": "commit", "message": c["message"], "lines": None,
         "withheld": False, "current": False}
        for c in file_log(project_dir, path, limit=KEEP)
    ]
    newest_first = sorted(kept + commits, key=lambda v: _when(v["at"]), reverse=True)
    # The same text can stand there twice: what is in the file now is the newest of them.
    seen = False
    for v in newest_first:
        v["current"], seen = v["current"] and not seen, seen or v["current"]
    return newest_first


def content(project_dir: Path, path: str, version: str) -> str | None:
    """The text of one version, or None when it is not there."""
    from havn.engine.git import file_at

    if not _ID.match(version):
        return None
    home = _home(project_dir, path)
    if any(v["id"] == version for v in _read(home)):
        try:
            return (home / f"{version}.txt").read_bytes().decode("utf-8")
        except OSError:
            return None
    return file_at(project_dir, path, version)
