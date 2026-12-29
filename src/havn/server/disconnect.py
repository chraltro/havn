"""Notices that a client has gone while its request is being answered.

An endpoint that runs in a thread cannot tell: without this a cancelled query
ran on until its timeout and kept the machine from everybody else.
"""

from __future__ import annotations

import asyncio

from havn.engine.client_gone import Reads, current_reads

_PATHS = ("/api/", "/v1/", "/odata", "/public/")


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
        token = current_reads.set(reads)
        try:
            await self.app(scope, heard, send)
        finally:
            current_reads.reset(token)
            if watcher is not None:
                watcher.cancel()
