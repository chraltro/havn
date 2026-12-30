"""Shared dependencies, helpers, and utilities for the server routes."""

from __future__ import annotations

import atexit
import logging
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any, Generator, Iterator

import duckdb
from fastapi import Depends, HTTPException, Query, Request

from havn.config import load_project

# The redundant aliases mark names that route modules import from here.
from havn.engine.database import ensure_meta_table as ensure_meta_table
from havn.engine.transform import (
    build_dag as build_dag,
    discover_all_models,
    discover_models,
    run_transform as run_transform,
)
from havn.engine.run_origin import asked_by
from havn.engine.utils import serialize_value

if TYPE_CHECKING:
    from havn.engine.run_gate import GateTicket

logger = logging.getLogger("havn.server")


# ---------------------------------------------------------------------------
# State accessors (globals live in app.py for backward compat)
# ---------------------------------------------------------------------------


def _get_project_dir() -> Path:
    from havn.server.app import PROJECT_DIR

    return PROJECT_DIR


def _get_active_env() -> str | None:
    from havn.server.app import ACTIVE_ENV

    return ACTIVE_ENV


def _get_auth_enabled() -> bool:
    from havn.server.app import AUTH_ENABLED

    return AUTH_ENABLED


def _set_active_env(env: str) -> None:
    import havn.server.app as _app

    _app.ACTIVE_ENV = env


# How many rows a list may be asked for. A negative or enormous number is a
# mistake in the request and is answered as one; DuckDB fails on it.
PageLimit = Annotated[int, Query(ge=0, le=1_000_000)]

# ---------------------------------------------------------------------------
# Config cache
# ---------------------------------------------------------------------------

_config_cache: dict[str, Any] = {"config": None, "mtime": 0.0, "path": None}
# The last project.yml that could be read, and what is wrong with the one there now.
_config_good: dict[str, Any] = {"config": None, "path": None, "problem": None}


def _get_config_cached():
    """Load project config with file-mtime-based caching.

    Resolved against the git head the server has *switched to*
    (:func:`applied_git_head`), not the live one: a checkout moves the
    warehouse only when :func:`sync_branch_warehouse` decides it is safe.
    """
    active_env = _get_active_env()
    head = applied_git_head()
    # With sign-in on, users, tokens and masking policies live in the
    # warehouse, and a fresh branch warehouse has none of them: following a
    # checkout would log everyone out and offer first-run admin setup to
    # whoever asks first. A server with --auth therefore never resolves to a
    # branch warehouse.
    use_branches = not _get_auth_enabled()
    config_path = _get_project_dir() / "project.yml"
    try:
        mtime = config_path.stat().st_mtime
    except FileNotFoundError:
        return load_project(_get_project_dir(), env=active_env, git_head=head, use_branches=use_branches)

    cache_key = f"{config_path}:{active_env}:{head.key}:{use_branches}"
    if (
        _config_cache["config"] is not None
        and _config_cache["path"] == cache_key
        and _config_cache["mtime"] == mtime
    ):
        return _config_cache["config"]

    from havn.config import ProjectConfigError

    try:
        config = load_project(_get_project_dir(), env=active_env, git_head=head, use_branches=use_branches)
    except ProjectConfigError as e:
        # A typo in project.yml must not take down a server people are using,
        # nor the editor it would be corrected in: the settings from before
        # the change stay in use until the file can be read again.
        if _config_good["config"] is None or _config_good["path"] != cache_key:
            raise
        config = _config_good["config"]
        _config_good["problem"] = str(e)
        logger.error("%s. The settings from before the change stay in use.", str(e).rstrip("."))
    else:
        _config_good.update(config=config, path=cache_key, problem=None)
    _config_cache["config"] = config
    _config_cache["mtime"] = mtime
    _config_cache["path"] = cache_key
    return config


def _get_config():
    return _get_config_cached()


def code_that_starts():
    """The code of what starts by itself: main, when the folder stands on another branch (engine/main_code.py)."""
    from havn.engine.main_code import code_for

    return code_for(_get_project_dir(), _get_config(), sign_in=_get_auth_enabled())


def config_problem() -> str | None:
    """Why the project.yml on disk is not the one in use, or None when it is."""
    _get_config_cached()
    return _config_good["problem"]


def _clear_config_cache():
    """Clear the config cache so next call reloads from disk."""
    _config_cache["config"] = None
    _config_cache["mtime"] = 0.0
    _config_cache["path"] = None


def _get_db_path() -> Path:
    config = _get_config()
    return _get_project_dir() / config.database.path


def invalidate_config_cache() -> None:
    """Invalidate the config cache (e.g. after environment switch)."""
    _config_cache["config"] = None


# ---------------------------------------------------------------------------
# Model discovery cache
# ---------------------------------------------------------------------------

_MODEL_CACHE_VERSION = 4
_model_cache: dict[str, Any] = {
    "models": None,
    "mtime_map": None,
    "transform_dir": None,
    "version": None,
}


def _model_files(transform_dir: Path) -> list[Path]:
    """Every file under ``transform_dir`` whose edit can change the DAG."""
    return [
        *transform_dir.rglob("*.sql"),
        *(p for p in transform_dir.rglob("*.py") if "__pycache__" not in p.parts),
    ]


def _discover_models_cached(transform_dir: Path):
    """Discover project and package models, with file-mtime-based caching.

    The cache key covers every ``.sql`` and ``.py`` file the DAG is built
    from (Python models, and the helper modules they import), including
    each installed package's, every macro file, plus ``havn_packages.lock`` itself: installing
    or upgrading a package changes the model list without touching a single
    file under ``transform/``.
    """
    from havn.engine.packages import lock_path, package_roots

    project_dir = transform_dir.parent
    roots = package_roots(project_dir) if transform_dir.name == "transform" else []
    if not transform_dir.exists() and not roots:
        return []

    current_mtimes = {}
    for sql_file in sorted(_model_files(transform_dir)):
        current_mtimes[str(sql_file)] = sql_file.stat().st_mtime
    lock = lock_path(project_dir)
    if lock.is_file():
        current_mtimes[str(lock)] = lock.stat().st_mtime
    for root in roots:
        for sql_file in sorted(_model_files(root.transform_dir)):
            current_mtimes[str(sql_file)] = sql_file.stat().st_mtime
    # A model's hash includes the macros it calls, so a macro edit changes
    # which models count as modified.
    macro_dirs = [project_dir / "macros"] if transform_dir.name == "transform" else []
    macro_dirs += [root.macros_dir for root in roots]
    for macro_dir in macro_dirs:
        if macro_dir.is_dir():
            for macro_file in sorted(macro_dir.rglob("*")):
                if macro_file.suffix in (".py", ".sql"):
                    current_mtimes[str(macro_file)] = macro_file.stat().st_mtime

    if (
        _model_cache["models"] is not None
        and _model_cache["transform_dir"] == str(transform_dir)
        and _model_cache["mtime_map"] == current_mtimes
        and _model_cache["version"] == _MODEL_CACHE_VERSION
    ):
        return _model_cache["models"]

    models = (
        discover_all_models(project_dir)
        if transform_dir.name == "transform"
        else discover_models(transform_dir)
    )
    _model_cache["models"] = models
    _model_cache["mtime_map"] = current_mtimes
    _model_cache["transform_dir"] = str(transform_dir)
    _model_cache["version"] = _MODEL_CACHE_VERSION
    return models


