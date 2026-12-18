"""The matchup routes: the list, one plan, its edits and the one-click actions.

Every edit answers with the fresh plan (``MatchupOut``), so the screen shows
the server's result at once. A plan is named by ``hero``, ``kind`` and ``name``
(query of a GET, ``plan`` of a body).
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query

from fab_sideboard_companion import services
from fab_sideboard_companion.api.errors import DeckUnreadableError
from fab_sideboard_companion.api.matchup_schemas import (
    CodeIn,
    CopiesIn,
    DeleteDialogOut,
    EquipmentIn,
    FlagIn,
    GridOut,
    HeroesIn,
    MatchupOut,
    MatchupsOut,
    NoteIn,
    PairIn,
    PickIn,
    PlanIn,
    PlanTurnOrderIn,
    ShareIn,
    TargetIn,
    TargetOptionOut,
    VariantIn,
    VariantNameIn,
    VariantOptionsOut,
)
from fab_sideboard_companion.api.routes import MAX_ID, decks_router, require_ready
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Pitch

matchups_router = APIRouter(
    prefix="/api",
    dependencies=[Depends(require_ready)],
    responses=decks_router.responses,
)

type DeckId = Annotated[int, Path(ge=1, le=MAX_ID)]
type PlanQuery = Annotated[PlanIn, Query()]


def _page(deck_id: int, plan: PlanIn) -> MatchupOut:
    """Return the plan's page.

    Raises:
        DeckUnreadableError: the decklist can't be read with the card data.

    """
    view = services.matchup_page(deck_id, plan.key())
    if view is None:
        raise DeckUnreadableError
    return MatchupOut.model_validate(view)


@matchups_router.get(
    "/decks/{deck_id}/matchups", operation_id="matchups", response_model=MatchupsOut
)
def matchups(deck_id: DeckId) -> MatchupsOut:
    """Return the Matchups tab: the plans, the heroes without one, the archive offer."""
    view = services.matchups_tab(deck_id)
    if view is None:
        raise DeckUnreadableError
    return MatchupsOut.model_validate(view)


@matchups_router.get(
    "/decks/{deck_id}/matchup", operation_id="matchup", response_model=MatchupOut
)
def matchup(deck_id: DeckId, plan: PlanQuery) -> MatchupOut:
    """Return one plan's page, with what the editor lists and what prints."""
    return _page(deck_id, plan)


@matchups_router.put(
    "/decks/{deck_id}/matchup/copies",
    operation_id="set_plan_copies",
    response_model=MatchupOut,
)
def set_plan_copies(deck_id: DeckId, body: CopiesIn) -> MatchupOut:
    """Play ``count`` copies of a deck card in the plan."""
    key = CardKey(body.card, Pitch(body.pitch))
    services.set_plan_copies(deck_id, body.plan.key(), key, body.count)
    return _page(deck_id, body.plan)


@matchups_router.put(
    "/decks/{deck_id}/matchup/equipment",
    operation_id="set_plan_equipment",
    response_model=MatchupOut,
)
def set_plan_equipment(deck_id: DeckId, body: EquipmentIn) -> MatchupOut:
    """Wear another item of the deck in place of a worn one."""
    services.set_plan_equipment(
        deck_id, body.plan.key(), CardKey(body.worn), CardKey(body.replacement)
    )
    return _page(deck_id, body.plan)


@matchups_router.put(
    "/decks/{deck_id}/matchup/note",
    operation_id="set_plan_note",
    response_model=MatchupOut,
)
def set_plan_note(deck_id: DeckId, body: NoteIn) -> MatchupOut:
    """Save the plan's note exactly as typed."""
    services.set_note(deck_id, body.plan.key(), body.text)
    return _page(deck_id, body.plan)


