"""Rename a column across the models that read it.

A column rename is not a text substitution. The same word names different
things in different models, a downstream model may only filter or join on the
column without ever projecting it, and a model that re-exports the column
under the same name passes the rename on to its own children. Getting any of
that wrong ships SQL that still parses and no longer means the same thing.

So this module does three separate jobs, and keeps them separate:

1. :func:`find_column_references` builds the index: every place the column is
   written, with a byte range in the file it lives in, plus a list of the
   places it could not see through. Nothing is guessed. A downstream model
   that reaches the column through ``SELECT *`` is a blocker, not a silent
   skip, because a star yields no ``Column`` node to rewrite.
2. :func:`plan_rename` turns the index into a list of splices, refusing on a
   bad new name, a collision, or an unresolved blocker.
3. :func:`apply_rename` performs the splices, re-reading every file and
   checking the old text is still there before it writes anything, and
   restoring every file it touched if any write fails.

Offsets
-------

``strip_config_comments`` blanks directive lines in place: line *numbers*
survive, the characters do not, so a query offset is not a file offset.
:class:`OffsetMap` bridges the two by shifting per line, which is exact
because every line that is not a directive is copied verbatim.

Every offset a :class:`RenameSite` or a :class:`FileEdit` carries is a **file**
offset with an **exclusive** end, so ``text[start:end]`` is the identifier.
That differs from :class:`~havn.engine.sql_analysis.ColumnRef`, whose ``end``
is inclusive and whose offsets point into the stripped query.
"""

from __future__ import annotations

from .index import find_column_references
from .plan import (
    apply_rename,
    plan_rename,
    schemas_from_models,
    write_files_atomically,
)
from .plan import (
    atomic_write as atomic_write,
)
from .scan import is_package_path
from .sites import (
    COLUMNS_EXPR,
    CONFIG_EXPRESSION,
    NO_DEFINITION,
    OPAQUE_RELATION,
    PACKAGE,
    PACKAGE_MESSAGE,
    PACKAGES_DIR,
    POSITION,
    PYTHON,
    PYTHON_MESSAGE,
    STAR,
    UNION_BY_NAME,
    UNPARSED,
    UNRESOLVED,
    YAML_MENTION,
    Blocker,
    FileEdit,
    ReferenceReport,
    RenameError,
    RenameSite,
)

__all__ = [
    "Blocker",
    "COLUMNS_EXPR",
    "CONFIG_EXPRESSION",
    "FileEdit",
    "NO_DEFINITION",
    "OPAQUE_RELATION",
    "PACKAGE",
    "PACKAGES_DIR",
    "PACKAGE_MESSAGE",
    "POSITION",
    "PYTHON",
    "PYTHON_MESSAGE",
    "ReferenceReport",
    "RenameError",
    "RenameSite",
    "STAR",
    "UNION_BY_NAME",
    "UNPARSED",
    "UNRESOLVED",
    "YAML_MENTION",
    "apply_rename",
    "find_column_references",
    "is_package_path",
    "plan_rename",
    "schemas_from_models",
    "write_files_atomically",
]
