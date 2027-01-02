"""The AI gate: the one place warehouse contents become language model input.

The simple view lets a language model write models for people who cannot
read SQL, and explain the numbers that come out of them. It needs to know what
the tables look like, and what the result was, but both are the customer's
data. So everything a prompt may carry about a table is built here by
:func:`table_context`, everything it may carry of a query's result by
:func:`result_rows`, and nothing else in havn reads the warehouse to put its
contents in a prompt.

A model sees the values of a column when all of these hold. :class:`_Sees` is
the only place this is written down.

- No masking policy an engineer made and no ``@pii`` covers it, directly or
  through what it is made of. This wins over a choice.
- Nobody has turned it off (``_havn.ai_column_visibility``).
- Somebody has turned it on, or it is made of columns that are all visible. A
  model's column follows its source columns (column lineage), so nobody is
  asked twice, and what is made of nothing, such as a count of rows, is
  visible. A column nobody has decided on, and one that cannot be followed, is
  hidden. ``@declassify`` stops what is behind a column from hiding it, as for
  masking.

A column that is turned off also gets an ordinary masking policy
(:func:`set_visibility`, the one place that is made and removed), so that it is
masked in the engineer view and for its agent. The policy says that it came
from here (``origin``), and whether people may still see the column on the simple
view's own pages (``people`` in its settings): a customer's name is hidden from
the model and shown to people, a birth number is hidden from everybody there
(:func:`hidden_from_everybody`). The choice stands as long as something masks
the column. When an engineer removes the policy the
column is undecided again.

Sample rows and statistics are read through the governed read path as the role
``ai``, and a result as the person it is for, so row policies apply. A hidden
column of a result that still is the value itself (a customer's name) is sent
as a stand-in, ``[customer_name 1]``, which the server puts the value back for.
See :func:`result_rows`.

Column and table names are always sent; the visibility screen says so.
"""

from __future__ import annotations

import builtins
import decimal
import hashlib
import hmac
import json
import logging
import re
import sys
from dataclasses import dataclass, field, replace
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from typing import Any, Iterable

import duckdb
import sqlglot

from havn.engine import people
from havn.engine.audit import log_audit
from havn.engine.connector import get_connector, list_connectors
from havn.engine.database import ensure_meta_table
from havn.engine.governance import origins
from havn.engine.governance.catalog import get_snapshot, pinned, project_models
from havn.engine.governance.relations import called_functions
from havn.engine.governance.trace import column_names, fully_read, spell_out
from havn.engine.governance.viewer import Viewer, viewer_from_user
from havn.engine.governed_query import QueryIdentity, default_project_dir
from havn.engine.masking import SIMPLE_VIEW, create_policy, delete_policy, get_policy, load_policies, update_policy
from havn.engine.read_path import run_read_query
from havn.engine.sql_analysis import fetch_column_catalog
from havn.engine.utils import quote_identifier

logger = logging.getLogger("havn.ai.gate")

#: Reads with the masks made in the simple view off, so that a hidden column can be counted: this module decides what of it is sent.
AI_IDENTITY = QueryIdentity(username="ai", role="ai", source="wizard", attributes={}, simple_view=True)

#: Characters of a string sample that may reach a model.
SAMPLE_STRING_CHARS = 80
#: Values read per column by the value detectors. Read in the server, kept nowhere.
DETECT_VALUES = 1000
#: Share of sampled values a value detector needs before it suggests hiding.
DETECT_SHARE = 0.6
#: A table with no more rows and cells than this may be sent whole in place of a few sample rows: a chart of
#: accounts, a list of products. Which account is meant cannot be told from five of them.
WHOLE_TABLE_ROWS = 500
WHOLE_TABLE_CELLS = 1000
#: A column with no more distinct values than this has them all listed, one with more has the most used ones.
LISTED_VALUES = 100
MOST_USED_VALUES = 15
#: Values listed for all the columns of one table together.
TABLE_VALUES = 200

_NUMERIC_TYPES = (
    "TINYINT", "SMALLINT", "INTEGER", "BIGINT", "HUGEINT", "UTINYINT", "USMALLINT",
    "UINTEGER", "UBIGINT", "UHUGEINT", "FLOAT", "DOUBLE", "REAL", "DECIMAL", "NUMERIC",
)
_DATE_TYPES = ("DATE", "TIMESTAMP", "TIME")


def _relation(schema: str, table: str) -> str:
    return f"{quote_identifier(schema)}.{quote_identifier(table)}"


# ---------------------------------------------------------------------------
# Visibility
# ---------------------------------------------------------------------------


def get_visibility(conn: duckdb.DuckDBPyConnection, schema: str, table: str, project_dir=None) -> dict[str, bool]:
    """``{column: visible}`` for the columns with a decision that stands.

    Whether a model sees a column also depends on masking and on what the
    column is made of: ask :func:`hidden_columns`.
    """
    return _decisions(conn, project_dir).get(f"{schema}.{table}".lower(), {})


def _decisions(conn: duckdb.DuckDBPyConnection, project_dir) -> dict[str, dict[str, bool]]:
    """Every decision that stands, by ``schema.table``.

    A column that was turned off and that nothing masks any more is left out:
    an engineer has removed the policy, and the question is open again.
    """
    if not _visibility_table_ready(conn):
        return {}
    rows = conn.execute("SELECT schema_name, table_name, column_name, visible FROM _havn.ai_column_visibility").fetchall()
    masked = _masked(conn, project_dir) if any(not v for *_, v in rows) else set()
    out: dict[str, dict[str, bool]] = {}
    for schema, table, column, visible in rows:
        relation = f"{schema}.{table}"
        if visible or (relation, column) in masked:
            out.setdefault(relation, {})[str(column)] = bool(visible)
    return out


def _masked(conn: duckdb.DuckDBPyConnection, project_dir) -> set[tuple[str, str]]:
    """``(schema.table, column)`` for every column a policy masks in all its rows, its own or an inherited one."""
    return {(f"{p['schema_name']}.{p['table_name']}".lower(), p["column_name"].lower())
            for p in get_snapshot(conn, _project_dir(project_dir)).masks if not p.get("condition_column")}


def _project_dir(given):
    return given or default_project_dir()


def _visibility_table_ready(conn: duckdb.DuckDBPyConnection) -> bool:
    try:
        return bool(conn.execute(
            "SELECT 1 FROM duckdb_tables() WHERE database_name = current_database() "
            "AND schema_name = '_havn' AND table_name = 'ai_column_visibility'"
        ).fetchall())
    except duckdb.Error:
        return False


def forget_visibility(conn: duckdb.DuckDBPyConnection, tables: list[tuple[str, str]], username: str) -> None:
    """Delete the decisions for ``(schema, table)`` pairs that no longer exist, and the masks made from them."""
    if not _visibility_table_ready(conn):
        return

    for schema, table in tables:
        for policy_id in _own_masks(conn, schema.lower(), table.lower()).values():
            delete_policy(conn, policy_id)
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
    *,
    people: Iterable[str] | None = None,
    project_dir=None,
) -> None:
    """Store the user's decisions for ``schema.table`` (upsert by column), with the masks that go with them.

    ``people`` are the hidden columns that people may still see on the simple
    view's pages. Left out, a column keeps what was chosen for it before, and
    a new one gets what :func:`people_may_see` suggests.
    """
    ensure_meta_table(conn)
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
    _set_masks(conn, schema_l, table_l, {str(c).lower(): bool(v) for c, v in decisions.items()}, project_dir,
               None if people is None else {str(c).lower() for c in people})
    try:
        shown = sorted(c for c, v in decisions.items() if v)
        hidden = sorted(c for c, v in decisions.items() if not v)
        log_audit(
            conn,
            user=username,
            action="ai_visibility_change",
            resource=f"{schema_l}.{table_l}",
            detail=((f"people see={','.join(sorted(people))}; " if people else "")
                    + f"visible={','.join(shown)}; hidden={','.join(hidden)}")[:2000],
        )
    except Exception as e:
        logger.debug("Audit of a visibility change failed: %s", e)


