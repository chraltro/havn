"""The governed read path: every read-only query a person asks for runs here.

``/api/query``, its CSV export, dashboard widgets (in the editor and on
published links) and scheduled reports all go through this module, so the
rules applied to a query do not depend on which surface sent it:

1. ``validate_read_only_query`` (``engine/sql_safety.py``): one read-only
   statement, checked by the splitter and by DuckDB's own parser.
2. Governance rewrites for the identity the query runs as:
   ``havn.engine.governance.govern_query`` applies column masking and row
   policies, explicit and inherited through lineage, and refuses what it
   cannot govern. :func:`prepare_governed_sql` is the only caller on this
   path, so every surface picks up new governance without changes.
3. The query governor (``engine/query_governor.py``): a per-role timeout,
   enforced with ``conn.interrupt()``, and a resource-manager ``query`` slot.
4. Post-query masking for the policies the rewriter could not apply in SQL.

The identity is explicit (:class:`QueryIdentity`) rather than read from a
request, because a published dashboard runs as its link's "view as"
identity and a scheduled report runs as its owner, neither of whom is the
HTTP caller.

Callers pass a read cursor (the server's read pool, or any connection the
CLI or scheduler holds). Errors come back as :class:`GovernedQueryError`
with an HTTP-style ``status_code`` so routes can translate them directly.
"""

from __future__ import annotations

import logging
import re
import threading
import sys
import time
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator

import duckdb

from havn.engine.client_gone import gone, stopped_when_gone
from havn.engine.query_governor import STOPPED, TOO_LONG
from havn.engine.utils import serialize_value

logger = logging.getLogger("havn.engine.governed_query")

# Cap applied when neither the SQL nor the caller sets a limit, so DuckDB
# never buffers millions of rows for a browser.
SERVER_ROW_CAP = 50_000


@dataclass(frozen=True)
class QueryIdentity:
    """Who a query runs as.

    ``username`` is the havn user (or a synthetic name such as
    ``share:<id>`` for a public link that views as a role); ``role`` decides
    masking exemptions and the timeout. ``source`` says which surface ran
    the query (``query``, ``dashboard``, ``share``, ``report``) and is used
    only for logging and audit detail.
    """

    username: str
    role: str
    source: str = "query"
    # User attributes row policies read through havn_attr(). None means
    # "look them up for username"; {} means the identity has none (a public
    # link that views as a role).
    attributes: dict | None = field(default=None, compare=False, hash=False)
    # Which masks apply; see havn.engine.governance.viewer.Viewer.
    simple_view: bool = False
    on_page: bool = False
    agent: bool = False
    #: The user it is read for, whose row policies hold as well: what a language model is given for somebody.
    behalf: "QueryIdentity | None" = None

    @classmethod
    def from_user(cls, user: dict, source: str = "query") -> "QueryIdentity":
        attrs = user.get("attributes")
        return cls(
            username=str(user.get("username") or "anonymous"),
            role=str(user.get("role") or "viewer"),
            source=source,
            attributes=dict(attrs) if isinstance(attrs, dict) else None,
            simple_view=user.get("simple_view") is True,
            on_page=user.get("on_page") is True,
            agent=user.get("agent") is True,
            behalf=cls.from_user(user["behalf"], source) if user.get("behalf") else None,
        )

    def sees_internal(self) -> bool:
        """Whether havn's own tables are open: to an admin, not to an agent, not to an account locked to the simple view."""
        from havn.engine.wizard.access import is_simple_only

        return self.role == "admin" and not self.agent and not is_simple_only({"attributes": self.attributes})

    def cache_key(self) -> str:
        """Key for caching results per identity.

        Includes the username and attributes, not only the role: row policies
        depend on who is asking, so two viewers with the same role can see
        different rows and must not share a cache entry.
        """
        import json

        attrs = json.dumps(self.attributes, sort_keys=True, default=str) if self.attributes else ""
        masks = ("simple" if self.simple_view else "") + ("page" if self.on_page else "") + ("agent" if self.agent else "")
        behalf = f":{self.behalf.cache_key()}" if self.behalf else ""
        return f"{self.role}:{self.username}:{masks}:{attrs}{behalf}"

    def viewer(self, conn: duckdb.DuckDBPyConnection) -> dict:
        """The ``{username, role, attributes}`` governance evaluates policies against."""
        attrs = self.attributes
        if attrs is None:
            attrs = _stored_attributes(conn, self.username)
        return {"username": self.username, "role": self.role, "attributes": attrs,
                "simple_view": self.simple_view, "on_page": self.on_page, "agent": self.agent,
                **({"behalf": self.behalf.viewer(conn)} if self.behalf else {})}


