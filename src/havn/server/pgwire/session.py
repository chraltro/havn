"""One PostgreSQL client connection: sign-in, then statements in and results out.

The protocol is PostgreSQL's frontend/backend protocol, version 3.0: the
simple query flow (``Q``) and the extended one (Parse, Bind, Describe,
Execute, Close, Flush, Sync) with results in text or binary form. What a
statement does is decided by ``statements.py``; this module carries it out
and speaks the wire format.
"""

from __future__ import annotations

import contextlib
import ipaddress
import logging
import secrets
import select
import socket
import ssl
import struct
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable

import duckdb

from havn.engine.audit import query_text
from havn.engine.governed_query import GovernedQueryError, QueryIdentity
from havn.engine.query_governor import STOPPED, TOO_LONG
from havn.server.pgwire import catalog as cat
from havn.server.pgwire import pgtypes
from havn.server.pgwire.statements import (
    FEATURE_NOT_SUPPORTED,
    MAX_STATEMENTS,
    PgError,
    Plan,
    SessionInfo,
    check_length,
    plan_statement,
    split_statements,
)

logger = logging.getLogger("havn.server.pgwire")

PROTOCOL_3 = 196608
SSL_REQUEST = 80877103
GSSENC_REQUEST = 80877104
CANCEL_REQUEST = 80877102
MAX_STARTUP = 10_000
MAX_MESSAGE = 8 * 1024 * 1024
FETCH_BATCH = 2000
FLUSH_AT = 256 * 1024
CATALOG_TIMEOUT_S = 15.0
# What a catalog query may hand back. The rows of one are held in memory here, outside DuckDB's own limit.
CATALOG_MAX_ROWS = 200_000
CATALOG_MAX_BYTES = 32 * 1024 * 1024
# What one connection may keep on the server between messages.
MAX_NAME = 128                             # bytes of a user or a database name at sign-in
MAX_PREPARED = 512                         # prepared statements
MAX_PREPARED_CHARS = 8 * 1024 * 1024       # ... and their text in all
MAX_PORTALS = 64                           # bound statements
MAX_BOUND_BYTES = 16 * 1024 * 1024         # ... and their parameters in all
# How long finding a statement's columns may take: DuckDB works out constant expressions while it looks.
DESCRIBE_TIMEOUT_S = 30.0

_pack = struct.pack
_PROXY_V2 = b"\r\n\r\n\x00\r\nQUIT\n"


def _weight(value) -> int:
    """About how many bytes a value from the catalog database takes on the server."""
    if value is None:
        return 0
    if isinstance(value, (str, bytes)):
        return 40 + len(value)
    if isinstance(value, (list, tuple)):
        return 56 + sum(_weight(v) for v in value)
    if isinstance(value, dict):
        return 64 + sum(_weight(k) + _weight(v) for k, v in value.items())
    return 28


class Disconnect(Exception):
    """The client went away, or sent something that ends the connection."""


@dataclass
class Field:
    name: str
    oid: int
    typmod: int = -1


class Result:
    """What a statement produced: columns, then rows in batches, then a tag."""

    fields: list[Field] = []
    tag: str = ""

    def fetch(self, size: int) -> list:
        return []

    def close(self) -> None:
        pass


class RowsResult(Result):
    """Rows that are already in memory."""

    def __init__(self, fields: list[Field], rows: list, tag: str | None = None, weight: int = 0):
        self.fields = fields
        self._rows = rows
        self._at = 0
        self._tag = tag
        self.weight = weight
        self.opened = time.monotonic()

    @property
    def tag(self) -> str:  # type: ignore[override]
        return self._tag if self._tag is not None else f"SELECT {self._at}"

    def fetch(self, size: int) -> list:
        chunk = self._rows[self._at:self._at + size]
        self._at += len(chunk)
        return chunk

    def close(self) -> None:
        self._rows, self.weight = [], 0


class CursorResult(Result):
    """Rows read from the warehouse as they are sent on."""

    def __init__(self, stack: contextlib.ExitStack, cursor, fields: list[Field], conn=None):
        self._stack = stack
        self._cursor = cursor
        self.fields = fields
        self.conn = conn
        self.opened = time.monotonic()

    @property
    def tag(self) -> str:  # type: ignore[override]
        return f"SELECT {self._cursor.row_count}"

    def fetch(self, size: int) -> list:
        return self._cursor.fetch(size)

    def close(self) -> None:
        self._stack.close()


def fields_for(columns: list[str], duck_types: list[str], as_text: bool = False) -> list[Field]:
    out = []
    for name, kind in zip(columns, duck_types):
        oid, typmod = (pgtypes.TEXT, -1) if as_text else pgtypes.pg_type_of(kind)
        out.append(Field(name, oid, typmod))
    return out


@dataclass
class Prepared:
    sql: str
    plan: Plan | None            # None: an empty statement
    param_oids: list[int]
    fields: list[Field] | None = None      # filled by Describe
    described: bool = False


@dataclass
class Portal:
    prepared: Prepared
    params: list[Any]
    formats: list[int]
    size: int = 0                # bytes of the message that bound it
    result: Result | None = None
    encoders: list[Callable[[Any], bytes]] | None = None
    done: bool = False
    pending: list = field(default_factory=list)
    touched: float = field(default_factory=time.monotonic)   # when rows were last asked for