# ---------------------------------------------------------------------------
# Identifier validation
# ---------------------------------------------------------------------------


def _validate_identifier(value: str, label: str = "identifier") -> str:
    """Validate that a value is a safe SQL identifier (no injection)."""
    from havn.engine.utils import validate_identifier

    try:
        return validate_identifier(value, label)
    except ValueError:
        raise HTTPException(400, f"Invalid {label}: {value!r}")


def _validate_schema_label(value: str) -> tuple[str | None, str]:
    """Validate a schema label that may include a catalog prefix.

    Accepts either a bare schema name (``bronze``) or a catalog-qualified
    pair (``__ducklake_metadata_warehouse.main``). Each component must
    pass the strict identifier check on its own. Returns
    ``(catalog_or_none, schema)``.
    """
    from havn.engine.utils import validate_identifier

    if "." in value:
        catalog, schema = value.split(".", 1)
        if "." in schema:
            raise HTTPException(400, f"Invalid schema label: {value!r}")
        try:
            validate_identifier(catalog, "catalog")
            validate_identifier(schema, "schema")
        except ValueError:
            raise HTTPException(400, f"Invalid schema label: {value!r}")
        return catalog, schema
    try:
        validate_identifier(value, "schema")
    except ValueError:
        raise HTTPException(400, f"Invalid schema label: {value!r}")
    return None, value


# ---------------------------------------------------------------------------
# Database helpers
# ---------------------------------------------------------------------------


def _require_db(backend: WarehouseBackend) -> None:
    """Raise 404 if the warehouse hasn't been initialized yet."""
    if not backend.exists():
        raise HTTPException(404, "Warehouse not found. Run a pipeline first.")


# ---------------------------------------------------------------------------
# Write queue + read pool
# ---------------------------------------------------------------------------
# The server holds one connection to the warehouse. The WriteQueue
# serializes all mutations through it on a single background thread; the
# read pool hands out cursors of the same connection, since DuckDB does not
# let this process open the file a second time read-only.
#
# The FastAPI dependency injectors still yield cursors, so existing
# route handlers are unchanged.

from havn.engine.backends import WarehouseBackend, create_backend
from havn.engine.write_queue import WriteQueue, create_read_pool, SharedConnPool, cursor_for

_backend: WarehouseBackend | None = None
_write_queue: WriteQueue | None = None
_read_pool: SharedConnPool | None = None
_init_lock = threading.RLock()
# Set by the exit hook: the interpreter is ending, so nothing may reopen the
# warehouse (and start a new write-queue thread) after it has been closed.
_exiting = False


def _get_backend() -> WarehouseBackend:
    """Return the active warehouse backend (singleton).

    Resolution order:
    1. ``app.state.backend_factory`` (set by havn-cloud's create_app call)
    2. ``create_backend(config.database)`` from the loaded project.yml
    """
    global _backend
    if _backend is not None:
        return _backend
    try:
        from havn.server.app import app as _app
        factory = getattr(_app.state, "backend_factory", None)
    except Exception:
        factory = None
    project_dir = _get_project_dir()
    if factory is not None:
        _backend = factory(project_dir, _get_config())
    else:
        config = _get_config()
        if config.branch.active:
            from havn.engine.branches import write_branch_record

            write_branch_record(config)
        _backend = create_backend(config.database, project_dir=project_dir)
    return _backend


def _get_shared_conn() -> duckdb.DuckDBPyConnection:
    """Get the write connection (for backward compatibility).

    Prefer using ``_get_write_queue()`` or ``_get_read_pool()`` directly.
    """
    return _get_write_queue().conn


def warehouse_answers() -> str | None:
    """None when the warehouse answers, else what is wrong with it."""
    from havn.engine.write_queue import cursor_for

    try:
        cur = cursor_for(_get_shared_conn())
        try:
            cur.execute("SELECT 1").fetchone()
        finally:
            cur.close()
    except Exception as e:
        return f"the warehouse does not answer ({type(e).__name__})"
    return None


def log_audit_shared(
    user: str,
    action: str,
    resource: str,
    detail: str | None = None,
    ip_address: str | None = None,
) -> None:
    """Write an audit entry through a cursor of the shared connection.

    Never through the shared connection itself: request threads run at the
    same time as the write-queue thread, and on DuckDB 2.0 a connection that
    another thread is using refuses the call instead of waiting for it.
    """
    from havn.engine.audit import log_audit

    cur = cursor_for(_get_shared_conn())
    try:
        log_audit(cur, user=user, action=action, resource=resource,
                  detail=detail, ip_address=ip_address)
    finally:
        cur.close()


def audit(conn, request: Request, user: dict, action: str, resource: str, detail: str = "") -> None:
    """Write down what ``user`` did. The log failing never stops the thing itself."""
    from havn.engine.audit import log_audit

    try:
        log_audit(conn, user=user.get("username", "anonymous"), action=action, resource=resource, detail=detail,
                  ip_address=request.client.host if request.client else None)
    except Exception:
        logger.debug("Audit write failed for %s", action, exc_info=True)


def _get_write_queue() -> WriteQueue:
    """Get or create the write queue singleton."""
    global _write_queue, _read_pool
    with _init_lock:
        if _exiting:
            raise RuntimeError("The server is shutting down; the warehouse connection is closed")
        if _write_queue is None or _read_pool is None:
            backend = _get_backend()
            project_dir = _get_project_dir()
            if _write_queue is None:
                _write_queue = WriteQueue(backend)
                from havn.engine.database import ensure_meta_table
                ensure_meta_table(_write_queue.conn)
                # Register user-defined macros from macros/ directory
                try:
                    from havn.engine.macros import register_macros
                    register_macros(_write_queue.conn, project_dir)
                except Exception:
                    logger.debug("Macro registration skipped (no macros/ dir or error)")
                # Clean up stale orchestration runs
                try:
                    from havn.engine.orchestration import mark_stale_runs_failed
                    mark_stale_runs_failed(_write_queue.conn)
                except Exception:
                    logger.debug("mark_stale_runs_failed skipped on startup")
            if _read_pool is None:
                _read_pool = create_read_pool(backend, _write_queue.conn)
        return _write_queue


