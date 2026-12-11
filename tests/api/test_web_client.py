"""The web app's client follows the API: ``web/openapi.json`` is what it serves."""

import json
from pathlib import Path

from fab_sideboard_companion.api.app import create_app

OPENAPI = Path(__file__).parents[2] / "web" / "openapi.json"


def test_the_committed_document_is_up_to_date() -> None:
    """The client in ``web/src/client`` is made from it (``npm run check`` compares)."""
    committed = json.loads(OPENAPI.read_text(encoding="utf-8"))
    assert committed == create_app().openapi(), "run: just web-client"