def _own_masks(conn: duckdb.DuckDBPyConnection, schema: str, table: str) -> dict[str, str]:
    """``{column: policy id}`` for the masks that turning a column off in this table made."""
    return {p["column_name"].lower(): p["id"] for p in load_policies(conn)
            if p["origin"] == SIMPLE_VIEW and (p["schema_name"].lower(), p["table_name"].lower()) == (schema, table)}


def _set_masks(conn: duckdb.DuckDBPyConnection, schema: str, table: str, decisions: dict[str, bool], project_dir,
               people: set[str] | None = None) -> None:
    """A policy for every column turned off that nothing masks yet, and none from here for one turned on.

    A policy somebody has changed on the Masking page is left as it is, apart from who may see the column here.
    """
    own = _own_masks(conn, schema, table)
    for column, visible in decisions.items():
        if visible and column in own:
            delete_policy(conn, own[column])
    if all(decisions.values()):
        return
    masked = _masked(conn, project_dir)
    types = {c.lower(): t for c, t in _columns(conn, schema, table)}
    if people is None:
        hidden = {c for c, v in decisions.items() if not v}
        people = people_may_see(table, list(types), {c: r for c, r in _reasons(conn, schema, table).items() if c in hidden}) - own.keys()
    else:
        for column in own.keys() & {c for c, v in decisions.items() if not v}:
            settings = dict((get_policy(conn, own[column]) or {}).get("method_config") or {})
            if settings.get(PEOPLE) != (column in people):
                update_policy(conn, own[column], method_config={**settings, PEOPLE: column in people})
    for column, visible in decisions.items():
        if not visible and column in types and (f"{schema}.{table}", column) not in masked:
            # Text in place of a number or a date would break the queries that calculate with it.
            create_policy(conn, schema_name=schema, table_name=table, column_name=column,
                          method="redact" if types[column].upper() == "VARCHAR" else "null",
                          method_config={PEOPLE: column in people}, exempted_roles=_exempted_roles(), origin=SIMPLE_VIEW)


#: In the settings of a mask made here: whether people still see the column on the simple view's pages.
PEOPLE = "people"
#: Hidden from the model because a business does not send it away, and what people there need to see in their own lists.
_FOR_PEOPLE = frozenset({"name_person", "name_contact", "value_email", "value_phone", "free_text", "nested", "nested_person", "nested_contact"})
#: A column whose name has one of these says who somebody is, and not how to reach a customer.
_IDENTITY_PARTS = ("birth", "fodsel", "fodt", "ssn", "fnr", "personnummer")
_ACCOUNT_PARTS = ("iban", "konto", "account", "bank")


def _about_someone(table: str, columns: list[str], reasons: dict[str, str | None]) -> bool:
    """Whether a table is about persons, so that its names say whose pay, illness or birth number it is."""
    names = ["_".join(_folded(c)) for c in columns]
    if _has_employee(table, columns) or {"name_pay", "name_health", "value_health"} & set(reasons.values()):
        return True
    # ``fnr`` is a birth number, and in the address of a customer in Tripletex the number of a plot.
    plot = _connectors_say().get(table.lower()) is False
    if (not plot and any(part in n for n in names for part in _IDENTITY_PARTS)) or any(_is_health(t) for n in (table, *columns) for t in _folded(n)):
        return True
    return any(reason == "value_national_id" and not any(part in "_".join(_folded(c)) for part in _ACCOUNT_PARTS)
               for c, reason in reasons.items())


def people_may_see(table: str, columns: list[str], reasons: dict[str, str | None]) -> set[str]:
    """Which of the hidden columns in ``reasons`` people see on the simple view's pages unless somebody says otherwise.

    The names, contact details and texts of customers and vouchers: a list of who has not paid is of no use without
    them. Nothing in a table about persons, and nothing that was hidden for another reason.
    """
    if _about_someone(table, columns, reasons):
        return set()
    return {c for c, reason in reasons.items()
            if reason in _FOR_PEOPLE and not any(part in "_".join(_folded(c)) for part in _ACCOUNT_PARTS)}


def _reasons(conn: duckdb.DuckDBPyConnection, schema: str, table: str) -> dict[str, str | None]:
    """Why each hidden column of a table was suggested hidden, or None when a person chose it."""
    if not _visibility_table_ready(conn):
        return {}
    return {str(c): r for c, r in conn.execute(
        "SELECT column_name, reason FROM _havn.ai_column_visibility "
        "WHERE schema_name = ? AND table_name = ? AND NOT visible", [schema.lower(), table.lower()]).fetchall()}


def is_about_people(conn: duckdb.DuckDBPyConnection, schema: str, table: str) -> bool:
    """Whether ``schema.table`` is about persons: employees, pay, absence, health or birth numbers."""
    return _about_someone(table, [c for c, _ in _columns(conn, schema, table)], _reasons(conn, schema, table))


def names_somebody(column: str) -> bool:
    """Whether a column says which person a row is about, as far as its name tells."""
    whole = "_".join(_folded(column))
    return any(n in whole.replace("_", "") for n in _BIRTH_NUMBER_NAMES) or _name_person(column, "") or (_has_employee("", [column]) and tells_who(column))


def person_column(conn: duckdb.DuckDBPyConnection, schema: str, table: str) -> str | None:
    """The column of a table about persons that tells one of them from another, by why it was hidden. None when nothing says."""
    why = _reasons(conn, schema, table)
    named = {c.lower() for c, _ in _columns(conn, schema, table)}
    for reason in ("value_national_id", "name_person"):
        if found := sorted(c for c, r in why.items() if r == reason and c in named and not any(p in "_".join(_folded(c)) for p in _ACCOUNT_PARTS)):
            return found[0]
    # Why somebody hid a column themselves is not kept.
    return next((c for c in [*sorted(why), *sorted(named - set(why))] if c in named and names_somebody(c)), None)


def seen_by_people(conn: duckdb.DuckDBPyConnection, policies: list[dict]) -> set[str]:
    """The ids of those of ``policies``, made here, whose column people see on the simple view's pages."""
    out, unsaid = set(), {}
    for p in policies:
        chosen = (p.get("method_config") or {}).get(PEOPLE)
        if chosen is None:
            unsaid.setdefault((p["schema_name"].lower(), p["table_name"].lower()), []).append(p)
        elif chosen is True:
            out.add(p["id"])
    for (schema, table), found in unsaid.items():
        suggested = people_may_see(table, [c for c, _ in _columns(conn, schema, table)], _reasons(conn, schema, table))
        out |= {p["id"] for p in found if p["column_name"].lower() in suggested}
    return out


