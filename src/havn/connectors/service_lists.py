"""The lists of a web service, a table each: what Stripe, Shopify and HubSpot have in common."""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any
from urllib.error import HTTPError
import urllib.request

from havn.connectors.loading import columns_of, json_rows, quoted, write_rows
from havn.connectors.web import retry_after

#: What a service answers for a list the account or the key does not have. 401 is the key itself.
_NOT_THIS_ONE = (400, 402, 403, 404, 406, 422)


@dataclass(frozen=True)
class ServiceList:
    name: str
    path: str
    nb: str
    en: str
    group: tuple[str, str]
    #: The list it belongs to: ``{id}`` in the path is asked for once for each row of that one.
    parent: str | None = None
    #: The field of the parent's rows that holds these. Nothing more is asked for then.
    inside: str | None = None
    #: The name the rows stand under in the answer, where it is not the last part of the path.
    key: str | None = None


def by_name(*lists: ServiceList) -> dict[str, ServiceList]:
    return {one.name: one for one in lists}


def known_tables(prefix: str, lists: dict[str, ServiceList]) -> dict[str, dict]:
    """What :meth:`BaseConnector.known_tables` answers for them."""
    return {f"{prefix}{one.name}": {"label": {"nb": one.nb, "en": one.en}, "group": {"nb": one.group[0], "en": one.group[1]}}
            for one in lists.values()}


def ask(url: str, headers: dict[str, str], body: dict | None = None, *, retries: int = 3) -> tuple[Any, Any]:
    """The answer and its headers. Waits when the service asks for it, or has trouble of its own."""
    data = None if body is None else json.dumps(body).encode()
    if data is not None:
        headers = {**headers, "Content-Type": "application/json"}
    for attempt in range(retries + 1):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers, data=data), timeout=30) as resp:
                return json.loads(resp.read()), resp.headers
        except HTTPError as e:
            if attempt == retries or (e.code != 429 and e.code < 500):
                raise
            wait = retry_after(e.headers, attempt)
            print(f"  HTTP {e.code}, retrying in {wait}s...")
            time.sleep(wait)
    raise AssertionError("not reached")


def load_lists(
    db: Any, tables: Iterable[str], schema: str, prefix: str, lists: dict[str, ServiceList],
    read: Callable[[str, ServiceList], list[dict]],
) -> None:
    """Load each of ``tables``. ``read(path, list)`` gives every row the service has at ``path``.

    A list the service refuses does not stop the others, since an account need
    not have them all. One that has been loaded before is an error at the end.
    """
    kept: dict[str, list[dict]] = {}
    refused: dict[str, str] = {}
    wanted = [str(t).removeprefix(prefix) for t in tables]
    parents = {lists[n].parent for n in wanted}

    def rows_of(name: str) -> list[dict]:
        if name in kept:
            return kept[name]
        one = lists[name]
        if one.inside:
            whose = f"{one.parent[:-1]}_id"
            rows = [{whose: row.get("id"), **inner} for row in rows_of(one.parent) for inner in row.get(one.inside) or []]
        elif one.parent:
            rows = [r for row in rows_of(one.parent) for r in read(one.path.replace("{id}", str(row["id"])), one)]
        else:
            rows = read(one.path, one)
        if name in parents:
            kept[name] = rows
        return rows

    for name in wanted:
        table = f"{prefix}{name}"
        try:
            found = rows_of(name)
        except HTTPError as e:
            if e.code not in _NOT_THIS_ONE:
                raise
            refused[table] = f"HTTP {e.code}"
            print(f"Not loaded: {table}. HTTP {e.code}")
            continue
        if found:
            with json_rows(found) as rows:
                print(f"Loaded {write_rows(db, rows, schema, table)} rows into {schema}.{table}")
        else:
            if columns_of(db, schema, table):
                db.execute(f"DELETE FROM {quoted(schema)}.{quoted(table)}")
            print(f"No rows for {schema}.{table}")
    if len(refused) == len(wanted) or any(columns_of(db, schema, table) for table in refused):
        raise RuntimeError(f"Not given by the service: {', '.join(f'{t} ({why})' for t, why in refused.items())}")
