"""The AI gate: the one place table contents become language model input.

The simple view lets a language model write models for people who cannot
read SQL. The model needs to know what the tables look like, and a few
example rows help it a great deal, but the rows are the customer's data. So
everything a prompt may carry about a table is built here, by
:func:`table_context`, and nothing else in havn reads a table to put its
contents in a prompt.

Two things protect a value:

- **Visibility.** The user decides, per column, whether the model may see
  its values (``_havn.ai_column_visibility``). A column with no decision is
  hidden: :func:`is_visible` is the default-deny rule and the only place it
  is written down.
- **Governance.** Sample rows and statistics are read through the governed
  read path as the role ``ai``. No masking policy exempts that role, so every
  masking and row policy applies.

Column and table names are always sent; the visibility screen says so.
"""

from __future__ import annotations

import logging
import re
from typing import Any

import duckdb

from havn.engine.governed_query import QueryIdentity

logger = logging.getLogger("havn.ai.gate")

AI_IDENTITY = QueryIdentity(username="ai", role="ai", source="wizard", attributes={})

#: Characters of a string sample that may reach a model.
SAMPLE_STRING_CHARS = 80
#: Values read per column by the value detectors. Read in the server, kept nowhere.
DETECT_VALUES = 1000
#: Share of sampled values a value detector needs before it suggests hiding.
DETECT_SHARE = 0.6

_NUMERIC_TYPES = (
    "TINYINT", "SMALLINT", "INTEGER", "BIGINT", "HUGEINT", "UTINYINT", "USMALLINT",
    "UINTEGER", "UBIGINT", "UHUGEINT", "FLOAT", "DOUBLE", "REAL", "DECIMAL", "NUMERIC",
)
_DATE_TYPES = ("DATE", "TIMESTAMP", "TIME")


def ensure_ai_tables(conn: duckdb.DuckDBPyConnection) -> None:
    """The tables are defined in :mod:`havn.engine.migrations` (migration 3)."""
    from havn.engine.database import ensure_meta_table

    ensure_meta_table(conn)


def _q(name: str) -> str:
    return '"' + str(name).replace('"', '""') + '"'


def _relation(schema: str, table: str) -> str:
    return f"{_q(schema)}.{_q(table)}"


# ---------------------------------------------------------------------------
# Visibility
# ---------------------------------------------------------------------------


def _table_exists(conn: duckdb.DuckDBPyConnection, schema: str, table: str) -> bool:
    from havn.engine.database import meta_table_exists

    return meta_table_exists(conn, table) if schema == "_havn" else bool(
        conn.execute(
            "SELECT 1 FROM information_schema.tables WHERE lower(table_schema) = ? "
            "AND lower(table_name) = ?",
            [schema.lower(), table.lower()],
        ).fetchall()
    )


def get_visibility(conn: duckdb.DuckDBPyConnection, schema: str, table: str) -> dict[str, bool]:
    """``{column: visible}`` for the columns the user decided on.

    A column with no decision is absent, and absent means hidden.
    """
    if not _visibility_table_ready(conn):
        return {}
    rows = conn.execute(
        "SELECT column_name, visible FROM _havn.ai_column_visibility "
        "WHERE schema_name = ? AND table_name = ?",
        [schema.lower(), table.lower()],
    ).fetchall()
    return {str(c): bool(v) for c, v in rows}


def decided_columns(conn: duckdb.DuckDBPyConnection) -> dict[str, set[str]]:
    """``schema.table`` → its columns somebody has decided on, shown or hidden."""
    out: dict[str, set[str]] = {}
    if _visibility_table_ready(conn):
        for schema, table, column in conn.execute(
            "SELECT schema_name, table_name, column_name FROM _havn.ai_column_visibility"
        ).fetchall():
            out.setdefault(f"{schema}.{table}", set()).add(str(column))
    return out


def _visibility_table_ready(conn: duckdb.DuckDBPyConnection) -> bool:
    try:
        return bool(conn.execute(
            "SELECT 1 FROM duckdb_tables() WHERE database_name = current_database() "
            "AND schema_name = '_havn' AND table_name = 'ai_column_visibility'"
        ).fetchall())
    except duckdb.Error:
        return False