def _stored_attributes(conn: duckdb.DuckDBPyConnection, username: str) -> dict:
    """A user's attributes from ``_havn.users``; {} for synthetic or missing users."""
    # Look before reading: a failed statement aborts the caller's transaction
    # when there is one, so "try it and catch the missing table" is not safe.
    from havn.engine.database import meta_column_exists

    if not meta_column_exists(conn, "users", "attributes"):
        return {}
    try:
        row = conn.execute(
            "SELECT attributes FROM _havn.users WHERE username = ?", [username]
        ).fetchall()
        row = row[0] if row else None
    except duckdb.Error:
        return {}
    if not row:
        return {}
    from havn.engine.auth import _decode_attributes

    return _decode_attributes(row[0])


def _default_project_dir() -> Path | None:
    """The served project, when this runs inside ``havn serve``.

    Governance reads ``@pii`` / ``@declassify`` from the project's model
    files. Only consulted when the server module is already loaded, so the
    engine never imports the server.
    """
    app = sys.modules.get("havn.server.app")
    return getattr(app, "PROJECT_DIR", None) if app is not None else None


class GovernedQueryError(Exception):
    """A query was refused or failed. ``status_code`` follows HTTP."""

    def __init__(self, status_code: int, message: str):
        super().__init__(message)
        self.status_code = status_code

    @property
    def does_not_fit(self) -> bool:
        """The SQL itself is wrong, such as a filter on a column that is not there, and nothing was refused to somebody."""
        from havn.engine.governance.rewrite import NotPlanned

        return self.status_code == 400 or isinstance(self.__cause__, NotPlanned)


@dataclass
class PreparedQuery:
    """SQL after validation and governance rewrites, plus what post-query masking still owes."""

    original_sql: str
    sql: str
    # havn.engine.governance.GovernedQuery: owes the post-query masking pass.
    governed: Any = None
    project_dir: Path | None = None


def prepare_governed_sql(
    conn: duckdb.DuckDBPyConnection,
    sql: str,
    identity: QueryIdentity,
    *,
    params: dict | list | None = None,
    project_dir: Path | None = None,
) -> PreparedQuery:
    """Validate ``sql`` as read-only and apply the governance rewrites for ``identity``.

    Raises :class:`GovernedQueryError` (400/403) when the SQL is not a
    single read-only statement, or reads governed data (masked columns,
    row-filtered tables) in a way governance cannot follow.
    """
    from havn.engine.governance import govern_query
    from havn.engine.listings import spell_out_tables
    from havn.engine.masking_rewriter import MaskedColumnAccessError
    from havn.engine.other_dialects import with_hint
    from havn.engine.sql_safety import ReadOnlyQueryError, validate_read_only_query
    from havn.engine.wizard import small_groups

    sql = spell_out_tables(sql)
    try:
        validate_read_only_query(sql, admin=identity.sees_internal(), conn=conn)
    except ReadOnlyQueryError as e:
        raise GovernedQueryError(e.status_code, with_hint(str(e), sql)) from e

    try:
        governed = govern_query(
            sql, identity.viewer(conn), conn,
            project_dir=project_dir or _default_project_dir(),
            params=params,
        )
    except MaskedColumnAccessError as e:  # GovernanceError included
        raise GovernedQueryError(403, str(e)) from e

    if identity.source in small_groups.FEEDS and small_groups.refused_in_feed(conn, project_dir or _default_project_dir(), identity.viewer(conn), sql):
        raise GovernedQueryError(403, small_groups.REFUSED)

    final_sql = governed.sql
    if final_sql != sql:
        # Validate what actually runs, not only what was sent.
        try:
            validate_read_only_query(final_sql, admin=identity.sees_internal(), conn=conn)
        except ReadOnlyQueryError as e:
            raise GovernedQueryError(e.status_code, str(e)) from e
    return PreparedQuery(original_sql=sql, sql=final_sql, governed=governed, project_dir=project_dir or _default_project_dir())


