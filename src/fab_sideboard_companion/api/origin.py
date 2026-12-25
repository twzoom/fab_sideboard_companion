"""Refuse writing calls that a page of another site sent (``LocalOriginMiddleware``).

A browser names the calling page in ``Origin``. It asks the server first
(CORS preflight) before a JSON body, a PUT or a DELETE from another site, which
this API never allows, but it sends a POST without a body right away.
"""

from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from fastapi import status
from starlette.datastructures import Headers

from fab_sideboard_companion.api.errors import error_response

if TYPE_CHECKING:
    from collections.abc import Collection

    from starlette.types import ASGIApp, Receive, Scope, Send

FOREIGN_MESSAGE = "This call came from a page of another site."
_READING = frozenset({"GET", "HEAD", "OPTIONS"})


def _host(origin: str) -> str | None:
    """Return the host an ``Origin`` header names (``None``: none, as in ``null``)."""
    try:
        return urlsplit(origin).hostname
    except ValueError:
        return None


class LocalOriginMiddleware:
    """Answer 403 to a writing call whose ``Origin`` is not one of the hosts.

    Any port passes: the Vite dev server has its own. A call without the header
    (a script on this machine) passes too, browsers always send it.
    """

    def __init__(self, app: ASGIApp, allowed_hosts: Collection[str]) -> None:
        """Keep the wrapped app and the hosts whose pages may write."""
        self.app = app
        self.allowed = frozenset(allowed_hosts)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Pass the call on, or refuse it."""
        if scope["type"] == "http" and scope["method"] not in _READING:
            origin = Headers(scope=scope).get("origin")
            if origin is not None and _host(origin) not in self.allowed:
                refused = error_response(
                    status.HTTP_403_FORBIDDEN, "foreign_origin", FOREIGN_MESSAGE
                )
                await refused(scope, receive, send)
                return
        await self.app(scope, receive, send)
