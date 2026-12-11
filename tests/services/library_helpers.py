"""Fixtures of the services on the sample card data (a pytest plugin).

``tests/conftest.py`` registers this module, so the services tests and the
Streamlit screen tests share these fixtures. No Streamlit here.
"""

import sys
import threading
from types import SimpleNamespace
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion import services
from fab_sideboard_companion.cards.database import CardDatabase
from fab_sideboard_companion.changes.sync_target import NEW_DECK, SyncTarget
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.domain.enums import Format, Pitch
from fab_sideboard_companion.importers import ParsedExports
from fab_sideboard_companion.importers.fabrary.pdf import (
    ChangeAction,
    FabraryMatchup,
    FabraryPdfExport,
    MatchupChange,
    PdfCardLine,
    PdfTurnOrder,
    SheetColumn,
)
from fab_sideboard_companion.services import review_db
from fab_sideboard_companion.store import repo
from fab_sideboard_companion.store.db import get_engine
from tests.factories import (
    clean_card_db,
    clean_decklist,
    sage_card_db,
    unreleased_hero_db,
)
from tests.services.services_helpers import moved

if TYPE_CHECKING:
    from collections.abc import Callable

    from sqlalchemy import Engine
    from sqlmodel import Session

SAMPLE_VERSION = "sample-1"


@pytest.fixture
def app_argv(monkeypatch: pytest.MonkeyPatch, throwaway_state: SimpleNamespace) -> None:
    """Give the app no script arguments, and fresh ``--test-db`` and ``--review-db`` state.

    The services and UI test folders use it autouse (their ``conftest.py``).

    In tests ``sys.argv`` is pytest's own (the app would refuse it as unknown
    arguments). Any test database goes in this test's tmp folder, and no real
    ``atexit`` handler is registered (``throwaway_state``).
    """
    monkeypatch.setattr(sys, "argv", ["app.py"])
    monkeypatch.setattr(services.core._chosen, "options", None)
    fresh = SimpleNamespace(guard=threading.Lock(), choice=None)
    monkeypatch.setitem(vars(sys), review_db.STATE_NAME, fresh)  # no review choice


@pytest.fixture(scope="session")
def db(card_db: CardDatabase) -> CardDatabase:
    """Return the sample card database with a version, as ``load`` gives it."""
    return CardDatabase({card.key: card for card in card_db}, version=SAMPLE_VERSION)


@pytest.fixture
def library(
    monkeypatch: pytest.MonkeyPatch, engine: Engine, db: CardDatabase
) -> services.core.Library:
    """Point the services at the in-memory database and the sample cards."""
    found = services.core.Library(engine, db)
    monkeypatch.setattr(services.core, "library", lambda: found)
    return found


def _text_export(
    *, name: str = "Test deck", arena: str = "1x Talishar, the Lost Prince"
) -> str:
    return f"""Name: {name}
Hero: Dorinthea Ironsong
Format: Classic Constructed

Arena cards
{arena}

Deck cards
3x Sink Below (red)
2x Glistening Steelblade (yellow)
2x Blood on Her Hands (yellow)
1x Hala Goldenhelm

See the full deck @ https://fabrary.net/decks/01ARZ3NDEKTSV4RRFFQ69G5FAV
"""


@pytest.fixture(scope="session")
def text_export() -> Callable[..., str]:
    """Return a builder of Dorinthea card list txts of sample cards.

    Keywords ``name`` and ``arena`` (the Arena cards lines); the footer holds
    the placeholder deck link.
    """
    return _text_export


_DORINTHEA = CardKey("Dorinthea Ironsong")
_SINK = CardKey("Sink Below", Pitch.RED)
_STEELBLADE = CardKey("Glistening Steelblade", Pitch.YELLOW)
_BLOOD = CardKey("Blood on Her Hands", Pitch.YELLOW)
_SHEET: list[tuple[int, str, SheetColumn]] = [
    (1, "Talishar, the Lost Prince", SheetColumn.EQUIPMENT),
    (1, "Anothos", SheetColumn.EQUIPMENT),
    (1, "Ball Breaker", SheetColumn.EQUIPMENT),
    (3, "Sink Below", SheetColumn.WHITE_OR_RED),
    (1, "Hala Goldenhelm", SheetColumn.WHITE_OR_RED),
    (2, "Glistening Steelblade", SheetColumn.YELLOW),
    (2, "Blood on Her Hands", SheetColumn.YELLOW),
]


def _block(
    name: str,
    *changes: tuple[int, CardKey],
    turn_order: PdfTurnOrder = PdfTurnOrder.NO_PREFERENCE,
    note: str = "",
    size: int = 7,
) -> FabraryMatchup:
    return FabraryMatchup(
        name=name,
        turn_order=turn_order,
        deck_size=size,
        changes=tuple(
            MatchupChange(
                key=key,
                count=abs(delta),
                action=ChangeAction.ADD if delta > 0 else ChangeAction.REMOVE,
            )
            for delta, key in changes
        ),
        note=note,
    )


@pytest.fixture(scope="session")
def matchup_block() -> Callable[..., FabraryMatchup]:
    """Return a builder of a PDF matchup block: ``(name, (+1, key), ..., note=)``."""
    return _block


def _parsed_pdf(*matchups: FabraryMatchup) -> ParsedExports:
    lines = tuple(
        PdfCardLine(name=name, count=count, column=column, page=1, line=number)
        for number, (count, name, column) in enumerate(_SHEET, start=1)
    )
    pdf = FabraryPdfExport(hero=_DORINTHEA.name, lines=lines, matchups=matchups)
    return ParsedExports(
        text=None,
        pdf=pdf,
        hero=_DORINTHEA.name,
        deck_link=None,
        hero_key=_DORINTHEA,
        format=None,
        format_options=(Format.CC, Format.LL),
    )