def forget_visibility(conn: duckdb.DuckDBPyConnection, tables: list[tuple[str, str]], username: str) -> None:
    """Delete the decisions for ``(schema, table)`` pairs that no longer exist."""
    if not _visibility_table_ready(conn):
        return
    from havn.engine.audit import log_audit

    for schema, table in tables:
        conn.execute("DELETE FROM _havn.ai_column_visibility WHERE schema_name = ? AND table_name = ?",
                     [schema.lower(), table.lower()])
        try:
            log_audit(conn, username, "ai_visibility_change", f"{schema.lower()}.{table.lower()}", "forgotten")
        except Exception:  # noqa: BLE001 - the audit row is best effort, as in set_visibility
            continue


def set_visibility(
    conn: duckdb.DuckDBPyConnection,
    schema: str,
    table: str,
    decisions: dict[str, bool],
    username: str,
    reasons: dict[str, str] | None = None,
) -> None:
    """Store the user's decisions for ``schema.table`` (upsert by column)."""
    ensure_ai_tables(conn)
    schema_l, table_l = schema.lower(), table.lower()
    reasons = reasons or {}
    for column, visible in decisions.items():
        col = str(column).lower()
        # DELETE + INSERT rather than an upsert: DuckLake has no primary keys.
        conn.execute(
            "DELETE FROM _havn.ai_column_visibility "
            "WHERE schema_name = ? AND table_name = ? AND column_name = ?",
            [schema_l, table_l, col],
        )
        conn.execute(
            "INSERT INTO _havn.ai_column_visibility "
            "(schema_name, table_name, column_name, visible, reason, decided_by, decided_at) "
            "VALUES (?, ?, ?, ?, ?, ?, current_timestamp)",
            [schema_l, table_l, col, bool(visible), reasons.get(column), username],
        )
    try:
        from havn.engine.audit import log_audit

        shown = sorted(c for c, v in decisions.items() if v)
        hidden = sorted(c for c, v in decisions.items() if not v)
        log_audit(
            conn,
            user=username,
            action="ai_visibility_change",
            resource=f"{schema_l}.{table_l}",
            detail=f"visible={','.join(shown)}; hidden={','.join(hidden)}"[:2000],
        )
    except Exception as e:
        logger.debug("Audit of a visibility change failed: %s", e)


def is_visible(visibility: dict[str, bool], column: str) -> bool:
    """True only when the user marked ``column`` visible. Missing means hidden."""
    return visibility.get(str(column).lower()) is True


# ---------------------------------------------------------------------------
# Detectors
# ---------------------------------------------------------------------------

