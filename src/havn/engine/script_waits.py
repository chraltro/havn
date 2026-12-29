"""Ending what a script waits for, so that Stop reaches it.

A script runs in a thread, and an exception raised in it from outside takes
effect at its next line of Python. A script that sleeps, waits for a program
it started, or reads from an address has no next line until that is over.
Here the wait itself is ended: the sleep returns, the programs are asked to
stop and then made to, and the connections are closed.

``time.sleep``, ``subprocess.Popen`` and ``socket.connect`` are wrapped the
first time a script runs. For a thread that runs no script they do what they
always did.
"""

from __future__ import annotations

import logging
import os
import signal
import socket
import subprocess
import sys
import threading
import time
import weakref
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

logger = logging.getLogger("havn.runner")

#: Seconds a program that a script started gets to stop by itself.
PROGRAM_GRACE_S = 2.0


class ScriptStop(BaseException):
    """Raised inside a script to stop it.

    A BaseException, so the ``except Exception:`` of a script's retry loop
    does not swallow it.
    """


class Waits:
    """What one script, with the threads that belong to it, can be waiting for."""

    def __init__(self) -> None:
        self.stopped = threading.Event()
        self.threads: set[int] = set()       # as the operating system numbers them
        self.programs: list[weakref.ref] = []
        self.connections: list[tuple[int, int]] = []   # (file descriptor, inode)

    def end(self) -> None:
        """End every wait. Returns when the programs have stopped."""
        self.stopped.set()
        for fd, inode in self.connections:
            _shut(fd, inode)
        started = {p.pid for ref in self.programs if (p := ref()) is not None and p.returncode is None}
        started |= _children_of_threads(self.threads)
        if started:
            end_programs(started)


_scripts: dict[int, Waits] = {}
_installing = threading.Lock()


@contextmanager
def watched(waits: Waits) -> Iterator[None]:
    """The calling thread runs a script whose waits are ``waits``."""
    _install()
    ident = threading.get_ident()
    before = _scripts.get(ident)
    _scripts[ident] = waits
    waits.threads.add(threading.get_native_id())
    try:
        yield
    finally:
        if before is None:
            _scripts.pop(ident, None)
        else:
            _scripts[ident] = before


def current() -> Waits | None:
    """The waits of the script that runs in this thread."""
    return _scripts.get(threading.get_ident())


def _install() -> None:
    with _installing:
        if not isinstance(time.sleep, _Sleep) and time.sleep is _real_sleep:
            time.sleep = _Sleep()  # type: ignore[assignment]
        if subprocess.Popen.__init__ is _popen_init:
            subprocess.Popen.__init__ = _started  # type: ignore[method-assign]
            subprocess.Popen.wait = _waited  # type: ignore[method-assign]
        if "connect" not in vars(socket.socket):
            socket.socket.connect = _connected  # type: ignore[method-assign]


_real_sleep = time.sleep
_popen_init = subprocess.Popen.__init__
_popen_wait = subprocess.Popen.wait


class _Sleep:
    """``time.sleep``, ended by Stop in a thread that runs a script."""

    def __call__(self, seconds) -> None:
        waits = current()
        if waits is None or not isinstance(seconds, (int, float)) or not 0 < seconds < threading.TIMEOUT_MAX:
            _real_sleep(seconds)
        elif waits.stopped.wait(seconds):
            raise ScriptStop


def _started(self, *args, **kwargs) -> None:
    _popen_init(self, *args, **kwargs)
    waits = current()
    if waits is not None:
        waits.programs = [ref for ref in waits.programs if ref() is not None]
        waits.programs.append(weakref.ref(self))


def _waited(self, timeout=None):
    code = _popen_wait(self, timeout=timeout)
    waits = current()
    if waits is not None and waits.stopped.is_set():
        raise ScriptStop
    return code


def _connected(self, address):
    waits = current()
    if waits is not None and sys.platform != "win32":
        try:
            waits.connections.append((self.fileno(), os.fstat(self.fileno()).st_ino))
        except OSError:
            pass
    # Looked up on the parent class, so an object that is also something else keeps its own.
    return super(socket.socket, self).connect(address)


def _shut(fd: int, inode: int) -> None:
    """Close the connection behind ``fd`` for reading and writing, if it is still the same one."""
    try:
        if os.fstat(fd).st_ino != inode:
            return
        with socket.socket(fileno=os.dup(fd)) as other:
            other.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


def _children_of_threads(threads: set[int]) -> set[int]:
    """Programs these threads started some other way than with subprocess, where the system tells (Linux)."""
    found: set[int] = set()
    for thread in threads:
        try:
            found |= {int(p) for p in Path(f"/proc/self/task/{thread}/children").read_text(encoding="ascii").split()}
        except (OSError, ValueError):
            pass
    return found


def _family(pids: set[int]) -> list[int]:
    """``pids`` and everything they started, the youngest last."""
    try:
        listed = subprocess.run(["ps", "-A", "-o", "pid=,ppid="], capture_output=True, text=True, timeout=5).stdout
        pairs = [tuple(map(int, line.split())) for line in listed.splitlines()]
    except (OSError, ValueError, subprocess.SubprocessError):
        pairs = _pairs_from_proc()
    found = list(pids)
    for parent in found:
        found += [pid for pid, of in pairs if of == parent and pid not in found]
    return found


def _pairs_from_proc() -> list[tuple[int, int]]:
    pairs = []
    for stat in Path("/proc").glob("[0-9]*/stat"):
        try:
            text = stat.read_text(encoding="ascii")
            pairs.append((int(stat.parent.name), int(text.rpartition(")")[2].split()[1])))
        except (OSError, ValueError, IndexError):
            continue
    return pairs


def end_programs(pids: set[int]) -> None:
    """Ask ``pids`` and what they started to stop, and after ``PROGRAM_GRACE_S`` make them."""
    if sys.platform == "win32":
        for pid in pids:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True, timeout=10, check=False)
        return
    family = _family(pids)
    _signal(family, signal.SIGTERM)
    until = time.monotonic() + PROGRAM_GRACE_S
    while time.monotonic() < until and any(_alive(p) for p in family):
        _real_sleep(0.05)
    _signal([p for p in family if _alive(p)], signal.SIGKILL)


def _signal(pids: list[int], what: int) -> None:
    for pid in pids:
        try:
            os.kill(pid, what)
        except OSError:
            logger.debug("Program %d could not be signalled", pid, exc_info=True)


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    try:
        # One that has ended and is not collected yet still has its number.
        return Path(f"/proc/{pid}/stat").read_text(encoding="ascii").rpartition(")")[2].split()[0] != "Z"
    except (OSError, IndexError):
        return True