@matchups_router.put(
    "/decks/{deck_id}/matchup/turn-order",
    operation_id="set_plan_turn_order",
    response_model=MatchupOut,
)
def set_plan_turn_order(deck_id: DeckId, body: PlanTurnOrderIn) -> MatchupOut:
    """Save the plan's turn order (``null``: the tag or the deck default)."""
    plan = body.plan.key()
    if plan.built_in:
        msg = "A going first or going second plan has no turn order of its own."
        raise ValueError(msg)
    services.set_matchup_turn_order(deck_id, plan, body.order)
    return _page(deck_id, body.plan)


@matchups_router.post(
    "/decks/{deck_id}/matchup/acknowledge",
    operation_id="acknowledge_flag",
    response_model=MatchupOut,
)
def acknowledge_flag(deck_id: DeckId, body: FlagIn) -> MatchupOut:
    """Acknowledge a warning of the plan."""
    services.acknowledge(deck_id, body.plan.key(), body.fingerprint)
    return _page(deck_id, body.plan)


@matchups_router.post(
    "/decks/{deck_id}/matchup/withdraw",
    operation_id="withdraw_flag",
    response_model=MatchupOut,
)
def withdraw_flag(deck_id: DeckId, body: FlagIn) -> MatchupOut:
    """Withdraw the acknowledgment of a warning of the plan."""
    services.withdraw_acknowledgment(deck_id, body.plan.key(), body.fingerprint)
    return _page(deck_id, body.plan)


@matchups_router.post(
    "/decks/{deck_id}/matchup/acknowledge-pair",
    operation_id="acknowledge_pair",
    response_model=MatchupOut,
)
def acknowledge_pair(deck_id: DeckId, body: PairIn) -> MatchupOut:
    """Acknowledge the stacking of two rules, for the whole deck."""
    services.acknowledge_pair(deck_id, body.first, body.second)
    return _page(deck_id, body.plan)


@matchups_router.post(
    "/decks/{deck_id}/matchup/withdraw-pair",
    operation_id="withdraw_pair",
    response_model=MatchupOut,
)
def withdraw_pair(deck_id: DeckId, body: PairIn) -> MatchupOut:
    """Withdraw the acknowledgment of a stacking pair."""
    services.withdraw_pair(deck_id, body.first, body.second)
    return _page(deck_id, body.plan)


@matchups_router.post(
    "/decks/{deck_id}/matchup/hero",
    operation_id="pick_hero",
    response_model=MatchupOut,
)
def pick_hero(deck_id: DeckId, body: PickIn) -> MatchupOut:
    """Move a matchup without a hero to the plain plan of a hero; answer its page."""
    new = services.assign_hero(deck_id, body.plan.key(), body.hero)
    return _page(deck_id, PlanIn(hero=new.hero.name, kind=new.kind, name=new.name))


@matchups_router.post(
    "/decks/{deck_id}/matchups",
    operation_id="create_matchups",
    response_model=MatchupsOut,
)
def create_matchups(deck_id: DeckId, body: HeroesIn) -> MatchupsOut:
    """Create an empty matchup per hero (one that has one already is skipped)."""
    services.create_matchups(deck_id, body.heroes)
    return matchups(deck_id)


@matchups_router.post(
    "/decks/{deck_id}/matchups/acknowledge",
    operation_id="acknowledge_everywhere",
    response_model=MatchupsOut,
)
def acknowledge_everywhere(deck_id: DeckId, body: CodeIn) -> MatchupsOut:
    """Acknowledge a warning in every matchup that isn't archived."""
    services.acknowledge_everywhere(deck_id, body.code)
    return matchups(deck_id)


@matchups_router.post(
    "/decks/{deck_id}/matchups/living-legends",
    operation_id="create_living_legend_matchups",
    response_model=MatchupsOut,
)
def create_living_legend_matchups(deck_id: DeckId) -> MatchupsOut:
    """Create a matchup for each Living Legend hero the deck lacks."""
    services.create_living_legend_matchups(deck_id)
    return matchups(deck_id)


@matchups_router.post(
    "/decks/{deck_id}/matchups/archive",
    operation_id="archive_heroes",
    response_model=MatchupsOut,
)
def archive_heroes(deck_id: DeckId, body: HeroesIn) -> MatchupsOut:
    """Archive the suggested heroes' plans."""
    services.archive_suggested(deck_id, body.heroes)
    return matchups(deck_id)