def apply_post_query_governance(
    prepared: PreparedQuery,
    columns: list[str],
    rows: list[list],
    identity: QueryIdentity,
    conn: duckdb.DuckDBPyConnection,
) -> list[list]:
    """Apply what the SQL rewrite could not: post-query masking by column name."""
    if prepared.governed is None:
        return rows
    return prepared.governed.post_mask(columns, rows, conn)


_WRAP_PREFIX = "SELECT * FROM ("


def _unwrap_error_context(message: str, wrapped: str, original: str) -> str:
    """Point DuckDB's ``LINE 1:`` excerpt at the SQL the user wrote.

    A failing query is reported against the paging wrapper, so the error
    quoted ``SELECT * FROM (`` in front of the user's own first line, and the
    caret under it was shifted by as much. Both are taken back out.

    SQL that does not parse is parsed again on its own: inside the wrapper an
    unfinished query is reported at the wrapper's closing parenthesis.
    """
    if wrapped == original or not wrapped.startswith(_WRAP_PREFIX):
        return message
    if message.startswith("Parser Error"):
        try:
            duckdb.extract_statements(original)
        except duckdb.ParserException as e:
            return str(e)
    lines = message.split("\n")
    out: list[str] = []
    i = 0
    while i < len(lines):
        m = re.match(r"^(LINE 1: )(.*)$", lines[i])
        if m and m.group(2).startswith(_WRAP_PREFIX):
            out.append(m.group(1) + m.group(2)[len(_WRAP_PREFIX):])
            nxt = lines[i + 1] if i + 1 < len(lines) else None
            # One caret (DuckDB 1.x) or one per character of the token (2.0).
            marker = nxt.strip() if nxt is not None else ""
            if marker and set(marker) == {"^"}:
                indent = len(nxt) - len(nxt.lstrip(" "))
                out.append(" " * max(len(m.group(1)), indent - len(_WRAP_PREFIX)) + marker)
                i += 2
                continue
            i += 1
            continue
        out.append(lines[i])
        i += 1
    return "\n".join(out)


def _own_words(message: str, prepared: PreparedQuery) -> str:
    """DuckDB's error without its ``LINE 1:`` excerpt, where the excerpt would quote a policy.

    A query that a mask or a row policy rewrote is reported against the
    rewritten SQL: the excerpt shows the row policy's filter or the mask's
    expression, and nothing the user wrote.
    """
    from havn.engine.other_dialects import with_hint
    from havn.engine.unbuilt import not_built_yet

    message = not_built_yet(message, prepared.original_sql, prepared.project_dir)
    governed = prepared.governed
    if governed is None or not (governed.filtered or governed.masking_rewritten):
        return with_hint(message, prepared.original_sql)
    out: list[str] = []
    skip_marker = False
    for line in message.split("\n"):
        if re.match(r"^LINE \d+: ", line):
            skip_marker = True
            continue
        if skip_marker and line.strip() and set(line.strip()) == {"^"}:
            skip_marker = False
            continue
        skip_marker = False
        out.append(line)
    return with_hint("\n".join(out).rstrip(), prepared.original_sql)


