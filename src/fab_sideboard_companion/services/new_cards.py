"""Services: matchup suggestions for new sideboard cards."""

from typing import TYPE_CHECKING

from fab_sideboard_companion.cards.database import UnknownCardError
from fab_sideboard_companion.domain.decklist import DeckListError
from fab_sideboard_companion.engine.deck_resolution import (
    LoadoutChoiceNeededError,
    resolve_deck,
)
from fab_sideboard_companion.engine.new_cards import new_card_matches
from fab_sideboard_companion.services import core
from fab_sideboard_companion.services.core import _cards, _session, _write_session
from fab_sideboard_companion.services.pdf_export import _hero_namer
from fab_sideboard_companion.services.views import new_card_views
from fab_sideboard_companion.store import new_cards, plans, repo
from fab_sideboard_companion.store.resolution import load_inputs

if TYPE_CHECKING:
    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.domain.matchup import PlanKey


def new_card_suggestions(
    deck_id: int, plan: PlanKey | None = None
) -> tuple[new_card_views.NewCardView, ...]:
    """Return the new sideboard cards with the matchups suggested for them.

    With ``plan`` only that matchup is resolved and listed. Cards without a
    matchup to suggest are left out; ``()`` also for a decklist that can't be
    read or a default loadout that needs a choice.

    Raises:
        DeckNotFoundError: no deck has ``deck_id``.

    """
    cards = _cards()
    with _session() as session:
        deck = repo.get_deck(session, deck_id)
        stored = new_cards.list_new_cards(session, deck)
        if not stored:
            return ()
        only = None
        if plan is not None:
            matchup = plans.get_matchup(session, deck, plan)
            if matchup is None:
                return ()
            only = (matchup,)
        try:
            inputs = load_inputs(session, deck_id, cards, matchups=only)
            results = resolve_deck(inputs, cards, today=core.today())
        except (
            LoadoutChoiceNeededError,
            DeckListError,
            UnknownCardError,
            repo.NoDeckVersionError,
        ):
            return ()
        namer = _hero_namer(session, deck.format, cards)
    views = (
        new_card_views.card_view(
            card.key,
            new_card_matches(inputs, results, cards, card.key, card.dismissed),
            namer,
            inputs.tags.role_tag_names,
        )
        for card in stored
    )
    return tuple(view for view in views if view.matchups)


def dismiss_new_card(deck_id: int, key: CardKey) -> None:
    """Drop the new card for good.

    Raises:
        DeckNotFoundError: the deck was deleted.

    """
    with _write_session() as session:
        deck = repo.get_deck(session, deck_id)
        new_cards.delete_new_cards(session, deck, [key])
        session.commit()


def dismiss_new_card_for_matchup(deck_id: int, key: CardKey, plan: PlanKey) -> None:
    """Stop suggesting the new card for the matchup ``plan``.

    A card or matchup that is gone is ignored.

    Raises:
        DeckNotFoundError: the deck was deleted.

    """
    with _write_session() as session:
        deck = repo.get_deck(session, deck_id)
        new_cards.dismiss_for_plan(session, deck, key, plan)
        session.commit()
