"""Works out how to read an address: the format, where the rows are and how the next page is found.

A person who has an address and a key from a supplier does not know what a
JSON path is. One request answers all of it, and what could not be worked out
is reported instead of leaving rows out in silence.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request

from havn.connectors.web import open_url

#: Enough for a large answer, and small enough to hold in memory.
MAX_BYTES = 200_000_000
#: How deep the list of rows is looked for: ``{"data": {"items": [...]}}`` is two.
MAX_DEPTH = 3

_NEXT = ("next", "next_url", "nexturl", "next_page", "nextpage", "next_page_url", "nextpageurl", "next_link", "nextlink",
         "@odata.nextlink")
_NEXT_INNER = ("href", "url", "link")
_TOTAL = ("total", "count", "total_count", "totalcount", "total_results", "totalresults", "resultcount", "fullresultsize",
          "total_items", "totalitems")


@dataclass
class Found:
    """What one answer from the address shows."""

    config: dict = field(default_factory=dict)
    rows: int = 0
    #: How many rows the service says it has, when it says so.
    total: int | None = None
    #: There are more rows than the first page, and no known way to the next.
    partial: bool = False


class ProbeError(Exception):
    """Nothing that can be loaded. ``code`` is a stable word."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def ask(url: str, method: str, headers: dict[str, str], timeout: float = 30) -> tuple[bytes, Any]:
    """The body and the headers of the answer. Raises :class:`ProbeError` with a code for a refusal."""
    try:
        with open_url(Request(url, method=method, headers=headers), timeout=timeout) as resp:
            body = resp.read(MAX_BYTES + 1)
            if len(body) > MAX_BYTES:
                raise ProbeError("too_large", "The answer is larger than 200 MB")
            return body, resp.headers
    except HTTPError as e:
        code = {401: "refused", 403: "refused", 404: "not_found", 410: "not_found", 429: "busy"}.get(
            e.code, "their_error" if e.code >= 500 else "bad_request")
        raise ProbeError(code, f"HTTP {e.code}") from None
    except (URLError, TimeoutError, OSError) as e:
        reason = str(getattr(e, "reason", None) or e or type(e).__name__)
        raise ProbeError("certificate" if "CERTIFICATE" in reason.upper() else "unreachable", reason) from None


def _get(headers: Any, name: str) -> str:
    return str((headers.get(name) if headers is not None else None) or "")


def format_of(url: str, body: bytes, headers: Any) -> str:
    """``json``, ``csv`` or ``parquet``. Raises :class:`ProbeError` for a web page."""
    kind = _get(headers, "Content-Type").lower()
    start = body[:4096].lstrip(b"\xef\xbb\xbf \t\r\n")
    if body[:4] == b"PAR1":
        return "parquet"
    if start[:1] in (b"{", b"["):
        return "json"
    if not start:
        raise ProbeError("no_rows", "The answer is empty")
    if start[:1] == b"<" or "html" in kind or "xml" in kind:
        raise ProbeError("not_data", "The address answers with a web page or XML, not with data")
    path = url.split("?")[0].lower()
    first = start.split(b"\n")[0]
    if "csv" in kind or path.endswith((".csv", ".tsv", ".txt")) or any(first.count(c) for c in (b",", b";", b"\t")):
        return "csv"
    raise ProbeError("not_data", "The answer is neither JSON, CSV nor Parquet")


def rows_in(data: Any) -> tuple[str, list] | None:
    """The path to the longest list of records nearest the top, and the list."""
    if isinstance(data, list):
        return "$", data
    level, path_of = [("$", data)], []
    for _ in range(MAX_DEPTH):
        below = []
        for path, node in level:
            for key, value in node.items():
                if "." in str(key):
                    continue  # the path is split at every dot
                if isinstance(value, list) and (not value or isinstance(value[0], dict)):
                    path_of.append((f"{path}.{key}", value))
                elif isinstance(value, dict):
                    below.append((f"{path}.{key}", value))
        if any(rows for _, rows in path_of):
            break
        level = below
    return max(path_of, key=lambda x: len(x[1]), default=None)


def next_key(data: Any) -> str | None:
    """Where the address of the next page stands (``links.next.href``), also when this is the last page."""

    def usable(value: Any) -> bool:
        return value is None or (isinstance(value, str) and value.startswith(("http://", "https://", "/", "?")))

    def look(node: Any, path: tuple[str, ...]) -> str | None:
        if not isinstance(node, dict):
            return None
        for key, value in node.items():
            if str(key).lower() not in _NEXT:
                continue
            here = ".".join((*path, str(key)))
            if usable(value):
                return here
            if isinstance(value, dict):
                inner = next((k for k, v in value.items() if str(k).lower() in _NEXT_INNER and usable(v)), None)
                if inner:
                    return f"{here}.{inner}"
        if len(path) < 2:
            for key, value in node.items():
                found = look(value, (*path, str(key)))
                if found:
                    return found
        return None

    return look(data, ())


def _more_unasked(data: Any) -> bool:
    """Whether the answer says there is more in a way that is not an address: a cursor, a page number, a flag."""
    names = {*_NEXT, "next_cursor", "nextcursor", "next_page_token", "nextpagetoken", "has_more", "hasmore", "has_next", "hasnext"}
    nodes = [data, *data.values()] if isinstance(data, dict) else []
    return any(v and not isinstance(v, dict) for node in nodes if isinstance(node, dict)
               for k, v in node.items() if str(k).lower() in names)


def _total(data: Any, headers: Any) -> int | None:
    seen = []
    nodes = [data, *data.values()] if isinstance(data, dict) else []
    for node in nodes:
        if isinstance(node, dict):
            seen += [v for k, v in node.items() if str(k).lower() in _TOTAL and isinstance(v, int) and not isinstance(v, bool)]
    for name in (headers.keys() if headers is not None else []):
        if name.lower() == "x-total-count" or name.lower().endswith("result-count"):
            value = str(headers.get(name)).strip()
            seen += [int(value)] if value.isdigit() else []
    return max(seen, default=None)


def read(url: str, method: str, headers: dict[str, str]) -> Found:
    """Ask the address once and work out how to read it."""
    body, got = ask(url, method, headers)
    kind = format_of(url, body, got)
    out = Found({"response_format": kind})
    if kind != "json":
        out.rows = max(body.count(b"\n"), 1)
        return out
    try:
        data = json.loads(body)
    except ValueError:
        raise ProbeError("not_data", "The answer looks like JSON and cannot be read") from None
    found = rows_in(data)
    if found is None:
        path, rows = "$", [data]
    else:
        path, rows = found
    if not rows:
        raise ProbeError("no_rows", "The address answers, and has no rows")
    if not isinstance(rows[0], dict):
        raise ProbeError("not_data", "The answer is a list without columns")
    out.config["json_path"], out.rows, out.total = path, len(rows), _total(data, got)
    key = next_key(data)
    if key:
        out.config["pagination_key"] = key
    elif 'rel="next"' in _get(got, "Link"):
        out.config["pagination_key"] = "header:Link"
    if "pagination_key" not in out.config:
        out.partial = (out.total is not None and out.total > out.rows) or _more_unasked(data)
    return out
