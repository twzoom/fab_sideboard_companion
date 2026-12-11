"""Fixtures of the API tests."""

from typing import TYPE_CHECKING

import pytest
from fastapi.testclient import TestClient

from fab_sideboard_companion import services
from fab_sideboard_companion.api.app import create_app
from fab_sideboard_companion.services import startup

if TYPE_CHECKING:
    from collections.abc import Iterator

BASE_URL = "http://127.0.0.1"


@pytest.fixture(autouse=True)
def _app_argv(app_argv: None) -> Iterator[None]:
    """Every API test runs with ``app_argv`` and no remembered upgrade or problem."""
    startup._opened.clear()
    services.core._upgraded.clear()
    yield
    startup._opened.clear()
    services.core._upgraded.clear()


@pytest.fixture
def client() -> Iterator[TestClient]:
    """Return a client of a new app, as a browser on this machine calls it."""
    with TestClient(create_app(), base_url=BASE_URL) as found:
        yield found