def _wrap_for_paging(sql: str, limit: int | None, offset: int, row_cap: int | None) -> tuple[str, int | None]:
    """Return (sql to run, effective limit) with paging and the server cap applied.

    The SQL asks for one row more than the effective limit, so the caller can
    tell "exactly that many rows" from "more rows than that" and only report
    ``truncated`` for the second.
    """
    from havn.engine.sql_safety import strip_sql_comments_and_strings

    from havn.engine.governance.rewrite import split_explain

    if split_explain(sql)[0]:
        return sql, None  # a plan is a few rows, and EXPLAIN cannot stand inside a subquery

    # Trailing newline before the closing paren so a query that ends with a
    # `-- line comment` can't swallow the wrapper.
    sql_clean = sql.strip().rstrip(";") + "\n"
    # A LIMIT inside a comment or a string is not a LIMIT clause: matching it
    # skipped the cap for `SELECT * FROM big -- TODO limit`.
    has_limit = bool(re.search(r"\bLIMIT\b", strip_sql_comments_and_strings(sql), re.IGNORECASE))
    if offset > 0 and limit is not None:
        return f"{_WRAP_PREFIX}{sql_clean}) AS _q OFFSET {int(offset)} LIMIT {int(limit) + 1}", limit
    if limit is not None:
        return f"{_WRAP_PREFIX}{sql_clean}) AS _q LIMIT {int(limit) + 1}", limit
    if not has_limit and row_cap:
        # Keep the caller's offset: dropping it here re-served page 1 to
        # clients paginating without an explicit limit.
        offset_clause = f"OFFSET {int(offset)} " if offset > 0 else ""
        return f"{_WRAP_PREFIX}{sql_clean}) AS _q {offset_clause}LIMIT {int(row_cap) + 1}", row_cap
    if offset > 0:
        return f"{_WRAP_PREFIX}{sql_clean}) AS _q OFFSET {int(offset)}", None
    return sql, None


@contextmanager
def read_only_execution(conn: duckdb.DuckDBPyConnection) -> Iterator[None]:
    """Run what is executed inside on ``conn`` as locked down as DuckDB allows per connection.

    The last line of defence behind ``validate_read_only_query``:

    * a ``READ ONLY`` transaction, so a write that slipped past the validator
      (DuckDB 2.0 runs INSERT/UPDATE/DELETE inside a CTE of a "SELECT") fails
      instead of changing the database. A caller's own open transaction is
      left alone: BEGIN inside it would abort it.
    * ``python_enable_replacements = false``, so a table name cannot resolve
      to a Python object in the server process.

    It does not stop ``COPY ... TO`` a file, temp tables, ``SET``, or table
    functions that write files or change instance settings
    (``enable_logging``, ``checkpoint()``): DuckDB applies its file-access
    switches (``enable_external_access``, ``allowed_directories``,
    ``lock_configuration``) to the whole database instance, irreversibly, and
    the server's read cursors share that instance with pipeline runs that
    must read and write files. Those are the validator's job.
    """
    from havn.engine.utils import in_transaction

    previous_replacements = None
    try:
        previous_replacements = conn.execute(
            "SELECT current_setting('python_enable_replacements')"
        ).fetchall()[0][0]
        conn.execute("SET python_enable_replacements = false")
    except duckdb.Error:
        previous_replacements = None
    owns = False
    try:
        if not in_transaction(conn):
            conn.execute("BEGIN TRANSACTION READ ONLY")
            owns = True
        yield
    finally:
        if owns:
            try:
                conn.execute("ROLLBACK")
            except Exception:
                pass
        if previous_replacements is not None:
            try:
                conn.execute(
                    f"SET python_enable_replacements = {'true' if previous_replacements else 'false'}"
                )
            except Exception:
                pass


