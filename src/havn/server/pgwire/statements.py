"""What to do with one SQL statement a PostgreSQL client sent.

A statement is one of four things:

* session housekeeping (``SET``, ``SHOW``, ``BEGIN``, ``DISCARD ALL``) that
  PostgreSQL drivers send and DuckDB does not accept: answered here;
* a question to the system catalog: run against the catalog database of
  ``catalog.py``, after the names are pointed at it;
* a question to the warehouse: translated from PostgreSQL's dialect to
  DuckDB's and handed to the governed read path;
* anything that would change something: refused.

Nothing here runs SQL. :func:`plan_statement` returns a :class:`Plan` and the
session carries it out.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from havn.server.pgwire import catalog as cat
from havn.server.pgwire import pgtypes


class PgError(Exception):
    """An error as PostgreSQL reports one: a five-character SQLSTATE and a message."""

    def __init__(self, sqlstate: str, message: str, *, severity: str = "ERROR", hint: str | None = None):
        super().__init__(message)
        self.sqlstate = sqlstate
        self.message = message
        self.severity = severity
        self.hint = hint


READ_ONLY = "25006"
FEATURE_NOT_SUPPORTED = "0A000"
SYNTAX_ERROR = "42601"


@dataclass
class SessionInfo:
    """What a statement may ask about the connection it came on."""

    username: str
    database: str
    pid: int = 0
    settings: dict[str, str] = field(default_factory=dict)


@dataclass
class Plan:
    kind: str                       # empty | local | catalog | data | refuse
    raw: str = ""
    sql: str = ""                   # what to run, for catalog and data
    fallback: str | None = None     # data: the statement as sent, tried when the translation is not accepted
    tag: str = ""                   # local: the CommandComplete tag
    columns: list[tuple[str, int]] = field(default_factory=list)   # local: (name, type OID)
    rows: list[list[Any]] = field(default_factory=list)
    action: tuple | None = None     # local: ("set", name, value), ("begin",), ("commit",), ...
    error: PgError | None = None
    param_count: int = 0


# ---------------------------------------------------------------------------
# Splitting
# ---------------------------------------------------------------------------

def _scan(sql: str):
    """Yield ``(kind, start, end)`` for the stretches of ``sql``: code, string, ident, comment."""
    i, n = 0, len(sql)
    start = 0
    while i < n:
        ch = sql[i]
        nxt = sql[i + 1] if i + 1 < n else ""
        if ch == "'" or (ch in "eE" and nxt == "'" and (i == 0 or not (sql[i - 1].isalnum() or sql[i - 1] == "_"))):
            if start < i:
                yield "code", start, i
            escapes = ch != "'"
            j = i + (2 if escapes else 1)
            while j < n:
                if escapes and sql[j] == "\\":
                    j += 2
                    continue
                if sql[j] == "'":
                    if j + 1 < n and sql[j + 1] == "'":
                        j += 2
                        continue
                    break
                j += 1
            yield "string", i, min(j + 1, n)
            i = start = min(j + 1, n)
        elif ch == '"':
            if start < i:
                yield "code", start, i
            j = i + 1
            while j < n:
                if sql[j] == '"':
                    if j + 1 < n and sql[j + 1] == '"':
                        j += 2
                        continue
                    break
                j += 1
            yield "ident", i, min(j + 1, n)
            i = start = min(j + 1, n)
        elif ch == "-" and nxt == "-":
            if start < i:
                yield "code", start, i
            j = sql.find("\n", i)
            j = n if j < 0 else j
            yield "comment", i, j
            i = start = j
        elif ch == "/" and nxt == "*":
            if start < i:
                yield "code", start, i
            depth, j = 1, i + 2
            while j < n and depth:
                if sql.startswith("/*", j):
                    depth, j = depth + 1, j + 2
                elif sql.startswith("*/", j):
                    depth, j = depth - 1, j + 2
                else:
                    j += 1
            yield "comment", i, j
            i = start = j
        elif ch == "$":
            m = re.match(r"\$([A-Za-z_][A-Za-z_0-9]*)?\$", sql[i:])
            if m and (i == 0 or not (sql[i - 1].isalnum() or sql[i - 1] == "_")):
                if start < i:
                    yield "code", start, i
                tag = m.group(0)
                j = sql.find(tag, i + len(tag))
                j = n if j < 0 else j + len(tag)
                yield "string", i, j
                i = start = j
            else:
                i += 1
        else:
            i += 1
    if start < n:
        yield "code", start, n


def split_statements(sql: str) -> list[str]:
    """The statements of a query string, split on the semicolons that are not inside something."""
    out: list[str] = []
    current: list[str] = []
    for kind, a, b in _scan(sql):
        piece = sql[a:b]
        if kind != "code":
            current.append(piece)
            continue
        parts = piece.split(";")
        for part in parts[:-1]:
            current.append(part)
            out.append("".join(current))
            current = []
        current.append(parts[-1])
    out.append("".join(current))
    return [s.strip() for s in out if _code_only(s).strip()]


def _code_only(sql: str) -> str:
    """``sql`` with comments dropped and strings and quoted names blanked."""
    out = []
    for kind, a, b in _scan(sql):
        if kind == "code":
            out.append(sql[a:b])
        elif kind == "comment":
            out.append(" ")
        else:
            out.append(" ''" if kind == "string" else ' ""')
    return "".join(out)


def _without_comments(sql: str) -> str:
    return "".join(" " if kind == "comment" else sql[a:b] for kind, a, b in _scan(sql)).strip()


#: As PostgreSQL has it: a statement takes no more parameters than a Bind message can carry.
MAX_PARAMETERS = 65535
#: The longest statement that is read, as on the query API (``governed_query``).
MAX_STATEMENT = 200_000
#: Statements in one Query message. Tools send a handful.
MAX_STATEMENTS = 100


def count_parameters(sql: str) -> int:
    """The highest ``$n`` the statement names."""
    found = re.findall(r"\$(\d+)", _code_only(sql))
    highest = max((int(n) for n in found), default=0)
    if highest > MAX_PARAMETERS:
        raise PgError("54023", f"a statement takes at most {MAX_PARAMETERS} parameters")
    return highest


def check_length(sql: str) -> None:
    """Refuse a statement too long to plan: reading it happens before any time limit applies."""
    if len(sql) > MAX_STATEMENT:
        raise PgError("54000", f"statement is too long ({len(sql)} characters; the limit is {MAX_STATEMENT})")


# ---------------------------------------------------------------------------
# Housekeeping
# ---------------------------------------------------------------------------

_WRITES = frozenset({
    "insert", "update", "delete", "merge", "create", "drop", "alter", "truncate", "copy", "grant", "revoke",
    "comment", "vacuum", "analyze", "analyse", "reindex", "cluster", "lock", "call", "do", "refresh", "import",
    "security", "reassign", "prepare", "execute", "notify", "load", "attach", "detach", "install", "export",
    "pragma", "use", "checkpoint",
})
_CURSORS = frozenset({"declare", "fetch", "move"})
_SHOW_ALIASES = {
    "transaction isolation level": "transaction_isolation",
    "time zone": "timezone",
    "session authorization": "session_authorization",
}


def _unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
        quote = value[0]
        return value[1:-1].replace(quote * 2, quote)
    return value


def _local(raw: str, tag: str, action: tuple | None = None) -> Plan:
    return Plan("local", raw=raw, tag=tag, action=action)


def _plan_set(raw: str, body: str) -> Plan:
    rest = re.sub(r"(?is)^set\s+", "", body).strip()
    if not re.match(r"(?is)^session\s+(authorization|characteristics)\b", rest):
        rest = re.sub(r"(?is)^(session|local)\s+", "", rest)
    low = rest.lower()
    if low.startswith(("transaction", "session characteristics", "constraints", "role", "session authorization")):
        return _local(raw, "SET")
    if low.startswith("names"):
        value = _unquote(rest[5:].strip()) or "UTF8"
        return _local(raw, "SET", ("set", "client_encoding", value))
    if low.startswith("time zone"):
        return _local(raw, "SET", ("set", "timezone", _unquote(rest[9:].strip())))
    m = re.match(r"(?is)^([A-Za-z_][\w.]*|\"[^\"]+\")\s*(?:=|\bto\b)\s*(.*)$", rest)
    if not m:
        raise PgError(SYNTAX_ERROR, "syntax error in SET")
    return _local(raw, "SET", ("set", _unquote(m.group(1)).lower(), _unquote(m.group(2))))


def _plan_show(raw: str, body: str, info: SessionInfo) -> Plan:
    name = _unquote(body[4:].strip().rstrip(";").strip()).lower()
    name = _SHOW_ALIASES.get(name, name)
    if name == "all":
        return Plan("local", raw=raw, tag="SHOW",
                    columns=[("name", pgtypes.TEXT), ("setting", pgtypes.TEXT), ("description", pgtypes.TEXT)],
                    rows=[[k, v, ""] for k, v in sorted(info.settings.items())])
    if name not in info.settings:
        raise PgError("42704", f'unrecognized configuration parameter "{name}"')
    return Plan("local", raw=raw, tag="SHOW", columns=[(name, pgtypes.TEXT)], rows=[[info.settings[name]]])


# ---------------------------------------------------------------------------
# Queries
# ---------------------------------------------------------------------------

_OPERATOR_RE = re.compile(r"(?i)\boperator\s*\(\s*pg_catalog\s*\.\s*([^\s)]+)\s*\)")
# A type named with its schema, in a cast: ``::pg_catalog.regtype``, ``AS pg_catalog.text``.
_TYPE_SCHEMA_RE = re.compile(r"(?i)(::\s*|\bas\s+)pg_catalog\s*\.\s*(?=[a-z_])")


_DEFAULT_COLLATE_RE = re.compile(
    r'(?i)\s+collate\s+(?:pg_catalog\s*\.\s*)?(?:"(?:default|C|POSIX)"|(?:default|C|POSIX)\b)')


def _plain(body: str) -> str:
    """``body`` with the spellings only PostgreSQL has taken out of the code, strings left alone."""
    masked = list(body)
    for kind, a, b in _scan(body):
        if kind == "string":
            masked[a:b] = "x" * (b - a)
    shadow = "".join(masked)
    edits: list[tuple[int, int, str]] = []
    for pattern, keep in ((_OPERATOR_RE, 1), (_TYPE_SCHEMA_RE, 1), (_DEFAULT_COLLATE_RE, 0)):
        for m in pattern.finditer(shadow):
            edits.append((m.start(), m.end(), m.group(keep) if keep else ""))
    out = body
    for start, end, text in sorted(edits, reverse=True):
        out = out[:start] + text + out[end:]
    return out


_SESSION_NAMES = frozenset({"user", "current_user", "session_user", "current_role", "current_catalog"})


def _literal(value):
    from sqlglot import exp

    if value is None:
        return exp.Null()
    if isinstance(value, bool):
        return exp.Boolean(this=value)
    if isinstance(value, int):
        return exp.Literal.number(value)
    return exp.Literal.string(str(value))


def _function_name(node) -> str:
    from sqlglot import exp

    if isinstance(node, exp.Anonymous):
        return str(node.this).lower()
    try:
        return node.sql_name().lower()
    except Exception:
        return type(node).__name__.lower()


def _session_value(name: str, node, info: SessionInfo):
    """``(True, value)`` when ``name`` is a function this connection answers itself."""
    from sqlglot import exp

    args = list(node.expressions) if isinstance(node, exp.Anonymous) else [
        a for a in node.args.values() if isinstance(a, exp.Expression)
    ]
    if name in ("current_user", "session_user", "current_role", "user"):
        return True, info.username
    if name in ("current_database", "current_catalog"):
        return True, info.database
    if name in ("current_schema", "currentschema"):
        return True, "public"
    if name in ("version", "current_version"):
        return True, f"PostgreSQL {cat.SERVER_VERSION} (havn, DuckDB)"
    if name == "pg_backend_pid":
        return True, info.pid
    if name in ("inet_server_addr", "inet_client_addr", "pg_my_temp_schema", "inet_server_port", "inet_client_port"):
        return True, None
    if name == "current_query":
        return True, ""
    if name == "current_setting" and args and isinstance(args[0], exp.Literal):
        return True, info.settings.get(str(args[0].this).lower())
    if name == "set_config" and len(args) >= 2 and isinstance(args[1], exp.Literal):
        return True, str(args[1].this)
    return False, None


def _array_literal(text: str):
    """A PostgreSQL array literal (``{a,b}``) as a list of its items; None when it is not one."""
    text = text.strip()
    if not (text.startswith("{") and text.endswith("}")):
        return None
    body = text[1:-1]
    if not body.strip():
        return []
    items, current, quoted, i = [], [], False, 0
    while i < len(body):
        ch = body[i]
        if quoted:
            if ch == "\\" and i + 1 < len(body):
                current.append(body[i + 1])
                i += 2
                continue
            if ch == '"':
                quoted = False
            else:
                current.append(ch)
        elif ch == '"':
            quoted = True
        elif ch == ",":
            items.append("".join(current).strip())
            current = []
        else:
            current.append(ch)
        i += 1
    items.append("".join(current).strip())
    return items


def _lookup(select: str):
    import sqlglot

    return sqlglot.parse_one(select, read="duckdb").subquery()


def _rewrite_cast(node, for_catalog: bool):
    """A cast to one of PostgreSQL's catalog types, as something DuckDB can run."""
    from sqlglot import exp

    target = node.to
    kind = target.this
    name = (kind if isinstance(kind, str) else getattr(kind, "value", str(kind))).upper()
    operand = node.this
    if isinstance(operand, exp.Literal) and operand.is_string and target.is_type(exp.DataType.Type.ARRAY):
        items = _array_literal(str(operand.this))
        if items is not None:
            return exp.Array(expressions=[exp.Literal.string(i) for i in items])
    if name == "OID" or name in ("XID", "CID", "TID"):
        return exp.Cast(this=operand, to=exp.DataType.build("BIGINT"))
    if name in ("REGPROC", "REGPROCEDURE") and for_catalog:
        schema = cat.PG_SCHEMA
        if isinstance(operand, exp.Literal) and operand.is_string:
            found = _lookup(f"SELECT min(p.oid) FROM {schema}.pg_proc p WHERE p.proname = 'x'")
            found.find(exp.Literal).replace(exp.Literal.string(str(operand.this).split(".")[-1].split("(")[0]))
            return found
        found = _lookup(f"SELECT min(p.proname) FROM {schema}.pg_proc p WHERE p.oid = 0")
        found.find(exp.Literal).replace(exp.Paren(this=operand.copy()))
        return found
    if name in ("NAME", "REGPROC", "REGPROCEDURE", "REGOPER", "REGOPERATOR", "INT2VECTOR", "OIDVECTOR",
                "PG_NODE_TREE", "ACLITEM", "REGROLE", "REGCONFIG", "REGDICTIONARY", "REGCOLLATION"):
        return exp.Cast(this=operand, to=exp.DataType.build("TEXT"))
    if not for_catalog:
        return node
    literal = isinstance(operand, exp.Literal) and operand.is_string
    schema = cat.PG_SCHEMA
    if name == "REGCLASS":
        if literal:
            found = _lookup(f"SELECT min(n.oid) FROM {schema}.havn_relation_names n WHERE n.name = 'x'")
            found.find(exp.Literal).replace(operand.copy())
            return found
        found = _lookup(f"SELECT min(c.relname) FROM {schema}.pg_class c WHERE c.oid = 0")
        found.find(exp.Literal).replace(exp.Paren(this=operand.copy()))
        return found
    if name == "REGTYPE":
        if literal:
            found = _lookup(
                f"SELECT min(n.oid) FROM {schema}.havn_type_names n WHERE 'x' IN (n.typname, n.sql_name)")
            found.find(exp.Literal).replace(operand.copy())
            return found
        return exp.Dot(this=exp.to_identifier(schema),
                       expression=exp.Anonymous(this="format_type", expressions=[operand.copy(), exp.Null()]))
    if name == "REGNAMESPACE":
        if literal:
            found = _lookup(f"SELECT min(n.oid) FROM {schema}.pg_namespace n WHERE n.nspname = 'x'")
            found.find(exp.Literal).replace(operand.copy())
            return found
        found = _lookup(f"SELECT min(n.nspname) FROM {schema}.pg_namespace n WHERE n.oid = 0")
        found.find(exp.Literal).replace(exp.Paren(this=operand.copy()))
        return found
    return node


