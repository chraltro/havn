"""Notices that a client has gone while its request is being answered.

An endpoint that runs in a thread cannot tell: without this a cancelled query
ran on until its timeout and kept the machine from everybody else.

A server that is asked to stop tells every request the same
(:func:`when_asked_to_stop`): a browser tab keeps a stream open for as long as
it is there, and the server would wait for it to close.
"""

from __future__ import annotations

import asyncio
import signal
from collections.abc import Callable

from starlette.requests import Request
from starlette.responses import Response

from havn.engine.client_gone import Reads, current_reads, gone
from havn.engine.governed_query import GovernedQueryError
from havn.engine.query_governor import QueryTimeoutError

_PATHS = ("/api/", "/v1/", "/odata", "/public/")

#: Seconds a stopping server gives the answers it is still working on.
LAST_ANSWERS_S = 1.0

#: What the log says of a request whose client left before the answer, as nginx does.
CLIENT_LEFT = 499

_present: set[Callable[[], None]] = set()


def everybody_leaves() -> None:
    """Tell every request being answered that nobody waits for it. On the event loop."""
    for leave in list(_present):
        leave()


def when_asked_to_stop(loop: asyncio.AbstractEventLoop) -> None:
    """Have uvicorn's answer to a stop signal end what is still open, too."""
    for sig in (signal.SIGINT, signal.SIGTERM):
        before = signal.getsignal(sig)
        if getattr(before, "__name__", "") != "handle_exit":
            continue

        def asked(number, frame, before=before) -> None:
            before(number, frame)
            loop.call_soon_threadsafe(loop.call_later, LAST_ANSWERS_S, everybody_leaves)

        try:
            signal.signal(sig, asked)
        except ValueError:  # not the main thread
            return


def nobody_waits(request: Request, e: Exception) -> Response:
    """A query that was stopped because its reader left is no error. Nobody gets this answer."""
    if not gone():
        raise e
    return Response(status_code=CLIENT_LEFT)


class StopReadsWhenClientLeaves:
    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http" or not scope["path"].startswith(_PATHS):
            await self.app(scope, receive, send)
            return

        reads = Reads()
        coming: asyncio.Queue[dict] = asyncio.Queue()
        watcher: asyncio.Task | None = None

        async def watch() -> None:
            while True:
                message = await receive()
                coming.put_nowait(message)
                if message["type"] == "http.disconnect":
                    # Interrupting takes locks that DuckDB may hold for a moment.
                    await asyncio.to_thread(reads.stop)
                    return

        gone: list[asyncio.Future] = []

        def leave() -> None:
            coming.put_nowait({"type": "http.disconnect"})
            gone.append(asyncio.ensure_future(asyncio.to_thread(reads.stop)))

        async def heard() -> dict:
            """The next message. A body is read as the endpoint asks for it, and then the connection is watched."""
            nonlocal watcher
            if watcher is None:
                message = await receive()
                if message["type"] == "http.disconnect":
                    reads.stop()
                elif not message.get("more_body"):
                    watcher = asyncio.create_task(watch())
                return message
            message = await coming.get()
            if message["type"] == "http.disconnect":
                coming.put_nowait(message)  # whoever asks again hears the same
            return message

        if scope["method"] in ("GET", "HEAD"):
            watcher = asyncio.create_task(watch())
        _present.add(leave)
        token = current_reads.set(reads)
        try:
            await self.app(scope, heard, send)
        finally:
            _present.discard(leave)
            current_reads.reset(token)
            if watcher is not None:
                watcher.cancel()


def add_to(app) -> None:
    """Has to be the last that is added, so that it is the outermost."""
    for stopped in (QueryTimeoutError, GovernedQueryError):
        app.add_exception_handler(stopped, nobody_waits)
    app.add_middleware(StopReadsWhenClientLeaves)