_PERSON_TOKENS = {"name", "navn", "fornavn", "etternavn", "contact", "kontakt"}
# Tokens that make a name column a person's name wherever it is.
_PERSON_QUALIFIERS = {"first", "last", "fornavn", "etternavn", "contact", "kontakt", "person"}
# Norwegian writes compounds as one word. These end in ``navn`` or ``name`` and
# name a thing; any other compound (``kundenavn``, ``fullname``) may name a person.
_THING_NAMES = (
    "produkt", "vare", "artikkel", "konto", "prosjekt", "avdeling", "kategori", "gruppe", "land", "sted", "by",
    "kommune", "butikk", "lager", "kampanje", "fil", "tabell", "kolonne", "enhet", "merke", "modell",
    "file", "table", "column", "host", "domain", "path", "product", "item", "brand", "account", "project", "category",
)
# Words for someone's part in a thing. A text column that ends in one holds their
# name (``selger``, ``Kundeansvarlig``), unless its values are numbers.
_ROLE_ENDINGS = (
    "person", "ansvarlig", "ansatt", "medarbeider", "selger", "leder", "behandler", "innkjoper", "kjoper", "bestiller",
    "eier", "medlem", "elev", "pasient", "foresatt", "leietaker", "forer", "sjafor", "montor", "konsulent", "signatur",
    "attestant", "kunde", "leverandor", "employee", "owner", "manager", "seller", "salesperson", "buyer", "member",
    "patient", "tenant", "driver", "consultant", "customer", "supplier", "client", "assignee",
)
# Tables whose rows are never people: a bare ``name`` there names a product,
# an account or an organisation. Customers, suppliers and companies are left
# out on purpose: a customer can be a private person, and a sole
# proprietorship (enkeltpersonforetak) is usually named after its owner.
_BUSINESS_TABLE_WORDS = ("product", "account", "konto", "organization", "organisation")
# Tables of people. These win over a business word in the same table name:
# ``account_users`` and ``organization_members`` list persons.
_PERSON_TABLE_WORDS = (
    "employee", "ansatt", "staff", "contact", "kontakt", "person", "people",
    "user", "bruker", "member", "medlem",
)
_FREE_TEXT_TOKENS = {
    "description", "beskrivelse", "comment", "comments", "kommentar", "note", "notes", "notat", "memo",
    "message", "melding", "remark", "remarks", "merknad",
}
_CONTACT_PARTS = (
    "email", "epost", "e_post", "phone", "telefon", "mobil", "address", "adresse",
    "tlf", "birth", "fodsel", "fodt", "ssn", "fnr", "personnummer", "iban", "kontonummer", "account_number",
)
_LEDGER_PARTS = ("kontonummer", "account_number")
_LEDGER_TABLE_WORDS = ("ledger", "posting", "hovedbok", "konto", "account", "voucher", "bilag")

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")
_PHONE_RE = re.compile(r"^(?:\+47|0047)?\d{8}$")
_ELEVEN_RE = re.compile(r"^\d{11}$")


def _tokens(name: str) -> list[str]:
    """The words of a column name: ``contactPerson``, ``Contact person`` and ``contact_person`` are the same two."""
    parted = re.sub(r"(?<=[a-z0-9æøå])(?=[A-ZÆØÅ])", "_", str(name))
    return [t for t in re.split(r"[^0-9a-zæøå]+", parted.lower()) if t]


def _person_compound(token: str) -> bool:
    for ending in ("navn", "name"):
        if token.endswith(ending) and token not in _PERSON_TOKENS:
            return token[:-len(ending)] not in _THING_NAMES
    return False


def _name_person(column: str, table: str) -> bool:
    """A column that names a person.

    Any column with a name token (``name``, ``navn``, ``fornavn``, ...) counts,
    with one exemption: its last token is ``name`` or ``navn``, no token is a
    person qualifier, and the table name contains a business word and no
    person-table word. That keeps ``product.name`` and ``ledger_account.name``
    visible and hides ``customer.name`` and ``account_users.name``.
    """
    tokens = _tokens(column)
    if any(_person_compound(t) for t in tokens):
        return True
    if not any(t in _PERSON_TOKENS for t in tokens):
        return False
    plain_name = tokens[-1] in ("name", "navn")
    qualified = any(t in _PERSON_QUALIFIERS for t in tokens)
    table_l = table.lower()
    business_table = (any(w in table_l for w in _BUSINESS_TABLE_WORDS)
                      and not any(w in table_l for w in _PERSON_TABLE_WORDS))
    if plain_name and not qualified and business_table:
        return False
    return True


def _name_contact(column: str, table: str) -> bool:
    col = "_".join(_tokens(column)).replace("ø", "o")
    table_l = table.lower()
    for part in _CONTACT_PARTS:
        if part not in col:
            continue
        if part in _LEDGER_PARTS and any(w in table_l for w in _LEDGER_TABLE_WORDS):
            continue
        return True
    return False


def _name_role(column: str) -> bool:
    tokens = _tokens(column)
    return bool(tokens) and tokens[-1].replace("ø", "o").replace("å", "a").endswith(_ROLE_ENDINGS)


def _name_free_text(column: str) -> bool:
    """A column people write in. ``Faktura 10023 Kari Nordmann`` is too short for the value check."""
    tokens = _tokens(column)
    return bool(tokens) and tokens[-1] in _FREE_TEXT_TOKENS and "credit" not in tokens


