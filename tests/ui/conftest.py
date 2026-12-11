"""Fixtures of the Streamlit UI tests (the library ones: ``services/library_helpers.py``)."""

from typing import TYPE_CHECKING

import pytest
import streamlit as st

from fab_sideboard_companion import services
from fab_sideboard_companion.store.db import get_engine
from tests.ui.app_helpers import use_cards

if TYPE_CHECKING:
    from typing import Literal

    from fab_sideboard_companion.cards.database import CardDatabase


@pytest.fixture(autouse=True)
def _app_argv(app_argv: None) -> None:
    """Every UI test runs with ``app_argv``."""


@pytest.fixture
def rerun_spy(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Record the ``scope`` of every ``st.rerun`` call; return the list.

    AppTest always runs the whole script, so a dialog that only reruns itself in
    the browser looks closed there: tests check that an app rerun was asked for.
    """
    scopes: list[str] = []
    rerun = st.rerun

    def spy(*, scope: Literal["app", "fragment"] = "app") -> None:
        scopes.append(scope)
        rerun(scope=scope)

    monkeypatch.setattr(st, "rerun", spy)
    return scopes


@pytest.fixture
def sample_app(monkeypatch: pytest.MonkeyPatch, db: CardDatabase) -> None:
    """Run the app on the tmp database with the sample cards (no pinned data)."""
    monkeypatch.setattr(
        services.core,
        "library",
        lambda: services.core.Library(get_engine(services.db_path()), db),
    )


@pytest.fixture
def clean_app(monkeypatch: pytest.MonkeyPatch, clean_db: CardDatabase) -> None:
    """Run the app on the tmp database with the sample cards plus the clean fillers."""
    monkeypatch.setattr(
        services.core,
        "library",
        lambda: services.core.Library(get_engine(services.db_path()), clean_db),
    )


@pytest.fixture
def sage_app(monkeypatch: pytest.MonkeyPatch, sage_db: CardDatabase) -> None:
    """Run the app on the tmp database with ``sage_db``."""
    use_cards(monkeypatch, sage_db)
