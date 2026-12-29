"""An OData 4.0 feed of the warehouse, for Excel's "From OData Feed".

Read only. Every row comes from ``havn.engine.governed_query``, as the person
who signed in, so column masks and row policies hold here as in the editor.
The engine part (names, metadata, ``$filter`` to SQL, JSON) is
``havn.engine.odata``; this module signs the person in and streams the answer.

Excel's dialog offers a username and password (HTTP Basic), so the feed takes
those next to the token the rest of the API takes.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import logging
import os
import queue
import re
import threading
import time
import zlib
from urllib.parse import parse_qsl

from fastapi import APIRouter, HTTPException, Request
from starlette.responses import JSONResponse, Response, StreamingResponse

from havn.engine import odata
from havn.engine.governed_query import GovernedQueryError, QueryIdentity, open_governed_cursor
from havn.engine.query_governor import TOO_LONG
from havn.server import deps

logger = logging.getLogger("havn.server.odata")

router = APIRouter()

_HEADERS = {"OData-Version": "4.0", "Cache-Control": "no-store"}
_BATCH_ROWS = 2000
_QUEUE_CHUNKS = 8
# A reader that takes nothing for this long has gone away without saying so.
_STALL_SECONDS = 120.0
# One table may take this long to send in all, however steadily it is read.
_FEED_SECONDS = 1800.0
# Tables being sent at once, and to one person: below the server's own limit
# for queries, so the web interface keeps a share.
_FEEDS_AT_ONCE = 6
_FEEDS_PER_USER = 4
_FEED_WAIT_SECONDS = 30.0


class _Feeds:
    """Counts the tables being sent, so one reader cannot take every place for a query."""

    def __init__(self) -> None:
        self._changed = threading.Condition()
        self.taken: dict[str, int] = {}

    def enter(self, username: str) -> bool:
        deadline = time.monotonic() + _FEED_WAIT_SECONDS
        with self._changed:
            while sum(self.taken.values()) >= _FEEDS_AT_ONCE or self.taken.get(username, 0) >= _FEEDS_PER_USER:
                left = deadline - time.monotonic()
                if left <= 0:
                    return False
                self._changed.wait(left)
            self.taken[username] = self.taken.get(username, 0) + 1
        return True

    def leave(self, username: str) -> None:
        with self._changed:
            left = self.taken.get(username, 1) - 1
            if left > 0:
                self.taken[username] = left
            else:
                self.taken.pop(username, None)
            self._changed.notify_all()


_feeds = _Feeds()

# What a person sees changes when a mask or a table does, so their model is kept briefly.
_MODEL_TTL = 20.0
_models: dict[tuple, tuple[float, odata.Model]] = {}
_models_lock = threading.Lock()

# Excel sends the password with every request and checking one costs about
# 80 ms of hashing. A password that was right is remembered for a few minutes
# under a key that also covers the stored hash, so changing the password ends
# it at once. Role and attributes are read again on every request.
_PASSWORD_TTL = 300.0
_PASSWORD_KEYS_MAX = 2000
_password_secret = os.urandom(32)
_password_ok: dict[bytes, float] = {}
_password_lock = threading.Lock()
_login_locks = [threading.Lock() for _ in range(64)]
_FAILURES_PER_ADDRESS = 20
_logins_seen: dict[tuple[str, str], float] = {}


def _error(status_code: int, message: str, headers: dict | None = None) -> JSONResponse:
    return JSONResponse(
        status_code=status_code, content=odata.error_body(status_code, message),
        headers={**_HEADERS, **(headers or {})},
    )


def _client(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _audit(user: str, action: str, resource: str, detail: str | None, client: str | None) -> None:
    try:
        deps.log_audit_shared(user=user, action=action, resource=resource, detail=detail, ip_address=client)
    except Exception:
        logger.debug("Failed to write audit log for the OData feed", exc_info=True)


# ---------------------------------------------------------------------------
# Who is asking
# ---------------------------------------------------------------------------

def _basic_credentials(request: Request) -> tuple[str, str] | None:
    header = request.headers.get("authorization", "")
    scheme, _, encoded = header.partition(" ")
    if scheme.lower() != "basic" or not encoded.strip():
        return None
    try:
        raw = base64.b64decode(encoded.strip(), validate=True)
    except (binascii.Error, ValueError):
        return None
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    username, sep, password = text.partition(":")
    if not sep or not username:
        return None
    return username, password


def _stored_user(conn, username: str) -> tuple[str, dict] | None:
    """The stored password hash of ``username`` and the user as the API describes one."""
    from havn.engine.auth import _decode_attributes
    from havn.engine.database import meta_column_exists

    if not (meta_column_exists(conn, "users", "attributes")
            and meta_column_exists(conn, "users", "password_iterations")):
        return None
    row = conn.execute(
        "SELECT password_hash, role, display_name, attributes FROM _havn.users WHERE username = ?", [username],
    ).fetchone()
    if not row:
        return None
    return str(row[0]), {
        "username": username, "role": row[1], "display_name": row[2], "attributes": _decode_attributes(row[3]),
    }


def _password_key(username: str, password: str, stored_hash: str) -> bytes:
    mac = hmac.new(_password_secret, digestmod=hashlib.sha256)
    for part in (username, password, stored_hash):
        data = part.encode("utf-8", "surrogatepass")
        mac.update(len(data).to_bytes(8, "big"))
        mac.update(data)
    return mac.digest()


def _basic_user(request: Request, username: str, password: str) -> dict:
    """The user a username and password belong to, under the limits a sign-in has."""
    from havn.engine.auth import verify_login

    client = _client(request)
    deps._require_db(deps._get_backend())
    with deps._get_read_pool().connection() as conn:
        stored = _stored_user(conn, username)
    if stored is not None:
        key = _password_key(username, password, stored[0])
        with _password_lock:
            until = _password_ok.get(key)
        if until is not None and until > time.monotonic():
            return stored[1]

    address_key = f"odata-login:{client}"
    # One check per username at a time: Excel opens several connections at
    # once, and the limit on attempts would count each as an attempt in flight.
    with _login_locks[hash(deps._login_user_key(username)) % len(_login_locks)]:
        try:
            deps._check_rate_limit(address_key, max_attempts=_FAILURES_PER_ADDRESS)
            user_key = deps._check_login_user_limit(username, client)
        except HTTPException as e:
            raise odata.ODataError(429, "Too many sign-in attempts. Try again later.") from e
        with deps._get_read_pool().connection() as conn:
            user = verify_login(conn, username, password)
            stored = _stored_user(conn, username) if user is not None else None
        if user is not None:
            deps._release_rate_limit(user_key)
            deps._release_rate_limit(address_key)

    now = time.monotonic()
    if user is None:
        _audit(username, "auth_failed", "odata", "Invalid credentials", client)
        raise odata.ODataError(401, "Wrong username or password")
    if stored is not None:
        with _password_lock:
            if len(_password_ok) >= _PASSWORD_KEYS_MAX:
                for old in [k for k, until in _password_ok.items() if until <= now]:
                    del _password_ok[old]
                if len(_password_ok) >= _PASSWORD_KEYS_MAX:
                    _password_ok.clear()
            _password_ok[_password_key(username, password, stored[0])] = now + _PASSWORD_TTL
    if now - _logins_seen.get((username, client), -1e9) > 3600:
        # Excel signs in with every request; the first of the hour is the one written down.
        if len(_logins_seen) > 10_000:
            _logins_seen.clear()
        _logins_seen[(username, client)] = now
        _audit(username, "login", "odata", "success", client)
    return user


def _user(request: Request) -> dict:
    """The person a request is from, who may read. Raises :class:`odata.ODataError` otherwise."""
    from havn.engine.auth import has_permission
    from havn.engine.governance.viewer import AGENT_HEADER

    user = deps._get_user(request)
    if user is None:
        credentials = _basic_credentials(request)
        if credentials is None:
            raise odata.ODataError(401, "Sign in with your havn username and password")
        user = _basic_user(request, *credentials)
        if request.headers.get(AGENT_HEADER):
            user = {**user, "agent": True}
    if not has_permission(user["role"], "read"):
        _audit(user["username"], "permission_denied", str(request.url.path),
               f"Required: read, role: {user['role']}", _client(request))
        raise odata.ODataError(403, "This account may not read the warehouse")
    return user


def _refusal(e: odata.ODataError) -> JSONResponse:
    headers = {"WWW-Authenticate": 'Basic realm="havn", charset="UTF-8"'} if e.status_code == 401 else None
    return _error(e.status_code, e.message, headers)


# ---------------------------------------------------------------------------
# The model a person sees
# ---------------------------------------------------------------------------

def _model(identity: QueryIdentity) -> odata.Model:
    project_dir = deps._get_project_dir()
    key = (str(project_dir), identity.cache_key())
    now = time.monotonic()
    with _models_lock:
        cached = _models.get(key)
        if cached is not None and cached[0] > now:
            return cached[1]
    deps._require_db(deps._get_backend())
    with deps._get_read_pool().connection() as conn:
        model = odata.build_model(conn, identity, project_dir)
    with _models_lock:
        if len(_models) > 500:
            _models.clear()
        _models[key] = (now + _MODEL_TTL, model)
    return model


def clear_model_cache() -> None:
    with _models_lock:
        _models.clear()


#: A host name or an address, with a port or without. Nothing that could end the address early.
_HOST = re.compile(r"[A-Za-z0-9.\-]{1,253}(:\d{1,5})?|\[[0-9A-Fa-f:.]{2,45}\](:\d{1,5})?")


def _base_url(request: Request) -> str:
    """The address of the service root as the client wrote it, behind a proxy too."""
    scheme = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
    if scheme not in ("http", "https"):
        scheme = request.url.scheme
    host = request.url.netloc
    for said in (request.headers.get("x-forwarded-host", "").split(",")[0].strip(), request.headers.get("host", "")):
        if _HOST.fullmatch(said):
            host = said
            break
    return f"{scheme}://{host}{request.scope.get('root_path', '')}/odata/"


class _Asked:
    """A request after sign-in: who asks, their model, and the warehouse counted as in use."""

    def __init__(self, request: Request):
        self.request = request
        self.user: dict = {}
        self.identity: QueryIdentity | None = None

    def __enter__(self) -> "_Asked":
        deps.request_started()
        try:
            try:
                deps.sync_branch_warehouse()
            except Exception as e:
                logger.debug("Branch sync skipped: %s", e)
            self.user = _user(self.request)
            self.identity = QueryIdentity.from_user(self.user, source="odata")
        except BaseException:
            deps.request_finished()
            raise
        return self

    def __exit__(self, *exc) -> None:
        deps.request_finished()

    def model(self) -> odata.Model:
        assert self.identity is not None
        return _model(self.identity)


def _guard(handler):
    """Answer what a handler raises in OData's error shape."""
    def answer(request: Request, *args):
        try:
            return handler(request, *args)
        except odata.ODataError as e:
            return _refusal(e)
        except GovernedQueryError as e:
            return _error(e.status_code, str(e))
        except HTTPException as e:
            return _error(e.status_code, str(e.detail))
    return answer