@contextmanager
def watched(conn: duckdb.DuckDBPyConnection, username: str | None, timeout_s: float, label: str) -> Iterator[None]:
    """Run what is inside as a query: listed with what runs now, and stopped by Stop, by its time limit, or when whoever asked has left."""
    from havn.engine.resource_manager import current_task, get_resource_manager

    manager = get_resource_manager()
    late = threading.Event()

    def too_long() -> None:
        late.set()
        conn.interrupt()

    timer = threading.Timer(timeout_s, too_long)
    timer.daemon = True
    task = None
    try:
        with manager.acquire_sync("query", label, conn=conn), stopped_when_gone(conn):
            task = current_task()
            if task is not None:
                task.by = task.by or username
                manager.register_cancel(task.task_id, conn.interrupt)
            timer.start()
            yield
    except duckdb.InterruptException as e:
        if late.is_set():
            raise GovernedQueryError(TOO_LONG, f"Query exceeded {timeout_s}s timeout. Try adding filters or a LIMIT clause.") from e
        by = task.stopped_by if task is not None else None
        raise GovernedQueryError(STOPPED, "Query was cancelled" if gone() or not by else f"The query was stopped by {by}") from e
    finally:
        timer.cancel()


def run_governed_query(
    conn: duckdb.DuckDBPyConnection,
    sql: str,
    identity: QueryIdentity,
    *,
    params: dict | list | None = None,
    limit: int | None = None,
    offset: int = 0,
    timeout_s: float | None = None,
    row_cap: int | None = SERVER_ROW_CAP,
    task_label: str | None = None,
    project_dir: Path | None = None,
    hold: Callable[[str], str] | None = None,
) -> dict:
    """Run a read-only query as ``identity`` and return a JSON-ready result.

    Returns ``{columns, column_types, rows, row_count, truncated, offset,
    limit, duration_ms}``, and ``masked`` (``{column: method}``) when some are masked for them. ``params``
    binds ``$name`` (dict) or ``$1``/``?`` (list) placeholders; values are never spliced into the SQL. ``hold`` is
    havn's own change to the query once it has passed every check.

    Raises :class:`GovernedQueryError`: 400 for invalid or failing SQL,
    403 for masked-column access, ``STOPPED`` and ``TOO_LONG`` (engine/query_governor.py).
    """
    from havn.engine.query_governor import get_timeout_for_role
    from havn.engine.resource_manager import current_task, get_resource_manager
    from havn.engine.sql_safety import ReadOnlyQueryError, validate_read_only_query

    prepared = prepare_governed_sql(conn, sql, identity, params=params, project_dir=project_dir)
    wrapped, effective_limit = _wrap_for_paging(prepared.sql, limit, offset, row_cap)
    # What is fetched is capped even when the SQL was left unwrapped because
    # it has a LIMIT of its own: a LIMIT in a subquery or a CTE does not bound
    # the outer result, and fetchall() on that sent every row to the browser.
    fetch_cap = effective_limit if effective_limit is not None else row_cap
    if wrapped != prepared.sql:
        try:
            validate_read_only_query(wrapped, admin=identity.sees_internal(), conn=conn)
        except ReadOnlyQueryError as e:
            raise GovernedQueryError(e.status_code, str(e)) from e
    if hold is not None:
        wrapped = hold(wrapped)

    query_timeout = timeout_s if timeout_s is not None else get_timeout_for_role(identity.role)
    holder: dict = {}
    errors: list[BaseException] = []

    def _exec() -> None:
        try:
            with read_only_execution(conn):
                result = conn.execute(wrapped, params)
                description = result.description or []
                columns = [d[0] for d in description]
                column_types = [str(d[1]) for d in description]
                if fetch_cap is not None:
                    rows = result.fetchmany(fetch_cap + 1)
                else:
                    rows = result.fetchall()
                holder["columns"] = columns
                holder["column_types"] = column_types
                holder["rows"] = rows
        except BaseException as e:  # noqa: BLE001 - re-raised on the caller's thread
            errors.append(e)

    label = task_label or f"sql:{sql[:60]}"
    manager = get_resource_manager()
    t_start = time.monotonic()
    try:
        with manager.acquire_sync("query", label, conn=conn), stopped_when_gone(conn):
            task = current_task()
            if task is not None:
                task.by = task.by or identity.username
                manager.register_cancel(task.task_id, conn.interrupt)
            thread = threading.Thread(target=_exec, daemon=True, name="havn-governed-query")
            deadline = time.monotonic() + query_timeout
            if not gone():
                thread.start()
            while thread.is_alive() and (left := deadline - time.monotonic()) > 0:
                thread.join(timeout=min(left, 0.5))
                if gone():
                    # Again until it stops: an interrupt sent before the query had begun does nothing.
                    conn.interrupt()
            if gone():
                raise GovernedQueryError(STOPPED, "Query was cancelled")
            if thread.is_alive():
                try:
                    conn.interrupt()
                except Exception:
                    pass
                # The caller closes this cursor next, which DuckDB refuses while the query is still stopping.
                thread.join(timeout=5)
                raise GovernedQueryError(
                    TOO_LONG,
                    f"Query exceeded {query_timeout}s timeout. "
                    f"Try adding filters or a LIMIT clause.",
                )
    except GovernedQueryError:
        raise
    except duckdb.InterruptException as e:
        raise GovernedQueryError(STOPPED, f"Query was cancelled: {e}") from e
    duration_ms = int((time.monotonic() - t_start) * 1000)

    if errors:
        err = errors[0]
        if isinstance(err, ReadOnlyQueryError):
            raise GovernedQueryError(err.status_code, str(err)) from err
        if isinstance(err, GovernedQueryError):
            raise err
        if _broken_off(err):
            by = task.stopped_by if task is not None else None
            raise GovernedQueryError(STOPPED, "The query was stopped" + (f" by {by}" if by else "")) from err
        raise GovernedQueryError(
            400, _own_words(_unwrap_error_context(str(err), wrapped, prepared.sql), prepared),
        ) from err

    columns = holder["columns"]
    raw_rows = holder["rows"]
    # One row past the cap was asked for; its presence is what "truncated"
    # means. A result of exactly `limit` rows used to be reported as capped.
    truncated = fetch_cap is not None and len(raw_rows) > fetch_cap
    if truncated:
        raw_rows = raw_rows[:fetch_cap]
    rows = [[serialize_value(v) for v in row] for row in raw_rows]
    rows = apply_post_query_governance(prepared, columns, rows, identity, conn)
    return {
        "columns": columns,
        "column_types": holder["column_types"],
        "rows": rows,
        "row_count": len(rows),
        "truncated": truncated,
        "offset": offset,
        "limit": effective_limit,
        "duration_ms": duration_ms,
        **({"masked": hidden} if (hidden := prepared.governed.hidden(columns, conn) if prepared.governed else {}) else {}),
    }


