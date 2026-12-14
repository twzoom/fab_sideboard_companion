"""The fetch tests never download hero art: ``main`` gets a stub that finds none.

A test about the art passes its own ``get`` to ``fetch_hero_art`` or replaces the
stub; nothing here reaches the network.
"""

import pytest

from fab_sideboard_companion.fetch import cards_fetch
from fab_sideboard_companion.fetch.hero_art import ArtReport


@pytest.fixture(autouse=True)
def _no_hero_art_download(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        cards_fetch, "fetch_hero_art", lambda *_args, **_kwargs: ArtReport(0, ())
    )