# ---------------------------------------------------------------------------
# Service document and metadata
# ---------------------------------------------------------------------------

@_guard
def _service_document(request: Request) -> Response:
    with _Asked(request) as asked:
        body = odata.service_document(asked.model(), _base_url(request))
    return JSONResponse(body, headers=_HEADERS, media_type=odata.JSON_CONTENT_TYPE)


@router.api_route("/odata", methods=["GET", "HEAD"], include_in_schema=False)
def service_document_bare(request: Request) -> Response:
    return _service_document(request)


@router.head("/odata/", include_in_schema=False)
@router.get("/odata/")
def service_document(request: Request) -> Response:
    """The entity sets the person may read: one per table or view."""
    return _service_document(request)


@router.head("/odata/$metadata", include_in_schema=False)
@router.get("/odata/$metadata")
def metadata(request: Request) -> Response:
    """The columns and types of every entity set, as this person's queries return them."""
    @_guard
    def answer(request: Request) -> Response:
        with _Asked(request) as asked:
            xml = odata.metadata_xml(asked.model())
        return Response(xml, media_type="application/xml", headers=_HEADERS)
    return answer(request)


# ---------------------------------------------------------------------------
# Data
# ---------------------------------------------------------------------------

_END = object()


class _Stopped(Exception):
    pass


