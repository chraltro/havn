"""Putting form values into the scripts connectors generate.

A generated script is Python with SQL inside, written from what somebody typed
in a form, and it later runs on the server. Every value therefore goes in
through one of these functions and never as bare f-string text, so that it is
data whatever it contains.
"""

from __future__ import annotations

import json
import re
from typing import Any

_ENV_REF = re.compile(r"\$\{(.*)\}", re.DOTALL)
_PLAIN_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def literal(value: Any) -> str:
    """``value`` as a Python string literal."""
    # A JSON string is also a Python string, except for the surrogate pairs
    # that ensure_ascii=True would write.
    return json.dumps(str(value), ensure_ascii=False)


def fstring(*parts: str) -> str:
    """An f-string of text and ``{expressions}``, alternating and starting with text.

    ``fstring("host=" + host + " password=", "password")`` gives
    ``f"host=db password={password}"``. Braces in the text stay text.
    """
    code = ""
    for i, part in enumerate(parts):
        if i % 2:
            code += "{" + part + "}"
        else:
            code += literal(part.replace("{", "{{").replace("}", "}}"))[1:-1]
    return f'f"{code}"'


def comment(value: Any) -> str:
    """``value`` for a docstring or a comment: one line that cannot end either."""
    text = " ".join(str(value).split()).replace("\\", "/").replace('"', "'")
    return "".join(c for c in text if c.isprintable())


def sql_text(value: Any) -> str:
    """``value`` for between single quotes in SQL."""
    return str(value).replace("'", "''")


def sql_name(value: str, quote: str = '"') -> str:
    """``value`` as an SQL name: as it is when plain, otherwise quoted."""
    if _PLAIN_NAME.fullmatch(value):
        return value
    return quote + value.replace(quote, quote * 2) + quote


def named_resources(prefix: str, tables: list[str]) -> list[str]:
    """The service's own names for the chosen landing tables: ``shopify_orders`` is ``orders``."""
    return [t[len(prefix):] for t in tables if t.startswith(prefix)]


def env_name(value: Any) -> str | None:
    """``NAME`` when ``value`` is a ``${NAME}`` reference to a secret, else None."""
    match = _ENV_REF.fullmatch(value) if isinstance(value, str) else None
    return match.group(1) if match else None


def from_env(value: Any, default: str) -> str:
    """Code that reads the secret ``value`` refers to, or ``default`` when it refers to none."""
    name = env_name(value)
    return f'os.environ.get({literal(default if name is None else name)}, "")'