def _put(node, made) -> None:
    """``node.replace(made)``, in a time that does not grow with the list ``node`` is in.

    sqlglot's own goes over every sibling to number it again, so a select
    list of thirty thousand casts took most of a minute to translate.
    """
    parent, key, index = node.parent, node.arg_key, node.index
    siblings = parent.args.get(key) if parent is not None and key else None
    if index is None or not isinstance(siblings, list) or isinstance(made, list) \
            or not 0 <= index < len(siblings) or siblings[index] is not node:
        node.replace(made)
        return
    above = parent
    while above is not None and getattr(above, "_hash", None) is not None:
        above._hash = None
        above = above.parent
    siblings[index] = made
    made.parent, made.arg_key, made.index = parent, key, index
    node.parent = node.arg_key = node.index = None


def _translate(tree, info: SessionInfo, for_catalog: bool):
    """The parsed statement with PostgreSQL's catalog names, functions and types made runnable."""
    from sqlglot import exp

    cte_names = {c.alias_or_name.lower() for c in tree.find_all(exp.CTE)}
    always = ("current_user", "session_user", "current_role", "user", "current_database", "current_catalog",
              "version", "current_version", "current_schema", "pg_backend_pid")

    def answer(node, value, name):
        """The literal that stands in for a function, under the column name PostgreSQL would give it."""
        parent = node.parent
        if isinstance(parent, exp.Dot):
            parent = parent.parent
        if isinstance(parent, exp.Select):
            return exp.alias_(_literal(value), "version" if name == "current_version" else name, quoted=True)
        return _literal(value)

    def in_catalog_schema(node) -> bool:
        parent = node.parent
        return isinstance(parent, exp.Dot) and parent.expression is node \
            and isinstance(parent.this, exp.Identifier) \
            and parent.this.name.lower() in ("pg_catalog", "information_schema")

    def visit(node):
        if isinstance(node, exp.Dot) and isinstance(node.this, exp.Identifier) \
                and node.this.name.lower() in ("pg_catalog", "information_schema") \
                and not isinstance(node.expression, (exp.Identifier, exp.Star)):
            # The function, literal or macro call the schema was written in front of.
            return node.expression.copy()
        if isinstance(node, exp.Func) and not isinstance(node, (exp.Cast, exp.Array)):
            name = _function_name(node)
            answered, value = _session_value(name, node, info)
            if answered and (for_catalog or name in always):
                return answer(node, value, name)
            if name == "current_schemas":
                return exp.Array(expressions=[exp.Literal.string(s) for s in ("pg_catalog", "public")])
            if name == "btrim":
                return exp.Anonymous(this="trim", expressions=[e.copy() for e in node.expressions])
            if for_catalog and name in cat.MACRO_NAMES and isinstance(node, exp.Anonymous) \
                    and not isinstance(node.parent, exp.Table):
                if in_catalog_schema(node):
                    node.parent.set("this", exp.to_identifier(cat.PG_SCHEMA))
                    node.parent.set("havn_done", True)
                    return node
                return exp.Dot(this=exp.to_identifier(cat.PG_SCHEMA), expression=node.copy(), havn_done=True)
            return node
        if isinstance(node, exp.Column) and for_catalog and not node.table and not node.this.quoted \
                and node.name.lower() in _SESSION_NAMES:
            return answer(node, info.database if node.name.lower() == "current_catalog" else info.username,
                          node.name.lower())
        if isinstance(node, exp.Column) and for_catalog and node.args.get("db") is not None \
                and node.args["db"].name.lower() in ("pg_catalog", "information_schema"):
            node.set("db", None)
            node.set("catalog", None)
            return node
        if isinstance(node, exp.Cast):
            return _rewrite_cast(node, for_catalog)
        if isinstance(node, exp.DataType) and node.this == exp.DataType.Type.DECIMAL and not node.expressions:
            # PostgreSQL's numeric without a size holds any number; DuckDB's would be DECIMAL(18, 3).
            return exp.DataType.build("DECIMAL(38, 8)")
        if isinstance(node, exp.Table) and isinstance(node.this, (exp.GenerateSeries, exp.ExplodingGenerateSeries)) \
                and node.args.get("alias") is not None and not node.args["alias"].columns:
            # PostgreSQL calls the column what the table is called. In DuckDB 1.5 that name is the whole row.
            node.args["alias"].set("columns", [node.args["alias"].this.copy()])
        if isinstance(node, exp.Table) and for_catalog:
            db = node.db.lower()
            if isinstance(node.this, exp.Identifier):
                name = node.name.lower()
                if db == "information_schema":
                    node.set("db", exp.to_identifier(cat.INFO_SCHEMA))
                    node.set("this", exp.to_identifier(name))
                    node.set("catalog", None)
                elif db == "pg_catalog" or (not db and name in cat.PG_TABLE_NAMES and name not in cte_names):
                    if not node.alias:
                        node.set("alias", exp.TableAlias(this=exp.to_identifier(name)))
                    node.set("db", exp.to_identifier(cat.PG_SCHEMA))
                    node.set("this", exp.to_identifier(name))
                    node.set("catalog", None)
            elif db in ("pg_catalog", "information_schema", ""):
                in_macros = isinstance(node.this, exp.Anonymous) and _function_name(node.this) in cat.MACRO_NAMES
                node.set("db", exp.to_identifier(cat.PG_SCHEMA) if in_macros else None)
        return node

    # Children before their parents, so that what a node is replaced with is
    # built from parts that are already translated.
    for node in reversed(list(tree.walk())):
        if isinstance(node, exp.Dot) and node.args.get("havn_done"):
            continue
        made = visit(node)
        if made is node:
            continue
        if node is tree:
            tree = made
        else:
            _put(node, made)
    return tree


