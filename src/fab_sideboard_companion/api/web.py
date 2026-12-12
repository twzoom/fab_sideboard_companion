"""Serve the built web app (``web/dist``) beside the API.

Every address outside ``/api`` that is no built file gets ``index.html``: the
app reads its screen from the address, so a reload works. An unknown ``/api``
address and a missing asset stay a 404 in the API's error shape.

Trap: Windows takes a file's type from the registry, which may call ``.js``
plain text; browsers then refuse to run the app (``mimetypes.add_type``).
"""

import mimetypes
from pathlib import Path
from typing import TYPE_CHECKING

from fastapi import status
from starlette.exceptions import HTTPException
from starlette.staticfiles import StaticFiles

from fab_sideboard_companion.paths import checkout_root

if TYPE_CHECKING:
    from fastapi import FastAPI
    from starlette.responses import Response
    from starlette.types import Receive, Scope, Send


def default_dist() -> Path:
    """Return the built app: ``web/dist`` in a checkout, the wheel's copy when installed.

    Trap: a checkout never serves the copy (``just build-wheel`` removes it):
    it would show an old app after every ``just build-web``.
    """
    root = checkout_root()
    if root is not None:
        return root / "web" / "dist"
    return Path(__file__).resolve().parent / "webapp"


WEB_DIST = default_dist()
"""Where the app is built (``just build-web``) or bundled (the wheel)."""
INDEX = "index.html"
NOT_BUILT = "The web app is not built. Run: just build-web"
_NO_FALLBACK = ("api", "assets")
"""First folders whose missing files are an error, not a screen of the app."""


def serve_web(app: FastAPI, dist: Path = WEB_DIST) -> None:
    """Serve the app built in ``dist`` at every address no route answers."""
    mimetypes.add_type("text/javascript", ".js")
    mimetypes.add_type("text/css", ".css")
    files = StaticFiles(directory=dist, check_dir=False)
    missing = status.HTTP_404_NOT_FOUND

    async def found(path: str, scope: Scope) -> Response:
        first = path.partition("/")[0]
        if first != "api":
            try:
                return await files.get_response(path or INDEX, scope)
            except HTTPException as error:
                if error.status_code != missing:
                    raise
        if first in _NO_FALLBACK:
            raise HTTPException(missing)
        if not (dist / INDEX).is_file():
            raise HTTPException(missing, NOT_BUILT)
        return await files.get_response(INDEX, scope)

    async def web(scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await app.router.not_found(scope, receive, send)
            return
        response = await found(scope["path"].removeprefix("/"), scope)
        await response(scope, receive, send)

    # Not a route: a route for every address would hide the ones added later.
    app.router.default = web