def hidden_from_everybody(conn: duckdb.DuckDBPyConnection, policies: list[dict]) -> list[dict]:
    """Those of ``policies``, made here, that also hide the column from people on the simple view's pages."""
    shown = seen_by_people(conn, policies)
    return [p for p in policies if p["id"] not in shown]


def people_columns(conn: duckdb.DuckDBPyConnection, schema: str, table: str) -> set[str]:
    """The columns of a table that are hidden from the model only."""
    own = [p for p in load_policies(conn)
           if p["origin"] == SIMPLE_VIEW and (p["schema_name"].lower(), p["table_name"].lower()) == (schema.lower(), table.lower())]
    shown = seen_by_people(conn, own)
    return {p["column_name"].lower() for p in own if p["id"] in shown}


def _exempted_roles() -> list[str]:
    """As the Masking page has it: administrators, or nobody on a server without accounts, where everyone is one."""
    return [] if "havn.server.app" in sys.modules and not people.signs_in() else ["admin"]


def hidden_columns(conn: duckdb.DuckDBPyConnection, schema: str, table: str, project_dir=None) -> dict[str, str]:
    """``{column: why}`` for the columns of a table a model does not see the values of.

    ``masked`` by an engineer's policy or ``@pii``, ``chosen`` by somebody in
    the simple view, ``behind``: made of a column that is hidden, or
    ``undecided``: nobody has been asked, and it cannot be told from what it
    is made of.
    """
    return _Sees(conn, project_dir).hidden(f"{schema}.{table}".lower())


def undecided_columns(conn: duckdb.DuckDBPyConnection, project_dir=None) -> dict[str, set[str]]:
    """The columns somebody has to decide on before a model sees them, by ``schema.table``."""
    sees = _Sees(conn, project_dir)
    return {relation: found for relation in sees.columns
            if (found := {c for c, why in sees.hidden(relation).items() if why == "undecided"})}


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
    "email", "e_mail", "epost", "e_post", "phone", "telefon", "mobil", "address", "adresse",
    "tlf", "birth", "fodsel", "fodt", "ssn", "fnr", "personnummer", "iban", "kontonummer", "account_number",
)
_LEDGER_PARTS = ("kontonummer", "account_number")
# What someone is paid, with ø and å written as o and a. ``lonn`` also ends ``arslonn`` and ``timelonn``.
_WAGE_TOKENS = {"salary", "salaries", "wage", "wages", "remuneration", "lonnstrinn", "lonnsgrunnlag", "lonnsbelop", "lonnssats"}
# Pay only when the table is about people: a shop has a bonus and an hourly rate too.
_EMPLOYEE_PAY_TOKENS = {"pay", "payroll", "bonus", "commission", "provisjon", "timesats", "overtidstillegg", "rate"}
# Amounts that follow from what somebody is paid, in a table that has the pay too.
_FROM_PAY_TOKENS = {"tax", "taxes", "gross", "net", "brutto", "netto", "earnings", "deduction", "deductions", "withheld", "aga"}
_FROM_PAY_STARTS = ("skatt", "trekk", "forskuddstrekk", "arbeidsgiveravgift", "pensjon", "pension", "feriepenger", "utbetal", "payout")
_EMPLOYEE_PARTS = ("ansatt", "employee", "medarbeider", "staff", "personnel", "personal", "arbeidstaker", "worker")
_EMPLOYEE_TOKENS = {"emp", "empno", "empid"}
# Absence, health and what else the law calls sensitive. Read against whole words' beginnings.
_HEALTH_STARTS = (
    "fravar", "fraver", "fravaer", "sykdom", "syke", "sykt", "sykmeld", "egenmeld", "permisjon", "diagnos", "helse", "absence", "absent",
    "sick", "illness", "disease", "health", "medical", "disability", "parental", "maternity", "uforhet", "fagforening",
    "religion", "ethnicity",
)
# What the other columns of a table of absence say about it: which kind, and how much.
_KIND_TOKENS = {"type", "kind", "reason", "cause", "arsak", "grunn", "kode", "code", "category", "kategori", "status"}
_AMOUNT_TOKENS = {"dager", "days", "timer", "hours", "antall", "count", "prosent", "percent", "grad"}
# A list of shifts that also has absence: its hours are the hours of the shifts.
_SHIFT_PARTS = ("vakt", "skift", "shift", "turnus", "roster", "rota", "timeliste", "timesheet")
# Words that are about absence or illness wherever they stand. ``helse`` and ``health`` are a trade too.
_AWAY_STARTS = ("fravar", "fraver", "fravaer", "sykdom", "sykedag", "sykefrav", "sykemeld", "sykepeng", "sykmeld", "sykt", "egenmeld", "permisjon", "diagnos", "absence",
                "absent", "sick", "illness", "maternity", "uforhet")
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


def _of_things(table: str) -> bool:
    """Whether the rows of a table are things: ``navn`` in ``vare`` is what ``varenavn`` is anywhere."""
    last = (_tokens(table) or [""])[-1]
    return any(last in (t, f"{t}r", f"{t}er", f"{t}e", f"{t}s", f"{t[:-1]}ies") for t in _THING_NAMES)