def _mod11(digits: str, weights: tuple[int, ...]) -> int | None:
    total = sum(int(d) * w for d, w in zip(digits, weights))
    k = 11 - total % 11
    if k == 11:
        return 0
    if k == 10:
        return None
    return k


def valid_birth_number(value: str) -> bool:
    """The two control digits of a Norwegian national identity number."""
    if not _ELEVEN_RE.match(value):
        return False
    k1 = _mod11(value[:9], (3, 7, 6, 1, 8, 9, 4, 5, 2))
    if k1 is None or k1 != int(value[9]):
        return False
    k2 = _mod11(value[:10], (5, 4, 3, 2, 7, 6, 5, 4, 3, 2))
    return k2 is not None and k2 == int(value[10])


def valid_bank_account(value: str) -> bool:
    """The control digit of a Norwegian bank account number."""
    if not _ELEVEN_RE.match(value):
        return False
    k = _mod11(value[:10], (5, 4, 3, 2, 7, 6, 5, 4, 3, 2))
    return k is not None and k == int(value[10])


def _share(values: list[str], test) -> float:
    if not values:
        return 0.0
    return sum(1 for v in values if test(v)) / len(values)


def _value_reason(values: list[str], col_type: str) -> str | None:
    if not values:
        return None
    if _share(values, lambda v: bool(_EMAIL_RE.match(v.strip()))) >= DETECT_SHARE:
        return "value_email"
    if _share(values, lambda v: bool(_PHONE_RE.match(v.replace(" ", "")))) >= DETECT_SHARE:
        return "value_phone"
    compact = lambda v: v.replace(" ", "").replace(".", "")  # noqa: E731
    if _share(values, lambda v: valid_birth_number(compact(v)) or valid_bank_account(compact(v))) >= DETECT_SHARE:
        return "value_national_id"
    if col_type.upper().startswith("VARCHAR"):
        avg = sum(len(v) for v in values) / len(values)
        if avg > 40 and _share(values, lambda v: v.count(" ") >= 2) >= 0.5:
            return "free_text"
    return None


def _columns(conn: duckdb.DuckDBPyConnection, schema: str, table: str) -> list[tuple[str, str]]:
    rows = conn.execute(
        "SELECT column_name, data_type FROM information_schema.columns "
        "WHERE lower(table_schema) = ? AND lower(table_name) = ? ORDER BY ordinal_position",
        [schema.lower(), table.lower()],
    ).fetchall()
    return [(str(c), str(t)) for c, t in rows]


_NESTED_RE = re.compile(r"^(STRUCT|MAP|UNION|JSON|VARIANT)\b|\]$", re.IGNORECASE)
_KEYED_RE = re.compile(r"\b(MAP|JSON|VARIANT)\b", re.IGNORECASE)
_WHOLE_NUMBER_RE = re.compile(r"^U?(BIG|HUGE)INT$", re.IGNORECASE)


def _is_nested(col_type: str) -> bool:
    """A column whose value holds more columns, or a list of them."""
    return bool(_NESTED_RE.search(col_type.strip()))


def _type_fields(col_type: str) -> list[str]:
    """Every field name inside a nested type: ``STRUCT(a INTEGER, b STRUCT("c d" VARCHAR)[])`` has a, b and c d."""
    out: list[str] = []

    def walk(t) -> None:
        try:
            children = t.children
        except duckdb.Error:  # a type without parts
            return
        for name, child in children:
            if not hasattr(child, "children"):
                continue
            if t.id in ("struct", "union") and name:
                out.append(str(name))
            walk(child)

    try:
        walk(duckdb.type(col_type))
    except (duckdb.Error, RuntimeError):
        # A type only this connection knows. Its quoted and bare words include every field name.
        out += [a or b for a, b in re.findall(r'"((?:[^"]|"")+)"|([A-Za-z_]\w*)', col_type)]
    return out


