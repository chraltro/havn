"""The warehouse as an OData 4.0 feed: what Excel's "From OData Feed" reads.

Every table and view is an entity set. A request for one becomes a single
SELECT, which the caller runs through the governed read path
(``havn.engine.governed_query``), so column masks and row policies apply to
the person who signed in. This module holds what can be worked out without a
server: the names a feed uses, the metadata document, the translation of
``$filter``, ``$orderby``, ``$select``, ``$top`` and ``$skip`` to SQL with
bound parameters, and the JSON of a row.

Warehouse tables declare no keys and OData readers refuse an entity type
without one, so every row carries ``havn_row``: its place in the answer.
"""

from __future__ import annotations

import base64
import datetime as dt
import decimal
import json
import math
import re
import uuid
from dataclasses import dataclass, field
from json.encoder import encode_basestring
from pathlib import Path
from typing import Any, Callable
from xml.sax.saxutils import quoteattr

import duckdb

from havn.engine.governed_query import GovernedQueryError, QueryIdentity, describe_governed_query

NAMESPACE = "havn"
CONTAINER = "Warehouse"
ROW_KEY = "havn_row"
JSON_CONTENT_TYPE = (
    "application/json;odata.metadata=minimal;odata.streaming=true;IEEE754Compatible=false;charset=utf-8"
)
MAX_FILTER_LENGTH = 16_000
MAX_DEPTH = 40