def _name_person(column: str, table: str) -> bool:
    """A column that names a person.

    Any column with a name token (``name``, ``navn``, ``fornavn``, ...) counts,
    with one exemption: its last token is ``name`` or ``navn``, no token is a
    person qualifier, and the table name contains a business word or is the word
    for a thing, and has no person-table word. That keeps ``product.name``, ``vare.navn`` and
    ``ledger_account.name`` visible and hides ``customer.name`` and ``account_users.name``.
    """
    tokens = _tokens(column)
    if any(_person_compound(t) for t in tokens):
        return True
    if not any(t in _PERSON_TOKENS for t in tokens):
        return False
    plain_name = tokens[-1] in ("name", "navn")
    qualified = any(t in _PERSON_QUALIFIERS for t in tokens)
    table_l = table.lower()
    business_table = ((any(w in table_l for w in _BUSINESS_TABLE_WORDS) or _of_things(table))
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


def _folded(name: str) -> list[str]:
    return [t.replace("ø", "o").replace("å", "a").replace("æ", "a") for t in _tokens(name)]


#: What stands for one customer, person or invoice as surely as the name does, besides :data:`_CONTACT_PARTS`.
_WHO_PARTS = ("orgnr", "orgnummer", "organisasjonsnummer", "organisasjonsnr", "organization_number", "organisation_number", "vat_number", "mvanr", "mva_nummer")
_WHO_TOKENS = {"org", "organization", "organisation", "customer", "kunde", "supplier", "leverandor", "vendor", "contact", "kontakt", "employee", "ansatt",
               "person", "member", "medlem", "patient", "invoice", "faktura"}
_NUMBER_TOKENS = {"id", "no", "nr", "number", "nummer", "code", "kode", "ref"}
_WHO_ENDINGS = tuple(f"{who}{no}" for who in ("kunde", "leverandor", "ansatt", "medlems", "faktura") for no in ("nr", "nummer", "id"))


def tells_who(column: str) -> bool:
    """Whether a column says which customer, person or invoice a row is about without naming them: their
    organisation number, customer number, invoice number, e-mail, phone or address. An account in the books does not."""
    tokens = _folded(column)
    whole = "_".join(tokens)
    if any(part in whole for part in _LEDGER_PARTS):
        return False
    return (_name_contact(column, "") or any(part in whole for part in _WHO_PARTS) or any(t.endswith(_WHO_ENDINGS) for t in tokens)
            or (len(tokens) > 1 and tokens[-1] in _NUMBER_TOKENS and any(t in _WHO_TOKENS for t in tokens[:-1])))


def give_away(columns: list[str], starred: Iterable[str]) -> set[str]:
    """The columns that would tell whose the stars are, where one of the ``starred`` is a name or an identity itself."""
    gone = {c.lower() for c in starred}
    if not any(_name_person(c, "") or _name_role(c) or tells_who(c) for c in gone):
        return set()
    return {c for c in columns if c.lower() not in gone and tells_who(c)}


def _is_health(token: str) -> bool:
    return token.startswith(_HEALTH_STARTS)


def _is_away(token: str) -> bool:
    return token.startswith(_AWAY_STARTS)


_NAME_WORDS = {"navn", "navnet", "navnene", "fornavn", "etternavn", "names", "surname", "surnames"}


def speaks_of_people(text: str) -> bool:
    """Whether a sentence somebody wrote is about what is hidden about people: absence, health, names or birth numbers."""
    words = _folded(text)
    return any(_is_health(w) or w in _NAME_WORDS or any(p in w for p in _CONTACT_PARTS) for w in words)


def _has_person(table: str, columns: list[str]) -> bool:
    """Whether a table names persons without saying that they work there: a list of shifts with ``Navn``."""
    return any(_name_person(c, table) or _name_role(c) for c in columns)


@lru_cache(maxsize=1)
def _connectors_say() -> dict[str, bool]:
    """``{table: whether its rows are about persons}`` for the tables a connector knows that of."""
    return {name.lower(): said["persons"] for c in list_connectors()
            for name, said in get_connector(c["name"]).known_tables().items() if "persons" in said}


def _has_employee(table: str, columns: list[str]) -> bool:
    """Whether each row of a table is about someone who works there: what its connector says, else as far as names tell."""
    if (said := _connectors_say().get(table.lower())) is not None:
        return said
    tokens = [t for name in (table, *columns) for t in _folded(name)]
    return any(t in _EMPLOYEE_TOKENS or any(part in t for part in _EMPLOYEE_PARTS) for t in tokens)


def _name_pay(column: str, of_employees: bool) -> bool:
    """A column with someone's pay: ``Årslønn``, ``base_salary``. ``lonnsomhet`` is profitability."""
    tokens = _folded(column)
    if any(t in _WAGE_TOKENS or t.endswith("lonn") for t in tokens):
        return True
    return of_employees and any(t in _EMPLOYEE_PAY_TOKENS or (t.startswith("lonns") and not t.startswith("lonnsom")) for t in tokens)


#: Neither a day nor a yes or no is an amount, so ``pay_month`` is not what somebody is paid.
_NOT_AMOUNTS = (*_DATE_TYPES, "BOOLEAN")
_DAY_RE = re.compile(r"^\d{4}-\d{2}(-\d{2})?([ T]\d{2}:\d{2}.*)?$")


def _is_amount(col_type: str, values_of) -> bool:
    kind = col_type.upper()
    if kind.split(" ")[0].split("(")[0].split("_")[0] in _NOT_AMOUNTS:
        return False
    return not kind.startswith("VARCHAR") or _share(values_of(), lambda v: bool(_DAY_RE.match(v))) < DETECT_SHARE


def _gives_pay_away(conn: duckdb.DuckDBPyConnection, rel: str, out: list[dict]) -> None:
    """Hide the amounts beside somebody's pay that it can be worked out from: ``employer_tax`` is 14.1 % of it.

    Told by the name, and by the values: a column that is the same share of the pay on every row.
    """
    pay = [c["column"] for c in out if c["reason"] == "name_pay" and _is_numeric(c["type"])]
    for c in out if pay else ():
        if c["reason"] or not _is_numeric(c["type"]):
            continue
        tokens = _folded(c["column"])
        named = any(t in _FROM_PAY_TOKENS or t.startswith(_FROM_PAY_STARTS) for t in tokens)
        if named or any(_same_share(conn, rel, c["column"], p) for p in pay):
            c.update(suggested="hide", reason="name_pay")


def _same_share(conn: duckdb.DuckDBPyConnection, rel: str, column: str, pay: str) -> bool:
    a, p = (f"TRY_CAST({quote_identifier(name)} AS DOUBLE)" for name in (column, pay))
    kinds, low, high = conn.execute(
        f"SELECT count(DISTINCT p), min(a / p), max(a / p) FROM (SELECT {a} AS a, {p} AS p FROM {rel} "
        f"WHERE {quote_identifier(column)} IS NOT NULL AND {quote_identifier(pay)} IS NOT NULL LIMIT {DETECT_VALUES}) WHERE p <> 0").fetchone()
    return kinds >= 3 and low != 0 and abs(high - low) <= 0.005 * abs(low)


def _name_health(column: str, table: str) -> bool:
    """A column of a table of employees that says someone was away, or why: ``Fraværstype``, or ``Type`` in ``fravaer``."""
    tokens = _folded(column)
    about = _folded(table)
    says = _KIND_TOKENS if any(part in t for t in about for part in _SHIFT_PARTS) else _KIND_TOKENS | _AMOUNT_TOKENS
    return any(map(_is_health, tokens)) or (bool(tokens) and tokens[-1] in says and any(map(_is_health, about)))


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


#: What a column with a person's identity number is called, with ø written as o.
_BIRTH_NUMBER_NAMES = ("fodselsn", "fodselnr", "personnummer", "personnr", "fnr", "ssn", "nationalid", "nationalidentity", "socialsecurity")


def birth_numbers(column: str, values: list[str]) -> bool:
    """Whether a column holds the numbers that say who a person is: by its control digits, or its name and eleven digits."""
    compact = [re.sub(r"[ .-]", "", v) for v in values]
    if not compact:
        return False
    named = any(n in "".join(_folded(column)) for n in _BIRTH_NUMBER_NAMES)
    test = (lambda v: bool(_ELEVEN_RE.match(v.zfill(11)))) if named else valid_birth_number
    return _share(compact, test) >= DETECT_SHARE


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
    out = []
    for v in values:
        if v.lstrip()[:1] in ("{", "["):
            try:
                out.append(json.loads(v))
            except (ValueError, RecursionError):
                continue
    return out


def _health_reason(values: list[str], of_employees: bool, of_people: bool = False) -> str | None:
    """Kinds of absence are listed among others, such as holidays and hours, so one that is an illness is enough."""
    says = _is_health if of_employees else _is_away
    return "value_health" if (of_employees or of_people) and any(says(t) for v in values for t in _folded(v)[:1]) else None


def _nested_reason(fields) -> str:
    """Why a nested column is suggested hidden: a field in it that names a person or a contact, else that it is nested."""
    # The table does not say what a field inside a value is about, so no business table exempts it.
    for f in fields:
        if _name_person(f, ""):
            return "nested_person"
        if _name_contact(f, ""):
            return "nested_contact"
    return "nested"


def _column_reason(column: str, col_type: str, table: str, values_of, of_employees: bool = False,
                   of_people: bool = False) -> str | None:
    """Why to suggest hiding ``column``, or None. ``values_of()`` reads up to :data:`DETECT_VALUES` of its values as text."""
    if _name_pay(column, of_employees) and _is_amount(col_type, values_of):
        return "name_pay"
    if (of_employees and _name_health(column, table)) or (of_people and any(map(_is_away, _folded(column)))):
        return "name_health"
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
        return _value_reason(values, col_type) or _health_reason(values, of_employees, of_people)
    if kind.startswith("ENUM"):
        values = values_of()
        return _value_reason(values, "VARCHAR") or _health_reason(values, of_employees, of_people)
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
    columns = _columns(conn, schema, table)
    of_people = _has_person(table, [c for c, _ in columns])
    # Whoever is on a list with what they are paid works there, whatever the list is called.
    of_employees = _has_employee(table, [c for c, _ in columns]) or (of_people and any(_name_pay(c, False) for c, _ in columns))
    for column, col_type in columns:

        def values_of(column=column, col_type=col_type) -> list[str]:
            # A MAP prints as {k=v}; as JSON its keys can be told from its values.
            text = f"CAST(to_json({quote_identifier(column)}) AS VARCHAR)" if _is_nested(col_type) else f"CAST({quote_identifier(column)} AS VARCHAR)"
            return [
                str(r[0]) for r in conn.execute(
                    f"SELECT {text} FROM {rel} WHERE {quote_identifier(column)} IS NOT NULL LIMIT {DETECT_VALUES}"
                ).fetchall()
            ]

        reason = _column_reason(column, col_type, table, values_of, of_employees, of_people)
        out.append({
            "column": column,
            "type": col_type,
            "suggested": "hide" if reason else "show",
            "reason": reason,
        })
    if of_employees:
        _gives_pay_away(conn, rel, out)
    return out


#: Reasons that are about what a column holds. A name of a person or a text is told by its table too: ``name`` of a product.
_ALIKE = frozenset({"name_health", "value_health", "name_pay", "value_email", "value_phone", "value_national_id"})
_FILLERS = {"av", "for", "og", "i", "til", "pa", "ant", "antall", "nr", "no", "of", "the", "and", "to", "in", "number", "count"}


def _core(column: str) -> frozenset[str]:
    tokens = _folded(column)
    return frozenset(t for t in tokens if t not in _FILLERS) or frozenset(tokens)


def treated_alike(found: dict[str, list[dict]], decided: dict[str, dict[str, bool]] | None = None) -> None:
    """Suggest hiding a column when one of nearly the same name is hidden in another table of the same source.

    ``Årsak til fravær`` on one sheet and ``Årsak fravær`` on the next hold the same, whatever else is beside them.
    ``found`` is what :func:`detect_columns` gave for each table and is changed in place. ``decided`` has what somebody
    chose before, by table and column, so that a column that got a new name in next month's file is hidden still.
    """
    hidden: dict[frozenset, str] = {}
    for columns in found.values():
        for c in columns:
            if c["reason"] in _ALIKE:
                hidden.setdefault(_core(c["column"]), c["reason"])
    for table, chosen in (decided or {}).items():
        here = {str(c["column"]).lower() for c in found.get(table, [])}
        for column, visible in chosen.items():
            # One that is still in the file keeps its own choice. One that is gone may have a new name.
            if not visible and column not in here:
                hidden.setdefault(_core(column), "alike")
    for columns in found.values():
        for c in columns:
            if c["suggested"] == "show" and _core(c["column"]) in hidden:
                c.update(suggested="hide", reason=hidden[_core(c["column"])])


# ---------------------------------------------------------------------------
# Model input
# ---------------------------------------------------------------------------


def _is_numeric(col_type: str) -> bool:
    return col_type.upper().split("(")[0].strip() in _NUMERIC_TYPES


def _is_date(col_type: str) -> bool:
    return col_type.upper().split(" ")[0] in _DATE_TYPES


def _plain(value: Any) -> Any:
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


def _statistics(conn, rel: str, cols: list[tuple[str, str]], visible: set[str], project_dir, identity: QueryIdentity = AI_IDENTITY) -> tuple[int | None, dict]:
    """``(row count, {column: (non-null, distinct, min, max)})`` as :data:`AI_IDENTITY` (for the user it reads for) may see them.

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
            parts += [f"count({quote_identifier(name)})", f"count(DISTINCT {quote_identifier(name)})"]
            parts += [f"min({quote_identifier(name)})", f"max({quote_identifier(name)})"] if ranged else ["NULL", "NULL"]
            take.append(name)
        select = ", ".join(f"{p} AS s{i}" for i, p in enumerate(parts))
        try:
            result = run_governed_query(conn, f"SELECT {select} FROM {rel}", identity, row_cap=1,
                                        project_dir=project_dir, task_label="ai:statistics")
        except GovernedQueryError as e:
            logger.info("No statistics on %s for the model: %s", rel, e)
            continue
        row = result["rows"][0]
        row_count = int(row[0])
        for i, name in enumerate(take):
            stats[name] = tuple(row[1 + 4 * i:5 + 4 * i])
    return row_count, stats


_ID_RE = re.compile(r"(^|_)id$", re.IGNORECASE)


def _listed(name: str, col_type: str, filled: int, distinct: int) -> int:
    """How many of a visible column's values to list: a kind, a channel or an account number repeats, a key does not."""
    kind = col_type.upper()
    if not distinct or _ID_RE.search(name) or not (
            kind.startswith(("VARCHAR", "ENUM", "BOOLEAN")) or (_is_numeric(kind) and "INT" in kind)):
        return 0
    if distinct <= LISTED_VALUES:
        return distinct if filled >= 2 * distinct else 0
    return MOST_USED_VALUES if filled >= 20 * distinct else 0


def _list_values(conn, rel: str, columns: list[dict], filled: dict[str, int], project_dir, identity: QueryIdentity = AI_IDENTITY) -> None:
    """Puts ``values``, ``[value, rows with it]`` with the most used first, on the columns whose values repeat."""
    from havn.engine.governed_query import GovernedQueryError, run_governed_query

    room = TABLE_VALUES
    for entry in columns:
        count = _listed(entry["name"], entry["type"], filled.get(entry["name"], 0), entry.get("distinct") or 0) if entry["visible"] else 0
        count = min(count, room)
        if not count:
            continue
        col = quote_identifier(entry["name"])
        try:
            found = run_governed_query(
                conn, f"SELECT {col} AS v, count(*) AS n FROM {rel} WHERE {col} IS NOT NULL GROUP BY {col} ORDER BY n DESC, v LIMIT {count}",
                identity, row_cap=count, project_dir=project_dir, task_label="ai:values")
        except GovernedQueryError as e:
            logger.info("No values of %s for the model: %s", rel, e)
            continue
        entry["values"] = [[_plain(v), int(n)] for v, n in found["rows"]]
        room -= len(entry["values"])
        if entry["distinct"] > len(entry["values"]):
            entry["values_left_out"] = entry["distinct"] - len(entry["values"])


def _limited(conn, schema: str, table: str, project_dir, identity: QueryIdentity) -> bool:
    """Whether a policy keeps rows of the table from the one it is read for."""
    found = get_snapshot(conn, _project_dir(project_dir), simple_view=True).for_viewer(viewer_from_user(identity.viewer(conn)))
    behind = {(schema.lower(), table.lower()), *found.snapshot.catalog.closure((schema.lower(), table.lower()))}
    return any(p.get("read_for") for key in behind for p in found.rows.get(key, ()))


@pinned()
def table_context(
    conn: duckdb.DuckDBPyConnection,
    schema: str,
    table: str,
    sample_rows: int,
    *,
    project_dir=None,
    values: bool = False,
    user: dict | None = None,
) -> dict:
    """What a model may know about ``schema.table``.

    With ``values`` it may know what there is to choose from: a small table is
    sent whole (``all_rows``), and in a larger one the visible columns whose
    values repeat have them listed with how many rows hold each.

    A column that people do not see on the simple view's pages either says so
    (``never_shown``).

    ``user`` is the one who asks. Rows that a policy keeps from that person are
    not in anything here, and the table then says ``only_own_rows``.

    Visible columns get statistics (and min and max when numeric or a date)
    and appear in the sample rows. Hidden columns (:func:`hidden_columns`) get
    name, type, null fraction and distinct count where those are known, nothing else. Sample rows
    name the visible columns one by one and are read as :data:`AI_IDENTITY`;
    with no visible column no sample query runs.
    """
    from havn.engine.governed_query import GovernedQueryError, run_governed_query

    rel = _relation(schema, table)
    hidden = hidden_columns(conn, schema, table, project_dir)
    cols = _columns(conn, schema, table)
    visible_cols = [name for name, _ in cols if name.lower() not in hidden]
    nobody = {p["column_name"].lower() for p in get_snapshot(conn, _project_dir(project_dir), simple_view=True, on_page=True).masks
              if p.get("origin") == SIMPLE_VIEW and (p["schema_name"].lower(), p["table_name"].lower()) == (schema.lower(), table.lower())}
    identity = replace(AI_IDENTITY, behalf=QueryIdentity.from_user(user)) if user else AI_IDENTITY
    row_count, stats = (None, {}) if _Sees(conn, project_dir).rows_tell(f"{schema}.{table}".lower()) else _statistics(
        conn, rel, cols, set(visible_cols), project_dir, identity)
    columns: list[dict] = []
    filled_in: dict[str, int] = {}
    for name, col_type in cols:
        entry: dict[str, Any] = {"name": name, "type": _type_name(col_type), "visible": name in visible_cols}
        if name.lower() in nobody:
            entry["never_shown"] = True
        # A hidden column a policy blanks out counts as empty here, and nothing is known of how it is filled in.
        if name in stats and (entry["visible"] or stats[name][0] or not row_count):
            filled, distinct, lo, hi = stats[name]
            entry["null_fraction"] = round(1 - float(filled) / row_count, 4) if row_count else 0.0
            entry["distinct"], filled_in[name] = int(distinct), int(filled)
            if entry["visible"] and (_is_numeric(col_type) or _is_date(col_type)):
                as_shown = _number if _is_numeric(col_type) else _plain
                entry["min"], entry["max"] = as_shown(lo), as_shown(hi)
        columns.append(entry)

    whole = bool(values and sample_rows > 0 and row_count and visible_cols and row_count <= WHOLE_TABLE_ROWS
                 and row_count * len(visible_cols) <= WHOLE_TABLE_CELLS)
    if whole:
        sample_rows = max(row_count, sample_rows)
    elif values:
        _list_values(conn, rel, columns, filled_in, project_dir, identity)
    samples: list[dict] = []
    if visible_cols and sample_rows > 0:
        sql = f"SELECT {', '.join(quote_identifier(c) for c in visible_cols)} FROM {rel} LIMIT {int(sample_rows)}"
        try:
            result = run_governed_query(
                conn, sql, identity, row_cap=int(sample_rows), project_dir=project_dir,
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
        **({"all_rows": True} if whole and len(samples) == row_count else {}),
        **({"only_own_rows": True} if user and _limited(conn, schema, table, project_dir, identity) else {}),
    }


# ---------------------------------------------------------------------------
# Results of a query
# ---------------------------------------------------------------------------

#: Rows of a result the server reads to work out its figures. How many of them are sent is up to the caller.
RESULT_ROWS = 5000
_STAND_IN_RE = re.compile(r"\[([^\[\]]{1,60}) (\d+)\]")


class StandIns:
    """What a model gets in place of a hidden value: the same for the same value, within one call.

    The values stay in this object. Nothing here is logged, and what is kept
    with a text afterwards (:meth:`marks`) can only confirm a value somebody
    already has.
    """

    def __init__(self) -> None:
        self._tokens: dict[str, str] = {}
        self._counts: dict[str, int] = {}

    def __repr__(self) -> str:
        return f"<StandIns for {len(self._tokens)} values>"

    def token(self, name: str, value: Any) -> str | None:
        if value is None:
            return None
        key = str(value)
        if key not in self._tokens:
            name = re.sub(r"[\[\]\s]+", " ", str(name)).strip()[:60] or "value"
            self._counts[name] = self._counts.get(name, 0) + 1
            self._tokens[key] = f"[{name} {self._counts[name]}]"
        return self._tokens[key]

    def tokens(self) -> set[str]:
        return set(self._tokens.values())

    def values(self) -> dict[str, str]:
        """``{stand-in: value}``. For the server to put back, never for a prompt, a log or a file."""
        return {t: v for v, t in self._tokens.items()}

    def marks(self, text: str, salt: str) -> dict[str, str]:
        """``{stand-in: mark}`` for the stand-ins in ``text``, to keep with it. See :func:`find_values`."""
        used = set(stand_ins_in(text))
        return {t: _mark(salt, v) for v, t in self._tokens.items() if t in used}


def _mark(salt: str, value: str) -> str:
    return hmac.new(salt.encode(), value.encode("utf-8"), hashlib.sha256).hexdigest()


def stand_ins_in(text: str) -> list[str]:
    return [m.group(0) for m in _STAND_IN_RE.finditer(text)]


#: What masking_rewriter.py has in place of a name nobody is to see.
_STARS = re.compile(r"\*\*\* [0-9a-f]{8}")


def find_values(marks: dict[str, str], salt: str, candidates) -> dict[str, str] | None:
    """The value of each stand-in, found among what the reader may see. None when one of them is not there.

    Names hidden from everybody are other stars each time havn starts: a text about them then has stars and no more.
    """
    wanted = {m: t for t, m in marks.items()}
    out: dict[str, str] = {}
    if wanted:
        seen = {str(c) for c in candidates if c is not None}
        for value in seen:
            token = wanted.get(_mark(salt, value))
            if token:
                out[token] = value
        if any(_STARS.fullmatch(value) for value in seen):
            out = {token: out.get(token, "***") for token in marks}
    return out if len(out) == len(marks) else None


def put_back(text: str, values: dict[str, str]) -> str:
    """``text`` with the values in place of their stand-ins."""
    return _STAND_IN_RE.sub(lambda m: values.get(m.group(0), m.group(0)), text)


@dataclass
class ResultRows:
    """A query's result as a model may see it.

    ``rows`` hold values of visible columns, stand-ins for hidden labels, and
    None in a column whose ``shown`` is ``hidden``. Whatever is worked out
    from them is made of the same and may be sent too. ``withheld`` says why
    there are no rows at all.
    """

    columns: list[dict]
    rows: list[list[Any]]
    truncated: bool = False
    withheld: str | None = None
    #: ``bronze.table.column`` of every column that had values in the result, for ``_havn.ai_calls``.
    sent: list[str] = field(default_factory=list)

    def shown(self, name: str) -> str:
        return next((c["shown"] for c in self.columns if c["name"].lower() == name.lower()), "hidden")

    def payload(self, limit: int, add_up: Iterable[str] = ()) -> dict:
        """The result for a prompt: at most ``limit`` rows, and what the others come to.

        ``add_up`` names the columns whose rows may be added together; a
        percentage may not.
        """
        cols = [{"name": c["name"], "type": _type_name(c["type"]),
                 **({"shown": "stand-in" if c["shown"] == "stand_in" else "hidden"} if c["shown"] != "value" else {})}
                for c in self.columns]
        if self.withheld:
            return {"columns": cols, "rows": None, "withheld": self.withheld}
        out: dict[str, Any] = {"columns": cols, "rows": [[_sent(v) for v in r] for r in self.rows[:limit]],
                               "row_count": len(self.rows)}
        if rest := self.rows[limit:]:
            sums = {}
            for i, c in enumerate(self.columns):
                if c["shown"] == "value" and c["name"].lower() in {a.lower() for a in add_up}:
                    numbers = [r[i] for r in rest if r[i] is not None]
                    if numbers and all(_is_number(n) for n in numbers):
                        sums[c["name"]] = _sent(sum(numbers))
            out["not_listed"] = {"rows": len(rest), "sums": sums}
        if self.truncated:
            out["more_rows_exist"] = True
        return out


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float, decimal.Decimal)) and not isinstance(value, bool)