def _json_keys(value: Any, found: set[str], depth: int = 0) -> None:
    if depth > 8 or len(found) > 500:
        return
    if isinstance(value, dict):
        for k, v in value.items():
            found.add(str(k))
            _json_keys(v, found, depth + 1)
    elif isinstance(value, list):
        for v in value[:20]:
            _json_keys(v, found, depth + 1)


def _parsed(values: list[str]) -> list[Any]:
    """The values that are JSON objects or lists."""
    import json

    out = []
    for v in values:
        if v.lstrip()[:1] in ("{", "["):
            try:
                out.append(json.loads(v))
            except (ValueError, RecursionError):
                continue
    return out


def _nested_reason(fields) -> str:
    """Why a nested column is suggested hidden: a field in it that names a person or a contact, else that it is nested."""
    # The table does not say what a field inside a value is about, so no business table exempts it.
    for f in fields:
        if _name_person(f, ""):
            return "nested_person"
        if _name_contact(f, ""):
            return "nested_contact"
    return "nested"


def _column_reason(column: str, col_type: str, table: str, values_of) -> str | None:
    """Why to suggest hiding ``column``, or None. ``values_of()`` reads up to :data:`DETECT_VALUES` of its values as text."""
    if _name_person(column, table):
        return "name_person"
    if _name_contact(column, table):
        return "name_contact"
    if _is_nested(col_type):
        fields = _type_fields(col_type)
        if _KEYED_RE.search(col_type):
            found: set[str] = set()
            for v in _parsed(values_of()):
                _json_keys(v, found)
            fields += sorted(found)
        return _nested_reason(fields)
    kind = col_type.upper()
    if kind.startswith("VARCHAR"):
        if _name_free_text(column):
            return "free_text"
        values = values_of()
        if _name_role(column) and any(any(ch.isalpha() for ch in v) for v in values):
            return "name_person"
        parsed = _parsed(values)
        if values and len(parsed) / len(values) >= DETECT_SHARE:
            found = set()
            for v in parsed:
                _json_keys(v, found)
            return _nested_reason(sorted(found))
        return _value_reason(values, col_type)
    if kind.startswith("ENUM"):
        return _value_reason(values_of(), "VARCHAR")
    if _WHOLE_NUMBER_RE.match(kind):
        # Eleven digits with the right control digit. Eight digits prove nothing here: ids and amounts have them too.
        if _share(values_of(), lambda v: valid_birth_number(v.zfill(11)) or valid_bank_account(v.zfill(11))
                  if len(v) in (10, 11) else False) >= DETECT_SHARE:
            return "value_national_id"
    return None


def detect_columns(conn: duckdb.DuckDBPyConnection, schema: str, table: str) -> list[dict]:
    """A show or hide suggestion for each column, with the reason for a hide.

    Plain code, no model. Value checks read up to :data:`DETECT_VALUES`
    non-null values of a column in the server and keep none of them.
    """
    out = []
    rel = _relation(schema, table)
    for column, col_type in _columns(conn, schema, table):

        def values_of(column=column, col_type=col_type) -> list[str]:
            # A MAP prints as {k=v}; as JSON its keys can be told from its values.
            text = f"CAST(to_json({_q(column)}) AS VARCHAR)" if _is_nested(col_type) else f"CAST({_q(column)} AS VARCHAR)"
            return [
                str(r[0]) for r in conn.execute(
                    f"SELECT {text} FROM {rel} WHERE {_q(column)} IS NOT NULL LIMIT {DETECT_VALUES}"
                ).fetchall()
            ]

        reason = _column_reason(column, col_type, table, values_of)
        out.append({
            "column": column,
            "type": col_type,
            "suggested": "hide" if reason else "show",
            "reason": reason,
        })
    return out


# ---------------------------------------------------------------------------
# Model input
# ---------------------------------------------------------------------------


def _is_numeric(col_type: str) -> bool:
    return col_type.upper().split("(")[0].strip() in _NUMERIC_TYPES


def _is_date(col_type: str) -> bool:
    return col_type.upper().split(" ")[0] in _DATE_TYPES