def _broken_off(e: Exception) -> bool:
    """Whether ``e`` says the query was interrupted. DuckDB 1.5 says it in another error when the rows are being fetched."""
    return isinstance(e, duckdb.InterruptException) or (
        isinstance(e, duckdb.InvalidInputException) and str(e).rstrip().endswith("INTERRUPT Error: Interrupted!"))


class GovernedCursor:
    """An open, governed result that is read in batches.

    For a caller that sends rows on as they arrive (the PostgreSQL endpoint)
    instead of holding the whole result. Values are the Python objects DuckDB
    returns, not the JSON-ready ones of :func:`run_governed_query`.
    """

    def __init__(self, conn: duckdb.DuckDBPyConnection, prepared: PreparedQuery,
                 identity: QueryIdentity, timeout_s: float):
        self._conn = conn
        self._prepared = prepared
        self._identity = identity
        self._timeout_s = timeout_s
        self._left = float(timeout_s)
        self._timed_out = False
        self.columns: list[str] = []
        self.column_types: list[str] = []
        self.row_count = 0

    @property
    def post_masked(self) -> bool:
        """Whether a value may have been replaced after the query, so it need not match its column's type."""
        governed = self._prepared.governed
        return governed is not None and governed.needs_post_mask

    def _expire(self) -> None:
        self._timed_out = True
        try:
            self._conn.interrupt()
        except Exception:
            pass

    def _too_long(self) -> GovernedQueryError:
        return GovernedQueryError(
            TOO_LONG, f"Query exceeded {self._timeout_s}s timeout. Try adding filters or a LIMIT clause.")

    def _guarded(self, call):
        """Run one call into DuckDB under the timeout.

        The timeout is for the warehouse's own time over the whole statement,
        every batch counted, as it is for a query whose result is held whole.
        The time a reader takes between batches does not count against it.
        """
        if self._left <= 0:
            raise self._too_long()
        timer = threading.Timer(self._left, self._expire)
        timer.daemon = True
        started = time.monotonic()
        timer.start()
        try:
            return call()
        except duckdb.Error as e:
            if _broken_off(e):
                raise (self._too_long() if self._timed_out else GovernedQueryError(STOPPED, "Query was cancelled")) from e
            raise GovernedQueryError(400, _own_words(str(e), self._prepared)) from e
        finally:
            timer.cancel()
            self._left -= time.monotonic() - started

    def _open(self, params) -> None:
        result = self._guarded(lambda: self._conn.execute(self._prepared.sql, params))
        description = result.description or []
        self.columns = [d[0] for d in description]
        self.column_types = [str(d[1]) for d in description]

    def fetch(self, size: int) -> list[list]:
        """The next ``size`` rows at most; an empty list when the result is read."""
        rows = self._guarded(lambda: self._conn.fetchmany(size))
        if not rows:
            return []
        self.row_count += len(rows)
        out = [list(r) for r in rows]
        if self.post_masked:
            out = apply_post_query_governance(self._prepared, self.columns, out, self._identity, self._conn)
        return out

    def cancel(self) -> None:
        """Stop the query from another thread."""
        try:
            self._conn.interrupt()
        except Exception:
            pass


