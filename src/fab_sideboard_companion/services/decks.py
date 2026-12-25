"""Services: decks."""

from dataclasses import replace
from typing import TYPE_CHECKING

from fab_sideboard_companion.cards.database import (
    CardDatabase,
    UnknownCardError,
)
from fab_sideboard_companion.domain.decklist import DeckListError
from fab_sideboard_companion.services import core
from fab_sideboard_companion.services.core import (
    _cards,
    _id,
    _now,
    _session,
    _write_session,
)
from fab_sideboard_companion.services.views import deck_views
from fab_sideboard_companion.services.views.models import (
    DeckSummary,
    DeckView,
)
from fab_sideboard_companion.store import pending, repo
from fab_sideboard_companion.store.models import decode_choice
from fab_sideboard_companion.store.resolution import (
    deck_checks,
)

if TYPE_CHECKING:
    from sqlmodel import Session

    from fab_sideboard_companion.domain.enums import (
        Format,
        PdfSplitMode,
    )
    from fab_sideboard_companion.domain.flags import Flag
    from fab_sideboard_companion.domain.loadout import LoadoutChoice
    from fab_sideboard_companion.store.models import Deck


# --- Decks --------------------------------------------------------------------


def list_decks() -> list[DeckSummary]:
    """Return the saved decks, most recently modified first (``list_decks``).

    Each row reads its deck's latest version for the pitch counts, so the cost grows with
    the number of decks.
    """
    cards = _cards()
    with _session() as session:
        return [
            DeckSummary(
                _id(deck.id),
                deck.name,
                deck.hero_name,
                deck.format,
                deck_views.format_modified(deck.modified_at, now=_now()),
                pending.load_pending(session, deck) is not None,
                _pitch_counts(session, deck, cards),
            )
            for deck in repo.list_decks(session)
        ]


def _pitch_counts(session: Session, deck: Deck, cards: CardDatabase) -> tuple[int, ...]:
    """Return the deck's main-deck pitch counts, ``()`` when it can't be read."""
    try:
        stored = repo.load_latest(session, deck, cards)
    except DeckListError, UnknownCardError, repo.NoDeckVersionError:
        return ()
    return deck_views.pitch_counts(stored.decklist)


def deck_view(deck_id: int) -> DeckView:
    """Return the open deck at its last approved version, with counts and flags.

    Deck checks: ``deck_flags``. Stored cards the card data can't read are left
    out and flagged; an unreadable hero or a deck without a version gives a view
    with ``problem``.

    Raises:
        DeckNotFoundError: no deck has ``deck_id`` (it was deleted).

    """
    cards = _cards()
    with _session() as session:
        deck = repo.get_deck(session, deck_id)
        base = DeckView(
            deck_id=deck_id,
            name=deck.name,
            hero=deck.hero_name,
            format=deck.format,
            link=deck.fabrary_link,
            fabrary_name=deck.fabrary_name,
            modified=deck_views.format_modified(deck.modified_at, now=_now()),
            turn_order=deck.turn_order_default.value,
            card_db_version=deck.card_db_version,
            split_mode=deck.pdf_split_mode,
            review_pending=pending.load_pending(session, deck) is not None,
        )
        try:
            stored = repo.load_latest(session, deck, cards)
        except (DeckListError, UnknownCardError, repo.NoDeckVersionError) as error:
            problem = (
                f"The last approved version of {deck.name} can't be read with the "
                f"card data {cards.version}: {error}"
            )
            return replace(base, problem=problem)
        decklist = stored.decklist
        choice = stored.loadout_choice(decode_choice(deck.default_loadout_choice))
    return replace(
        base,
        metrics=deck_views.deck_counts(decklist),
        flags=deck_flags(stored, cards, base.format, choice),
        zones=deck_views.zone_lists(decklist, cards),
        loadout_pick=deck_views.loadout_pick(decklist, cards, choice),
    )


def deck_flags(
    stored: repo.StoredDeckList,
    cards: CardDatabase,
    deck_format: Format,
    choice: LoadoutChoice | None,
) -> tuple[Flag, ...]:
    """Return the deck checks (``resolution.deck_checks``) as of ``today()``.

    An overflowing loadout has no loadout warnings (the deck page shows it in
    the Default loadout section).
    """
    return deck_checks(stored, cards, deck_format, choice, core.today())


def set_pdf_split_mode(deck_id: int, mode: PdfSplitMode) -> None:
    """Save the deck's PDF split mode.

    Raises:
        DeckNotFoundError: the deck was deleted.

    """
    with _write_session() as session:
        repo.set_pdf_split_mode(session, repo.get_deck(session, deck_id), mode)
        session.commit()


def rename_deck(deck_id: int, name: str) -> str:
    """Give the deck its own ``name`` (stripped); return the stored name.

    Raises:
        ValueError: the name is blank.
        DeckNotFoundError: the deck was deleted.

    """
    stripped = name.strip()
    if not stripped:
        msg = "A deck name can't be blank."
        raise ValueError(msg)
    with _write_session() as session:
        repo.update_deck(session, repo.get_deck(session, deck_id), name=stripped)
        session.commit()
    return stripped


def delete_deck(deck_id: int) -> str:
    """Delete the deck and everything stored for it; return its name.

    Raises:
        DeckNotFoundError: the deck was already deleted.

    """
    with _write_session() as session:
        deck = repo.get_deck(session, deck_id)
        name = deck.name
        repo.delete_deck(session, deck)
        session.commit()
    return name