@matchups_router.get(
    "/decks/{deck_id}/matchup/variant-options",
    operation_id="variant_options",
    response_model=VariantOptionsOut,
)
def variant_options(deck_id: DeckId, hero: str) -> VariantOptionsOut:
    """Return what a new plan against ``hero`` can be."""
    return VariantOptionsOut.model_validate(services.variant_options(deck_id, hero))


@matchups_router.post(
    "/decks/{deck_id}/matchup/variant",
    operation_id="create_variant",
    response_model=MatchupOut,
)
def create_variant(deck_id: DeckId, body: VariantIn) -> MatchupOut:
    """Create a plan with some of the hero's rules switched on; answer its page."""
    services.create_variant(deck_id, body.plan.key(), body.use_rules)
    return _page(deck_id, body.plan)


@matchups_router.put(
    "/decks/{deck_id}/matchup/variant-name",
    operation_id="rename_variant",
    response_model=MatchupOut,
)
def rename_variant(deck_id: DeckId, body: VariantNameIn) -> MatchupOut:
    """Rename a custom plan; answer the page under its new name."""
    new = services.rename_variant(deck_id, body.plan.key(), body.name)
    return _page(deck_id, PlanIn(hero=new.hero.name, kind=new.kind, name=new.name))


@matchups_router.get(
    "/decks/{deck_id}/matchup/delete-dialog",
    operation_id="delete_dialog",
    response_model=DeleteDialogOut,
)
def delete_dialog(deck_id: DeckId, plan: PlanQuery) -> DeleteDialogOut:
    """Return what the delete confirmation of a plan says."""
    return DeleteDialogOut.model_validate(
        services.matchup_delete_dialog(deck_id, plan.key())
    )


@matchups_router.delete(
    "/decks/{deck_id}/matchup",
    operation_id="delete_matchup",
    response_model=MatchupsOut,
)
def delete_matchup(deck_id: DeckId, plan: PlanQuery) -> MatchupsOut:
    """Delete a plan and the hero rules no remaining plan has on."""
    services.delete_matchup(deck_id, plan.key())
    return matchups(deck_id)


@matchups_router.get(
    "/decks/{deck_id}/matchups/targets",
    operation_id="target_options",
    response_model=list[TargetOptionOut],
)
def target_options(deck_id: DeckId) -> list[TargetOptionOut]:
    """Return the classes, talents and tags that can get their first matchup."""
    return [
        TargetOptionOut.model_validate(option)
        for option in services.target_options(deck_id)
    ]


@matchups_router.post(
    "/decks/{deck_id}/matchups/target",
    operation_id="create_target",
    response_model=MatchupOut,
)
def create_target(deck_id: DeckId, body: TargetIn) -> MatchupOut:
    """Create the plain matchup of a class, talent or tag; answer its page."""
    services.create_target(deck_id, body.name)
    return _page(deck_id, PlanIn(hero=body.name))


@matchups_router.get(
    "/decks/{deck_id}/matchups/grid",
    operation_id="matchup_grid",
    response_model=GridOut,
)
def matchup_grid(deck_id: DeckId) -> GridOut:
    """Return the grid of the hero plans against the deck's cards."""
    view = services.matchup_grid(deck_id)
    if view is None:
        raise DeckUnreadableError
    return GridOut.model_validate(view)


@matchups_router.post(
    "/decks/{deck_id}/shared-swaps", operation_id="share_swap", response_model=GridOut
)
def share_swap(deck_id: DeckId, body: ShareIn) -> GridOut:
    """Use one card's swap in the chosen plans, or again in a shared swap's plans."""
    if body.again is not None:
        services.share_swap_again(deck_id, body.again, body.change)
    else:
        key = CardKey(body.card, Pitch(body.pitch))
        services.share_swap(deck_id, key, body.change, [p.key() for p in body.plans])
    return matchup_grid(deck_id)