@contextmanager
def open_governed_cursor(
    conn: duckdb.DuckDBPyConnection,
    sql: str,
    identity: QueryIdentity,
    *,
    params: dict | list | None = None,
    timeout_s: float | None = None,
    task_label: str | None = None,
    project_dir: Path | None = None,
) -> Iterator[GovernedCursor]:
    """Run a read-only query as ``identity`` and hand back its rows in batches.

    The same validation, governance rewrites, read-only transaction, resource
    slot and post-query masking as :func:`run_governed_query`, without the row
    cap: the caller reads as far as it wants and the result is never held
    whole. ``conn`` is busy until the block is left.

    Raises :class:`GovernedQueryError` as :func:`run_governed_query` does.
    """
    from havn.engine.query_governor import get_timeout_for_role
    from havn.engine.resource_manager import current_task, get_resource_manager

    prepared = prepare_governed_sql(conn, sql, identity, params=params, project_dir=project_dir)
    query_timeout = timeout_s if timeout_s is not None else get_timeout_for_role(identity.role)
    cursor = GovernedCursor(conn, prepared, identity, query_timeout)
    manager = get_resource_manager()
    with manager.acquire_sync("query", task_label or f"sql:{sql[:60]}", conn=conn):
        task = current_task()
        if task is not None:
            task.by = task.by or identity.username
            manager.register_cancel(task.task_id, conn.interrupt)
        with read_only_execution(conn):
            cursor._open(params)
            yield cursor


def describe_governed_query(
    conn: duckdb.DuckDBPyConnection,
    sql: str,
    identity: QueryIdentity,
    *,
    params: dict | list | None = None,
    project_dir: Path | None = None,
) -> tuple[list[str], list[str], bool]:
    """``(columns, column_types, post_masked)`` of a query's result, without running it.

    What is described is the SQL as it would run for ``identity``, so a query
    that would be refused is refused here too.
    """
    prepared = prepare_governed_sql(conn, sql, identity, params=params, project_dir=project_dir)
    try:
        with read_only_execution(conn):
            rows = conn.execute("DESCRIBE " + prepared.sql.strip().rstrip(";"), params).fetchall()
    except duckdb.Error as e:
        raise GovernedQueryError(400, _own_words(str(e), prepared)) from e
    governed = prepared.governed
    return [r[0] for r in rows], [str(r[1]) for r in rows], bool(governed is not None and governed.needs_post_mask)