def _sent(value: Any) -> Any:
    """One cell for a prompt: a number with the digits that matter, a date as a date."""
    value = _plain(value)
    if isinstance(value, float):
        return round(value, 2) if abs(value) >= 1 else round(value, 6)
    return re.sub(r" 00:00:00$", "", value) if isinstance(value, str) else value


def _function_names(conn: duckdb.DuckDBPyConnection) -> set[str]:
    return {str(r[0]).lower() for r in conn.execute("SELECT DISTINCT function_name FROM duckdb_functions()").fetchall()}


@lru_cache(maxsize=1)
def built_in_functions() -> frozenset[str]:
    """What DuckDB comes with. It lists a registered Python function as built in, so an empty database is asked."""
    with duckdb.connect(":memory:") as empty:
        return frozenset(_function_names(empty))


class _Sees:
    """What a model sees of the warehouse: the rule at the top of this module, column by column.

    What a built table is made of is what was recorded when it was built
    (:mod:`havn.engine.governance.lineage`), as for masking. The snapshot is
    the one without the simple view's own masks: a column turned off there is
    ``chosen``, not ``masked``.
    """

    def __init__(self, conn: duckdb.DuckDBPyConnection, project_dir) -> None:
        project_dir = _project_dir(project_dir)
        self.snapshot = get_snapshot(conn, project_dir, simple_view=True)
        self.catalog = self.snapshot.catalog
        self.columns = {k.lower(): [str(c).lower() for c in v] for k, v in fetch_column_catalog(conn).items()
                        if not k.lower().startswith("_havn.")}
        self.decided = _decisions(conn, project_dir)
        # A SQL macro that reads a table brings values no column lineage shows.
        self.reading_macros = {m for m in self.catalog.macros if self.catalog.macro_closure(m)}
        self.models = project_models(project_dir) if self.reading_macros else {}
        self._why: dict[tuple[str, str], str | None] = {}
        self._rows: dict[str, bool] = {}

    def hidden(self, relation: str) -> dict[str, str]:
        return {c: why for c in self.columns.get(relation, []) if (why := self.why(relation, c))}

    def why(self, relation: str, column: str) -> str | None:
        """Why ``relation.column`` is hidden, or None when a model sees it."""
        at = (relation, column)
        if at not in self._why:
            self._why[at] = None  # a relation that reads itself adds nothing to its own answer
            self._why[at] = self._reason(relation, column)
        return self._why[at]

    def _reason(self, relation: str, column: str) -> str | None:
        key = tuple(relation.split(".", 1))
        if column in self.snapshot.classifications.get(key, {}):
            return "masked"
        decided = self.decided.get(relation, {}).get(column)
        if decided is False:
            return "chosen"
        declassified = self.snapshot.declassified.get(key, {})
        if column in declassified or "*" in declassified:
            return None
        record = self.snapshot.lineage.get(key)
        made = ((record or {}).get("columns") or {}).get(column)
        if made is None or made.get("unresolved") or self.any_hidden(self._read_by_macros(relation)):
            return None if decided else "undecided"
        return "behind" if self.rows_tell(relation) or any(self.why(str(t).lower(), str(c).lower()) for t, c in made.get("sources") or []) else None

    def rows_tell(self, relation: str) -> bool:
        """Whether how many rows ``relation`` has says something of a hidden value: one was turned into as many rows."""
        if relation not in self._rows:
            self._rows[relation] = False  # a relation that reads itself adds nothing to its own answer
            record = self.snapshot.lineage.get(tuple(relation.split(".", 1))) or {}
            self._rows[relation] = any(self.why(str(t).lower(), str(c).lower()) for t, c in record.get("rows") or []) or any(
                self.rows_tell(str(up).lower()) for up in record.get("reads") or [])
        return self._rows[relation]

    def any_hidden(self, relations: Iterable[str]) -> bool:
        return any(self.why(r, c) for r in relations for c in self.columns.get(r, []))

    def _read_by_macros(self, relation: str) -> set[str]:
        if not self.reading_macros:
            return set()
        view, model = self.catalog.views.get(tuple(relation.split(".", 1))), self.models.get(relation)
        sql = view.sql if view is not None else str(getattr(model, "query", "") or "")
        used = [m for m in self.reading_macros if origins.calls(sql, m)]
        return {".".join(k) for m in used for k in self.catalog.macro_closure(m)} - {relation}

    def named(self, relation: str, column: str) -> set[str]:
        """The loaded columns behind ``relation.column``, as ``_havn.ai_calls`` names them."""
        record = self.snapshot.lineage.get(tuple(relation.split(".", 1)))
        made = ((record or {}).get("columns") or {}).get(column)
        if made is None or made.get("unresolved") or relation.split(".", 1)[0] in ("landing", "bronze"):
            return {f"{relation}.{column}"}
        return set().union(*(self.named(str(t).lower(), str(c).lower()) for t, c in made.get("sources") or []))

    def row_policy(self, reads: Iterable[str]) -> bool:
        """Whether a row policy keeps some of the rows from the role ``ai``."""
        limited = set(self.snapshot.for_viewer(Viewer(username=AI_IDENTITY.username, role=AI_IDENTITY.role)).rows)
        keys = {tuple(r.split(".", 1)) for r in reads}
        return bool(limited & (keys | {base for k in keys for base in self.catalog.closure(k)}))


