"""The new sideboard card routes: the suggestions and their Dismiss.

A card is new when the update put it in the sideboard and no matchup holds it
(spec "Additions"). The routes only list and dismiss; a matchup takes the card
through its own editor.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Response

from fab_sideboard_companion import services
from fab_sideboard_companion.api.matchup_schemas import PlanIn, PlanOut
from fab_sideboard_companion.api.new_card_schemas import (
    DismissIn,
    DismissMatchupIn,
    NewCardMatchupOut,
    NewCardOut,
    NewCardsOut,
)
from fab_sideboard_companion.api.routes import MAX_ID, decks_router, require_ready
from fab_sideboard_companion.api.schemas import CardOut
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.services.views import new_card_views

new_card_router = APIRouter(
    prefix="/api",
    dependencies=[Depends(require_ready)],
    responses=decks_router.responses,
)

type DeckId = Annotated[int, Path(ge=1, le=MAX_ID)]


def _out(found: tuple[new_card_views.NewCardView, ...]) -> NewCardsOut:
    return NewCardsOut(
        cards=[
            NewCardOut(
                key=CardOut.model_validate(card.key),
                matchups=[
                    NewCardMatchupOut(
                        plan=PlanOut.model_validate(item.plan),
                        label=item.label,
                        reasons=list(item.reasons),
                        flag=new_card_views.flag_text(card.key, item),
                    )
                    for item in card.matchups
                ],
            )
            for card in found
        ]
    )


@new_card_router.get(
    "/decks/{deck_id}/new-cards", operation_id="new_cards", response_model=NewCardsOut
)
def new_cards(deck_id: DeckId) -> NewCardsOut:
    """Return the new sideboard cards with the matchups suggested for each."""
    return _out(services.new_card_suggestions(deck_id))


@new_card_router.get(
    "/decks/{deck_id}/matchup/new-cards",
    operation_id="matchup_new_cards",
    response_model=NewCardsOut,
)
def matchup_new_cards(deck_id: DeckId, plan: Annotated[PlanIn, Query()]) -> NewCardsOut:
    """Return the new cards suggested for one matchup."""
    return _out(services.new_card_suggestions(deck_id, plan.key()))


@new_card_router.post(
    "/decks/{deck_id}/new-cards/dismiss",
    operation_id="dismiss_new_card",
    status_code=204,
)
def dismiss_new_card(deck_id: DeckId, body: DismissIn) -> Response:
    """Drop the new card for good."""
    services.dismiss_new_card(deck_id, CardKey(body.card.name, body.card.pitch))
    return Response(status_code=204)


@new_card_router.post(
    "/decks/{deck_id}/new-cards/dismiss-matchup",
    operation_id="dismiss_new_card_for_matchup",
    status_code=204,
)
def dismiss_new_card_for_matchup(deck_id: DeckId, body: DismissMatchupIn) -> Response:
    """Stop suggesting the new card for one matchup."""
    services.dismiss_new_card_for_matchup(
        deck_id, CardKey(body.card.name, body.card.pitch), body.plan.key()
    )
    return Response(status_code=204)
