"""Running a script in a thread under time limits: output capture, idle detection, stopping it."""

from __future__ import annotations

import io
import logging
import sys
import threading
import time
from collections.abc import Callable
from contextlib import contextmanager

from havn.engine.script_waits import ScriptStop as _ScriptStop
from havn.engine.script_waits import Waits, watched

logger = logging.getLogger("havn.runner")


# Hard timeout: absolute max execution time (2 hours)
SCRIPT_TIMEOUT_SECONDS = 7200
# Idle timeout: no output and no CPU use for this long (30 minutes) means
# stuck. Generous, because a script waiting on a slow remote source looks
# exactly like this; a script can change it with `# @havn: idle_timeout=N`.
SCRIPT_IDLE_TIMEOUT_SECONDS = 1800
# Poll interval between activity checks while a script is running. Exposed as
# a module-level constant so tests can shorten it.
SCRIPT_POLL_INTERVAL_SECONDS = 5
# After a timeout, how long to keep trying to stop the script thread
# (interrupting DuckDB and raising in the thread) before giving up on it.
SCRIPT_STOP_GRACE_SECONDS = 5


# Script threads that timed out and could not be stopped, keyed by id() of
# the connection they hold. The thread keeps a reference to the connection,
# so the id cannot be reused while it is alive. A later run_script on the
# same connection refuses to start rather than race the orphan on a
# connection that is not thread-safe.
_orphaned: dict[int, tuple[list[threading.Thread], str]] = {}
_orphaned_lock = threading.Lock()


def orphaned_script(conn) -> str | None:
    """Name of a timed-out script still running on ``conn``, if any."""
    with _orphaned_lock:
        entry = _orphaned.get(id(conn))
        if entry is None:
            return None
        threads, name = entry
        if any(t.is_alive() for t in threads):
            return name
        del _orphaned[id(conn)]
        return None


def _raise_in_thread(thread: threading.Thread, exc_type: type[BaseException]) -> bool:
    """Ask the interpreter to raise ``exc_type`` in ``thread``.

    Takes effect at the thread's next bytecode, so it stops a Python loop
    but not a blocking C call. DuckDB queries are ended by
    ``conn.interrupt()``, and sleeps, programs and connections by
    engine/script_waits.py. Returns True once the exception is pending.
    """
    import ctypes

    ident = thread.ident
    if ident is None or _is_importing(ident):
        return False
    n = ctypes.pythonapi.PyThreadState_SetAsyncExc(
        ctypes.c_ulong(ident), ctypes.py_object(exc_type)
    )
    if n > 1:  # should not happen; undo rather than hit other threads
        ctypes.pythonapi.PyThreadState_SetAsyncExc(ctypes.c_ulong(ident), None)
        return False
    return n == 1


def _is_importing(ident: int) -> bool:
    """True if the thread is inside the import machinery right now.

    An exception raised mid-import leaves a half-initialised module in
    sys.modules ("partially initialized module 'pandas'") that breaks every
    later script in the process, so the stop is deferred to the next poll.
    """
    frame = sys._current_frames().get(ident)
    while frame is not None:
        if frame.f_code.co_filename.startswith("<frozen importlib"):
            return True
        frame = frame.f_back
    return False


def _stop_threads(conn, thread: threading.Thread, extra: list[threading.Thread], name: str, waits: Waits) -> bool:
    """Try to stop a timed-out script. True once every thread has exited.

    The stop exception is raised in ``thread`` once (deferred while it is
    importing); raising it again could land in cleanup code, such as
    a context manager's ``__exit__``, and leave process state half restored.
    After that only DuckDB is interrupted, repeatedly, since a script may
    run several queries on its way out. ``extra`` are threads the script
    started (a notebook's sandboxed cells) that may also use ``conn``; they
    cannot be raised into safely and are only waited for.
    """
    deadline = time.perf_counter() + SCRIPT_STOP_GRACE_SECONDS
    raised = False
    while True:
        alive = [t for t in [thread, *extra] if t.is_alive()]
        if not alive or time.perf_counter() >= deadline:
            return not alive
        try:
            conn.interrupt()
        except Exception:
            logger.debug("Script %s: conn.interrupt() failed", name, exc_info=True)
        if not raised and thread.is_alive():
            raised = _raise_in_thread(thread, _ScriptStop)
            if raised:
                waits.end()
        alive[0].join(timeout=min(0.25, max(0.0, deadline - time.perf_counter())))


