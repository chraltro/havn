"""Why a source could not be read, in words for the person who connected it.

Connectors and the scripts they write fail with whatever the service, the
driver or Python said. The usual causes are few, and each has one thing to do
about it, so the text is recognised here. What is not recognised is shown as
it is, without values and secrets.
"""

from __future__ import annotations

import re

from havn.engine.wizard import library
from havn.engine.wizard.copy import pick, t

#: Tried in this order: a refused login on a server that was reached is not "unreachable".
_KNOWN = [(code, re.compile(pattern, re.IGNORECASE)) for code, pattern in (
    ("package_missing", r"is not installed\. ?(?:Run|Install)|No module named"),
    ("extension", r"Failed to download extension|Extension .* (?:not found|could not be loaded)|extensions\.duckdb\.org"),
    ("not_shared", r"is not shared with everyone"),
    ("refused", r"\b40[13]\b|unauthori[sz]ed|forbidden|authentication failed|access denied|invalid api key|"
                r"incorrect username or password|invalid access token|did not accept the token"),
    ("not_found", r"\bHTTP(?: Error)? (?:404|410)\b"),
    ("busy", r"\b429\b|too many requests|rate limit"),
    ("their_error", r"\bHTTP(?: Error)? 5\d\d\b"),
    ("certificate", r"CERTIFICATE_VERIFY_FAILED|certificate verify"),
    ("no_database", r"database \S+ does not exist|unknown database"),
    ("no_table", r"Table with name .* does not exist|relation .* does not exist|table .* doesn't exist"),
    ("no_column", r"column .* (?:not found|does not exist)"),
    ("unreachable", r"could not translate host name|name or service not known|nodename nor servname|"
                    r"temporary failure in name resolution|getaddrinfo|connection refused|could not connect|"
                    r"can't connect|timed? ?out|unreachable|connection reset|could not reach|failed after \d+ retries"),
    ("no_rows", r"no tables were loaded"),
)]


def cause(error: str) -> str | None:
    """The stable word for a known cause, or None."""
    return next((code for code, pattern in _KNOWN if pattern.search(error or "")), None)


def explain(connector: str, error: str, locale: str, *, source: str, code: str | None = None) -> str | None:
    """A sentence or two on what happened and what to do, or None when the cause is not known.

    The source's own texts come first: they know what its token is called and
    where it is made. ``match`` in the library lists the messages its script
    fails with, since a script run from a schedule leaves only its text.
    """
    src = library.source(connector)
    own = src.errors if src else {}
    if code and code in own:
        return pick(own[code], locale)
    for text in own.values():
        if any(str(part).lower() in (error or "").lower() for part in text.get("match") or []):
            return pick(text, locale)
    found = code if code and f"source_error.{code}" in _codes() else cause(error)
    if found is None:
        return None
    if found in own:
        return pick(own[found], locale)
    return t(f"source_error.{found}", locale, source=source) if f"source_error.{found}" in _codes() else None


def _codes() -> set[str]:
    from havn.engine.wizard.copy import COPY

    return {k for k in COPY if k.startswith("source_error.")}
