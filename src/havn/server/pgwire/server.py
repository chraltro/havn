"""The listener of the PostgreSQL endpoint: accepts connections and gives each a session.

Started by ``havn serve`` when a port is configured. A connection is a thread:
the tools on the other end (Power BI, Tableau, a driver's pool) keep a handful
open each, and a query blocks in DuckDB whichever way it is waited for.
"""

from __future__ import annotations

import contextlib
import hashlib
import ipaddress
import logging
import socket
import ssl
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from havn.engine.governed_query import QueryIdentity
from havn.server.pgwire import catalog as cat
from havn.server.pgwire.session import Backend, Session
from havn.server.pgwire.statements import PgError

logger = logging.getLogger("havn.server.pgwire")

TLS_MODES = ("required", "proxy", "off")


@dataclass
class PgSettings:
    """How the endpoint listens. ``port`` 0 lets the system pick one (tests)."""

    port: int
    host: str = "127.0.0.1"
    cert: Path | None = None
    key: Path | None = None
    # required: remote clients must use TLS (needs cert and key); clients on this machine may connect without.
    # proxy: TLS ends at a proxy in front, which is the only remote peer accepted.
    # off: no encryption asked for. For a closed network only.
    tls: str = "required"
    trusted_proxies: list[str] = field(default_factory=list)
    # With ``proxy``: the proxy opens every connection with a PROXY protocol header
    # that names the client. Off, no such header is read: where the proxy sends
    # none, the first bytes are the client's, who could name any address.
    proxy_protocol: bool = False
    max_connections: int = 100
    max_per_user: int = 20
    # Connections from one address that have not signed in yet, and from all
    # addresses. When the second is reached the one that has waited longest is closed.
    max_unsigned_per_address: int = 10
    max_unsigned: int = 32
    # Warehouse queries open at once over the endpoint, and for one person. Below
    # the server's own limit for queries, so the web interface keeps a share.
    max_running: int = 6
    max_running_per_user: int = 4
    # Seconds: for the whole of a sign-in, for a result nobody reads on from, for a
    # result in all, and between two looks at whether the account still stands.
    login_timeout: float = 15.0
    open_result_timeout: float = 120.0
    result_max_seconds: float = 1800.0
    user_check_interval: float = 1.0
    # What people outside connect to, when a proxy or a port mapping makes it differ.
    public_host: str | None = None
    public_port: int | None = None


class SettingsError(ValueError):
    """The endpoint cannot be started as configured."""


