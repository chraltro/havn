"""What a rename finds: the sites to edit, the blockers, and the report that holds them."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterator


# Reasons a rename refuses to touch a model. Stable strings: the API and the
# CLI both render them, and tests assert on them.
STAR = "select_star"
COLUMNS_EXPR = "columns_expression"
UNION_BY_NAME = "union_by_name"
OPAQUE_RELATION = "opaque_relation"
UNRESOLVED = "unresolved_reference"
YAML_MENTION = "yaml_mention"
NO_DEFINITION = "no_definition"
UNPARSED = "unparsed"
POSITION = "position_mismatch"
PACKAGE = "installed_package"
CONFIG_EXPRESSION = "config_expression"
PYTHON = "python_model"

# Where installed packages live. Nothing under it is ever edited: the next
# ``havn packages install`` deletes the checkout, so a rename written there is
# lost and the project stops building.
PACKAGES_DIR = "havn_packages"

PACKAGE_MESSAGE = "installed package; edit the package source"

PYTHON_MESSAGE = (
    "Python model; the column is named in code, which a rename does not "
    "edit. Change it there by hand"
)


class RenameError(ValueError):
    """A rename cannot be planned or applied."""


@dataclass(frozen=True)
class RenameSite:
    """One place the column is written, as a range in a project file.

    ``start`` and ``end`` are 0-based character offsets into the file, with
    ``end`` exclusive, so ``file_text[start:end]`` is the identifier as
    written, quotes included when it is quoted.
    """

    model: str
    """Model ``full_name``, or "" for a YAML site that belongs to no model."""

    path: str
    """Project-relative path, posix separators."""

    line: int
    col: int
    start: int
    end: int
    clause: str
    """select, where, join, group, order, having, qualify, window, or yaml."""

    kind: str
    """definition, reference, alias or yaml. See the module docstring."""

    resolved: bool
    """False when the site is a candidate the index could not attribute."""

    text: str = ""
    """The identifier exactly as it appears in the file."""

    needs_alias: bool = False
    """The site defines an output column by projecting an upstream column
    unaliased. Renaming it means adding ``AS <new>`` rather than rewriting the
    identifier, which would silently point at a column that does not exist."""


@dataclass(frozen=True)
class Blocker:
    """Something the index saw but refuses to rename around."""

    reason: str
    model: str
    path: str
    message: str
    line: int | None = None


@dataclass
class ReferenceReport:
    """Everything :func:`find_column_references` found.

    Iterates over its sites, so a caller that only wants the list can treat it
    as one.
    """

    target: str
    column: str
    sites: list[RenameSite] = field(default_factory=list)
    blocked: list[Blocker] = field(default_factory=list)

    def __iter__(self) -> Iterator[RenameSite]:
        return iter(self.sites)

    def __len__(self) -> int:
        return len(self.sites)

    def __getitem__(self, index: int) -> RenameSite:
        return self.sites[index]

    @property
    def models(self) -> list[str]:
        """Distinct models with at least one site, in first-seen order."""
        seen: list[str] = []
        for site in self.sites:
            if site.model and site.model not in seen:
                seen.append(site.model)
        return seen


@dataclass(frozen=True)
class FileEdit:
    """One splice: replace ``old_text`` at ``[start, end)`` with ``new_text``."""

    path: str
    start: int
    end: int
    old_text: str
    new_text: str
    kind: str = "reference"
    model: str = ""
    line: int = 0