def _catalog_kind(tree) -> str:
    """``catalog``, ``data`` or ``mixed``: which database the tables of a query are in."""
    from sqlglot import exp

    cte_names = {c.alias_or_name.lower() for c in tree.find_all(exp.CTE)}
    catalog = data = 0
    for table in tree.find_all(exp.Table):
        if not isinstance(table.this, exp.Identifier):
            if isinstance(table.this, exp.Anonymous) and _function_name(table.this) in cat.MACRO_NAMES:
                catalog += 1
            continue
        name, db = table.name.lower(), table.db.lower()
        if db in ("pg_catalog", "information_schema"):
            catalog += 1
        elif not db and name in cte_names:
            continue
        elif not db and name in cat.PG_TABLE_NAMES:
            catalog += 1
        else:
            data += 1
    if catalog and data:
        return "mixed"
    return "data" if data else "catalog"


def _plan_query(raw: str, body: str, info: SessionInfo) -> Plan:
    import sqlglot
    from sqlglot import exp
    from sqlglot.errors import SqlglotError

    params = count_parameters(body)
    try:
        tree = sqlglot.parse_one(_plain(body), read="postgres")
    except (SqlglotError, RecursionError, ValueError):
        # DuckDB's parser descends from PostgreSQL's: what sqlglot cannot read may still run as it is.
        return Plan("data", raw=raw, sql=body, param_count=params)
    if tree is None:
        return Plan("empty", raw=raw)
    if tree.find(exp.Into) is not None or tree.find(
            exp.Insert, exp.Update, exp.Delete, exp.Merge, exp.Create, exp.Drop, exp.Alter, exp.Command):
        raise PgError(READ_ONLY, "havn is read only over this connection")
    if not isinstance(tree, (exp.Query, exp.Values)):
        raise PgError(FEATURE_NOT_SUPPORTED, "only queries can be run over this connection")
    kind = _catalog_kind(tree)
    if kind == "mixed":
        raise PgError(FEATURE_NOT_SUPPORTED,
                      "a query cannot read the system catalog and warehouse tables together")
    try:
        sql = _translate(tree, info, for_catalog=kind == "catalog").sql(dialect="duckdb")
    except (SqlglotError, RecursionError, ValueError) as e:
        if kind == "catalog":
            raise PgError(FEATURE_NOT_SUPPORTED, f"this catalog query is not supported: {e}") from e
        return Plan("data", raw=raw, sql=body, param_count=params)
    if kind == "catalog":
        return Plan("catalog", raw=raw, sql=sql, param_count=params)
    return Plan("data", raw=raw, sql=sql, fallback=body if sql != body else None, param_count=params)