def without_hidden_values(conn: duckdb.DuckDBPyConnection, texts: list[str], project_dir=None) -> list[str]:
    """``texts`` that people have written, with "(hidden)" for each name in them that somebody keeps from the model.

    Only columns somebody has masked or turned off count: one nobody has decided on can hold any word there is.
    """
    sees, said = _Sees(conn, project_dir), "\n".join(texts)
    found: set[str] = set()
    for relation in sees.columns:
        if not (closed := {c for c, why in sees.hidden(relation).items() if why in ("masked", "chosen")}):
            continue
        schema, table = relation.split(".", 1)
        rel = _relation(schema, table)
        for column, col_type in _columns(conn, schema, table):
            if column.lower() not in closed or col_type.upper() != "VARCHAR":
                continue
            name = quote_identifier(column)
            sql = (f"SELECT DISTINCT {name} FROM {rel} "
                   f"WHERE length({name}) BETWEEN 3 AND 200 AND contains(lower(?), lower({name})) LIMIT 1000")
            found.update(str(v) for (v,) in conn.execute(sql, [said]).fetchall())
    if not found:
        return texts
    longest_first = "|".join(re.escape(v) for v in sorted(found, key=len, reverse=True))
    either = re.compile(rf"(?<!\w)(?:{longest_first})(?!\w)", re.IGNORECASE)
    return [either.sub("(hidden)", text) for text in texts]