class _Feed:
    """One entity set being read, on a thread of its own.

    The governed cursor is opened, read and closed by the same thread: it
    holds a slot of the resource manager and a read transaction, and neither
    may be left to whichever pool thread happens to send the next chunk.
    Chunks wait in a short queue, so a slow reader holds the query back
    instead of filling memory.
    """

    def __init__(self, query: odata.Query, identity: QueryIdentity, context: str, gzip: bool):
        self._query = query
        self._identity = identity
        self._context = context
        self._gzip = zlib.compressobj(1, zlib.DEFLATED, 31) if gzip else None
        self._queue: queue.Queue = queue.Queue(maxsize=_QUEUE_CHUNKS)
        self._stop = threading.Event()
        self._cursor = None
        self._project_dir = deps._get_project_dir()

    def start(self) -> tuple[int, str] | None:
        """Run the query. Returns why it was refused, or None once the first rows are on their way."""
        threading.Thread(target=self._run, name="odata-feed", daemon=True).start()
        first = self._queue.get()
        return first if isinstance(first, tuple) else None

    def _put(self, item) -> None:
        waited = 0.0
        while not self._stop.is_set():
            try:
                self._queue.put(item, timeout=0.25)
                return
            except queue.Full:
                waited += 0.25
                if waited >= _STALL_SECONDS:
                    self._stop.set()
        raise _Stopped

    def _send(self, text: str) -> None:
        data = text.encode("utf-8")
        if self._gzip is not None:
            data = self._gzip.compress(data)
        if data:
            self._put(data)

    def _run(self) -> None:
        started = False
        username = self._identity.username
        if not _feeds.enter(username):
            self._queue.put((429, "Too many tables are being read at once. Try again in a moment."))
            return
        closes_at = time.monotonic() + _FEED_SECONDS
        deps.request_started()
        try:
            deps._require_db(deps._get_backend())
            query = self._query
            with deps._get_read_pool().connection() as conn:
                head = '{"@odata.context":' + odata.encode_basestring(self._context) + ","
                if query.count:
                    head += f'"@odata.count":{_count(conn, query, self._identity, self._project_dir)},'
                head += '"value":['
                with open_governed_cursor(
                    conn, query.sql, self._identity, params=query.params or None,
                    task_label=f"odata {query.entity.name}", project_dir=self._project_dir,
                ) as cursor:
                    self._cursor = cursor
                    write = odata.row_writer(
                        query.properties, query.with_key, query.skip + 1,
                        query.entity.all_text or cursor.post_masked,
                    )
                    rows = cursor.fetch(_BATCH_ROWS)
                    self._put(None)
                    started = True
                    separator = ""
                    self._send(head)
                    while rows:
                        if time.monotonic() > closes_at:
                            raise GovernedQueryError(TOO_LONG, "The table took too long to send")
                        self._send(separator + write(rows))
                        separator = ","
                        rows = cursor.fetch(_BATCH_ROWS)
                    self._send("]}")
                    if self._gzip is not None:
                        self._put(self._gzip.flush())
        except _Stopped:
            pass
        except Exception as e:
            status, message = _failure(e)
            if started:
                # The status line has left. The answer ends without its closing
                # brackets, which no reader takes for a whole one.
                logger.warning("OData feed of %s stopped part way: %s", self._query.entity.name, message)
                self._stop.set()
            else:
                self._queue.put((status, message))
        finally:
            self._cursor = None
            _feeds.leave(username)
            deps.request_finished()
            if started:
                try:
                    self._queue.put(_END, timeout=_STALL_SECONDS)
                except queue.Full:
                    pass

    def body(self):
        try:
            while True:
                item = self._queue.get()
                if item is _END:
                    return
                yield item
        finally:
            self._stop.set()
            cursor = self._cursor
            if cursor is not None:
                cursor.cancel()
            # Room for the thread's last word, if the reader left before it.
            try:
                while True:
                    self._queue.get_nowait()
            except queue.Empty:
                pass


