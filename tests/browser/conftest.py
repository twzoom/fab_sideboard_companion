"""Fixtures of the browser tests: a mini card set and the app served on this machine."""

import threading
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
import uvicorn

from fab_sideboard_companion import services
from fab_sideboard_companion.api.app import create_app
from fab_sideboard_companion.api.web import WEB_DIST
from fab_sideboard_companion.cards.database import CardDatabase
from fab_sideboard_companion.services import startup
from fab_sideboard_companion.services.core import db_path
from fab_sideboard_companion.store.db import get_engine
from tests.browser.browser_helpers import (
    require_enabled,
    shared_browser_folder,
    skip_or_fail,
)

if TYPE_CHECKING:
    from collections.abc import Iterator

FIXTURES = Path(__file__).parents[1] / "fixtures"


@pytest.fixture(autouse=True)
def _app_state(app_argv: None) -> Iterator[None]:
    """Run with no script arguments and no remembered upgrade or problem."""
    startup._opened.clear()
    services.core._upgraded.clear()
    yield
    startup._opened.clear()
    services.core._upgraded.clear()


@pytest.fixture(scope="session")
def mini_cards() -> CardDatabase:
    """Return the mini card set (see this folder's ``__init__.py``)."""
    return CardDatabase.from_path(
        FIXTURES / "browser_cards.csv",
        FIXTURES / "browser_legality.json",
        version="browser-test",
    )


@pytest.fixture
def mini_library(monkeypatch: pytest.MonkeyPatch, mini_cards: CardDatabase) -> None:
    """Run the app on the tmp database with the mini card set."""
    monkeypatch.setattr(
        services.core,
        "library",
        lambda: services.core.Library(get_engine(db_path()), mini_cards),
    )


@pytest.fixture
def browser_folder(monkeypatch: pytest.MonkeyPatch) -> None:
    """Point Playwright at the shared browser folder, when there is one."""
    folder = shared_browser_folder()
    if folder is not None:
        monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(folder))


@pytest.fixture
def app_url(mini_library: None) -> Iterator[str]:
    """Serve the built web app and its API on a free port; return its URL.

    Skips unless the run opted in; skips or fails (``skip_or_fail``) when
    ``web/dist`` is not built.
    """
    require_enabled()
    if not (WEB_DIST / "index.html").is_file():
        skip_or_fail("web/dist is not built (just build-web)")
    server = uvicorn.Server(
        uvicorn.Config(create_app(), host="127.0.0.1", port=0, log_level="warning")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        thread.join(0.05)
        if not thread.is_alive():
            pytest.fail("the app server did not start")
    try:
        yield f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
    finally:
        server.should_exit = True
        thread.join(10)