class Backend:
    """What a session needs from the server it belongs to."""

    auth_enabled: bool = True
    project_dir = None

    def login(self, username: str, password: str, client: str, *, shared_address: bool = False) -> dict | None:
        """The user dict for a correct password, None for a wrong one. PgError when refused.

        ``shared_address`` says ``client`` is a proxy's address, not the person's.
        """
        raise NotImplementedError

    def local_user(self) -> dict:
        return {"username": "local", "role": "admin", "display_name": "Local User"}

    def current_user(self, user: dict) -> dict | None:
        """``user`` as the server has them now. None when the account is gone or its password changed."""
        return user

    @contextlib.contextmanager
    def cursor(self):
        """A read cursor on the warehouse."""
        raise NotImplementedError
        yield  # pragma: no cover

    def catalog(self, database: str, identity: QueryIdentity | None = None) -> cat.Catalog:
        raise NotImplementedError

    def audit(self, user: str, action: str, resource: str, detail: str | None, client: str | None) -> None:
        pass


_ERROR_STATES = (
    ("Parser Error", "42601"),
    ("Catalog Error: Table", "42P01"),
    ("Catalog Error: Schema", "3F000"),
    ("Catalog Error: Scalar Function", "42883"),
    ("Catalog Error", "42704"),
    ("Binder Error: Referenced column", "42703"),
    ("Binder Error", "42804"),
    ("Conversion Error", "22P02"),
    ("Out of Range Error", "22003"),
    ("Invalid Input Error", "22023"),
    ("Not implemented Error", "0A000"),
)


def error_for(e: Exception) -> PgError:
    """Any failure as the PostgreSQL error the client is told."""
    if isinstance(e, PgError):
        return e
    if isinstance(e, GovernedQueryError):
        text = str(e)
        if e.status_code == 403:
            return PgError("42501", text)
        if e.status_code in (STOPPED, TOO_LONG):
            return PgError("57014", "canceling statement due to user request" if text == "Query was cancelled"
                           else text)
        for prefix, state in _ERROR_STATES:
            if text.startswith(prefix):
                return PgError(state, text)
        return PgError("42000", text)
    if isinstance(e, duckdb.InterruptException):
        return PgError("57014", "canceling statement due to user request")
    if isinstance(e, duckdb.Error):
        text = str(e)
        for prefix, state in _ERROR_STATES:
            if text.startswith(prefix):
                return PgError(state, text)
        return PgError("42000", text)
    if isinstance(e, pgtypes.ParameterError):
        return PgError("22P02", str(e))
    if isinstance(e, (struct.error, IndexError, OverflowError, UnicodeDecodeError)):
        # A message that does not hold what its kind says it does. The client's doing: no stack trace.
        logger.debug("Malformed message on a PostgreSQL connection", exc_info=True)
        return PgError("08P01", "malformed message")
    logger.exception("Unexpected error on a PostgreSQL connection")
    return PgError("XX000", "internal error")


class _TimeLimit:
    """Interrupts a DuckDB connection when its time is up, and again until the work has stopped.

    One interrupt is not enough: DuckDB forgets it when the next statement
    starts, and a piece of work that does not look for it runs on to its end.
    """

    def __init__(self, target, seconds: float):
        self._target = target
        self._seconds = seconds
        self._done = threading.Event()
        self._thread = threading.Thread(target=self._watch, daemon=True, name="havn-postgres-limit")
        self.expired = False

    def _watch(self) -> None:
        if self._done.wait(self._seconds):
            return
        self.expired = True
        while True:
            with contextlib.suppress(Exception):
                self._target.interrupt()
            if self._done.wait(0.05):
                return

    def __enter__(self) -> "_TimeLimit":
        self._thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self._done.set()
        # Not before the watcher has stopped: its last interrupt must not land on the next query.
        self._thread.join()


def _hung_up(sock: socket.socket) -> bool:
    """Whether the other end has closed the connection, without reading from it."""
    try:
        if hasattr(select, "poll") and hasattr(select, "POLLRDHUP"):
            watch = select.poll()
            watch.register(sock.fileno(), select.POLLRDHUP)
            return any(event & (select.POLLRDHUP | select.POLLHUP | select.POLLERR | select.POLLNVAL)
                       for _, event in watch.poll(0))
        if hasattr(socket, "MSG_DONTWAIT") and type(sock) is socket.socket:
            return sock.recv(1, socket.MSG_PEEK | socket.MSG_DONTWAIT) == b""
    except (BlockingIOError, InterruptedError):
        return False
    except (OSError, ValueError):
        return True
    return False


class _Watch:
    """Stops the work on a connection when the client asks, or has hung up and waits for nothing.

    It interrupts again until the block is left. One interrupt is lost when it
    comes before the statement has reached DuckDB, which forgets it at the
    start of the next statement. And without the look at the socket, a query
    whose client is gone runs on to its end or its time limit, and holds one
    of the user's places for running queries until then.
    """

    EVERY = 0.5

    def __init__(self, sock: socket.socket, target):
        self._sock = sock
        self._target = target
        self._done = threading.Event()
        self._wake = threading.Event()
        self._thread = threading.Thread(target=self._watch, daemon=True, name="havn-postgres-watch")
        self.asked = False
        self.gone = False

    def stop_work(self) -> None:
        self.asked = True
        with contextlib.suppress(Exception):
            self._target.interrupt()
        self._wake.set()

    def _watch(self) -> None:
        while not self.asked:
            self._wake.wait(self.EVERY)
            if self._done.is_set():
                return
            if not self.asked and _hung_up(self._sock):
                self.gone = True
                break
        while not self._done.wait(0.05):
            with contextlib.suppress(Exception):
                self._target.interrupt()

    def __enter__(self) -> "_Watch":
        self._thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self._done.set()
        self._wake.set()
        # Not before the watcher has stopped: its last interrupt must not land on the next query.
        self._thread.join()