def _failure(e: Exception) -> tuple[int, str]:
    if isinstance(e, GovernedQueryError):
        return e.status_code, str(e)
    if isinstance(e, odata.ODataError):
        return e.status_code, e.message
    if isinstance(e, HTTPException):
        return e.status_code, str(e.detail)
    logger.exception("OData feed failed")
    return 500, "The query failed"


def _count(conn, query: odata.Query, identity: QueryIdentity, project_dir) -> int:
    with open_governed_cursor(
        conn, query.count_sql, identity, params=query.count_params or None,
        task_label=f"odata count {query.entity.name}", project_dir=project_dir,
    ) as cursor:
        rows = cursor.fetch(1)
    try:
        return int(rows[0][0])
    except (IndexError, TypeError, ValueError):
        raise GovernedQueryError(403, "The number of rows is not available to your role") from None


def _entity_query(request: Request, asked: _Asked, name: str) -> odata.Query:
    entity = asked.model().by_name.get(name)
    if entity is None:
        raise odata.ODataError(404, f"There is no entity set named '{name}'")
    raw = request.scope.get("query_string", b"").decode("latin-1")
    _audit(
        asked.user.get("username", "anonymous"), "query",
        f"odata {request.url.path.rsplit('/odata/', 1)[-1]}{'?' + raw if raw else ''}"[:500],
        "asked by a coding agent" if asked.user.get("agent") else None, _client(request),
    )
    return odata.parse_query(entity, parse_qsl(raw, keep_blank_values=True))