def is_loopback(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return address == "localhost"
    mapped = getattr(ip, "ipv4_mapped", None)
    return ip.is_loopback or bool(mapped and mapped.is_loopback)


def _networks(addresses: list[str]) -> list:
    out = []
    for value in addresses:
        for part in str(value).split(","):
            part = part.strip()
            if part and part.lower() != "none":
                out.append(ipaddress.ip_network(part, strict=False))
    return out


class Registry:
    """The open sessions: counts them, numbers them, and finds one to cancel."""

    def __init__(self, max_connections: int, max_per_user: int, max_running: int = 6,
                 max_running_per_user: int = 4, running_wait_s: float = 60.0):
        self._lock = threading.Lock()
        self._sessions: dict[int, Session] = {}
        self._next = 1000
        self._max = max_connections
        self._per_user = max_per_user
        self._max_running = max_running
        self._max_running_per_user = max_running_per_user
        self._running_wait_s = running_wait_s
        self._running: dict[str, int] = {}
        self._wrong_cancels: dict[str, list[float]] = {}
        self._running_changed = threading.Condition()

    @contextlib.contextmanager
    def running(self, username: str):
        """Hold one of the places for an open warehouse query; waits for one, then gives up."""
        deadline = time.monotonic() + self._running_wait_s
        with self._running_changed:
            while (sum(self._running.values()) >= self._max_running
                   or self._running.get(username, 0) >= self._max_running_per_user):
                left = deadline - time.monotonic()
                if left <= 0:
                    raise PgError("53300", "too many queries are running over this endpoint; try again")
                self._running_changed.wait(left)
            self._running[username] = self._running.get(username, 0) + 1
        try:
            yield
        finally:
            with self._running_changed:
                left = self._running.get(username, 1) - 1
                if left > 0:
                    self._running[username] = left
                else:
                    self._running.pop(username, None)
                self._running_changed.notify_all()

    def add(self, session: Session) -> None:
        name = session.info.username
        with self._lock:
            if sum(1 for s in self._sessions.values() if s.info.username == name) >= self._per_user:
                raise PgError("53300", f'too many connections for user "{name}"')
            self._next += 1
            session.pid = self._next
            self._sessions[session.pid] = session

    def remove(self, session: Session) -> None:
        with self._lock:
            self._sessions.pop(session.pid, None)

    #: Cancel requests with a wrong key that one address may send in a minute.
    WRONG_CANCELS_PER_MINUTE = 30

    def cancel(self, pid: int, secret: int, client: str = "") -> None:
        """Stop the query of session ``pid`` when ``secret`` is its key.

        The key is 31 bits and a request needs no sign-in, so an address that
        sends wrong ones is no longer listened to for the rest of the minute.
        """
        now = time.monotonic()
        with self._lock:
            session = self._sessions.get(pid)
            wrong = [t for t in self._wrong_cancels.get(client, ()) if now - t < 60.0]
            right = session is not None and session.secret == secret
            if not right and len(wrong) < self.WRONG_CANCELS_PER_MINUTE:
                wrong.append(now)
                if len(wrong) == self.WRONG_CANCELS_PER_MINUTE:
                    logger.warning("Cancel requests with a wrong key from %s: ignoring it for a minute", client)
            if len(self._wrong_cancels) > 10_000:
                self._wrong_cancels.clear()
            if wrong:
                self._wrong_cancels[client] = wrong
            else:
                self._wrong_cancels.pop(client, None)
            listened = len(wrong) < self.WRONG_CANCELS_PER_MINUTE
        if right and listened:
            session.cancel()

    def count(self) -> int:
        with self._lock:
            return len(self._sessions)

    def sessions(self) -> list[Session]:
        with self._lock:
            return list(self._sessions.values())


class PgServer:
    """Listens on ``settings.port`` and serves each connection from ``backend``."""

    def __init__(self, settings: PgSettings, backend: Backend):
        if settings.tls not in TLS_MODES:
            raise SettingsError(f"postgres tls must be one of {', '.join(TLS_MODES)}")
        if bool(settings.cert) != bool(settings.key):
            raise SettingsError("postgres cert and key are given together")
        if not backend.auth_enabled and not is_loopback(settings.host):
            raise SettingsError(
                "the PostgreSQL endpoint is open to other machines only with sign-in on (--auth)")
        self.settings = settings
        self._backend = backend
        self._tls_context: ssl.SSLContext | None = None
        if settings.cert and settings.key:
            try:
                context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                context.minimum_version = ssl.TLSVersion.TLSv1_2
                context.load_cert_chain(str(settings.cert), str(settings.key))
            except (OSError, ssl.SSLError) as e:
                raise SettingsError(f"could not read the postgres certificate: {e}") from e
            self._tls_context = context
        try:
            self._proxies = _networks(settings.trusted_proxies)
        except ValueError as e:
            raise SettingsError(f"trusted proxy: {e}") from e
        self._registry = Registry(settings.max_connections, settings.max_per_user,
                                  settings.max_running, settings.max_running_per_user)
        self._socket: socket.socket | None = None
        self._thread: threading.Thread | None = None
        # By session and not by socket: a session that has made a TLS handshake reads from
        # another socket than the one that was accepted.
        self._open: set[Session] = set()
        self._unsigned: dict[str, int] = {}
        # Connections that have not signed in yet, oldest first.
        self._waiting: dict[Session, None] = {}
        self._open_lock = threading.Lock()
        self._stopping = False
        self.port = settings.port

    @property
    def encrypted(self) -> bool:
        return self._tls_context is not None

    def start(self) -> None:
        family = socket.AF_INET6 if ":" in self.settings.host else socket.AF_INET
        listener = socket.socket(family, socket.SOCK_STREAM)
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            listener.bind((self.settings.host, self.settings.port))
        except OSError as e:
            listener.close()
            raise SettingsError(f"could not listen on {self.settings.host}:{self.settings.port}: {e}") from e
        listener.listen(128)
        # Closing a socket does not wake a thread that waits in accept, and the port stays open until it wakes.
        listener.settimeout(1.0)
        self.port = listener.getsockname()[1]
        self._socket = listener
        self._thread = threading.Thread(target=self._accept, daemon=True, name="havn-postgres")
        self._thread.start()

    def stop(self) -> None:
        self._stopping = True
        if self._socket is not None:
            with contextlib.suppress(OSError):
                self._socket.shutdown(socket.SHUT_RDWR)
            with contextlib.suppress(OSError):
                self._socket.close()
            if self._thread is not None:
                self._thread.join(timeout=3)
        with self._open_lock:
            open_now = list(self._open)
        for session in open_now:
            session.hang_up()

    def _plain_allowed(self, client: str) -> bool:
        if self.settings.tls == "off" or is_loopback(client):
            return True
        if self.settings.tls == "proxy":
            try:
                ip = ipaddress.ip_address(client)
            except ValueError:
                return False
            return any(ip in network for network in self._proxies)
        return False

    def _accept(self) -> None:
        assert self._socket is not None
        while not self._stopping:
            try:
                sock, address = self._socket.accept()
                sock.setblocking(True)
            except TimeoutError:
                continue
            except OSError:
                if self._stopping:
                    return
                time.sleep(0.05)
                continue
            client = str(address[0])
            # Behind a proxy every connection has the proxy's address, so the count per address says nothing.
            counted = not (self.settings.tls == "proxy" and self._plain_allowed(client))
            dropped = None
            session = Session(
                sock, client, self._backend,
                tls_context=self._tls_context,
                allow_plain=self._plain_allowed(client),
                registry=self._registry,
                behind_proxy=self.settings.tls == "proxy" and self._plain_allowed(client),
                proxy_protocol=self.settings.proxy_protocol,
                login_timeout=self.settings.login_timeout,
                open_result_timeout=self.settings.open_result_timeout,
                result_max_seconds=self.settings.result_max_seconds,
                user_check_interval=self.settings.user_check_interval,
            )
            with self._open_lock:
                too_many = counted and self._unsigned.get(client, 0) >= self.settings.max_unsigned_per_address
                full = len(self._open) >= self.settings.max_connections
                if not too_many and self._waiting and (full or len(self._waiting) >= self.settings.max_unsigned):
                    # Somebody who opens connections and says nothing must not keep
                    # the rest out: the one that has waited longest makes room.
                    dropped = next(iter(self._waiting))
                    del self._waiting[dropped]
                    self._open.discard(dropped)
                    full = len(self._open) >= self.settings.max_connections
                too_many = too_many or full
                if not too_many:
                    self._open.add(session)
                    self._waiting[session] = None
                    if counted:
                        self._unsigned[client] = self._unsigned.get(client, 0) + 1
            if dropped is not None:
                dropped.hang_up()
            if too_many:
                with contextlib.suppress(OSError):
                    sock.close()
                continue
            state = {"unsigned": counted}

            def signed_in(client=client, state=state, session=session) -> None:
                with self._open_lock:
                    self._waiting.pop(session, None)
                    if state["unsigned"]:
                        state["unsigned"] = False
                        left = self._unsigned.get(client, 1) - 1
                        if left > 0:
                            self._unsigned[client] = left
                        else:
                            self._unsigned.pop(client, None)

            with contextlib.suppress(OSError):
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
            session.on_signed_in = signed_in
            threading.Thread(target=self._serve, args=(session, signed_in), daemon=True,
                             name="havn-postgres-client").start()

    def _serve(self, session: Session, done) -> None:
        try:
            session.run()
        finally:
            done()
            with self._open_lock:
                self._open.discard(session)


#: Where a signed-in user's dict keeps the mark of the password they signed in with.
_CREDENTIAL = "_credential"


class HavnBackend(Backend):
    """The running ``havn serve``: its users, its warehouse and its audit log."""

    _FAILURES_PER_ADDRESS = 20

    def __init__(self) -> None:
        self._catalogs = cat.CatalogCache()
        self._login_locks = [threading.Lock() for _ in range(64)]
        self._seen: dict[tuple[str, str], float] = {}

    @property
    def auth_enabled(self) -> bool:  # type: ignore[override]
        from havn.server.deps import _get_auth_enabled

        return _get_auth_enabled()

    @property
    def project_dir(self):  # type: ignore[override]
        from havn.server.deps import _get_project_dir

        return _get_project_dir()

    def local_user(self) -> dict:
        from havn.server.deps import LOCAL_ADMIN

        return dict(LOCAL_ADMIN)

    @contextlib.contextmanager
    def cursor(self):
        from havn.server import deps

        deps._require_db(deps._get_backend())
        with deps._get_read_pool().connection() as conn:
            yield conn

    def catalog(self, database: str, identity: QueryIdentity | None = None) -> cat.Catalog:
        from havn.engine.wizard.access import is_simple_only
        from havn.engine.wizard.small_groups import kept_in

        locked = identity is not None and is_simple_only({"attributes": identity.attributes})

        def build() -> cat.Catalog:
            try:
                with self.cursor() as conn:
                    relations = cat.load_relations(conn)
                    if locked:
                        kept = kept_in(conn, self.project_dir, identity.viewer(conn))
                        relations = [r for r in relations if not kept((r.schema, r.name))]
            except Exception:
                # No warehouse yet: the catalog is empty, and a query says why.
                logger.debug("No warehouse to list for the PostgreSQL catalog", exc_info=True)
                relations = []
            return cat.Catalog(relations, database=database, username="havn")

        return self._catalogs.get((database, locked), build)

    def login(self, username: str, password: str, client: str, *, shared_address: bool = False) -> dict | None:
        from fastapi import HTTPException

        from havn.engine.auth import verify_login
        from havn.server import deps

        # An address that many people come from (a proxy that does not say who
        # is behind it) is not limited as one: the first to mistype would lock
        # the others out. The limit per username still holds, and counts all
        # who come through that proxy as one place.
        address_key = None if shared_address else f"postgres-login:{client}"
        # One sign-in per username at a time: a tool that opens ten connections
        # at once is ten correct passwords, which the limit on attempts for a
        # username would otherwise count as ten attempts in flight.
        with self._login_locks[hash(deps._login_user_key(username)) % len(self._login_locks)]:
            try:
                if address_key:
                    deps._check_rate_limit(address_key, max_attempts=self._FAILURES_PER_ADDRESS)
                user_key = deps._check_login_user_limit(username, None if shared_address else client)
            except HTTPException as e:
                raise PgError("53300", "too many sign-in attempts; try again later") from e
            try:
                with self.cursor() as conn:
                    user = verify_login(conn, username, password)
            except HTTPException:
                user = None
            if user is not None:
                deps._release_rate_limit(user_key)
                if address_key:
                    deps._release_rate_limit(address_key)
                with contextlib.suppress(Exception), self.cursor() as conn:
                    user = {**user, _CREDENTIAL: self._credential(conn, username)}
        now = time.monotonic()
        if user is None:
            self.audit(username, "auth_failed", "postgres", "Invalid credentials", client)
        elif now - self._seen.get((username, client), -1e9) > 3600:
            # A tool reconnects all day; the first sign-in of the hour is the one written down.
            if len(self._seen) > 10_000:
                self._seen.clear()
            self._seen[(username, client)] = now
            self.audit(username, "login", "postgres", "success", client)
        return user

    @staticmethod
    def _credential(conn, username: str) -> str | None:
        """A mark of the stored password, to tell later that it is still the one signed in with."""
        row = conn.execute(
            "SELECT password_hash, password_salt FROM _havn.users WHERE username = ?", [username]).fetchone()
        if not row:
            return None
        return hashlib.sha256(f"{row[0]}:{row[1]}".encode()).hexdigest()

    def current_user(self, user: dict) -> dict | None:
        if not self.auth_enabled or _CREDENTIAL not in user:
            return user
        from havn.engine.auth import _decode_attributes
        from havn.engine.database import meta_column_exists

        username = str(user["username"])
        with self.cursor() as conn:
            # A warehouse from before users had attributes is read as it is.
            attributes = "attributes" if meta_column_exists(conn, "users", "attributes") else "NULL"
            row = conn.execute(
                f"SELECT role, display_name, {attributes} FROM _havn.users WHERE username = ?", [username]).fetchone()
            if not row or self._credential(conn, username) != user[_CREDENTIAL]:
                return None
        return {**user, "role": row[0], "display_name": row[1], "attributes": _decode_attributes(row[2])}

    def audit(self, user: str, action: str, resource: str, detail: str | None, client: str | None) -> None:
        try:
            from havn.server.deps import log_audit_shared

            log_audit_shared(user=user, action=action, resource=resource, detail=detail, ip_address=client)
        except Exception:
            logger.debug("Failed to write audit log for the PostgreSQL endpoint", exc_info=True)


_active: PgServer | None = None
_switch_lock = threading.Lock()


@dataclass
class ServeSetup:
    """How this ``havn serve`` would run the endpoint, for the switch in Settings.

    ``settings`` gives the settings for a port, a certificate and a key.
    ``fixed`` says the port was given on the command line or in the
    environment, which decides over the switch.
    """

    settings: Callable[[int, Path | None, Path | None], PgSettings]
    fixed: bool = False


#: Set by ``havn serve``. None where the app runs some other way: the endpoint is then not switched from the page.
serve_setup: ServeSetup | None = None


def active() -> PgServer | None:
    """The endpoint of this process, when ``havn serve`` started one."""
    return _active


def start_for_serve(settings: PgSettings) -> PgServer:
    """Start the endpoint over the running server's warehouse and users."""
    global _active
    server = PgServer(settings, HavnBackend())
    server.start()
    _active = server
    return server


def switch(settings: PgSettings | None) -> None:
    """Run the endpoint with ``settings``, or stop it with None. What ran before goes on when the new cannot start."""
    with _switch_lock:
        before = _active.settings if _active is not None else None
        stop_for_serve()
        if settings is None:
            return
        try:
            start_for_serve(settings)
        except SettingsError:
            if before is not None:
                start_for_serve(before)
            raise


def stop_for_serve() -> None:
    global _active
    if _active is not None:
        _active.stop()
        _active = None