class Session:
    """The life of one connection. ``run()`` returns when it is over."""

    def __init__(self, sock: socket.socket, client: str, backend: Backend, *,
                 tls_context: ssl.SSLContext | None, allow_plain: bool, registry=None,
                 behind_proxy: bool = False, proxy_protocol: bool = False,
                 login_timeout: float = 15.0, idle_timeout: float | None = None, write_timeout: float = 60.0,
                 open_result_timeout: float = 120.0, result_max_seconds: float = 1800.0,
                 user_check_interval: float = 1.0):
        self._sock = sock
        self._hung_up = False
        self._client = client
        self._backend = backend
        self._tls_context = tls_context
        self._allow_plain = allow_plain
        self._registry = registry
        self.on_signed_in: Callable[[], None] | None = None
        # A trusted proxy that is said to send one opens with a PROXY protocol header
        # that names the real client. Where it is not said to, no header is read:
        # the first bytes would be the client's own, who could name any address.
        self._behind_proxy = behind_proxy and proxy_protocol
        self._client_named = not behind_proxy
        self._login_timeout = login_timeout
        self._idle_timeout = idle_timeout
        # How long a result that is only partly read may wait for the client to ask for more.
        self._open_result_timeout = open_result_timeout
        # How long one result may stay open in all, however steadily the client reads it.
        self._result_max_seconds = result_max_seconds
        # How often the account is looked up again: a removed or demoted user loses an open connection too.
        self._user_check_interval = user_check_interval
        self._user_checked = 0.0
        # Until sign-in is over, the whole of it has this long, not each read.
        self._deadline: float | None = None
        self._write_timeout = write_timeout
        self._read_timeout: float | None = login_timeout
        self._in = bytearray()
        self._out = bytearray()
        self._tls = False
        self.pid = 0
        self.secret = secrets.randbits(31)
        self.user: dict | None = None
        self.info = SessionInfo("", "havn")
        self._identity: QueryIdentity | None = None
        self._tx = "I"
        self._prepared: dict[str, Prepared] = {}
        self._portals: dict[str, Portal] = {}
        self._skip = False
        self._busy = None            # the watch over the DuckDB cursor this connection waits on, for a cancel request
        self._answering = False      # whether a message is being carried out, so a cancel request is about something
        self._cancel_asked = False   # a cancel request that came before the statement had reached DuckDB
        self._lock = threading.Lock()

    # -- bytes -------------------------------------------------------------

    def _read(self, n: int) -> bytes:
        while len(self._in) < n:
            if self._deadline is not None:
                left = self._deadline - time.monotonic()
                if left <= 0:
                    raise Disconnect("sign-in took too long")
                with contextlib.suppress(OSError):
                    self._sock.settimeout(left)
            try:
                chunk = self._sock.recv(65536)
            except (OSError, ssl.SSLError) as e:
                raise Disconnect(str(e)) from e
            if not chunk:
                raise Disconnect("closed")
            self._in += chunk
        data = bytes(self._in[:n])
        del self._in[:n]
        return data

    def _send(self, kind: bytes, body: bytes = b"") -> None:
        self._out += kind + _pack(">i", len(body) + 4) + body
        if len(self._out) >= FLUSH_AT:
            self._flush()

    def _flush(self) -> None:
        if not self._out:
            return
        try:
            # A client that stops reading must not hold a query open for ever.
            self._sock.settimeout(self._write_timeout)
            self._sock.sendall(self._out)
            if self._deadline is None:
                self._sock.settimeout(self._read_timeout)
        except (OSError, ssl.SSLError) as e:
            raise Disconnect(str(e)) from e
        finally:
            self._out.clear()

    def _error(self, e: PgError) -> None:
        body = b"S" + e.severity.encode() + b"\x00V" + e.severity.encode() + b"\x00C" + e.sqlstate.encode() \
            + b"\x00M" + e.message.encode("utf-8", "replace") + b"\x00"
        if e.hint:
            body += b"H" + e.hint.encode("utf-8", "replace") + b"\x00"
        self._send(b"E", body + b"\x00")

    def _ready(self) -> None:
        self._end_answer()
        self._send(b"Z", self._tx.encode())
        self._flush()

    def _status(self, name: str, value: str) -> None:
        self._send(b"S", name.encode() + b"\x00" + value.encode("utf-8") + b"\x00")

    def _complete(self, tag: str) -> None:
        self._send(b"C", tag.encode() + b"\x00")

    def _row_description(self, fields: list[Field], formats: list[int] | None = None) -> None:
        body = _pack(">h", len(fields))
        for i, f in enumerate(fields):
            code = _format_of(formats, i, f.oid) if formats is not None else 0
            body += f.name.encode("utf-8") + b"\x00" + _pack(
                ">ihihih", 0, 0, f.oid, pgtypes.type_length(f.oid), f.typmod, code)
        self._send(b"T", body)

    # -- start -------------------------------------------------------------

    def hang_up(self) -> None:
        """End the connection from another thread: whatever the session waits for on it ends.

        By the socket the session has now, which after a TLS handshake is not the
        one it was given: that one is emptied when it is wrapped.
        """
        self._hung_up = True
        with contextlib.suppress(OSError, ValueError):
            self._sock.shutdown(socket.SHUT_RDWR)

    def run(self) -> None:
        try:
            self._sock.settimeout(self._login_timeout)
            self._deadline = time.monotonic() + self._login_timeout
            if not self._startup():
                return
            self._deadline = None
            self._user_checked = time.monotonic()
            self._read_timeout = self._idle_timeout
            self._sock.settimeout(self._idle_timeout)
            self._serve()
        except Disconnect:
            pass
        except Exception:
            logger.exception("PostgreSQL connection from %s failed", self._client)
        finally:
            self._close_all()
            if self._registry is not None:
                self._registry.remove(self)
            with contextlib.suppress(Exception):
                self._sock.close()

    def _fatal(self, sqlstate: str, message: str) -> bool:
        self._error(PgError(sqlstate, message, severity="FATAL"))
        with contextlib.suppress(Disconnect):
            self._flush()
        return False

    def _proxy_header(self) -> None:
        """Read a PROXY protocol header (version 1 or 2), when the connection starts with one."""
        head = self._read(8)
        if head[:6] == b"PROXY ":
            line = bytearray(head)
            while not line.endswith(b"\r\n"):
                if len(line) > 107:
                    raise Disconnect("bad PROXY header")
                line += self._read(1)
            parts = line.decode("ascii", "replace").split()
            if len(parts) >= 3 and parts[1] in ("TCP4", "TCP6"):
                try:
                    named = str(ipaddress.ip_address(parts[2]))
                except ValueError as e:
                    raise Disconnect("bad PROXY header") from e
                self._client, self._client_named = named, True
            return
        if head == _PROXY_V2[:8]:
            rest = self._read(8)
            if rest[:4] != _PROXY_V2[8:]:
                raise Disconnect("bad PROXY header")
            command, family, length = rest[4], rest[5], struct.unpack(">H", rest[6:8])[0]
            body = self._read(length)
            if command & 0x0F == 1:
                if family >> 4 == 1 and length >= 12:
                    self._client, self._client_named = socket.inet_ntop(socket.AF_INET, body[:4]), True
                elif family >> 4 == 2 and length >= 36:
                    self._client, self._client_named = socket.inet_ntop(socket.AF_INET6, body[:16]), True
            return
        self._in[:0] = head

    def _startup(self) -> bool:
        if self._behind_proxy:
            self._proxy_header()
        while True:
            length = struct.unpack(">i", self._read(4))[0]
            if length < 8 or length > MAX_STARTUP:
                return False
            body = self._read(length - 4)
            code = struct.unpack(">i", body[:4])[0]
            if code == SSL_REQUEST:
                if self._tls or self._tls_context is None:
                    self._sock.sendall(b"N")
                    continue
                if self._in:
                    # Bytes sent before the handshake would be read as if they came after it.
                    return False
                self._sock.sendall(b"S")
                try:
                    self._sock.settimeout(max(0.1, (self._deadline or 0) - time.monotonic()) if self._deadline
                                          else self._login_timeout)
                    # The handshake as a step of its own, so that the socket to hang up on is
                    # the wrapped one while it lasts too.
                    self._sock = self._tls_context.wrap_socket(self._sock, server_side=True,
                                                               do_handshake_on_connect=False)
                    if self._hung_up:
                        raise Disconnect("closed to make room")
                    self._sock.do_handshake()
                except (OSError, ssl.SSLError) as e:
                    raise Disconnect(str(e)) from e
                if self._hung_up:
                    raise Disconnect("closed to make room")
                self._tls = True
                continue
            if code == GSSENC_REQUEST:
                self._sock.sendall(b"N")
                continue
            if code == CANCEL_REQUEST:
                if len(body) >= 12 and self._registry is not None:
                    pid, secret = struct.unpack(">ii", body[4:12])
                    self._registry.cancel(pid, secret, self._client)
                return False
            break
        if code >> 16 != 3:
            return self._fatal("0A000", "unsupported frontend protocol; havn speaks version 3.0")
        params = _startup_params(body[4:])
        if code & 0xFFFF or any(k.startswith("_pq_.") for k in params):
            unknown = [k for k in params if k.startswith("_pq_.")]
            note = _pack(">ii", PROTOCOL_3, len(unknown)) + b"".join(k.encode() + b"\x00" for k in unknown)
            self._send(b"v", note)
        if not self._tls and not self._allow_plain:
            return self._fatal("28000", "this server takes encrypted connections only: turn SSL on")
        username = params.get("user") or ""
        if not username:
            return self._fatal("28000", "no user name given")
        database = params.get("database") or username
        if len(username.encode()) > MAX_NAME or len(database.encode()) > MAX_NAME:
            return self._fatal("28000", "the user name or the database name is too long")
        if "replication" in params:
            return self._fatal("0A000", "replication connections are not supported")
        if (params.get("client_encoding") or "UTF8").replace("-", "").replace("_", "").upper() not in (
                "UTF8", "UNICODE", "SQLASCII"):
            return self._fatal("22023", "client_encoding must be UTF8")

        if self._backend.auth_enabled:
            self._send(b"R", _pack(">i", 3))
            self._flush()
            kind = self._read(1)
            length = struct.unpack(">i", self._read(4))[0]
            if kind != b"p" or length < 5 or length > MAX_STARTUP:
                return False
            password = self._read(length - 4).split(b"\x00", 1)[0].decode("utf-8", "replace")
            try:
                user = self._backend.login(username, password, self._client,
                                           shared_address=not self._client_named)
            except PgError as e:
                e.severity = "FATAL"
                self._error(e)
                self._flush()
                return False
            if user is None:
                return self._fatal("28P01", f'password authentication failed for user "{username}"')
        else:
            user = self._backend.local_user()
        from havn.engine.auth import has_permission

        if not has_permission(str(user.get("role")), "read"):
            return self._fatal("42501", "this user may not read the warehouse")
        self.user = user
        self._identity = QueryIdentity.from_user(user, source="postgres")
        self.info = SessionInfo(str(user["username"]), database, self.pid,
                                cat.settings(database, str(user["username"])))
        for name in ("application_name", "TimeZone", "extra_float_digits", "search_path"):
            if params.get(name):
                self.info.settings[name.lower()] = params[name]
        if self._registry is not None:
            try:
                self._registry.add(self)
            except PgError as e:
                e.severity = "FATAL"
                self._error(e)
                self._flush()
                return False
            self.info.pid = self.pid

        if self.on_signed_in is not None:
            self.on_signed_in()
        self._send(b"R", _pack(">i", 0))
        settings = self.info.settings
        for name, key in (("server_version", "server_version"), ("server_encoding", "server_encoding"),
                          ("client_encoding", "client_encoding"), ("application_name", "application_name"),
                          ("DateStyle", "datestyle"), ("IntervalStyle", "intervalstyle"),
                          ("TimeZone", "timezone"), ("integer_datetimes", "integer_datetimes"),
                          ("standard_conforming_strings", "standard_conforming_strings"),
                          ("is_superuser", "is_superuser"), ("session_authorization", "session_authorization"),
                          ("default_transaction_read_only", "default_transaction_read_only"),
                          ("in_hot_standby", "in_hot_standby")):
            self._status(name, settings[key])
        self._send(b"K", _pack(">ii", self.pid, self.secret))
        self._ready()
        return True

    # -- statements --------------------------------------------------------

    def _open_results(self) -> list[tuple[str, Portal]]:
        return [(name, p) for name, p in self._portals.items()
                if isinstance(p.result, (CursorResult, RowsResult)) and not p.done]

    def _result_expiry(self, portal: Portal) -> float:
        """When ``portal``'s open result is closed: left unread for too long, or open for too long in all."""
        return min(portal.touched + self._open_result_timeout, portal.result.opened + self._result_max_seconds)

    def _expire_results(self) -> None:
        now = time.monotonic()
        for name, portal in self._open_results():
            if self._result_expiry(portal) <= now:
                self._close_portal(name)

    def _await_message(self) -> None:
        """Wait for the next message. A result left half read is closed when its time is up.

        An open result holds a connection to the warehouse and one of the
        server's few places for a running query. A client that fetches a few
        rows and then says nothing, or only says it is still there, would
        keep both for as long as it liked.
        """
        while not self._in:
            waiting = self._open_results()
            if not waiting:
                return
            left = min(self._result_expiry(p) for _, p in waiting) - time.monotonic()
            if left <= 0:
                self._expire_results()
                continue
            self._sock.settimeout(left)
            try:
                chunk = self._sock.recv(65536)
            except TimeoutError:
                continue
            except (OSError, ssl.SSLError) as e:
                raise Disconnect(str(e)) from e
            finally:
                with contextlib.suppress(OSError):
                    self._sock.settimeout(self._read_timeout)
            if not chunk:
                raise Disconnect("closed")
            self._in += chunk
        self._expire_results()

    def _check_user(self) -> None:
        """Look the account up again, at most once in a while; end the connection when it may no longer read."""
        now = time.monotonic()
        if self.user is None or now - self._user_checked < self._user_check_interval:
            return
        self._user_checked = now
        try:
            fresh = self._backend.current_user(self.user)
        except Exception:
            # No warehouse to ask: the statement that follows says so.
            logger.debug("Could not look up the user of a PostgreSQL connection", exc_info=True)
            return
        from havn.engine.auth import has_permission

        if fresh is None or not has_permission(str(fresh.get("role")), "read"):
            self._close_all()
            self._fatal("57P01", "terminating connection: this account was removed, or its password or role changed")
            raise Disconnect("account changed")
        if fresh != self.user:
            # What is open was opened with the rights the account had before.
            self._close_portals()
            self.user = fresh
            self._identity = QueryIdentity.from_user(fresh, source="postgres")

    def _serve(self) -> None:
        while True:
            self._answers(False)
            self._await_message()
            kind = self._read(1)
            length = struct.unpack(">i", self._read(4))[0]
            if length < 4 or length > MAX_MESSAGE:
                raise Disconnect("message too long")
            body = self._read(length - 4)
            self._answers(True)
            if kind == b"X":
                return
            if kind == b"Q":
                self._simple(_cstr(body)[0])
                continue
            if kind == b"S":
                self._skip = False
                if self._tx == "I":
                    self._close_portals()
                self._ready()
                continue
            if kind == b"H":
                self._flush()
                continue
            if self._skip:
                continue
            try:
                if kind == b"P":
                    self._parse(body)
                elif kind == b"B":
                    self._bind(body)
                elif kind == b"D":
                    self._describe(body)
                elif kind == b"E":
                    self._execute(body)
                elif kind == b"C":
                    self._close(body)
                elif kind in (b"d", b"c", b"f"):
                    raise PgError(FEATURE_NOT_SUPPORTED, "COPY is not supported over this connection")
                elif kind == b"F":
                    raise PgError(FEATURE_NOT_SUPPORTED, "function calls are not supported over this connection")
                else:
                    raise PgError("08P01", f"unknown message type {kind!r}")
            except Disconnect:
                raise
            except Exception as e:  # noqa: BLE001 - every failure is reported to the client
                self._fail(e)
                self._skip = True

    def _fail(self, e: Exception) -> None:
        if self._tx == "T":
            self._tx = "E"
        self._error(error_for(e))

    def _guard_aborted(self, plan: Plan) -> None:
        if self._tx == "E" and not (plan.action and plan.action[0] in ("commit", "rollback", "rollback_to")):
            raise PgError("25P02", "current transaction is aborted, commands ignored until end of transaction block")

    def _plan(self, sql: str) -> Plan:
        return plan_statement(sql, self.info)

    def _simple(self, sql: str) -> None:
        self._close_portal("")
        self._prepared.pop("", None)
        try:
            check_length(sql)
            statements = split_statements(sql)
            if len(statements) > MAX_STATEMENTS:
                raise PgError("54000", f"too many statements in one message (the limit is {MAX_STATEMENTS})")
        except Exception as e:  # noqa: BLE001
            self._fail(e)
            self._ready()
            return
        if not statements:
            self._send(b"I")
            self._ready()
            return
        for statement in statements:
            result = None
            try:
                plan = self._plan(statement)
                self._guard_aborted(plan)
                result = self._run(plan, [])
                if plan.kind == "empty":
                    self._send(b"I")
                    continue
                if result.fields:
                    self._row_description(result.fields)
                    encoders = [pgtypes.cell_encoder(f.oid, False) for f in result.fields]
                    self._stream(result, encoders, 0)
                self._complete(result.tag)
            except Disconnect:
                raise
            except Exception as e:  # noqa: BLE001
                self._fail(e)
                break
            finally:
                if result is not None:
                    self._finish(result)
        self._ready()

    def _stream(self, result: Result, encoders, limit: int, portal: Portal | None = None) -> bool:
        """Send rows; True when the result is read to its end, False when ``limit`` rows were sent first."""
        sent = 0
        closes_at = result.opened + self._result_max_seconds if isinstance(result, CursorResult) else None
        with self._cancellable(getattr(result, "conn", None)):
            while True:
                if closes_at is not None and time.monotonic() > closes_at:
                    raise PgError("57014", "canceling statement: its result was open for too long")
                if portal is not None and portal.pending:
                    rows, portal.pending = portal.pending, []
                else:
                    rows = result.fetch(FETCH_BATCH)
                if not rows:
                    return True
                if limit and sent + len(rows) > limit:
                    keep = limit - sent
                    if portal is not None:
                        portal.pending = rows[keep:]
                    rows = rows[:keep]
                self._out += pgtypes.encode_rows(rows, encoders)
                sent += len(rows)
                if len(self._out) >= FLUSH_AT:
                    self._flush()
                if limit and sent >= limit:
                    return False

    @contextlib.contextmanager
    def _cancellable(self, conn):
        """While the block runs, a cancel request from the client interrupts ``conn``."""
        if conn is None:
            yield
            return
        watch = _Watch(self._sock, conn)
        with self._lock:
            self._busy = watch
            asked = self._cancel_asked
        if asked:
            watch.stop_work()
        try:
            with watch:
                yield
        finally:
            with self._lock:
                self._busy = None
                # Asked for at the very end of this piece of work: it holds for the rest of the statement.
                self._cancel_asked = self._cancel_asked or watch.asked

    def _answers(self, answering: bool) -> None:
        with self._lock:
            self._answering = answering

    def _end_answer(self) -> None:
        """What the client asks to cancel from here on is over: it must not stop the next statement.

        Not at the end of every message: a driver sends one statement as
        several (parse, bind, execute), and a cancel holds for all of them.
        """
        with self._lock:
            self._answering = self._cancel_asked = False

    def _finish(self, result: Result) -> None:
        with contextlib.suppress(Exception):
            result.close()

    # -- carrying out a plan -----------------------------------------------

    def _run(self, plan: Plan, params: list[Any]) -> Result:
        if plan.kind == "empty":
            return Result()
        if plan.kind == "local":
            self._act(plan)
            if plan.columns:
                return RowsResult([Field(n, oid) for n, oid in plan.columns], plan.rows, plan.tag)
            result = Result()
            result.tag = plan.tag
            return result
        self._check_user()
        if plan.kind == "catalog":
            return self._run_catalog(plan, params)
        return self._run_data(plan, params)

    def _act(self, plan: Plan) -> None:
        action = plan.action
        if not action:
            return
        verb = action[0]
        if verb == "begin":
            self._tx = "T"
        elif verb == "commit":
            if self._tx == "E":
                plan.tag = "ROLLBACK"
            self._tx = "I"
            self._close_portals()
        elif verb == "rollback":
            self._tx = "I"
            self._close_portals()
        elif verb == "rollback_to":
            if self._tx == "E":
                self._tx = "T"
        elif verb == "discard":
            self._close_portals()
            self._prepared.clear()
        elif verb == "deallocate":
            if action[1] is None:
                self._prepared.clear()
            else:
                self._prepared.pop(action[1], None)
        elif verb == "set":
            name, value = action[1], action[2]
            if name == "client_encoding" and value.replace("-", "").replace("_", "").upper() not in (
                    "UTF8", "UNICODE", "SQLASCII", "DEFAULT"):
                raise PgError("22023", "client_encoding must be UTF8")
            if name in ("application_name", "timezone", "search_path", "extra_float_digits"):
                self.info.settings[name] = value
                if name == "application_name":
                    self._status("application_name", value)
                elif name == "timezone":
                    self._status("TimeZone", value)

    def _held(self) -> int:
        """The weight of the catalog rows this connection keeps in results it has not read to the end."""
        return sum(p.result.weight for p in self._portals.values() if isinstance(p.result, RowsResult))

    def _ask_catalog(self, sql: str, params: list[Any], room: int = CATALOG_MAX_BYTES) -> tuple[list, list, int]:
        """``(description, rows)`` of a query on the catalog database, under its limits."""
        catalog = self._backend.catalog(self.info.database, self._identity)
        limit = None
        try:
            with catalog.slot(username=self.info.username):
                cursor = catalog.cursor()
                limit = _TimeLimit(cursor, CATALOG_TIMEOUT_S)
                try:
                    with limit, self._cancellable(cursor):
                        cursor.execute("BEGIN TRANSACTION READ ONLY")
                        done = cursor.execute(sql, params or None)
                        description = done.description or []
                        rows: list = []
                        size = 0
                        while True:
                            batch = done.fetchmany(FETCH_BATCH)
                            if not batch:
                                break
                            rows += batch
                            size += sum(_weight(v) for row in batch for v in row)
                            if len(rows) > CATALOG_MAX_ROWS or size > room:
                                raise PgError("54000", "this query on the system catalog returns too much")
                finally:
                    # The transaction ends with its cursor; nothing in it was written.
                    with contextlib.suppress(Exception):
                        cursor.close()
        except duckdb.InterruptException as e:
            if limit is not None and limit.expired:
                raise PgError("57014", "canceling statement due to statement timeout") from e
            raise
        except TimeoutError as e:
            raise PgError("53300", "too many catalog queries at once; try again") from e
        return description, rows, size

    def _run_catalog(self, plan: Plan, params: list[Any]) -> Result:
        # Results that are open and not read to the end count too: a connection keeps what it leaves in them.
        description, rows, size = self._ask_catalog(plan.sql, params, CATALOG_MAX_BYTES - self._held())
        fields = fields_for([d[0] for d in description], [str(d[1]) for d in description])
        return RowsResult(fields, rows, weight=size)

    def _open_data(self, sql: str, params: list[Any]) -> CursorResult:
        from havn.engine.governed_query import open_governed_cursor

        stack = contextlib.ExitStack()
        try:
            if self._registry is not None:
                stack.enter_context(self._registry.running(self.info.username))
            conn = stack.enter_context(self._backend.cursor())
            with self._cancellable(conn):
                cursor = stack.enter_context(open_governed_cursor(
                    conn, sql, self._identity, params=params or None,
                    task_label=f"postgres:{sql[:60]}", project_dir=self._backend.project_dir,
                ))
        except BaseException:
            stack.close()
            raise
        fields = fields_for(cursor.columns, cursor.column_types, as_text=cursor.post_masked)
        return CursorResult(stack, cursor, fields, conn)

    def _run_data(self, plan: Plan, params: list[Any]) -> Result:
        self._backend.audit(self.info.username, "query", query_text(plan.raw), "over the PostgreSQL endpoint",
                            self._client)
        try:
            return self._open_data(plan.sql, params)
        except GovernedQueryError as e:
            # The translation is not always accepted where the statement as sent is.
            if plan.fallback is None or e.status_code != 400:
                raise
            try:
                return self._open_data(plan.fallback, params)
            except GovernedQueryError:
                raise e from None

    def _describe_plan(self, plan: Plan | None, param_count: int) -> list[Field]:
        """The columns a statement will return, without running it."""
        if plan is None or plan.kind == "empty":
            return []
        if plan.kind == "local":
            return [Field(n, oid) for n, oid in plan.columns]
        self._check_user()
        blanks = [None] * param_count
        if plan.kind == "catalog":
            _, rows, _ = self._ask_catalog("DESCRIBE " + plan.sql, blanks)
            return fields_for([r[0] for r in rows], [str(r[1]) for r in rows])
        from havn.engine.governed_query import describe_governed_query

        def describe(conn, sql: str):
            return describe_governed_query(conn, sql, self._identity, params=blanks or None,
                                           project_dir=self._backend.project_dir)

        with contextlib.ExitStack() as stack:
            if self._registry is not None:
                stack.enter_context(self._registry.running(self.info.username))
            conn = stack.enter_context(self._backend.cursor())
            limit = _TimeLimit(conn, DESCRIBE_TIMEOUT_S)
            try:
                with limit, self._cancellable(conn):
                    try:
                        columns, kinds, masked = describe(conn, plan.sql)
                    except GovernedQueryError as e:
                        if plan.fallback is None or e.status_code != 400 or limit.expired:
                            raise
                        try:
                            columns, kinds, masked = describe(conn, plan.fallback)
                        except GovernedQueryError:
                            raise e from None
            except (GovernedQueryError, duckdb.InterruptException) as e:
                if limit.expired:
                    raise PgError("57014", "canceling statement due to statement timeout") from e
                raise
        return fields_for(columns, kinds, as_text=masked)

    # -- extended protocol -------------------------------------------------

    def _parse(self, body: bytes) -> None:
        name, rest = _cstr(body)
        sql, rest = _cstr(rest)
        count = struct.unpack(">h", rest[:2])[0]
        oids = list(struct.unpack(f">{count}i", rest[2:2 + 4 * count])) if count else []
        if name and name in self._prepared:
            raise PgError("42P05", f'prepared statement "{name}" already exists')
        check_length(sql)
        kept = sum(len(p.sql) for key, p in self._prepared.items() if key != name)
        if len(self._prepared) - (name in self._prepared) >= MAX_PREPARED or kept + len(sql) > MAX_PREPARED_CHARS:
            raise PgError("53400", "too many prepared statements on this connection; close some first")
        statements = split_statements(sql)
        if len(statements) > 1:
            raise PgError("42601", "cannot insert multiple commands into a prepared statement")
        plan = self._plan(statements[0]) if statements else None
        if plan is not None:
            oids += [0] * (plan.param_count - len(oids))
        if not name:
            self._close_portal("")
        self._prepared[name] = Prepared(sql, plan, oids)
        self._send(b"1")

    def _bind(self, body: bytes) -> None:
        portal_name, rest = _cstr(body)
        statement_name, rest = _cstr(rest)
        prepared = self._prepared.get(statement_name)
        if prepared is None:
            raise PgError("26000", f'prepared statement "{statement_name}" does not exist')
        at = 0
        n_formats = struct.unpack_from(">h", rest, at)[0]
        at += 2
        formats = list(struct.unpack_from(f">{n_formats}h", rest, at)) if n_formats else []
        at += 2 * n_formats
        n_params = struct.unpack_from(">h", rest, at)[0]
        at += 2
        params: list[Any] = []
        for i in range(n_params):
            size = struct.unpack_from(">i", rest, at)[0]
            at += 4
            data = None
            if size >= 0:
                data = rest[at:at + size]
                at += size
            binary = (formats[i] if len(formats) > 1 else formats[0] if formats else 0) == 1
            oid = prepared.param_oids[i] if i < len(prepared.param_oids) else 0
            params.append(pgtypes.decode_parameter(data, oid, binary))
        n_results = struct.unpack_from(">h", rest, at)[0]
        at += 2
        result_formats = list(struct.unpack_from(f">{n_results}h", rest, at)) if n_results else []
        if portal_name and portal_name in self._portals:
            raise PgError("42P03", f'cursor "{portal_name}" already exists')
        self._close_portal(portal_name)
        if len(self._portals) >= MAX_PORTALS \
                or sum(p.size for p in self._portals.values()) + len(body) > MAX_BOUND_BYTES:
            raise PgError("53400", "too many open portals on this connection; close some first")
        self._portals[portal_name] = Portal(prepared, params, result_formats, size=len(body))
        self._send(b"2")

    def _open(self, portal: Portal) -> Result:
        if portal.result is None:
            plan = portal.prepared.plan
            if plan is None:
                portal.result = Result()
            else:
                self._guard_aborted(plan)
                portal.result = self._run(plan, portal.params)
            portal.encoders = [
                pgtypes.cell_encoder(f.oid, _format_of(portal.formats, i, f.oid) == 1)
                for i, f in enumerate(portal.result.fields)
            ]
        return portal.result

    def _describe(self, body: bytes) -> None:
        kind, name = body[:1], _cstr(body[1:])[0]
        if kind == b"S":
            prepared = self._prepared.get(name)
            if prepared is None:
                raise PgError("26000", f'prepared statement "{name}" does not exist')
            self._send(b"t", _pack(">h", len(prepared.param_oids)) + b"".join(
                _pack(">i", oid or pgtypes.TEXT) for oid in prepared.param_oids))
            if not prepared.described:
                prepared.fields = self._describe_plan(prepared.plan, len(prepared.param_oids))
                prepared.described = True
            if prepared.fields:
                self._row_description(prepared.fields)
            else:
                self._send(b"n")
            return
        portal = self._portals.get(name)
        if portal is None:
            raise PgError("34000", f'portal "{name}" does not exist')
        result = self._open(portal)
        if result.fields:
            self._row_description(result.fields, portal.formats)
        else:
            self._send(b"n")

    def _execute(self, body: bytes) -> None:
        name, rest = _cstr(body)
        limit = struct.unpack(">i", rest[:4])[0]
        portal = self._portals.get(name)
        if portal is None:
            raise PgError("34000", f'portal "{name}" does not exist')
        if portal.prepared.plan is None or portal.prepared.plan.kind == "empty":
            self._send(b"I")
            return
        self._check_user()
        if self._portals.get(name) is not portal:
            raise PgError("34000", f'portal "{name}" does not exist')
        result = self._open(portal)
        if portal.done:
            self._complete(result.tag)
            return
        if not result.fields:
            portal.done = True
            self._complete(result.tag)
            return
        finished = self._stream(result, portal.encoders, max(limit, 0), portal)
        portal.touched = time.monotonic()
        if finished:
            portal.done = True
            self._complete(result.tag)
            self._finish(result)
        else:
            self._send(b"s")

    def _close(self, body: bytes) -> None:
        kind, name = body[:1], _cstr(body[1:])[0]
        if kind == b"S":
            self._prepared.pop(name, None)
        else:
            self._close_portal(name)
        self._send(b"3")

    def _close_portal(self, name: str) -> None:
        portal = self._portals.pop(name, None)
        if portal is not None and portal.result is not None:
            self._finish(portal.result)

    def _close_portals(self) -> None:
        for name in list(self._portals):
            self._close_portal(name)

    def _close_all(self) -> None:
        self._close_portals()
        self._prepared.clear()

    def cancel(self) -> None:
        """Stop what is running; called from the thread of a cancel request."""
        with self._lock:
            busy = self._busy
            if busy is None and self._answering:
                # Still planning, or making the list of tables: the statement stops when it gets to DuckDB.
                self._cancel_asked = True
        if busy is not None:
            busy.stop_work()


def _format_of(formats: list[int] | None, index: int, oid: int) -> int:
    """0 (text) or 1 (binary) for a result column: one code for every column, or one each."""
    if not formats:
        return 0
    code = formats[index] if len(formats) > 1 and index < len(formats) else formats[0]
    return 1 if code == 1 else 0


def _cstr(data: bytes) -> tuple[str, bytes]:
    end = data.find(b"\x00")
    if end < 0:
        return data.decode("utf-8", "replace"), b""
    return data[:end].decode("utf-8", "replace"), data[end + 1:]


def _startup_params(data: bytes) -> dict[str, str]:
    parts = data.split(b"\x00")
    out: dict[str, str] = {}
    for key, value in zip(parts[0::2], parts[1::2]):
        if key:
            out[key.decode("utf-8", "replace")] = value.decode("utf-8", "replace")
    return out