class _StreamRouter:
    """A sys.stdout/sys.stderr stand-in that sends each thread's writes to
    that thread's buffer, and everyone else's to the stream it replaced.

    ``redirect_stdout`` swaps the process-wide stream, so a script that
    timed out and kept running held every other thread's output (CLI
    progress, server logs) in its buffer, possibly for good. The router is
    installed while a script runs and removed when the last one finishes.
    Threads a script starts itself write to the real stream.
    """

    def __init__(self, target):
        self.target = target
        self.routes: dict[int, io.StringIO] = {}

    def _out(self):
        return self.routes.get(threading.get_ident(), self.target)

    def write(self, s):
        return self._out().write(s)

    def writelines(self, lines):
        for line in lines:
            self.write(line)

    def flush(self):
        try:
            self._out().flush()
        except Exception:
            pass

    def __getattr__(self, name):  # encoding, isatty, fileno, ...
        return getattr(self.target, name)


_router_lock = threading.Lock()


@contextmanager
def _capture_thread_output(stdout_buf: io.StringIO, stderr_buf: io.StringIO):
    """Route the calling thread's stdout/stderr into the given buffers."""
    ident = threading.get_ident()
    attached: list[tuple[str, _StreamRouter]] = []
    with _router_lock:
        for attr, buf in (("stdout", stdout_buf), ("stderr", stderr_buf)):
            current = getattr(sys, attr)
            if not isinstance(current, _StreamRouter):
                current = _StreamRouter(current)
                setattr(sys, attr, current)
            current.routes[ident] = buf
            attached.append((attr, current))
    try:
        yield
    finally:
        with _router_lock:
            for attr, router in attached:
                router.routes.pop(ident, None)
                # Unwrap only if nobody replaced it meanwhile.
                if not router.routes and getattr(sys, attr) is router:
                    setattr(sys, attr, router.target)


class _BusyProbe:
    """Tells whether the process is doing work while a script runs.

    A running DuckDB query burns CPU (the calling thread executes tasks
    alongside DuckDB's workers), as does Python code; a stuck script, asleep
    or blocked on a socket, burns next to none. Busy means at least
    ``CPU_BUSY_FRACTION`` of a core over a window of ``CPU_WINDOW_SECONDS``.

    This replaces a ``duckdb_queries()`` probe, which DuckDB 1.5 does not
    have: it failed on every poll, the failure counted as activity, and the
    idle timeout never fired. ``conn.query_progress()`` was tried as well but
    is not usable: it stays at 0 for a result the script fetched only partly
    (a script that ran ``.fetchone()`` and then hung looked busy forever) and
    was seen at -1 for the whole of a running query.

    The figure is process-wide, so other work in a server process can only
    delay an idle kill, never cause one. It reads no connection state, so it
    cannot disturb the script's use of the connection.
    """

    CPU_BUSY_FRACTION = 0.05
    # process_time() ticks in ~16ms steps on Windows, so CPU is measured over
    # windows at least this long; shorter polls reuse the last verdict.
    CPU_WINDOW_SECONDS = 0.25

    def __init__(self, cpu_clock=time.process_time, wall_clock=time.perf_counter):
        self._cpu_clock, self._wall_clock = cpu_clock, wall_clock
        self._cpu = cpu_clock()
        self._wall = wall_clock()
        self._busy = True  # until the first full window has been measured

    def active(self) -> bool:
        cpu, wall = self._cpu_clock(), self._wall_clock()
        if wall - self._wall >= self.CPU_WINDOW_SECONDS:
            self._busy = (cpu - self._cpu) >= self.CPU_BUSY_FRACTION * (wall - self._wall)
            self._cpu, self._wall = cpu, wall
        return self._busy


