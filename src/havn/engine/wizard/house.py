"""What a workspace has decided about its numbers, in ``simple/settings.yml``.

One small file beside the answers, in Git like them. A key that is absent has
its default, so a project without the file works as before.
"""

from __future__ import annotations

import os
import uuid
from pathlib import Path
from typing import Any

import yaml

#: A group of fewer people than this is not shown when the numbers are about persons. 0 shows every group.
SMALLEST_GROUP = 5

DEFAULTS: dict[str, Any] = {
    "smallest_group": SMALLEST_GROUP,
    #: Whether every question stops at its plan. Without it, only one that touches hidden columns does.
    "plan_first": False,
    #: One number on the front page before anybody has asked. Goes when somebody takes it away.
    "first_number": True,
    #: Whether a saved answer is committed, where the project has a Git repository.
    "commit_answers": True,
    #: The day a week begins on: 0 is Monday, 6 is Sunday.
    "week_starts": 0,
    #: The month the financial year begins in: 1 is January, 7 is July.
    "year_starts": 1,
    #: Which invoice a payment is counted against, see :mod:`.past_balances`.
    "payments": "invoice",
    #: Who changed it last, when, and what it was before.
    "payments_changed": None,
}


class HouseError(ValueError):
    """A value that cannot be kept. The message is a key in the wizard's copy."""


def path(project_dir: Path) -> Path:
    return Path(project_dir) / "simple" / "settings.yml"


def _stored(project_dir: Path | None) -> dict:
    if project_dir is None or not path(project_dir).is_file():
        return {}
    try:
        raw = yaml.safe_load(path(project_dir).read_text(encoding="utf-8"))
    except yaml.YAMLError:
        return {}
    return raw if isinstance(raw, dict) else {}


def _checked(key: str, value: Any) -> Any:
    if key == "smallest_group":
        if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 100:
            raise HouseError("house.smallest_group")
        return value
    if key in ("plan_first", "first_number", "commit_answers") and isinstance(value, bool):
        return value
    if key == "week_starts" and type(value) is int and 0 <= value <= 6:
        return value
    if key == "year_starts" and type(value) is int and 1 <= value <= 12:
        return value
    if key == "payments" and value in ("invoice", "oldest"):
        return value
    if key == "payments_changed" and (value is None or isinstance(value, dict) and {"at", "by", "before"} <= set(value)):
        return value
    raise HouseError("house.unknown")


def load(project_dir: Path | None) -> dict[str, Any]:
    """Every setting. A value in the file that makes no sense counts as absent."""
    out = dict(DEFAULTS)
    for key, value in _stored(project_dir).items():
        try:
            out[str(key)] = _checked(str(key), value)
        except HouseError:
            continue
    return out


def save(project_dir: Path, changes: dict[str, Any]) -> dict[str, Any]:
    kept = {**_stored(project_dir), **{k: _checked(k, v) for k, v in changes.items()}}
    at = path(project_dir)
    at.parent.mkdir(parents=True, exist_ok=True)
    tmp = at.with_name(f".{at.name}.{uuid.uuid4().hex[:6]}.tmp")
    tmp.write_text(yaml.safe_dump(kept, sort_keys=True, allow_unicode=True), encoding="utf-8")
    os.replace(tmp, at)
    return load(project_dir)
