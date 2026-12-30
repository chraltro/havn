"""What a request says about the page it comes from, kept where the engine can read it (:mod:`havn.engine.clash`)."""

from __future__ import annotations

from havn.engine import clash

PAGE, SEEN, OVER = b"x-havn-page", b"x-havn-seen", b"x-havn-over"


class PageMiddleware:
    """Plain ASGI, so that what is set here is seen by the endpoint, in its thread too."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http" or scope["method"] in ("GET", "HEAD", "OPTIONS"):
            await self.app(scope, receive, send)
            return
        said = {k: v.decode("latin-1")[:64] for k, v in scope["headers"] if k in (PAGE, SEEN, OVER)}
        seen = said.get(SEEN, "")
        token = clash.page.set(clash.Page(said.get(PAGE) or None, int(seen) if seen.isdecimal() else None, said.get(OVER) or None))
        try:
            await self.app(scope, receive, send)
        finally:
            clash.page.reset(token)