def _run_supervised(
    conn,
    name: str,
    target: Callable[[], object],
    *,
    timeout: float,
    activity: Callable[[], object],
    stop_event: threading.Event | None = None,
    idle_timeout: float | None = None,
    track_child_threads: bool = False,
    cancel: threading.Event | None = None,
) -> dict:
    """Run ``target`` in a thread under the hard and idle timeouts.

    ``activity`` returns a token that changes whenever the script shows life
    (output length, cells started); so does the process using CPU, which
    covers a DuckDB query in flight (see ``_BusyProbe``).
    No sign of life for ``idle_timeout`` (default
    ``SCRIPT_IDLE_TIMEOUT_SECONDS``; 0 disables it) means stuck. A query
    that waits on the network burns little CPU, so a script that runs a long
    remote scan without printing should raise or disable its idle timeout
    (``# @havn: idle_timeout=0``).

    ``track_child_threads``: threads the target starts are treated as part
    of the script after a timeout (waited for, and kept in the orphan
    record), for notebooks, whose code cells run in a sandbox thread.

    Limitation: a script blocked in a C call that neither DuckDB's interrupt,
    an injected exception nor engine/script_waits.py reaches (a long
    computation inside a library) cannot be killed from inside the process.
    It is reported as orphaned and left running; ``orphaned_script`` then stops
    later scripts from using the same connection.

    ``stop_event`` is set on timeout, for targets that can stop cooperatively
    (a notebook checks it between cells: its code cells run in their own
    sandbox thread, which an exception raised here cannot reach).

    ``cancel`` (the pipeline run's cancel event) stops the script the same
    way a timeout does: DuckDB is interrupted (the statement in flight rolls
    back) and a stop exception is raised in the script thread once. Unlike a
    timeout, a cancelled script that does not stop within the grace period
    is waited for, up to the hard timeout, rather than orphaned: the caller
    must not report the run over while the script still writes.

    Returns ``{"value", "error", "reason", "orphaned", "elapsed"}``, where
    ``reason`` is None, "timeout", "idle" or "cancelled".
    """
    box: dict = {}

    waits = Waits()

    def _execute():
        try:
            with watched(waits):
                box["value"] = target()
        except SystemExit as e:
            # sys.exit() / sys.exit(0) in a script is a clean finish.
            if e.code not in (None, 0):
                box["error"] = e
        except BaseException as e:  # includes the _ScriptStop we inject
            box["error"] = e

    probe = _BusyProbe()
    streams_before = (sys.stdout, sys.stderr)
    before = set(threading.enumerate()) if track_child_threads else set()
    start = time.perf_counter()
    thread = threading.Thread(target=_execute, daemon=True, name=f"havn-script:{name}")
    thread.start()

    if idle_timeout is None:
        idle_timeout = SCRIPT_IDLE_TIMEOUT_SECONDS
    last_activity = start
    last_token = activity()
    reason: str | None = None
    # With a cancel event, wake often enough to answer it promptly.
    poll = SCRIPT_POLL_INTERVAL_SECONDS if cancel is None else min(SCRIPT_POLL_INTERVAL_SECONDS, 0.2)
    while thread.is_alive():
        remaining = timeout - (time.perf_counter() - start)
        thread.join(timeout=max(0.0, min(poll, remaining)))
        if not thread.is_alive():
            break
        if cancel is not None and cancel.is_set():
            reason = "cancelled"
            break
        now = time.perf_counter()
        if now - start >= timeout:
            reason = "timeout"
            break
        token = activity()
        if token != last_token or probe.active():
            last_token = token
            last_activity = now
        elif idle_timeout > 0 and now - last_activity > idle_timeout:
            reason = "idle"
            break

    orphaned = False
    if reason is not None:
        if stop_event is not None:
            stop_event.set()
        # Only the sandbox's cell threads (``notebook/sandbox.py`` starts
        # them with target ``_worker``, which Python puts in the default
        # thread name). Other threads that started meanwhile in a server
        # process are request workers that live forever; counting them
        # would block the connection for good.
        extra = [
            t for t in threading.enumerate()
            if t not in before and t is not thread and t.is_alive()
            and t.name.endswith("(_worker)")
        ] if track_child_threads else []
        orphaned = not _stop_threads(conn, thread, extra, name, waits)
        if orphaned and reason == "cancelled":
            # Wait it out (the run stays "cancelling"); only the hard
            # timeout orphans a cancelled script.
            while time.perf_counter() - start < timeout:
                alive = [t for t in [thread, *extra] if t.is_alive()]
                if not alive:
                    break
                try:
                    conn.interrupt()
                except Exception:
                    pass
                alive[0].join(timeout=min(0.5, max(0.0, timeout - (time.perf_counter() - start))))
            orphaned = any(t.is_alive() for t in [thread, *extra])
        if orphaned:
            # The thread still holds the connection: later scripts on it
            # are refused; see orphaned_script().
            with _orphaned_lock:
                _orphaned[id(conn)] = ([thread, *extra], name)
            # Code that swapped the process-wide streams (redirect_stdout in
            # a notebook cell) would keep everyone's output until it exits.
            for attr, saved in zip(("stdout", "stderr"), streams_before):
                current = getattr(sys, attr)
                if current is not saved and not isinstance(current, _StreamRouter):
                    setattr(sys, attr, saved)
            logger.error(
                "Script %s did not stop after timing out; it is still running "
                "and holds its DuckDB connection", name,
            )
    return {
        "value": box.get("value"),
        "error": box.get("error"),
        "reason": reason,
        "orphaned": orphaned,
        "elapsed": time.perf_counter() - start,
        "idle_timeout": idle_timeout,
    }


def _timeout_message(sup: dict, timeout: float, notebook: bool = False) -> str:
    total = int(sup["elapsed"])
    if sup["reason"] == "idle":
        where = (
            "as the first line of the notebook's first code cell" if notebook
            else "at the top of the script"
        )
        msg = (
            f"Script appears stuck. No DuckDB activity or output for "
            f"{sup['idle_timeout']:g}s (total {total}s elapsed). If it legitimately "
            "waits that long (a slow remote query), put `# @havn: idle_timeout=<seconds>` "
            f"(0 turns the check off) {where}"
        )
    else:
        msg = f"Script timed out after {timeout:g}s"
    if sup["orphaned"]:
        msg += (
            ". It could not be stopped and is still running in the background; "
            "later scripts on this connection will not start until it exits"
        )
    return msg