class _Query:
    """One query, followed to the tables it reads. ``withheld`` when nothing of its result may be sent."""

    def __init__(self, conn: duckdb.DuckDBPyConnection, sql: str, sees: _Sees, asked: bool) -> None:
        self.sees, self.withheld = sees, None
        self.traced = origins.Origins(known=False)
        self.reads: set[str] = set()
        try:
            tree = spell_out(sqlglot.parse_one(sql, read="duckdb"))
            read = fully_read(sql, tree, column_names(tree, sees.columns))
        except (sqlglot.errors.SqlglotError, RecursionError):
            self.withheld = "not_followed"
            return
        # A macro or a Python function may carry a name sqlglot takes for a function of its own.
        own = {f for f in {*(_function_names(conn) - built_in_functions()), *sees.catalog.macros} if origins.calls(sql, f)}
        sees.catalog.canonicalize(tree)
        self.reads = {".".join(k) for k in sees.catalog.reference_counts(tree)}
        for name in own | called_functions(tree):
            self.reads |= {".".join(k) for k in sees.catalog.macro_closure(name)}
        if any(r.startswith("_havn.") for r in self.reads) or origins.reaches_outside(tree, own):
            self.withheld = "not_data"
            return
        macros = sees.catalog.macros

        def plain(name: str) -> bool:
            """A built-in, or a SQL macro that reads no table. What a Python function returns cannot be told."""
            if name not in macros:
                return name in built_in_functions() and name not in own
            return macros[name].parsed and name not in sees.reading_macros and all(
                plain(m) for m in macros[name].macro_calls if m != name)

        if read and all(plain(f) for f in own):
            self.traced = origins.trace(tree, sees.columns, plain)
        self.holds_hidden = sees.any_hidden(self.reads)
        self.same_as_hidden, crossed = self._equals_hidden()
        if not self.traced.known and (self.holds_hidden or origins.names_own_type(tree)):
            self.withheld = "not_followed"
        elif not asked and (crossed or any(sees.why(*c) for c in self.traced.conditions)
                            or any(sees.rows_tell(r) for r in self.reads)):
            self.withheld = "hidden_filter"
        elif sees.row_policy(self.reads):
            self.withheld = "row_policy"

    def _equals_hidden(self) -> tuple[set, bool]:
        """The visible columns that must equal a hidden one, and whether there are any.

        Their values are the hidden ones, and which of their rows are left
        says which values the hidden column has. Two hidden columns that must
        be equal, as a customer's name in two tables, say nothing.
        """
        found: set = set()
        while True:
            more = set()
            for one, other in self.traced.equal:
                for here, there in ((one, other), (other, one)):
                    if any(self.sees.why(*s) or s in found for s in here):
                        more |= {s for s in there if not self.sees.why(*s)}
            if more <= found:
                return found, bool(found)
            found |= more

    def shown(self, at: int) -> str:
        """``value``, ``stand_in`` or ``hidden`` for output column ``at``."""
        if not self.traced.known:
            return "value"  # nothing it reads is hidden, or it was withheld
        origin = self.traced.outputs[at][1]
        if any(self.sees.why(*s) or s in self.same_as_hidden for s in origin.sources) or (not origin.known and self.holds_hidden):
            return "stand_in" if origin.known and origin.keeps else "hidden"
        return "value"

    def names(self, at: int) -> set[str]:
        """What ``_havn.ai_calls`` says was sent when output column ``at`` was."""
        if not self.traced.known or not self.traced.outputs[at][1].known:
            return {f"{r}.*" for r in self.reads}
        return set().union(*(self.sees.named(*s) for s in self.traced.outputs[at][1].sources))