@pytest.fixture(scope="session")
def matchup_pdf() -> Callable[..., ParsedExports]:
    """Return a builder of the parsed decklist registration pdf of the sample deck."""
    return _parsed_pdf


@pytest.fixture
def matchup_deck(session: Session, db: CardDatabase) -> int:
    """Save the sample Dorinthea deck (one Sink Below in the sideboard); return its id."""
    decklist = DeckList(
        _DORINTHEA,
        db,
        main={_SINK: 2, _STEELBLADE: 2, _BLOOD: 2, CardKey("Hala Goldenhelm"): 1},
        side_cards={_SINK: 1},
        default_loadout={CardKey("Talishar, the Lost Prince"): 1},
        side_equipment={CardKey("Anothos"): 1, CardKey("Ball Breaker"): 1},
    )
    deck = repo.create_deck(
        session,
        name="Dori",
        deck_format=Format.CC,
        decklist=decklist,
        card_db_version=SAMPLE_VERSION,
    )
    session.commit()
    assert deck.id is not None
    return deck.id


@pytest.fixture
def clean_db(db: CardDatabase) -> CardDatabase:
    """Return the sample cards plus the fillers of a legal 60-card CC deck."""
    return clean_card_db(db)


@pytest.fixture
def clean_library(
    monkeypatch: pytest.MonkeyPatch, engine: Engine, clean_db: CardDatabase
) -> services.core.Library:
    """Point the services at the in-memory database and ``clean_db``."""
    found = services.core.Library(engine, clean_db)
    monkeypatch.setattr(services.core, "library", lambda: found)
    return found


@pytest.fixture
def unreleased_db(clean_db: CardDatabase) -> CardDatabase:
    """Return ``clean_db`` plus three unreleased heroes."""
    return unreleased_hero_db(clean_db)


@pytest.fixture
def unreleased_library(
    monkeypatch: pytest.MonkeyPatch, engine: Engine, unreleased_db: CardDatabase
) -> services.core.Library:
    """Point the services at the in-memory database and ``unreleased_db``."""
    found = services.core.Library(engine, unreleased_db)
    monkeypatch.setattr(services.core, "library", lambda: found)
    return found


@pytest.fixture
def sage_db(db: CardDatabase) -> CardDatabase:
    """Return the sample cards plus the cards of a legal Silver Age deck."""
    return sage_card_db(db)


@pytest.fixture
def sage_library(
    monkeypatch: pytest.MonkeyPatch, engine: Engine, sage_db: CardDatabase
) -> services.core.Library:
    """Point the services at the in-memory database and ``sage_db``."""
    found = services.core.Library(engine, sage_db)
    monkeypatch.setattr(services.core, "library", lambda: found)
    return found


@pytest.fixture
def clean_deck(session: Session, clean_db: CardDatabase) -> int:
    """Save the legal CC deck of ``factories.clean_decklist``; return its id.

    Its default configuration has no flags: a matchup without rules is Ready.
    """
    deck = repo.create_deck(
        session,
        name="Gravy",
        deck_format=Format.CC,
        decklist=clean_decklist(clean_db),
        card_db_version=SAMPLE_VERSION,
    )
    session.commit()
    assert deck.id is not None
    return deck.id


@pytest.fixture
def card_versions(
    monkeypatch: pytest.MonkeyPatch, db: CardDatabase
) -> Callable[..., CardDatabase]:
    """Run the services on the tmp database with switchable sample card data.

    Starts on the sample cards. The returned ``install(version, without=(),
    banned=())`` makes a version of them the installed one (``banned``: in CC);
    earlier versions stay loadable.
    """
    current = [db]
    known = {SAMPLE_VERSION: db}

    def install(
        version: str,
        *,
        without: tuple[CardKey, ...] = (),
        banned: tuple[CardKey, ...] = (),
    ) -> CardDatabase:
        ban = {"banned": {Format.CC: True}}
        cards = {
            card.key: card.model_copy(update=ban) if card.key in banned else card
            for card in db
            if card.key not in without
        }
        current[0] = known[version] = CardDatabase(cards, version=version)
        return current[0]

    monkeypatch.setattr(services.core, "installed_version", lambda: current[0].version)
    monkeypatch.setattr(
        services.core,
        "library",
        lambda: services.core.Library(get_engine(services.db_path()), current[0]),
    )
    monkeypatch.setattr(services.core, "load_old_card_data", known.__getitem__)
    return install


@pytest.fixture
def tmp_sample_library(monkeypatch: pytest.MonkeyPatch, db: CardDatabase) -> None:
    """Run the services on the tmp database (upgraded) with the sample cards."""
    monkeypatch.setattr(
        services.core,
        "library",
        lambda: services.core.Library(get_engine(services.db_path()), db),
    )
    services.open_library()


@pytest.fixture
def pending_deck(
    tmp_sample_library: None, db: CardDatabase, text_export: Callable[..., str]
) -> int:
    """Return a deck with one matchup and a sync (a card moved) waiting for review."""
    created = services.confirm_sync(
        services.stage_sync(
            services.importing.parse_inputs(text_export(), None), NEW_DECK
        )
    )
    deck_id = created.deck_id
    tab = services.matchups_tab(deck_id)
    assert tab is not None
    services.create_matchup(deck_id, tab.not_started[0].hero)
    staged = services.stage_sync(
        services.importing.parse_inputs(text_export(), None), SyncTarget(deck_id)
    )
    result = services.confirm_sync(staged, moved(staged.decklist, db))
    assert result.pending
    return deck_id