def _get_read_pool() -> SharedConnPool:
    """Get the read pool, initializing if needed."""
    _get_write_queue()  # ensures both are initialized
    return _read_pool  # type: ignore[return-value]


def reregister_macros_on_shared_conns(project_dir: Path) -> None:
    """Re-register all macros on the live write connection after a macros/ file change.

    Called by the FileWatcher's macro-change callback so that edits to
    ``macros/*.py`` or ``macros/*.sql`` take effect immediately without
    restarting the server.  The operation is submitted through the WriteQueue
    so it executes on the single write thread, avoiding races with in-flight
    queries on the same connection.
    """
    global _write_queue
    wq = _write_queue
    if wq is None:
        # Server not yet initialised — nothing to refresh.
        return

    from havn.engine.macros import register_macros, reset_macro_state

    macro_logger = logging.getLogger("havn.macros")

    def _reload(conn, project_dir: Path) -> int:
        reset_macro_state()
        count = register_macros(conn, project_dir, force_reload=True)
        macro_logger.info(
            "Hot-reloaded macros from %s (%d registered)", project_dir / "macros", count
        )
        return count

    try:
        future = wq.submit(_reload, project_dir, _queue_timeout=10.0)
        future.result(timeout=15.0)
    except Exception as exc:
        macro_logger.warning("Macro hot-reload failed: %s", exc)


# Held by the background checkpoint from before it takes the write connection
# until its cursor is closed, and by reset_shared_conn() around closing the
# connection, so a reset can never close the connection under a running
# checkpoint (that crashed the process natively, with no traceback). Lock
# order: _conn_use_lock first, _init_lock second, on both paths.
_conn_use_lock = threading.Lock()
_checkpoint_cursor: duckdb.DuckDBPyConnection | None = None
# The last background checkpoint thread started (see app.py). A reset and
# shutdown wait for it after closing the connection, so it is not still
# running when the caller goes on, or when the interpreter exits.
_checkpoint_thread: threading.Thread | None = None
# How long a reset waits for an interrupted checkpoint before logging that it
# is still waiting.
_RESET_WAIT_WARN_S = 5.0
# Bound on each wait at shutdown, and on waiting for the checkpoint thread to
# end after a reset. Shutdown waits only when it races new work, and then at
# most for: the checkpoint lock, putting the write queue's stop sentinel (2 s,
# WriteQueue.close), the write-queue worker, and the checkpoint thread; about
# 8 s in all.
_THREAD_STOP_TIMEOUT_S = 2.0
# What kept the connection open at the last shutdown attempt, if anything.
_left_open_reason: str | None = None


@contextmanager
def background_write_cursor():
    """A cursor of the live write connection for background maintenance.

    Yields None when there is no write connection: background work never
    creates the warehouse or the write queue. While the block runs,
    reset_shared_conn() cannot close the connection; a reset that arrives
    interrupts the cursor and waits for the block to end.
    """
    global _checkpoint_cursor
    from havn.engine.write_queue import cursor_for

    with _conn_use_lock:
        with _init_lock:
            wq = _write_queue
        if wq is None:
            yield None
            return
        cur = cursor_for(wq.conn)
        _checkpoint_cursor = cur
        try:
            yield cur
        finally:
            _checkpoint_cursor = None
            try:
                cur.close()
            except Exception:
                logger.debug("Closing the background cursor failed", exc_info=True)


def _acquire_conn_use_lock(timeout: float | None = None) -> bool:
    """Take _conn_use_lock for a reset, interrupting a running checkpoint.

    The reset is about to close the connection, so the checkpoint's work is
    moot: interrupting it bounds the wait to how long DuckDB takes to notice
    the interrupt, instead of the full checkpoint. With ``timeout``, gives up
    that many seconds after the interrupt and returns False.
    """
    if _conn_use_lock.acquire(timeout=0.05):
        return True
    cur = _checkpoint_cursor
    if cur is not None:
        try:
            cur.interrupt()
        except Exception:
            logger.debug("Interrupting the checkpoint failed", exc_info=True)
    if timeout is not None:
        return _conn_use_lock.acquire(timeout=timeout)
    if _conn_use_lock.acquire(timeout=_RESET_WAIT_WARN_S):
        return True
    logger.warning("Connection reset is waiting for a background checkpoint to stop")
    return _conn_use_lock.acquire()


def checkpoint_started(thread: threading.Thread) -> None:
    """Count a background checkpoint as in flight and record its thread.

    Called by app.py before the thread starts. The checkpoint counts as a
    request in flight, so a branch switch waits for it; _inflight
    ["checkpoint"] marks that one of the counted requests is the checkpoint,
    changed together with the count under the same lock, so shutdown can
    leave out exactly that one.
    """
    global _checkpoint_thread
    with _inflight_lock:
        _inflight["count"] += 1
        _inflight["checkpoint"] = 1
        _checkpoint_thread = thread


def checkpoint_finished(*, started: bool = True) -> None:
    """Undo checkpoint_started(); ``started=False`` when the thread never ran."""
    global _checkpoint_thread
    with _inflight_lock:
        _inflight["count"] = max(0, _inflight["count"] - 1)
        _inflight["checkpoint"] = 0
        if not started:
            _checkpoint_thread = None


def _checkpoint_alive() -> bool:
    thread = _checkpoint_thread
    return thread is not None and thread.is_alive()


def _join_checkpoint_thread(timeout: float) -> None:
    """Wait up to ``timeout`` seconds for the checkpoint thread to end.

    Called with _conn_use_lock released: a checkpoint thread that has not
    taken it yet needs it to find the connection gone and return.
    """
    thread = _checkpoint_thread
    if thread is None or thread is threading.current_thread() or thread.ident is None:
        return
    thread.join(timeout)
    if thread.is_alive():
        logger.warning("The background checkpoint thread did not end within %.0f s", timeout)


def reset_shared_conn() -> None:
    """Close and reset connections (e.g. after DB file changes)."""
    _acquire_conn_use_lock()
    try:
        _reset_shared_conn_locked()
    finally:
        _conn_use_lock.release()
    _join_checkpoint_thread(_THREAD_STOP_TIMEOUT_S)