class ODataError(Exception):
    """A request the feed cannot answer. ``status_code`` follows HTTP."""

    def __init__(self, status_code: int, message: str, code: str | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.message = message
        self.code = code or _CODES.get(status_code, "Error")


_CODES = {
    400: "BadRequest", 401: "Unauthorized", 403: "Forbidden", 404: "NotFound", 405: "MethodNotAllowed",
    409: "Stopped", 415: "UnsupportedMediaType", 422: "Timeout", 429: "TooManyRequests", 501: "NotImplemented",
}


def error_body(status_code: int, message: str, code: str | None = None) -> dict:
    return {"error": {"code": code or _CODES.get(status_code, "Error"), "message": message}}


# ---------------------------------------------------------------------------
# Types
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Edm:
    """A primitive type as the metadata document declares it."""

    name: str                      # without the "Edm." prefix
    precision: int | None = None
    scale: int | None = None

    def attributes(self) -> str:
        out = f' Type="Edm.{self.name}"'
        if self.precision is not None:
            out += f' Precision="{self.precision}"'
        if self.scale is not None:
            out += f' Scale="{self.scale}"'
        return out


_DECIMAL_RE = re.compile(r"^(?:DECIMAL|NUMERIC)\((\d+),\s*(\d+)\)$")
_PLAIN = {
    "BOOLEAN": Edm("Boolean"),
    "TINYINT": Edm("Int16"), "UTINYINT": Edm("Int16"), "SMALLINT": Edm("Int16"),
    "USMALLINT": Edm("Int32"), "INTEGER": Edm("Int32"),
    "UINTEGER": Edm("Int64"), "BIGINT": Edm("Int64"),
    "UBIGINT": Edm("Decimal", 20, 0), "HUGEINT": Edm("Decimal", 39, 0), "UHUGEINT": Edm("Decimal", 39, 0),
    "FLOAT": Edm("Single"), "REAL": Edm("Single"), "DOUBLE": Edm("Double"),
    "VARCHAR": Edm("String"), "DATE": Edm("Date"), "TIME": Edm("TimeOfDay", 6),
    "TIMESTAMP": Edm("DateTimeOffset", 6), "TIMESTAMP_S": Edm("DateTimeOffset", 0),
    "TIMESTAMP_MS": Edm("DateTimeOffset", 3), "TIMESTAMP_NS": Edm("DateTimeOffset", 6),
    "TIMESTAMP WITH TIME ZONE": Edm("DateTimeOffset", 6),
    "UUID": Edm("Guid"), "BLOB": Edm("Binary"), "INTERVAL": Edm("Duration"),
}
_STRING = Edm("String")


def edm_type(duck_type: str) -> Edm:
    """The OData type a DuckDB column is declared as. What OData has no type for is sent as text."""
    kind = duck_type.strip().upper()
    found = _PLAIN.get(kind)
    if found is not None:
        return found
    m = _DECIMAL_RE.match(kind)
    if m:
        return Edm("Decimal", int(m.group(1)), int(m.group(2)))
    return _STRING


def _is_zoned(duck_type: str) -> bool:
    return duck_type.strip().upper() == "TIMESTAMP WITH TIME ZONE"


# ---------------------------------------------------------------------------
# The model: entity sets and their properties
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Property:
    name: str          # in the feed
    column: str        # in the warehouse
    duck_type: str
    edm: Edm


@dataclass
class EntitySet:
    name: str
    type_name: str
    schema: str
    table: str
    properties: list[Property]
    # A value may have been replaced after the query (a mask that SQL could
    # not express), so no column can promise its type: all are sent as text.
    all_text: bool = False
    by_name: dict[str, Property] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.by_name = {p.name: p for p in self.properties}

    @property
    def relation_sql(self) -> str:
        return f"{quote_identifier(self.schema)}.{quote_identifier(self.table)}"


@dataclass
class Model:
    sets: list[EntitySet]
    by_name: dict[str, EntitySet] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.by_name = {s.name: s for s in self.sets}


def quote_identifier(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def simple_identifier(text: str) -> str:
    """``text`` as an OData SimpleIdentifier: letters, digits and underscores, not starting with a digit."""
    out = "".join(ch if (ch == "_" or ch.isalpha() or ch.isdigit()) else "_" for ch in text) or "_"
    if not (out[0] == "_" or out[0].isalpha()):
        out = "_" + out
    return out[:120]


def _unique(name: str, taken: set[str]) -> str:
    candidate, n = name, 1
    while candidate in taken:
        n += 1
        candidate = f"{name}_{n}"
    taken.add(candidate)
    return candidate


def list_relations(conn: duckdb.DuckDBPyConnection) -> list[tuple[str, str, list[tuple[str, str]]]]:
    """``(schema, table, [(column, type)])`` for every table and view a feed may offer.

    havn's own metadata and the system catalogs are left out. Only names and
    types are read here, never rows.
    """
    rows = conn.execute(
        """
        SELECT c.schema_name, c.table_name, c.column_name, c.data_type
        FROM duckdb_columns() c
        WHERE c.database_name = current_database() AND NOT c.internal
          AND c.schema_name NOT IN ('information_schema', 'pg_catalog')
          AND NOT starts_with(c.schema_name, '_havn')
        ORDER BY c.schema_name, c.table_name, c.column_index
        """
    ).fetchall()
    found: dict[tuple[str, str], list[tuple[str, str]]] = {}
    for schema, table, column, kind in rows:
        found.setdefault((schema, table), []).append((column, str(kind)))
    return [(schema, table, columns) for (schema, table), columns in found.items()]


def _governed_relations(conn, identity: QueryIdentity, project_dir: Path | None,
                        relations: list[tuple[str, str, list]]) -> set[tuple[str, str]] | None:
    """The relations a mask or row policy touches for ``identity``; None when that cannot be told."""
    try:
        from havn.engine.governance import viewer_policies
        from havn.engine.governed_query import _default_project_dir

        policies = viewer_policies(conn, identity.viewer(conn), project_dir or _default_project_dir())
        base = policies.governed_base_tables()
        catalog = policies.snapshot.catalog
        out = set()
        for schema, table, _ in relations:
            key = (schema.lower(), table.lower())
            if key in policies.rows or key in policies.masked or key in policies.opaque \
                    or set(catalog.closure(key)) & base:
                out.add((schema, table))
        return out
    except Exception:
        return None


def build_model(conn: duckdb.DuckDBPyConnection, identity: QueryIdentity,
                project_dir: Path | None = None) -> Model:
    """The feed as ``identity`` sees it.

    A column's type is the type the governed query returns for this person:
    a masked number is declared as the text its mask produces. A relation
    governance refuses outright is left out of their feed.
    """
    from havn.engine.governed_query import _default_project_dir
    from havn.engine.wizard.small_groups import FEEDS, kept_in

    relations = list_relations(conn)
    if identity.source in FEEDS:
        kept = kept_in(conn, project_dir or _default_project_dir(), identity.viewer(conn))
        relations = [r for r in relations if not kept((r[0], r[1]))]
    governed = _governed_relations(conn, identity, project_dir, relations)
    set_names: set[str] = set()
    sets: list[EntitySet] = []
    for schema, table, columns in relations:
        all_text = False
        if governed is None or (schema, table) in governed:
            try:
                names, types, all_text = describe_governed_query(
                    conn, f"SELECT * FROM {quote_identifier(schema)}.{quote_identifier(table)}", identity,
                    project_dir=project_dir,
                )
            except GovernedQueryError:
                continue
            columns = list(zip(names, types))
        if not columns:
            continue
        name = _unique(simple_identifier(f"{schema}_{table}"), set_names)
        type_name = f"{name}_row"
        taken = {type_name, ROW_KEY}
        properties = [
            Property(_unique(simple_identifier(column), taken), column, kind,
                     _STRING if all_text else edm_type(kind))
            for column, kind in columns
        ]
        sets.append(EntitySet(name, type_name, schema, table, properties, all_text))
    return Model(sets)


def metadata_xml(model: Model) -> str:
    """The CSDL document of ``model`` (OData 4.0)."""
    out = [
        '<?xml version="1.0" encoding="utf-8"?>',
        '<edmx:Edmx Version="4.0" xmlns:edmx="http://docs.oasis-open.org/odata/ns/edmx">',
        "<edmx:DataServices>",
        f'<Schema Namespace="{NAMESPACE}" xmlns="http://docs.oasis-open.org/odata/ns/edm">',
    ]
    for entity in model.sets:
        out.append(f"<EntityType Name={quoteattr(entity.type_name)}>")
        out.append(f'<Key><PropertyRef Name="{ROW_KEY}"/></Key>')
        for prop in entity.properties:
            out.append(f"<Property Name={quoteattr(prop.name)}{prop.edm.attributes()}/>")
        out.append(f'<Property Name="{ROW_KEY}" Type="Edm.Int64" Nullable="false"/>')
        out.append("</EntityType>")
    out.append(f'<EntityContainer Name="{CONTAINER}">')
    for entity in model.sets:
        out.append(
            f"<EntitySet Name={quoteattr(entity.name)} EntityType={quoteattr(NAMESPACE + '.' + entity.type_name)}/>"
        )
    out += ["</EntityContainer>", "</Schema>", "</edmx:DataServices>", "</edmx:Edmx>"]
    return "\n".join(out)


def service_document(model: Model, base_url: str) -> dict:
    return {
        "@odata.context": base_url + "$metadata",
        "value": [{"name": s.name, "kind": "EntitySet", "url": s.name} for s in model.sets],
    }


# ---------------------------------------------------------------------------
# $filter and $orderby
# ---------------------------------------------------------------------------

_TOKEN_RE = re.compile(
    r"""
    (?P<ws>\s+)
  | (?P<string>'(?:[^']|'')*')
  | (?P<guid>[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}(?![\w-]))
  | (?P<datetime>\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d{1,12})?)?(?:Z|z|[+-]\d{2}:\d{2}))
  | (?P<date>\d{4}-\d{2}-\d{2}(?![\w:.-]))
  | (?P<time>\d{2}:\d{2}(?::\d{2}(?:\.\d{1,12})?)?(?![\w:.-]))
  | (?P<number>-?(?:\d+(?:\.\d+)?(?:[eE][+-]?\d+)?[mMdDfFlL]?|INF)(?![\w.]))
  | (?P<name>[^\W\d]\w*)
  | (?P<punct>[(),])
    """,
    re.VERBOSE,
)
_DATETIME_RE = re.compile(
    r"^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2})(?:\.(\d{1,12}))?)?(Z|z|[+-]\d{2}:\d{2})$"
)
_COMPARISONS = {"eq": "IS NOT DISTINCT FROM", "ne": "IS DISTINCT FROM", "gt": ">", "ge": ">=", "lt": "<", "le": "<="}
# Division is exact for whole numbers too, as it is in the formula language Excel sends these from.
_ARITHMETIC = {"add": "+", "sub": "-", "mul": "*", "div": "/", "divby": "/", "mod": "%"}
_UNSUPPORTED_WORDS = frozenset({"has"})
# name -> (fewest arguments, most arguments)
_FUNCTIONS = {
    "contains": (2, 2), "startswith": (2, 2), "endswith": (2, 2), "tolower": (1, 1), "toupper": (1, 1),
    "trim": (1, 1), "length": (1, 1), "indexof": (2, 2), "substring": (2, 3), "concat": (2, 2),
    "year": (1, 1), "month": (1, 1), "day": (1, 1), "hour": (1, 1), "minute": (1, 1), "second": (1, 1),
    "date": (1, 1), "time": (1, 1), "now": (0, 0), "round": (1, 1), "floor": (1, 1), "ceiling": (1, 1),
}
_SIMPLE_CALLS = {
    "contains": "contains", "startswith": "starts_with", "endswith": "ends_with", "tolower": "lower",
    "toupper": "upper", "trim": "trim", "length": "length", "year": "year", "month": "month", "day": "day",
    "hour": "hour", "minute": "minute", "second": "second", "round": "round", "floor": "floor",
    "ceiling": "ceil",
}
_BOOLEAN_CALLS = frozenset({"contains", "startswith", "endswith"})


def _tokens(text: str) -> list[tuple[str, str]]:
    out, at = [], 0
    while at < len(text):
        m = _TOKEN_RE.match(text, at)
        if m is None:
            raise ODataError(400, f"Unexpected character {text[at]!r} at position {at + 1} of the expression")
        at = m.end()
        kind = m.lastgroup or ""
        if kind != "ws":
            out.append((kind, m.group()))
    return out


def _literal(kind: str, text: str) -> tuple:
    """A literal token as ``("lit", value, kind)``."""
    try:
        if kind == "string":
            return ("lit", text[1:-1].replace("''", "'"), "string")
        if kind == "guid":
            return ("lit", uuid.UUID(text), "guid")
        if kind == "date":
            return ("lit", dt.date.fromisoformat(text), "date")
        if kind == "time":
            hour, minute, *rest = text.split(":")
            second, _, fraction = (rest[0] if rest else "0").partition(".")
            return ("lit", dt.time(int(hour), int(minute), int(second), int((fraction + "000000")[:6])), "time")
        if kind == "datetime":
            m = _DATETIME_RE.match(text)
            assert m is not None
            year, month, day, hour, minute, second, fraction, zone = m.groups()
            offset = dt.timezone.utc
            if zone not in ("Z", "z"):
                minutes = int(zone[1:3]) * 60 + int(zone[4:6])
                offset = dt.timezone(dt.timedelta(minutes=-minutes if zone[0] == "-" else minutes))
            value = dt.datetime(int(year), int(month), int(day), int(hour), int(minute), int(second or 0),
                                int(((fraction or "") + "000000")[:6]), tzinfo=offset)
            return ("lit", value.astimezone(dt.timezone.utc), "datetime")
        if text.endswith("INF"):
            return ("lit", -math.inf if text.startswith("-") else math.inf, "double")
        suffix = text[-1].lower() if text[-1].isalpha() else ""
        body = text[:-1] if suffix else text
        if suffix in ("d", "f") or "e" in body.lower():
            return ("lit", float(body), "double")
        if suffix == "m" or "." in body:
            return ("lit", decimal.Decimal(body), "decimal")
        return ("lit", int(body), "int")
    except (ValueError, OverflowError, decimal.InvalidOperation) as e:
        raise ODataError(400, f"{text} is not a valid value") from e


class _Parser:
    """Recursive descent over a ``$filter`` or ``$orderby`` expression. Builds a small tree, runs nothing."""

    def __init__(self, text: str, entity: EntitySet):
        if len(text) > MAX_FILTER_LENGTH:
            raise ODataError(400, "The expression is too long")
        self._tokens = _tokens(text)
        self._at = 0
        self._entity = entity
        self._depth = 0

    def _peek(self) -> tuple[str, str]:
        return self._tokens[self._at] if self._at < len(self._tokens) else ("end", "")

    def _take(self) -> tuple[str, str]:
        token = self._peek()
        self._at += 1
        return token

    def _word(self, *words: str) -> str | None:
        kind, text = self._peek()
        if kind == "name" and text.lower() in words:
            self._at += 1
            return text.lower()
        return None

    def _expect(self, punct: str) -> None:
        kind, text = self._take()
        if kind != "punct" or text != punct:
            raise ODataError(400, f"Expected {punct!r} but found {text or 'the end of the expression'!r}")

    def at_end(self) -> bool:
        return self._at >= len(self._tokens)

    def expression(self):
        self._depth += 1
        if self._depth > MAX_DEPTH:
            raise ODataError(400, "The expression is nested too deeply")
        try:
            node = self._and()
            while self._word("or"):
                node = ("or", node, self._and())
            return node
        finally:
            self._depth -= 1

    def _and(self):
        node = self._not()
        while self._word("and"):
            node = ("and", node, self._not())
        return node

    def _not(self):
        kind, text = self._peek()
        following = self._tokens[self._at + 1] if self._at + 1 < len(self._tokens) else ("end", "")
        # "not" is the operator unless a column is called that and something that can only follow a value comes next.
        if kind == "name" and text.lower() == "not" and not (
                "not" in self._entity.by_name and (following[0] == "end" or following[1] == ")"
                                                   or following[1].lower() in _COMPARISONS)):
            self._at += 1
            self._depth += 1
            if self._depth > MAX_DEPTH:
                raise ODataError(400, "The expression is nested too deeply")
            try:
                return ("not", self._not())
            finally:
                self._depth -= 1
        return self._comparison()

    def _comparison(self):
        left = self._sum()
        op = self._word(*_COMPARISONS)
        if op:
            return ("cmp", op, left, self._sum())
        if self._word("in"):
            self._expect("(")
            items = []
            if self._peek() != ("punct", ")"):
                while True:
                    item = self._primary()
                    if item[0] != "lit":
                        raise ODataError(400, "Only plain values can be listed after 'in'")
                    items.append(item)
                    if self._peek() == ("punct", ","):
                        self._at += 1
                        continue
                    break
            self._expect(")")
            return ("in", left, items)
        kind, text = self._peek()
        if kind == "name" and text.lower() in _UNSUPPORTED_WORDS:
            raise ODataError(400, f"The operator '{text}' is not supported")
        return left

    def _sum(self):
        node = self._product()
        while True:
            op = self._word("add", "sub")
            if not op:
                return node
            node = ("arith", op, node, self._product())

    def _product(self):
        node = self._primary()
        while True:
            op = self._word("mul", "div", "divby", "mod")
            if not op:
                return node
            node = ("arith", op, node, self._primary())

    def _primary(self):
        kind, text = self._take()
        if kind == "punct" and text == "(":
            node = self.expression()
            self._expect(")")
            return ("group", node)
        if kind in ("string", "guid", "date", "time", "datetime", "number"):
            return _literal(kind, text)
        if kind == "name":
            if self._peek() == ("punct", "("):
                return self._call(text)
            if text in self._entity.by_name:
                return ("prop", self._entity.by_name[text])
            if text == "null":
                return ("lit", None, "null")
            if text in ("true", "false"):
                return ("lit", text == "true", "bool")
            if text == "NaN":
                return ("lit", math.nan, "double")
            if text == "INF":
                return ("lit", math.inf, "double")
            if text == ROW_KEY:
                raise ODataError(400, f"{ROW_KEY} is a row's place in the answer and cannot be filtered or sorted on")
            raise ODataError(400, f"There is no column named '{text}' in {self._entity.name}")
        raise ODataError(400, f"Unexpected {text or 'end of the expression'!r} in the expression")

    def _call(self, name: str):
        fn = name.lower()
        if fn not in _FUNCTIONS:
            raise ODataError(400, f"The function '{name}' is not supported")
        self._expect("(")
        args = []
        if self._peek() != ("punct", ")"):
            while True:
                args.append(self.expression())
                if self._peek() == ("punct", ","):
                    self._at += 1
                    continue
                break
        self._expect(")")
        fewest, most = _FUNCTIONS[fn]
        if not fewest <= len(args) <= most:
            raise ODataError(400, f"The function '{fn}' takes {fewest if fewest == most else f'{fewest} to {most}'} "
                                  f"argument{'' if most == 1 else 's'}")
        return ("call", fn, args)


class _Renderer:
    """Turns the tree into DuckDB SQL. Every value from the request becomes a bound parameter."""

    def __init__(self, params: dict[str, Any]):
        self.params = params

    def _bind(self, value: Any) -> str:
        name = f"odata{len(self.params) + 1}"
        self.params[name] = value
        return f"${name}"

    def _value(self, node, other=None) -> str:
        """A literal as SQL. ``other`` is what it is compared with, which decides how a point in time is bound."""
        _, value, kind = node
        if kind == "null":
            return "NULL"
        if kind == "bool":
            return "TRUE" if value else "FALSE"
        if kind == "datetime":
            if other is not None and other[0] == "prop" and _is_zoned(other[1].duck_type):
                return f"CAST({self._bind(value)} AS TIMESTAMP WITH TIME ZONE)"
            # A column without a zone is served as UTC, so it is compared as UTC.
            return f"CAST({self._bind(value.replace(tzinfo=None))} AS TIMESTAMP)"
        if kind == "guid":
            return f"CAST({self._bind(str(value))} AS UUID)"
        if kind == "date":
            return f"CAST({self._bind(value)} AS DATE)"
        if kind == "time":
            return f"CAST({self._bind(value)} AS TIME)"
        if kind == "double":
            return f"CAST({self._bind(value)} AS DOUBLE)"
        return self._bind(value)

    def render(self, node, strict: bool = False, other=None) -> str:
        """``strict`` is set under a ``not``: there a comparison with a missing value must be false, not unknown."""
        kind = node[0]
        if kind == "lit":
            return self._value(node, other)
        if kind == "prop":
            return quote_identifier(node[1].column)
        if kind == "group":
            return "(" + self.render(node[1], strict) + ")"
        if kind in ("and", "or"):
            return f"({self.render(node[1], strict)} {kind.upper()} {self.render(node[2], strict)})"
        if kind == "not":
            return f"(NOT {self.render(node[1], True)})"
        if kind == "cmp":
            _, op, left, right = node
            sql = f"({self.render(left, strict, right)} {_COMPARISONS[op]} {self.render(right, strict, left)})"
            if strict and op not in ("eq", "ne"):
                return f"COALESCE({sql}, FALSE)"
            return sql
        if kind == "arith":
            return f"({self.render(node[2])} {_ARITHMETIC[node[1]]} {self.render(node[3])})"
        if kind == "in":
            _, left, items = node
            if not items:
                return "FALSE"
            sql = f"({self.render(left, strict)} IN ({', '.join(self._value(i, left) for i in items)}))"
            return f"COALESCE({sql}, FALSE)" if strict else sql
        if kind == "call":
            return self._call(node[1], node[2], strict)
        raise ODataError(400, "The expression could not be read")

    def _call(self, fn: str, nodes: list, strict: bool) -> str:
        args = [self.render(a) for a in nodes]
        if fn == "now":
            return f"CAST({self._bind(dt.datetime.now(dt.timezone.utc).replace(tzinfo=None))} AS TIMESTAMP)"
        if fn == "indexof":
            return f"(instr({args[0]}, {args[1]}) - 1)"
        if fn == "substring":
            rest = f", {args[2]}" if len(args) == 3 else ""
            return f"substr({args[0]}, {args[1]} + 1{rest})"
        if fn == "concat":
            return f"({args[0]} || {args[1]})"
        if fn == "date":
            return f"CAST({args[0]} AS DATE)"
        if fn == "time":
            return f"CAST({args[0]} AS TIME)"
        sql = f"{_SIMPLE_CALLS[fn]}({', '.join(args)})"
        if strict and fn in _BOOLEAN_CALLS:
            return f"COALESCE({sql}, FALSE)"
        return sql


def translate_filter(text: str, entity: EntitySet, params: dict[str, Any] | None = None) -> tuple[str, dict]:
    """``$filter`` as a SQL condition over ``entity``'s columns and the parameters it binds."""
    params = {} if params is None else params
    parser = _Parser(text, entity)
    if parser.at_end():
        raise ODataError(400, "$filter is empty")
    tree = parser.expression()
    if not parser.at_end():
        raise ODataError(400, f"Unexpected {parser._peek()[1]!r} in $filter")
    return _Renderer(params).render(tree), params


def translate_orderby(text: str, entity: EntitySet, params: dict[str, Any] | None = None) -> tuple[str, dict]:
    """``$orderby`` as the body of an ORDER BY. Missing values sort lowest, as OData says."""
    params = {} if params is None else params
    parser = _Parser(text, entity)
    renderer = _Renderer(params)
    items = []
    while True:
        if parser.at_end():
            raise ODataError(400, "$orderby is empty or ends with a comma")
        sql = renderer.render(parser.expression())
        descending = parser._word("asc", "desc") == "desc"
        items.append(f"{sql} {'DESC NULLS LAST' if descending else 'ASC NULLS FIRST'}")
        if parser.at_end():
            break
        parser._expect(",")
    return ", ".join(items), params


# ---------------------------------------------------------------------------
# A request for an entity set
# ---------------------------------------------------------------------------

_UNSUPPORTED_OPTIONS = frozenset({
    "$expand", "$apply", "$search", "$compute", "$skiptoken", "$deltatoken", "$levels", "$index", "$id",
    "$schemaversion",
})


@dataclass
class Query:
    """What one request reads: the SQL to run and how to write the answer."""

    entity: EntitySet
    properties: list[Property]
    with_key: bool
    where: str | None
    order: str | None
    top: int | None
    skip: int
    count: bool
    params: dict[str, Any]
    count_params: dict[str, Any]    # the ones $filter binds: all the count query has
    selected: list[str] | None      # names as asked for, for the context URL

    @property
    def sql(self) -> str:
        columns = ", ".join(quote_identifier(p.column) for p in self.properties) or "1"
        sql = f"SELECT {columns} FROM {self.entity.relation_sql}"
        if self.where:
            sql += f" WHERE {self.where}"
        if self.order:
            sql += f" ORDER BY {self.order}"
        if self.top is not None:
            sql += f" LIMIT {self.top}"
        if self.skip:
            sql += f" OFFSET {self.skip}"
        return sql

    @property
    def count_sql(self) -> str:
        """How many rows the filter leaves, before ``$top`` and ``$skip``."""
        sql = f"SELECT count(*) FROM {self.entity.relation_sql}"
        return sql + (f" WHERE {self.where}" if self.where else "")

    def context(self, base_url: str) -> str:
        url = f"{base_url}$metadata#{self.entity.name}"
        return url + (f"({','.join(self.selected)})" if self.selected else "")


def _whole_number(name: str, text: str) -> int:
    if not re.fullmatch(r"\d{1,18}", text.strip()):
        raise ODataError(400, f"{name} must be a whole number, zero or more")
    return int(text)


def parse_query(entity: EntitySet, options: list[tuple[str, str]]) -> Query:
    """The query options of a request (``$filter``, ``$select``, ...) as a :class:`Query`.

    ``options`` are the decoded name and value pairs of the query string.
    Options that do not start with ``$`` are the caller's own and are ignored.
    """
    given: dict[str, str] = {}
    for name, value in options:
        if not name.startswith("$"):
            continue
        key = name.lower()
        if key in _UNSUPPORTED_OPTIONS:
            raise ODataError(501, f"{name} is not supported")
        if key not in ("$select", "$filter", "$orderby", "$top", "$skip", "$count", "$format"):
            raise ODataError(400, f"Unknown query option {name}")
        if key in given:
            raise ODataError(400, f"{name} is given more than once")
        given[key] = value

    fmt = given.get("$format", "json").strip().lower()
    if fmt != "json" and not fmt.startswith("application/json"):
        raise ODataError(415, "Only JSON is served ($format=json)")

    properties, with_key, selected = list(entity.properties), True, None
    if "$select" in given:
        names = [n.strip() for n in given["$select"].split(",")]
        if not all(names):
            raise ODataError(400, "$select has an empty name")
        if "*" not in names:
            properties, with_key, selected, seen = [], False, [], set()
            for name in names:
                if name in seen:
                    continue
                seen.add(name)
                if name == ROW_KEY:
                    with_key = True
                elif name in entity.by_name:
                    properties.append(entity.by_name[name])
                else:
                    raise ODataError(400, f"There is no column named '{name}' in {entity.name}")
                selected.append(name)

    params: dict[str, Any] = {}
    where = translate_filter(given["$filter"], entity, params)[0] if "$filter" in given else None
    count_params = dict(params)
    order = translate_orderby(given["$orderby"], entity, params)[0] if "$orderby" in given else None
    count = given.get("$count", "false").strip().lower()
    if count not in ("true", "false"):
        raise ODataError(400, "$count must be true or false")
    return Query(
        entity=entity, properties=properties, with_key=with_key, where=where, order=order,
        top=_whole_number("$top", given["$top"]) if "$top" in given else None,
        skip=_whole_number("$skip", given["$skip"]) if "$skip" in given else 0,
        count=count == "true", params=params, count_params=count_params, selected=selected,
    )


# ---------------------------------------------------------------------------
# JSON
# ---------------------------------------------------------------------------

def _as_text(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (bytes, bytearray, memoryview)):
        return base64.urlsafe_b64encode(bytes(value)).decode("ascii")
    if isinstance(value, dt.datetime):
        return _instant(value)
    if isinstance(value, (dt.date, dt.time)):
        return value.isoformat()
    if isinstance(value, decimal.Decimal):
        return format(value, "f")
    if isinstance(value, (list, tuple, dict)):
        return json.dumps(value, default=str, ensure_ascii=False)
    return str(value)


def _text(value: Any) -> str:
    return encode_basestring(_as_text(value))


def _instant(value: dt.datetime) -> str:
    if value.tzinfo is not None:
        value = value.astimezone(dt.timezone.utc).replace(tzinfo=None)
    return value.isoformat() + "Z"


def _boolean(value: Any) -> str:
    if value is True:
        return "true"
    if value is False:
        return "false"
    return _text(value)


def _integer(value: Any) -> str:
    return repr(value) if type(value) is int else _text(value)


def _double(value: Any) -> str:
    if type(value) is not float:
        return _integer(value)
    if value != value:
        return '"NaN"'
    if value in (math.inf, -math.inf):
        return '"INF"' if value > 0 else '"-INF"'
    return repr(value)


def _decimal(value: Any) -> str:
    if isinstance(value, decimal.Decimal):
        # Written from the decimal's own digits: a float in between would change the number.
        return format(value, "f") if value.is_finite() else _text(value)
    return _integer(value)


def _date_time(value: Any) -> str:
    return f'"{_instant(value)}"' if isinstance(value, dt.datetime) else _text(value)


def _duration(value: Any) -> str:
    if not isinstance(value, dt.timedelta):
        return _text(value)
    micros = value // dt.timedelta(microseconds=1)
    sign, micros = ("-" if micros < 0 else ""), abs(micros)
    days, rest = divmod(micros, 86_400_000_000)
    hours, rest = divmod(rest, 3_600_000_000)
    minutes, rest = divmod(rest, 60_000_000)
    seconds, fraction = divmod(rest, 1_000_000)
    exact = f"{seconds}.{fraction:06d}".rstrip("0") if fraction else str(seconds)
    return f'"{sign}P{days}DT{hours}H{minutes}M{exact}S"'


_WRITERS: dict[str, Callable[[Any], str]] = {
    "Boolean": _boolean, "Int16": _integer, "Int32": _integer, "Int64": _integer,
    "Single": _double, "Double": _double, "Decimal": _decimal, "DateTimeOffset": _date_time,
    "Duration": _duration,
}


def row_writer(properties: list[Property], with_key: bool, first_row: int, all_text: bool = False):
    """A function that turns a batch of rows into their JSON objects, joined by commas.

    ``first_row`` is the number the first row of the answer gets as ``havn_row``.
    """
    labels = [encode_basestring(p.name) + ":" for p in properties]
    writers = [_text if all_text else _WRITERS.get(p.edm.name, _text) for p in properties]
    cells = list(zip(labels, writers))
    key_label = encode_basestring(ROW_KEY) + ":"
    counter = [first_row]

    def write(rows: list) -> str:
        out = []
        number = counter[0]
        for row in rows:
            parts = [label + ("null" if value is None else writer(value))
                     for (label, writer), value in zip(cells, row)]
            if with_key:
                parts.append(key_label + str(number))
            number += 1
            out.append("{" + ",".join(parts) + "}")
        counter[0] = number
        return ",".join(out)

    return write
