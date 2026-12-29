"""Calling an outside watcher while havn is well.

A server that is down cannot tell anybody. A watcher outside of it
(Healthchecks, Better Stack, Uptime Kuma, Cronitor) expects a call at a fixed
interval, and tells somebody when it does not come. So nothing is called
while the scheduler has stopped or the warehouse does not answer.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from typing import Any

from havn.clock import stamp
from havn.engine.outgoing import OutgoingError, call

logger = logging.getLogger("havn.alerts")


class Heartbeat(threading.Thread):
    """``config()`` gives the project's settings, read again each time. ``ill()`` says why the watcher should miss a call, or None."""

    LOOK_SECONDS = 15.0

    def __init__(self, config: Callable[[], Any], ill: Callable[[], str | None]) -> None:
        super().__init__(daemon=True, name="havn-heartbeat")
        self._config = config
        self._ill = ill
        self._stop_event = threading.Event()
        self._called: tuple[str, float] | None = None
        #: When a call was last answered, and why the last one was not made or not answered.
        self.last_ok: float | None = None
        self.problem: str | None = None

    def stop(self) -> None:
        self._stop_event.set()

    def run(self) -> None:
        while True:
            try:
                self.tick()
            except Exception:
                logger.exception("The watcher could not be called")
            if self._stop_event.wait(self.LOOK_SECONDS):
                return

    def tick(self) -> None:
        alerts = self._config().alerts
        url = alerts.heartbeat_url
        if not url:
            self._called = self.last_ok = self.problem = None
            return
        now = time.monotonic()
        if self._called is not None and self._called[0] == url and now - self._called[1] < alerts.heartbeat_minutes * 60:
            return
        self._called = (url, now)
        before = self.problem
        self.problem = self._ill() or knock(url, alerts.heartbeat_internal)
        if self.problem is None:
            self.last_ok = time.time()
        elif self.problem != before:
            logger.warning("The watcher got no call: %s", self.problem)


def knock(url: str, internal: bool) -> str | None:
    """Call the watcher once. None when it answered, else why not."""
    try:
        status = call(url, internal=internal)
    except OutgoingError as e:
        return str(e)
    return None if status < 300 else f"it answered {status}"


_running: Heartbeat | None = None


def start(config: Callable[[], Any], ill: Callable[[], str | None]) -> None:
    """The one of this process."""
    global _running
    if _running is None:
        _running = Heartbeat(config, ill)
        _running.start()


def stop() -> None:
    global _running
    if _running is not None:
        _running.stop()
        _running = None


def status() -> dict[str, Any]:
    ok = _running.last_ok if _running is not None else None
    return {
        "last_ok": stamp(time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(ok))) if ok else None,
        "problem": _running.problem if _running is not None else None,
    }