@contextmanager
def warehouse_closed(holding: GateTicket, seconds: float = 10.0) -> Iterator[None]:
    """Nothing in this process has the warehouse open while the block runs. Who asks for it meanwhile waits.

    For one request, which holds the run gate with ``holding``. Pages that ask
    for something are waited out for ``seconds``; then, or at once when it is
    work that takes time, :class:`WarehouseBusy` says what is in the way.
    """
    until = time.monotonic() + seconds
    if not _acquire_conn_use_lock(timeout=seconds):
        raise WarehouseBusy("the warehouse is being tidied up")
    try:
        while True:
            # With this held, nobody gets a new cursor, so what is counted is all there is.
            _init_lock.acquire()
            blocker = _shutdown_blocker(1, holding=holding)
            if blocker is None:
                break
            _init_lock.release()
            if time.monotonic() >= until:
                raise WarehouseBusy(blocker)
            time.sleep(0.05)
        try:
            _reset_shared_conn_locked()
            yield
        finally:
            _init_lock.release()
    finally:
        _conn_use_lock.release()
    _join_checkpoint_thread(_THREAD_STOP_TIMEOUT_S)


class WarehouseBusy(Exception):
    """Something has the warehouse open. The text says what."""


def _shutdown_blocker(own_requests: int = 0, *, holding: GateTicket | None = None) -> str | None:
    """Why the connection must stay open at shutdown, or None.

    What blocks a branch switch, plus the users of the connection that hold
    no request or run lock: statements the resource manager is running
    (model builds, notebook, governed and /v1/sql queries, webhook flushes)
    and writes queued or running in the write queue. A background checkpoint
    counts itself as a request in flight; it is not a blocker here, since
    shutdown interrupts it and waits for it.
    """
    blocker = _switch_blocker(own_requests, exclude_checkpoint=True, holding=holding)
    if blocker:
        return blocker
    try:
        from havn.engine.resource_manager import get_resource_manager

        labels = [t.label for t in get_resource_manager().active_tasks()]
    except Exception:
        labels = []
    if labels:
        return f"{', '.join(sorted(labels))} still running"
    wq = _write_queue
    if wq is not None and wq.busy:
        return "a write is still running in the write queue"
    return None


def shutdown_shared_conn() -> None:
    """Close the warehouse connection when the server stops, if nothing uses it.

    While anything still runs on the connection it is left open, as it was
    before shutdown closed it at all: closing it under a running statement
    can crash the process. Otherwise the same as reset_shared_conn(), with
    every wait bounded by _THREAD_STOP_TIMEOUT_S.
    """
    global _left_open_reason
    if _write_queue is None and not _checkpoint_alive():
        # Nothing was opened (or it is closed already): return before
        # _shutdown_blocker() imports the app, for processes such as
        # `havn transform` that only import this module.
        return
    blocker = _shutdown_blocker()
    if blocker:
        # The exit hook repeats the server's own shutdown; say it once.
        if _write_queue is not None and blocker != _left_open_reason:
            logger.warning("Leaving the warehouse connection open at shutdown: %s", blocker)
        _left_open_reason = blocker
        return
    if _acquire_conn_use_lock(timeout=_THREAD_STOP_TIMEOUT_S):
        try:
            _reset_shared_conn_locked(queue_timeout=_THREAD_STOP_TIMEOUT_S, keep_open_if_running=True)
        finally:
            _conn_use_lock.release()
    else:
        logger.warning("A background checkpoint did not stop; leaving the warehouse connection open")
    _join_checkpoint_thread(_THREAD_STOP_TIMEOUT_S)


def _close_at_exit() -> None:
    """Close the warehouse connection before the interpreter finalizes.

    A daemon thread still inside a DuckDB call at finalization is torn down
    mid-call, which can abort the process.
    """
    global _exiting
    with _init_lock:
        _exiting = True
    shutdown_shared_conn()


atexit.register(_close_at_exit)


def _reset_shared_conn_locked(queue_timeout: float = 5.0, *, keep_open_if_running: bool = False) -> None:
    """Close the write queue, read pool and backend and forget them.

    With ``keep_open_if_running`` (shutdown), a write-queue worker that does
    not stop in time keeps its connection, and the queue, pool and backend
    stay recorded here, since the warehouse is still open.
    """
    global _backend, _write_queue, _read_pool, _left_open_reason
    _left_open_reason = None
    with _init_lock:
        if _write_queue is not None:
            try:
                closed = _write_queue.close(timeout=queue_timeout, keep_open_if_running=keep_open_if_running)
            except Exception:
                closed = True
            if not closed:
                return
            _write_queue = None
        if _read_pool is not None:
            try:
                _read_pool.close()
            except Exception:
                pass
            _read_pool = None
        if _backend is not None:
            try:
                _backend.close()
            except Exception:
                pass
            _backend = None


# ---------------------------------------------------------------------------
# Branch warehouses: follow git checkouts
# ---------------------------------------------------------------------------
# With `branches.enabled`, the warehouse depends on the checked-out git
# branch. The server pins the head it last switched to ("applied") and
# resolves every config against it; a checkout is noticed by reading
# .git/HEAD (throttled, see the middleware in app.py and the git checkout
# route) and the connection is moved only when nothing is using it: no
# pipeline, deploy or change build in flight and no other request open. Until
# then the switch is reported as pending and retried on the next request, so
# a build never has its warehouse closed under it.

_branch_lock = threading.Lock()
_branch_state: dict[str, Any] = {
    "applied": None,       # GitHead the server serves
    "project": None,       # project dir the applied head belongs to
    "pending": None,       # {"branch", "head", "reason"} while a switch waits
    "checked": 0.0,        # monotonic time of the last HEAD read
    "switched_at": None,   # wall time of the last switch
}
_BRANCH_CHECK_INTERVAL = 1.0
_inflight_lock = threading.Lock()
_inflight = {"count": 0, "checkpoint": 0}  # see checkpoint_started()


def applied_git_head():
    """The git head the server's warehouse resolution is pinned to."""
    from havn.engine.branches import read_git_head

    project = str(_get_project_dir())
    if _branch_state["applied"] is None or _branch_state["project"] != project:
        _branch_state["applied"] = read_git_head(project)
        _branch_state["project"] = project
        _branch_state["pending"] = None
    return _branch_state["applied"]


def request_started() -> None:
    with _inflight_lock:
        _inflight["count"] += 1


def request_finished() -> None:
    with _inflight_lock:
        _inflight["count"] = max(0, _inflight["count"] - 1)


