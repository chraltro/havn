"""Shared utility functions for the havn engine layer."""

from __future__ import annotations

import logging
import math
import re
import sys
import unicodedata
from pathlib import Path
from typing import Any, Callable, Iterable, TypeVar

IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


_Found = TypeVar("_Found")


def or_without(instead: _Found, find: Callable[[], _Found], log: logging.Logger, what: str, *of: Any) -> _Found:
    """What ``find`` gives, or ``instead`` when it fails, with ``what`` in the log: for what a page can do without."""
    try:
        return find()
    except Exception:  # noqa: BLE001 - whatever is wrong with it, the page stands
        log.warning(what, *of, exc_info=True)
        return instead


_PLAIN_LETTERS = str.maketrans({"æ": "ae", "ø": "o", "å": "a", "ß": "ss", "đ": "d", "ł": "l"})


def plain_name(text: str) -> str:
    """A name SQL takes as it stands: ``2024 kjøp`` is _2024_kjop.

    The same rule as ``tableName`` in frontend/src/csv.ts.
    """
    text = unicodedata.normalize("NFC", text).lower().translate(_PLAIN_LETTERS)
    text = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    text = re.sub(r"[^a-z0-9_]+", "_", text).strip("_")
    return text if text[:1].isalpha() else f"_{text or 'file'}"


def validate_identifier(value: str, label: str = "identifier") -> str:
    """Validate that a value is a safe SQL identifier.

    Only allows alphanumeric characters and underscores, starting with a letter
    or underscore. Raises ValueError if the identifier is unsafe.

    This is the single validation point for SQL identifiers used across the
    engine (transform model discovery, notebook cells, API endpoints).
    """
    if not IDENTIFIER_RE.fullmatch(value):
        raise ValueError(f"Invalid {label}: {value!r} (must match [A-Za-z_][A-Za-z0-9_]*)")
    return value


class NotThere(ValueError):
    """Asked for by a name nothing can have. The message is what the server answers with."""


def quote_identifier(name: str) -> str:
    """Double-quote an identifier for SQL, escaping quotes inside it. YAML may give a name that is a number."""
    return '"' + str(name).replace('"', '""') + '"'


def quote_text(value: Any) -> str:
    """``value`` as a text in SQL."""
    return "'" + str(value).replace("'", "''") + "'"


def quote_list(names: Iterable[str]) -> str:
    """Column names for a ``SELECT`` or a key, with commas between."""
    return ", ".join(map(quote_identifier, names))


def quote_path(*parts: str) -> str:
    """``schema``, ``table`` as one name for SQL. A part may have a dot in it."""
    return ".".join(quote_identifier(part) for part in parts)


def quote_relation(name: str) -> str:
    """``schema.table`` for SQL, each part quoted by itself."""
    return quote_path(*name.split("."))


#: The largest whole number that JavaScript holds exactly.
_EXACT = 2**53 - 1


def serialize_value(value: Any) -> Any:
    """A cell value as something JSON can hold: scalars as they are, the rest as text.

    A whole number with more digits than a browser keeps is text too: read as a
    number there, a long id would come out as another id.
    """
    if isinstance(value, int) and not -_EXACT <= value <= _EXACT:
        return str(value)
    if value is None or isinstance(value, (int, float, str, bool)):
        return value
    return str(value)


def engine_errors() -> tuple[type[Exception], ...]:
    """What a statement raises when it fails, also where the script's ``db`` is not DuckDB itself."""
    if duckdb := sys.modules.get("duckdb"):
        return (duckdb.Error,)
    # The process of a governed script, which python_child.py is the main module of
    return (getattr(sys.modules.get("__main__"), "GovernedError", RuntimeError),)


def error_place(e: BaseException) -> str:
    """What failed and in which line of havn, for the log. Not the message: it can quote a value or a secret."""
    line = e.__traceback__
    last = None
    while line:
        if "havn" in line.tb_frame.f_code.co_filename:
            last = line
        line = line.tb_next
    return type(e).__name__ + (f" at {Path(last.tb_frame.f_code.co_filename).name}:{last.tb_lineno}" if last else "")


def in_transaction(conn) -> bool:
    """Whether ``conn`` is inside an explicit ``BEGIN ... COMMIT`` right now.

    DuckDB has no direct way to ask. In autocommit mode every statement is
    its own transaction, so two ``txid_current()`` calls differ; inside an
    explicit transaction they are the same. Probing with a second ``BEGIN``
    instead is not an option: DuckDB rejects it *and aborts the outer
    transaction*, so every later statement in it fails.
    """
    try:
        first = conn.execute("SELECT txid_current()").fetchone()[0]
        second = conn.execute("SELECT txid_current()").fetchone()[0]
    except engine_errors():
        return False
    return first == second


def begin_transaction(conn) -> bool:
    """Open a transaction on ``conn``; return False when one was already open.

    The caller commits or rolls back only what it opened: on False it is
    running inside somebody else's transaction and must leave it alone.
    """
    if in_transaction(conn):
        return False
    conn.execute("BEGIN TRANSACTION")
    return True


def as_bool(value: Any, default: bool) -> bool:
    """A setting that is on or off. Quoted in the file, ``"no"`` is off too. Left out, it is ``default``."""
    if value is None or isinstance(value, bool):
        return default if value is None else value
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def number_in(value: Any) -> float | None:
    """A cell as a number, or None for one that holds something else or none at all."""
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None