def plan_statement(raw: str, info: SessionInfo) -> Plan:
    """Decide what one statement is. Raises :class:`PgError` for what is refused."""
    body = _without_comments(raw).rstrip(";").strip()
    if not body:
        return Plan("empty", raw=raw)
    words = re.findall(r"[A-Za-z_]+", body[:80].lstrip("( \t\r\n"))
    first = words[0].lower() if words else ""
    second = words[1].lower() if len(words) > 1 else ""
    if first == "set":
        return _plan_set(raw, body)
    if first == "reset":
        return _local(raw, "RESET")
    if first == "show":
        return _plan_show(raw, body, info)
    if first in ("begin", "start"):
        return _local(raw, "BEGIN", ("begin",))
    if first in ("commit", "end"):
        return _local(raw, "COMMIT", ("commit",))
    if first in ("rollback", "abort"):
        if re.match(r"(?is)^(rollback|abort)\s+(work\s+|transaction\s+)?to\b", body):
            return _local(raw, "ROLLBACK", ("rollback_to",))
        return _local(raw, "ROLLBACK", ("rollback",))
    if first == "savepoint":
        return _local(raw, "SAVEPOINT")
    if first == "release":
        return _local(raw, "RELEASE")
    if first == "discard":
        return _local(raw, f"DISCARD {second.upper() or 'ALL'}", ("discard",))
    if first == "deallocate":
        name = _unquote(re.sub(r"(?is)^deallocate\s+(prepare\s+)?", "", body).strip())
        everything = name.lower() == "all"
        return _local(raw, "DEALLOCATE ALL" if everything else "DEALLOCATE",
                      ("deallocate", None if everything else name))
    if first == "close":
        return _local(raw, "CLOSE CURSOR")
    if first in ("listen", "unlisten"):
        return _local(raw, first.upper())
    if first in _CURSORS:
        raise PgError(FEATURE_NOT_SUPPORTED, "cursors are not supported over this connection")
    if first in _WRITES:
        raise PgError(READ_ONLY, "havn is read only over this connection")
    if first in ("explain", "describe", "summarize"):
        return Plan("data", raw=raw, sql=body, param_count=count_parameters(body))
    return _plan_query(raw, body, info)