def _switch_blocker(own_requests: int, *, exclude_checkpoint: bool = False, holding: GateTicket | None = None) -> str | None:
    """Why the warehouse cannot be switched right now, or None.

    ``exclude_checkpoint`` leaves a running background checkpoint out of the
    requests in flight, and ``holding`` the run gate's ticket of who asks.
    """
    try:
        from havn.server.routes.pipeline import _pipeline_state

        if _pipeline_state.get("running"):
            label = _pipeline_state.get("operation_label") or _pipeline_state.get("operation") or "pipeline"
            return f"{label} is running"
    except Exception:
        pass
    try:
        # A scheduled run (`havn serve --schedule`) holds the run gate.
        from havn.engine.run_gate import gate_for

        gate = gate_for(_get_project_dir())
        busy = gate.busy()
        if busy is not None and gate.holders() != [holding]:
            return f"{', '.join(busy.labels) or 'a run'} is running"
    except Exception:
        pass
    try:
        from havn.engine.deploy import _deploy_lock

        if _deploy_lock.locked():
            return "a deploy is running"
    except Exception:
        pass
    try:
        from havn.engine.pr import _build_lock

        if _build_lock.locked():
            return "a change build is running"
    except Exception:
        pass
    with _inflight_lock:
        others = _inflight["count"] - own_requests
        if exclude_checkpoint:
            others -= _inflight["checkpoint"]
    if others > 0:
        return f"{others} other request(s) are using the warehouse"
    return None


def sync_branch_warehouse(*, force: bool = False, own_requests: int = 1) -> dict:
    """Move the server onto the checked-out branch's warehouse, when safe.

    ``own_requests`` is how many in-flight requests belong to the caller (the
    request running this check), so they do not count as "busy". Returns
    :func:`branch_sync_state`.
    """
    from havn.engine.branches import read_git_head

    applied = applied_git_head()
    now = time.monotonic()
    if not force and now - _branch_state["checked"] < _BRANCH_CHECK_INTERVAL:
        return branch_sync_state()
    _branch_state["checked"] = now
    project = _get_project_dir()
    live = read_git_head(project)
    if live.key == applied.key:
        _branch_state["pending"] = None
        return branch_sync_state()

    with _branch_lock:
        applied = applied_git_head()
        if live.key == applied.key:
            return branch_sync_state()
        blocker = _switch_blocker(own_requests)
        if blocker:
            _branch_state["pending"] = {"branch": live.branch, "head": live.key, "reason": blocker}
            return branch_sync_state()
        try:
            before = _get_config().database.model_dump()
        except Exception:
            before = None
        _branch_state["applied"] = live
        _branch_state["pending"] = None
        _branch_state["switched_at"] = time.time()
        _clear_config_cache()
        try:
            after = _get_config().database.model_dump()
        except Exception:
            after = None
        if before != after:
            # Close the old warehouse before anything opens the new one:
            # on Windows DuckDB holds an exclusive lock per file.
            reset_shared_conn()
            logger.info(
                "git checkout %s: warehouse is now %s",
                live.branch or "(detached)", (after or {}).get("path"),
            )
    return branch_sync_state()


def branch_sync_state() -> dict:
    head = _branch_state["applied"]
    return {
        "head": head.key if head is not None else None,
        "pending": _branch_state["pending"],
        "switched_at": _branch_state["switched_at"],
    }


def get_db() -> Generator[duckdb.DuckDBPyConnection, None, None]:
    """FastAPI dependency: yields a cursor from the write connection."""
    _require_db(_get_backend())
    wq = _get_write_queue()
    cursor = wq.cursor()
    try:
        yield cursor
    finally:
        cursor.close()


def get_db_autocreate() -> Generator[duckdb.DuckDBPyConnection, None, None]:
    """FastAPI dependency: yields a cursor, creating the database if it doesn't exist."""
    wq = _get_write_queue()
    cursor = wq.cursor()
    try:
        yield cursor
    finally:
        cursor.close()


def get_db_readonly() -> Generator[duckdb.DuckDBPyConnection, None, None]:
    """FastAPI dependency: yields a read cursor from the read pool."""
    _require_db(_get_backend())
    pool = _get_read_pool()
    with pool.connection() as cursor:
        yield cursor


def get_db_readonly_optional() -> Generator[duckdb.DuckDBPyConnection | None, None, None]:
    """FastAPI dependency: yields a read cursor, or None if DB doesn't exist."""
    if not _get_backend().exists():
        yield None
        return
    pool = _get_read_pool()
    with pool.connection() as cursor:
        yield cursor


DbConn = Annotated[duckdb.DuckDBPyConnection, Depends(get_db)]
DbConnAutoCreate = Annotated[duckdb.DuckDBPyConnection, Depends(get_db_autocreate)]
DbConnReadOnly = Annotated[duckdb.DuckDBPyConnection, Depends(get_db_readonly)]
DbConnReadOnlyOptional = Annotated[
    duckdb.DuckDBPyConnection | None, Depends(get_db_readonly_optional)
]


# ---------------------------------------------------------------------------
# Authentication & authorization
# ---------------------------------------------------------------------------


# token -> (stored at, user or None, deadline), times on _clock(). The deadline
# is when the token itself expires (None: no expiry, or an invalid token).
_token_cache: dict[str, tuple[float, dict | None, float | None]] = {}
_token_cache_lock = threading.Lock()
_TOKEN_CACHE_TTL = 30.0
_TOKEN_CACHE_MAX = 1000
# Bumped by every invalidation. A lookup that started before an invalidation
# must not store its (possibly revoked) result afterwards.
_token_cache_generation = 0
# The cache's clock; a module attribute so tests can move it.
_clock = time.monotonic