def _plain(value: Any) -> Any:
    import decimal

    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, decimal.Decimal):
        return float(value)
    text = str(value)
    return text[:SAMPLE_STRING_CHARS]


def _number(value: Any) -> Any:
    """A figure as a number: the read path returns DECIMAL as text. A masked one stays text."""
    try:
        return _plain(value) if value is None or not isinstance(value, str) else float(value)
    except ValueError:
        return _plain(value)


def _type_name(col_type: str) -> str:
    """The type without the values an ENUM lists: they are rows of the column."""
    return re.sub(r"ENUM\(.*\)", "ENUM", col_type, flags=re.IGNORECASE | re.DOTALL)


#: Columns per statistics query: each needs a distinct count, and those hold their values in memory.
_STATS_BATCH = 8


def _statistics(conn, rel: str, cols: list[tuple[str, str]], visible: set[str], project_dir) -> tuple[int | None, dict]:
    """``(row count, {column: (non-null, distinct, min, max)})`` as :data:`AI_IDENTITY` may see them.

    Empty when governance refuses the reading: a model may then know the
    columns' names and types only.
    """
    from havn.engine.governed_query import GovernedQueryError, run_governed_query

    row_count: int | None = None
    stats: dict[str, tuple] = {}
    for start in range(0, max(len(cols), 1), _STATS_BATCH):
        batch = cols[start:start + _STATS_BATCH]
        parts, take = ["count(*)"], []
        for name, col_type in batch:
            ranged = name in visible and (_is_numeric(col_type) or _is_date(col_type))
            parts += [f"count({_q(name)})", f"count(DISTINCT {_q(name)})"]
            parts += [f"min({_q(name)})", f"max({_q(name)})"] if ranged else ["NULL", "NULL"]
            take.append(name)
        select = ", ".join(f"{p} AS s{i}" for i, p in enumerate(parts))
        try:
            result = run_governed_query(conn, f"SELECT {select} FROM {rel}", AI_IDENTITY, row_cap=1,
                                        project_dir=project_dir, task_label="ai:statistics")
        except GovernedQueryError as e:
            logger.info("No statistics on %s for the model: %s", rel, e)
            continue
        row = result["rows"][0]
        row_count = int(row[0])
        for i, name in enumerate(take):
            stats[name] = tuple(row[1 + 4 * i:5 + 4 * i])
    return row_count, stats


def table_context(
    conn: duckdb.DuckDBPyConnection,
    schema: str,
    table: str,
    sample_rows: int,
    *,
    project_dir=None,
) -> dict:
    """What a model may know about ``schema.table``.

    Visible columns get statistics (and min and max when numeric or a date)
    and appear in the sample rows. Hidden columns get name, type, null
    fraction and distinct count, nothing else. Sample rows name the visible
    columns one by one and are read as :data:`AI_IDENTITY`; with no visible
    column no sample query runs.
    """
    from havn.engine.governed_query import GovernedQueryError, run_governed_query

    rel = _relation(schema, table)
    visibility = get_visibility(conn, schema, table)
    cols = _columns(conn, schema, table)
    visible_cols = [name for name, _ in cols if is_visible(visibility, name)]
    row_count, stats = _statistics(conn, rel, cols, set(visible_cols), project_dir)
    columns: list[dict] = []
    for name, col_type in cols:
        entry: dict[str, Any] = {"name": name, "type": _type_name(col_type), "visible": name in visible_cols}
        if name in stats:
            filled, distinct, lo, hi = stats[name]
            entry["null_fraction"] = round(1 - float(filled) / row_count, 4) if row_count else 0.0
            entry["distinct"] = int(distinct)
            if entry["visible"] and (_is_numeric(col_type) or _is_date(col_type)):
                as_shown = _number if _is_numeric(col_type) else _plain
                entry["min"], entry["max"] = as_shown(lo), as_shown(hi)
        columns.append(entry)

    samples: list[dict] = []
    if visible_cols and sample_rows > 0:
        sql = f"SELECT {', '.join(_q(c) for c in visible_cols)} FROM {rel} LIMIT {int(sample_rows)}"
        try:
            result = run_governed_query(
                conn, sql, AI_IDENTITY, row_cap=int(sample_rows), project_dir=project_dir,
                task_label="ai:samples",
            )
            samples = [{c: _plain(v) for c, v in zip(result["columns"], row)} for row in result["rows"]]
        except GovernedQueryError as e:
            logger.info("No sample rows of %s for the model: %s", rel, e)
    return {
        "table": f"{schema}.{table}".lower(),
        "row_count": row_count,
        "columns": columns,
        "sample_rows": samples,
    }


