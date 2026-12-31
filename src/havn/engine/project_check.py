"""Settings in project.yml that havn does not know: a misspelled name does nothing, and nothing else says so.

What it knows is read off the models in ``havn.config``. Names are told and never values, which can be passwords.
"""

from __future__ import annotations

import difflib
import os
import re
import typing
from collections.abc import Iterator
from dataclasses import dataclass, fields
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel

from havn.config import ProjectConfig, read_project_text
from havn.engine.ai.config import AIConfig
from havn.engine.live.settings import LiveSettings
from havn.engine.wizard.config import WizardConfig

#: A name for each entry is the project's own, and what stands under it is ``each``.
ANY = "*"
#: Read from a file of its own, so in project.yml it does nothing.
MOVED = {"sources": "sources.yml", "exposures": "exposures.yml", "jobs": "a file in orchestration/"}
#: Fields that hold what was worked out and not what was written.
_NOT_WRITTEN = {"project_dir", "active_environment", "branch", "sources", "exposures"}


@dataclass(frozen=True)
class Unknown:
    """``path`` as a person writes it, such as ``database.memory_limt``, where it stands and what was probably meant."""

    path: str
    line: int
    col: int
    meant: str | None = None

    @property
    def message(self) -> str:
        """The whole of it in one or two sentences."""
        where = MOVED.get(self.path)
        if where:
            return f"'{self.path}' is not read from project.yml. It belongs in {where}."
        meant = f" Did you mean '{self.meant}'?" if self.meant else ""
        return f"'{self.path}' is not a setting havn knows, so it does nothing.{meant}"


def _under(kind: Any) -> dict | None:
    """What may stand under a setting of this type, or None where anything may."""
    if isinstance(kind, type) and issubclass(kind, BaseModel):
        return _of(kind)
    args = typing.get_args(kind)
    if typing.get_origin(kind) is dict:
        each = _under(args[1])
        return {ANY: each} if each else None
    found = [u for a in args if (u := _under(a))]
    return found[0] if found else None


def _of(model: type[BaseModel]) -> dict[str, dict | None]:
    known: dict[str, dict | None] = {}
    for name, field in model.model_fields.items():
        known[field.alias or name] = _under(field.annotation)
    return known


@lru_cache(maxsize=1)
def known_settings() -> dict[str, Any]:
    """Every name project.yml can have, and under each what it can have there. None: anything."""
    known: dict[str, Any] = {k: v for k, v in _of(ProjectConfig).items() if k not in _NOT_WRITTEN}
    known["connections"] = None
    known["streams"][ANY]["steps"] = None
    known["scheduler"].pop("problems")
    known["alerts"].pop("smtp")
    known["environments"][ANY].update(database=known["database"], connections=None)
    known["live"] = {f.name: None for f in fields(LiveSettings)}
    simple = ("enabled", "default_view", "locale", "showcase")
    known["simple_view"] = dict.fromkeys(simple)
    wizard = {f.name: None for f in fields(WizardConfig) if f.name not in simple}
    known["ai"] = {**{f.name: None for f in fields(AIConfig)}, "wizard": wizard}
    known["models"] = {ANY: {"primary_key": None}}
    return known


def unknown_settings(text: str) -> list[Unknown]:
    """The settings in ``text`` that havn does not know, from the top. Empty for a text that is not YAML."""
    try:
        root = yaml.compose(text, Loader=yaml.SafeLoader)
    except yaml.YAMLError:
        return []
    return list(_walk(root, known_settings(), ()))


def _walk(node: Any, known: dict | None, at: tuple[str, ...]) -> Iterator[Unknown]:
    if known is None:
        return
    if isinstance(node, yaml.SequenceNode):
        for item in node.value:
            yield from _walk(item, known, at)
    if not isinstance(node, yaml.MappingNode):
        return
    for key, value in node.value:
        name = str(key.value)
        if name in known or ANY in known or key.tag == "tag:yaml.org,2002:merge":
            yield from _walk(value, known.get(name, known.get(ANY)), (*at, name))
            continue
        # The keys with a dot or an x- in front hold what the rest of the file repeats.
        if not at and name.startswith((".", "x-")):
            continue
        meant = name.lower().replace("-", "_")
        near = [] if name in MOVED and not at else difflib.get_close_matches(meant, list(known), n=1, cutoff=0.7)
        mark = key.start_mark
        yield Unknown(".".join((*at, name)), mark.line + 1, mark.column + 1, near[0] if near else None)


def as_marks(text: str) -> list[dict]:
    """The same for the editor, in the shape of what the SQL checks find."""
    return [{"line": u.line, "col": u.col, "end_col": u.col + len(u.path.rsplit(".", 1)[-1]), "code": "",
             "description": u.message, "fixable": False} for u in unknown_settings(text)]


def of_project(project_dir: Path) -> list[Unknown]:
    """The unknown settings of a project's own file. Empty when there is none, or it cannot be read."""
    try:
        return unknown_settings(read_project_text(Path(project_dir) / "project.yml"))
    except (OSError, ValueError):
        return []


def unset_variables(project_dir: Path) -> list[str]:
    """The ``${NAME}`` of a project's own file that nothing gives a value, comments aside."""
    try:
        text = read_project_text(Path(project_dir) / "project.yml")
    except (OSError, ValueError):
        return []
    lines = (line for line in text.splitlines() if not line.lstrip().startswith("#"))
    used = {name for line in lines for name in re.findall(r"\$\{(\w+)\}", line)}
    return sorted(name for name in used if not os.environ.get(name))