def _cached_validate_token(token: str) -> dict | None:
    """Validate a token with a short-lived cache.

    Token validation queries the write queue on every authenticated request.
    Without a cache, a heavy-traffic server serializes all requests through
    the single write connection just to look up the same token row repeatedly.

    An entry is served for at most ``_TOKEN_CACHE_TTL`` seconds and never past
    the token's own expiry. A result read before ``invalidate_token_cache()``
    ran is returned to its caller but not stored, so a password change or
    user deletion that races a lookup cannot re-cache the revoked token.
    """
    now = _clock()
    with _token_cache_lock:
        entry = _token_cache.get(token)
        if entry and (now - entry[0]) < _TOKEN_CACHE_TTL and (
            entry[2] is None or now < entry[2]
        ):
            return entry[1]
        generation = _token_cache_generation
    wq = _get_write_queue()
    cursor = wq.cursor()
    try:
        from havn.engine import auth

        result, remaining = auth.validate_token_with_expiry(cursor, token)
    finally:
        cursor.close()
    deadline = now + remaining if remaining is not None else None
    with _token_cache_lock:
        if generation == _token_cache_generation:
            if len(_token_cache) > _TOKEN_CACHE_MAX:
                for k in list(_token_cache.keys())[: _TOKEN_CACHE_MAX // 2]:
                    _token_cache.pop(k, None)
            _token_cache[token] = (now, result, deadline)
    return result


def invalidate_token_cache(token: str | None = None) -> None:
    """Drop one or all entries from the token cache.

    Called by logout / revoke flows so a revoked token cannot continue
    to be accepted until the TTL elapses. Also stops lookups already in
    flight from storing what they read.
    """
    global _token_cache_generation
    with _token_cache_lock:
        _token_cache_generation += 1
        if token is None:
            _token_cache.clear()
        else:
            _token_cache.pop(token, None)


#: Who everyone is on a server without sign-in.
LOCAL_ADMIN = {"username": "local", "role": "admin", "display_name": "Local User"}


def _get_user(request: Request) -> dict | None:
    """The user a request is from, or None. The local admin when sign-in is off.

    When an administrator looks at a page as somebody else, it is that person.
    """
    from havn.server import view_as

    user = _signed_in(request)
    said = view_as.asked(request)
    if not said or user is None:
        return user
    if not view_as.may_ask(user):
        raise HTTPException(403, view_as.NOT_YOURS)
    if not view_as.may_open(request.method, request.scope["path"]):
        raise HTTPException(403, view_as.CLOSED)
    cursor = _get_write_queue().cursor()
    try:
        seen_as = view_as.user_for(said, user, cursor)
    finally:
        cursor.close()
    if seen_as is None:
        raise HTTPException(404, "There is nobody by that name to see havn as")
    return seen_as


def _signed_in(request: Request) -> dict | None:
    from havn.engine import server_key
    from havn.engine.governance.viewer import AGENT_HEADER
    from havn.server import agent_access

    credential = agent_access.bearer(request)
    if credential:
        # Also with sign-in off: the credential takes away, whoever sends it.
        if not agent_access.may_open(request.method, request.scope["path"]):
            return None
        return agent_access.user_for(credential)

    agent = {"agent": True} if request.headers.get(AGENT_HEADER) else {}
    auth_header = request.headers.get("authorization", "")
    token = auth_header[7:] if auth_header.startswith("Bearer ") else ""
    if server_key.presented(token):
        client, server = request.client, request.scope.get("server") or (None,)
        if not server_key.accepts(token, client.host if client else None, server[0], request.headers):
            return None
        return {**LOCAL_ADMIN, "username": server_key.USERNAME, "display_name": "Command line",
                "command_line": True, **agent}
    if not _get_auth_enabled():
        return {**LOCAL_ADMIN, **agent}
    if not token:
        return None
    user = _cached_validate_token(token)
    return {**user, **agent} if user and agent else user


def _require_user(request: Request) -> dict:
    """Require authentication. Raises 401 if not authenticated."""
    user = _get_user(request)
    if user is None:
        raise HTTPException(401, "Authentication required")
    asked_by(user.get("viewed_by") or user.get("username"))
    return user


def _authenticate_websocket(websocket) -> dict | None:
    """Validate auth for a WebSocket connection.

    Checks the 'token' query parameter. Returns user dict if valid,
    or a default admin dict if auth is disabled. Returns None if invalid.
    """
    if not _get_auth_enabled():
        return dict(LOCAL_ADMIN)

    token = websocket.query_params.get("token", "")
    if not token:
        return None

    # Same cached lookup as HTTP requests, so a revoked token is refused on
    # both paths once the cache is invalidated, and a reconnect storm does not
    # queue a token query per socket.
    return _cached_validate_token(token)


# Close code for a socket whose session ended (RFC 6455 "policy violation").
WS_SESSION_ENDED = 1008


def _revalidate_websocket(websocket, ws_user: dict) -> dict | None:
    """Re-check an open socket's token before handling one of its messages.

    Returns the user as now stored, or None once the token connected with no
    longer validates (password changed, user deleted, token expired) or now
    belongs to someone else. Served from the token cache, so the common case
    costs a dict lookup; with auth off it returns the local admin, as at
    connect.
    """
    current = _authenticate_websocket(websocket)
    if current is None or current.get("username") != ws_user.get("username"):
        return None
    return current


def _require_permission(request: Request, permission: str) -> dict:
    """Require a specific permission."""
    user = _require_user(request)
    from havn.engine.auth import has_permission

    if user.get("agent_session") and permission != "read":
        # Whatever the person may do: an agent proposes, and they do it.
        raise HTTPException(403, "The assistant can only read here")
    if not has_permission(user["role"], permission):
        # Audit the permission denial
        try:
            from havn.engine.audit import log_audit

            conn = _get_shared_conn()
            cursor = conn.cursor()
            try:
                client_ip = request.client.host if request.client else None
                log_audit(
                    cursor,
                    user=user["username"],
                    action="permission_denied",
                    resource=str(request.url.path),
                    detail=f"Required: {permission}, role: {user['role']}",
                    ip_address=client_ip,
                )
            finally:
                cursor.close()
        except Exception:
            pass  # don't break auth flow on audit failure
        raise HTTPException(403, f"Permission denied: {permission}")
    if permission != "read":
        from havn.engine import no_python

        if no_python.is_no_python(user) and not no_python.may_change(request.method, request.url.path):
            raise HTTPException(403, no_python.REFUSED)
    return user


def _has_permission(request: Request, permission: str) -> bool:
    """Whether :func:`_require_permission` would let the request through, without noting a refusal."""
    from havn.engine.auth import has_permission

    user = _require_user(request)
    return has_permission(user["role"], permission) and not (user.get("agent_session") and permission != "read")


def _require_simple_permission(request: Request, permission: str) -> dict:
    """:func:`_require_permission` for the simple view's own routes, and for nothing else.

    The user it returns sees a column that is hidden from the language model
    only, and nobody sees one that is hidden from everybody (:mod:`havn.engine.ai.gate`).
    """
    from havn.engine.governance.viewer import on_page

    return on_page(_require_permission(request, permission))


# ---------------------------------------------------------------------------
# Governance (masking + row-level security)
# ---------------------------------------------------------------------------


def _govern(sql: str, user: dict, conn, *, params=None):
    """Govern ``sql`` for ``user``: masking and row policies, or a 403.

    Every route that hands warehouse rows to a person runs its SQL through
    this (see ``havn.engine.governance``). Returns a GovernedQuery: execute
    ``.sql`` and pass the rows through ``.post_mask(columns, rows, conn)``.
    """
    from havn.engine.governance import govern_query
    from havn.engine.masking_rewriter import MaskedColumnAccessError

    try:
        return govern_query(sql, user, conn, project_dir=_get_project_dir(), params=params)
    except MaskedColumnAccessError as e:
        raise HTTPException(403, str(e))


def _is_governed(user: dict, conn) -> bool:
    """Whether any masking or row policy applies to ``user``."""
    from havn.engine.governance import is_governed

    return is_governed(conn, user, _get_project_dir())


def _governed_relation(user: dict, conn, schema: str, table: str) -> bool:
    """Whether masking or row policies apply to ``user`` on this relation."""
    from havn.engine.governance import viewer_policies

    try:
        vp = viewer_policies(conn, user, _get_project_dir())
    except Exception:
        return user.get("role") != "admin" or bool(user.get("agent"))
    key = (schema.lower(), table.lower())
    if key in vp.rows or key in vp.masked or key in vp.opaque:
        return True
    cat = vp.snapshot.catalog
    return bool(set(cat.closure(key)) & vp.governed_base_tables())


def _governed_tables(user: dict, conn):
    """Says of a table, by its ``schema.name``, whether a mask or a row policy applies to what ``user`` reads of it.

    One look at the policies for a whole list of tables, where ``_governed_relation`` looks once for each.
    """
    from havn.engine.governance import viewer_policies

    try:
        vp = viewer_policies(conn, user, _get_project_dir())
    except Exception:
        closed = user.get("role") != "admin" or bool(user.get("agent"))
        return lambda _name: closed
    if not vp.subject_to_policies:
        return lambda _name: False
    base = vp.governed_base_tables()
    known = vp.snapshot.catalog
    closure = known.closure

    def governed(name: str) -> bool:
        parts = str(name or "").lower().split(".")
        if len(parts) != 2:
            return True
        key = (parts[0], parts[1])
        # A model that was never built is in no catalog, so what it reads is not known.
        if key not in known.tables and key not in known.views:
            return True
        return key in vp.rows or key in vp.masked or key in vp.opaque or bool(set(closure(key)) & base)

    return governed


_SCRIPT_ENDINGS = frozenset({"py", "sql", "ipynb", "dlt", "yml", "yaml"})


def _counts_withheld(user: dict, conn):
    """Says of a table, by its ``schema.name``, whether how many rows it holds is kept from ``user``.

    It is where a row policy filters what they read of it: the stored count
    is of every row, the ones they cannot see too. A run over several tables,
    or a name that is a script and no table, has a sum that is kept back when
    any table could be: ask for those with the script's name, or with none.
    """
    from havn.engine.governance import viewer_policies

    try:
        vp = viewer_policies(conn, user, _get_project_dir())
    except Exception:
        closed = user.get("role") != "admin" or bool(user.get("agent"))
        return lambda _name=None: closed
    if not vp.rows:
        return lambda _name=None: False

    def withheld(name: str | None = None) -> bool:
        parts = str(name or "").lower().split(".")
        if len(parts) != 2 or "/" in parts[0] or parts[1] in _SCRIPT_ENDINGS:
            return True
        key = (parts[0], parts[1])
        return key in vp.rows or key in vp.opaque or vp.reaches_rls(key)

    return withheld


#: In the place of what a check, an anomaly or a failed build noted about a table.
DETAILS_KEPT_BACK = "The details are kept back: a mask or a row policy applies to what you read of this table."


def _details_withheld(user: dict, conn):
    """Says of a table, by its ``schema.name``, whether what was noted about it is kept from ``user``.

    The text of a failed check, an anomaly or a failed build is written from
    every row of the table: it gives counts, and it can quote values. It is
    kept from somebody a mask or a row policy applies to there. A script is no
    table, and what a script printed is shown as before.
    """
    governed = _governed_tables(user, conn)

    def withheld(name: str | None) -> bool:
        parts = str(name or "").lower().split(".")
        if len(parts) != 2 or "/" in parts[0] or parts[1] in _SCRIPT_ENDINGS:
            return False
        return governed(str(name))

    return withheld


def _without_withheld_counts(user: dict, conn, items: list[dict], *, name: str | None = "target",
                             counts: tuple[str, ...] = ("rows_affected",),
                             details: tuple[str, ...] = ("error",)) -> list[dict]:
    """``items`` without the row counts and the noted details that are kept from ``user``.

    Each is named by ``item[name]``. A detail that is empty stays empty.
    """
    withheld = _counts_withheld(user, conn)
    noted = _details_withheld(user, conn)
    for item in items:
        if withheld(item.get(name) if name else None):
            for count in counts:
                if count in item:
                    item[count] = None
        if name and noted(item.get(name)):
            for detail in details:
                if item.get(detail):
                    item[detail] = DETAILS_KEPT_BACK
    return items


def _checks_without_details(noted, results: list[dict]) -> list[dict]:
    """Contract results without what they noted about a table ``noted`` keeps back.

    ``assertions`` is the list of checks; a stored result has the same list as JSON in ``detail``.
    """
    import json

    def bare(checks) -> list[dict]:
        return [{**c, "detail": DETAILS_KEPT_BACK if c.get("detail") else c.get("detail")} for c in checks or []]

    shown = []
    for result in results:
        if noted(result.get("model")):
            result = dict(result)
            if result.get("error"):
                result["error"] = DETAILS_KEPT_BACK
            if "assertions" in result:
                result["assertions"] = bare(result["assertions"])
            if result.get("detail"):
                try:
                    stored = result["detail"]
                    result["detail"] = json.dumps(bare(json.loads(stored) if isinstance(stored, str) else stored))
                except (TypeError, ValueError, AttributeError):
                    result["detail"] = json.dumps([])
        shown.append(result)
    return shown


def _holds_accounts(conn) -> bool:
    """Whether people sign in with accounts that are kept in this warehouse."""
    from havn.engine.database import meta_column_exists

    if conn is None or not meta_column_exists(conn, "users"):
        return False
    return conn.execute("SELECT count(*) FROM _havn.users").fetchone()[0] > 0


# ---------------------------------------------------------------------------
# Rate limiting
# ---------------------------------------------------------------------------

_login_attempts: dict[str, list[float]] = {}
_login_attempts_lock = threading.Lock()
_RATE_LIMIT_WINDOW = 60.0
_RATE_LIMIT_MAX = 5
_RATE_LIMIT_MAX_KEYS = 10_000

# Second login limit, keyed on the username being tried. Failed attempts are
# counted for the username from one address, and for the username over all
# addresses with a higher limit: somebody guessing from one place is stopped
# after a few tries without keeping the user out from everywhere else, and
# guesses spread over many addresses are still bounded. Only failed attempts
# use it up (a success hands its slot back), so a user who signs in often is
# never limited, and one colleague's typos do not lock out another account.
#
# The limit over all addresses is for places the user has not signed in from.
# An address with a sign-in of theirs behind it keeps its own count and is
# not held up by guesses from elsewhere, so nobody can keep a user out of the
# place they work from by guessing from many others.
_LOGIN_USER_WINDOW = 900.0
_LOGIN_USER_MAX = 10
_LOGIN_USER_MAX_ALL = 50
_LOGIN_KNOWN_DAYS = 90
_LOGIN_KNOWN_PER_USER = 16
_login_known: dict[str, list[str]] = {}
#: How the count of one user name from one address is keyed: this, the address, an @ and the name's key.
_LOGIN_FROM = "login-from:"

# Longest window of any limit above: keys idle for longer are evicted.
_RATE_LIMIT_SWEEP_WINDOW = max(_RATE_LIMIT_WINDOW, _LOGIN_USER_WINDOW)


def _login_user_key(username: str) -> str:
    """Rate-limit key for a username: case variants share one bucket.

    Applied to whatever is typed, before the user is looked up, so the limit
    behaves the same for usernames that exist and ones that do not.
    """
    import unicodedata

    return "login-user:" + unicodedata.normalize("NFKC", username).strip().casefold()


def _check_rate_limit(
    key: str,
    *,
    max_attempts: int | None = None,
    window: float | None = None,
) -> None:
    """Enforce rate limiting. Raises 429 if too many attempts.

    Defaults to the per-address login limit (5 per 60 seconds).
    """
    limit = _RATE_LIMIT_MAX if max_attempts is None else max_attempts
    span = _RATE_LIMIT_WINDOW if window is None else window
    now = time.time()
    # FastAPI runs sync handlers on a threadpool, so concurrent logins hit this
    # from several threads at once. Without the lock the read-modify-write below
    # loses updates (letting attempts past the cap) and the eviction sweep can
    # raise "dictionary changed size during iteration" out of the login handler.
    with _login_attempts_lock:
        attempts = _login_attempts.get(key, [])
        attempts = [t for t in attempts if now - t < span]
        over_limit = len(attempts) >= limit
        if not over_limit:
            attempts.append(now)
        _login_attempts[key] = attempts
        if len(_login_attempts) > _RATE_LIMIT_MAX_KEYS:
            stale = [
                k
                for k, v in list(_login_attempts.items())
                if not v or now - v[-1] > _RATE_LIMIT_SWEEP_WINDOW
            ]
            for k in stale:
                del _login_attempts[k]
    if over_limit:
        logger.warning("Rate limit exceeded for %s", key)
        raise HTTPException(429, "Too many login attempts. Try again later.")


def _signed_in_from(key: str, username: str, address: str | None) -> bool:
    """Whether this user has signed in from this address before.

    From memory first. After a restart the audit log is asked, and only when
    the limit over all addresses is used up, which is when the answer matters.
    """
    if not address or address == "unknown":
        return False
    with _login_attempts_lock:
        if address in _login_known.get(key, ()):
            return True
        now = time.time()
        used = sum(1 for t in _login_attempts.get(key, ()) if now - t < _LOGIN_USER_WINDOW)
    if used < _LOGIN_USER_MAX_ALL:
        return False
    try:
        from havn.engine.write_queue import cursor_for

        cur = cursor_for(_get_shared_conn())
        try:
            # Sign-ins are few; the name is compared the way the limit's key is made.
            rows = cur.execute(
                'SELECT DISTINCT "user" FROM _havn.audit_log '
                "WHERE action = 'login' AND detail = 'success' AND ip_address = ? "
                f"AND timestamp > now() - INTERVAL {_LOGIN_KNOWN_DAYS} DAY",
                [address],
            ).fetchall()
        finally:
            cur.close()
    except Exception:
        return False
    if not any(_login_user_key(str(r[0])) == key for r in rows):
        return False
    _remember_sign_in(key, address)
    return True


def _remember_sign_in(key: str, address: str) -> None:
    with _login_attempts_lock:
        if len(_login_known) > _RATE_LIMIT_MAX_KEYS:
            _login_known.clear()
        places = _login_known.setdefault(key, [])
        if address in places:
            places.remove(address)
        places.append(address)
        del places[:-_LOGIN_KNOWN_PER_USER]


def _check_login_user_limit(username: str, address: str | None = None) -> tuple[str, ...]:
    """Apply the per-username login limits; returns the keys to release on success.

    ``address`` is where the attempt comes from. Without one (a proxy that
    does not say who is behind it) every such attempt counts as one place.
    """
    key = _login_user_key(username)
    here = f"{_LOGIN_FROM}{address or 'unknown'}@{key}"
    taken: tuple[str, ...] = ()
    if not _signed_in_from(key, username, address):
        _check_rate_limit(key, max_attempts=_LOGIN_USER_MAX_ALL, window=_LOGIN_USER_WINDOW)
        taken = (key,)
    try:
        _check_rate_limit(here, max_attempts=_LOGIN_USER_MAX, window=_LOGIN_USER_WINDOW)
    except HTTPException:
        _release_rate_limit(taken, signed_in=False)
        raise
    return (*taken, here)


def _release_rate_limit(key: str | tuple[str, ...], *, signed_in: bool = True) -> None:
    """Hand back one attempt recorded by ``_check_rate_limit``.

    The slot is taken before the password is checked, so concurrent guesses
    cannot all slip past the limit while the hash runs; a successful login
    then returns it, and the address it came from is remembered for the user.
    """
    keys = (key,) if isinstance(key, str) else key
    with _login_attempts_lock:
        for one in keys:
            attempts = _login_attempts.get(one)
            if attempts:
                attempts.pop()
                if not attempts:
                    del _login_attempts[one]
    if signed_in:
        for one in keys:
            if one.startswith(_LOGIN_FROM):
                # The address first: a user name may hold an @, an address never does.
                address, _, name = one[len(_LOGIN_FROM):].partition("@")
                if address != "unknown":
                    _remember_sign_in(name, address)


# ---------------------------------------------------------------------------
# Utility functions
# ---------------------------------------------------------------------------

# The name route modules import it by.
_serialize = serialize_value


def _detect_language(path: Path) -> str:
    return {
        "sql": "sql",
        "py": "python",
        "yml": "yaml",
        "yaml": "yaml",
        "dpnb": "json",
    }.get(path.suffix.lstrip("."), "text")