# ---------------------------------------------------------------------------
# Error text
# ---------------------------------------------------------------------------

_QUOTED_RE = re.compile(r"'((?:[^']|'')*)'|\"((?:[^\"]|\"\")*)\"")
_DIGITS_RE = re.compile(r"\d{6,}")
_ENUM_TYPE_RE = re.compile(r"ENUM\((?:[^()']|'(?:[^']|'')*')*\)", re.IGNORECASE)
#: ``Conversion Error:``, ``ConversionException:``: what stands before a DuckDB message.
_ERROR_CLASS_RE = re.compile(r"\b(\w+?) ?(Error|Exception)\s*:")
#: Errors raised before any row is read. Their message is about the SQL.
_COMPILE_ERRORS = frozenset({"binder", "catalog", "parser", "syntax", "permission", "dependency"})
#: Names of the others, as far as they tell a model what to correct.
_RUN_ERRORS = ("Conversion", "Invalid Input", "InvalidInput", "Out of Range", "OutOfRange", "Constraint",
               "Out of Memory", "OutOfMemory", "Not implemented", "NotImplemented", "Interrupt")


def _run_error(text: str) -> tuple[int, str] | None:
    """Where the first error raised while rows were read stands in ``text``, and what to call it."""
    import builtins

    for m in _ERROR_CLASS_RE.finditer(text):
        word = m.group(1)
        if word.lower() in _COMPILE_ERRORS or hasattr(builtins, word + m.group(2)):
            continue
        before = text[:m.end(1)]
        name = next((n for n in _RUN_ERRORS if before.endswith(n)), None)
        start = m.end(1) - len(name) if name else m.start()
        return start, f"{name} Error" if name else "Error"
    return None


def error_class(text: str) -> str | None:
    """``Conversion Error`` for a message that holds one, and nothing else of it."""
    raised = _run_error(str(text or ""))
    return raised[1] if raised else None


def scrub_text(text: str, identifiers) -> str:
    """Remove values from ``text`` before it can enter a prompt.

    An error raised while rows are read holds row values, quoted or not
    (``Could not convert string 'Kari O'Brien' to INT32``, ``decimal value
    665``). Of such an error only its class is kept: which known names or types
    it mentions can itself be made to depend on a value. In any other text, quoted spans that are not a
    known schema, table, column or model name become ``<value>`` and runs of
    six or more digits become ``<number>``. The result is cut to 2000
    characters.
    """
    text = str(text or "")
    known = set()
    for ident in identifiers or ():
        s = str(ident).lower()
        known.add(s)
        known.update(s.split("."))

    def quoted(m: re.Match) -> str:
        inner = m.group(1) if m.group(1) is not None else m.group(2)
        quote = "'" if m.group(1) is not None else '"'
        if inner.lower() in known:
            return m.group(0)
        return f"{quote}<value>{quote}"

    raised = _run_error(text)
    if raised:
        start, kind = raised
        text = text[:start] + kind
    elif _ERROR_CLASS_RE.search(text) and text.count("'") % 2:
        # An apostrophe in a value: which quotes belong together cannot be told.
        text = text[:text.index("'")] + "'<value>'" + text[text.rindex("'") + 1:]
    out = _QUOTED_RE.sub(quoted, _ENUM_TYPE_RE.sub("ENUM", text))
    out = _DIGITS_RE.sub("<number>", out)
    return out[:2000]