@router.get("/odata/{name}/$count")
def entity_count(request: Request, name: str) -> Response:
    """How many rows an entity set has for this person, after ``$filter``."""
    @_guard
    def answer(request: Request) -> Response:
        with _Asked(request) as asked:
            query = _entity_query(request, asked, name)
            deps._require_db(deps._get_backend())
            with deps._get_read_pool().connection() as conn:
                total = _count(conn, query, asked.identity, deps._get_project_dir())
        return Response(str(total), media_type="text/plain", headers=_HEADERS)
    return answer(request)


@router.get("/odata/{name}")
def entity_set(request: Request, name: str) -> Response:
    """The rows of one table or view, as one streamed JSON answer."""
    @_guard
    def answer(request: Request) -> Response:
        with _Asked(request) as asked:
            query = _entity_query(request, asked, name)
            gzip = "gzip" in request.headers.get("accept-encoding", "").lower()
            feed = _Feed(query, asked.identity, query.context(_base_url(request)), gzip)
            refused = feed.start()
        if refused is not None:
            return _error(*refused)
        headers = {**_HEADERS, "Content-Type": odata.JSON_CONTENT_TYPE, "Vary": "Accept-Encoding"}
        if gzip:
            headers["Content-Encoding"] = "gzip"
        return StreamingResponse(feed.body(), headers=headers)
    return answer(request)


@router.api_route("/odata/{rest:path}", methods=["POST", "PUT", "PATCH", "DELETE"], include_in_schema=False)
def read_only(rest: str) -> Response:
    return _error(405, "The feed is read only", {"Allow": "GET, HEAD"})


@router.get("/odata/{rest:path}", include_in_schema=False)
def not_served(rest: str) -> Response:
    return _error(404, "The feed serves entity sets and their $count: /odata/<entity set>")