def result_rows(conn: duckdb.DuckDBPyConnection, sql: str, user: dict, *, project_dir, stand_ins: StandIns,
                params: dict | None = None, limit: int = RESULT_ROWS, asked: bool = False,
                timeout: float | None = None) -> ResultRows:
    """Run ``sql`` as ``user`` through the governed read path and keep what a model may see of the result.

    ``withheld`` is set, and nothing is read, when the query

    * could not be followed, and reads a table with a hidden column (``not_followed``),
    * asks something of a hidden column in a filter, a join with a visible
      column or a grouping, or makes as many rows as its value says, so that
      even a count would tell of its values (``hidden_filter``). ``asked``
      allows it: the filter is part of an answer a person asked for and approved.
      A visible column that has to equal a hidden one is a stand-in even then,
    * reads a table with a row policy for the role ``ai`` (``row_policy``),
    * reads havn's own tables, a setting or a file (``not_data``).

    ``stand_ins`` is shared by the calls whose results go into one prompt. The
    simple view's own masks are off while reading, so that a hidden name is
    the same stand-in for the same customer: what they cover is hidden here.
    The rows are those the pages show, also for a locked month or a day that is past.
    """

    from havn.engine.wizard.saved.answers import holding

    query = _Query(conn, sql, _Sees(conn, project_dir), asked)
    outputs = query.traced.outputs
    if query.withheld:
        return ResultRows(columns=[{"name": n, "type": "", "shown": "hidden"} for n, _ in outputs], rows=[],
                          withheld=query.withheld)
    got = run_read_query(conn, sql, user={**user, "simple_view": True}, params=params, limit=limit, timeout=timeout,
                         task_label="ai:result", hold=holding(conn))
    if query.traced.known and len(got.columns) != len(outputs):
        return ResultRows(columns=[], rows=[], withheld="not_followed")
    shown = [query.shown(i) for i in range(len(got.columns))]
    sent = set().union(*(query.names(i) for i, s in enumerate(shown) if s == "value"))

    def cell(at: int, value: Any) -> Any:
        if shown[at] == "hidden":
            return None
        if shown[at] == "stand_in":
            return stand_ins.token(got.columns[at], value)
        if isinstance(value, str) and str(got.column_types[at]).upper().startswith("DECIMAL"):
            try:
                return Decimal(value)
            except InvalidOperation:
                return None
        return value

    return ResultRows(
        columns=[{"name": n, "type": str(t), "shown": s} for n, t, s in zip(got.columns, got.column_types, shown)],
        rows=[[cell(i, v) for i, v in enumerate(row)] for row in got.rows],
        truncated=got.truncated, sent=sorted(sent),
    )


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
