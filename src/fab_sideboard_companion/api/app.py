"""The API's application: ``create_app``.

Local and single user: it answers only requests for ``127.0.0.1`` or
``localhost`` (``TrustedHostMiddleware``), so a web page whose name resolves
to this machine can't read it (DNS rebinding); no CORS headers. A writing call
that a page of another site sent is refused (``LocalOriginMiddleware``): the
browser asks first only for some calls, not for a POST without a body. The docs
pages are off: they load scripts from a CDN. It also serves the built web
app (``web``).
"""

from typing import TYPE_CHECKING

from fastapi import FastAPI
from starlette.middleware.trustedhost import TrustedHostMiddleware

from fab_sideboard_companion.api.errors import add_error_handlers
from fab_sideboard_companion.api.hero_art_routes import hero_art_router
from fab_sideboard_companion.api.matchup_routes import matchups_router
from fab_sideboard_companion.api.new_card_routes import new_card_router
from fab_sideboard_companion.api.origin import LocalOriginMiddleware
from fab_sideboard_companion.api.print_routes import print_router
from fab_sideboard_companion.api.routes import (
    decks_router,
    status_router,
)
from fab_sideboard_companion.api.rule_routes import rules_router
from fab_sideboard_companion.api.settings_routes import (
    card_data_router,
    settings_router,
)
from fab_sideboard_companion.api.update_routes import update_router
from fab_sideboard_companion.api.web import WEB_DIST, serve_web
from fab_sideboard_companion.services.drafts import DraftStore

if TYPE_CHECKING:
    from pathlib import Path

TITLE = "FaB Sideboard Companion"
HOSTS = ["127.0.0.1", "localhost"]


def create_app(web_dist: Path = WEB_DIST) -> FastAPI:
    """Return the API with its routes, error handlers and an empty drafts store.

    ``web_dist`` is the folder of the built web app.
    """
    app = FastAPI(
        title=TITLE,
        openapi_url="/api/openapi.json",
        docs_url=None,
        redoc_url=None,
    )
    app.add_middleware(LocalOriginMiddleware, allowed_hosts=HOSTS)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=HOSTS)
    add_error_handlers(app)
    app.include_router(status_router)
    app.include_router(decks_router)
    app.include_router(hero_art_router)
    app.include_router(matchups_router)
    app.include_router(new_card_router)
    app.include_router(print_router)
    app.include_router(rules_router)
    app.include_router(update_router)
    app.include_router(settings_router)
    app.include_router(card_data_router)
    app.state.drafts = DraftStore()
    serve_web(app, web_dist)
    return app
