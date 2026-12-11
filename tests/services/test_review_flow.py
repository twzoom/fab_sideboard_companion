"""Tests of the review-flow services: split editor and worn state."""

from collections import Counter
from typing import TYPE_CHECKING

from fab_sideboard_companion import services
from fab_sideboard_companion.changes.sync_target import NEW_DECK
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Format
from fab_sideboard_companion.services.views import deck_views
from fab_sideboard_companion.services.views.models import LoadoutPick
from fab_sideboard_companion.store import repo
from fab_sideboard_companion.store.db import get_session
from tests.services.services_helpers import SINK

if TYPE_CHECKING:
    from collections.abc import Callable


TALISHAR = CardKey("Talishar, the Lost Prince")


PARRY = CardKey("Parry Blade")


BALL = CardKey("Ball Breaker")


# --- Review helpers ----------------------------------------------------------------


def test_split_editor_helpers(
    library: services.core.Library, text_export: Callable[..., str]
) -> None:
    staged = services.stage_sync(
        services.importing.parse_inputs(text_export(), None), NEW_DECK
    )
    rows = services.split_rows(staged.decklist, staged.decklist)
    assert not any(row.differs for row in rows)
    assert services.split_counts(staged.decklist)[1] == 0
    assert [r.key for r in rows][-1] == SINK
    edited = services.with_side_edits(staged.decklist, {SINK: 1})
    assert edited.side_cards == Counter({SINK: 1})
    assert services.count_line(edited).startswith("Main Cards: 8 (7 deck cards")
    confirmed = services.confirm_sync(staged, decklist=edited)
    assert services.deck_view(confirmed.deck_id).metrics[2].value == 1
    assert services.format_name(Format.SAGE) == "Silver Age"


def test_confirm_saves_worn_set(
    library: services.core.Library, text_export: Callable[..., str]
) -> None:
    """Wearing a sideboard item moves one copy to main and saves the worn set."""
    text = text_export(arena="1x Parry Blade\n1x Ball Breaker")
    staged = services.stage_sync(services.importing.parse_inputs(text, None), NEW_DECK)
    base = deck_views.with_side(staged.decklist, library.cards, 1, {BALL: 1})
    assert base.side_equipment == Counter({BALL: 1})
    state = services.initial_worn(base, staged.kept_choice)
    assert state.worn == {PARRY: 1}
    hands = services.equipment_view(base, state).rows[0]
    ball = next(c for c in hands.chips if c.key == BALL)
    state = services.toggle(state, hands.group, ball, base)
    answer = services.loadout_answer(base, state, staged.kept_choice)
    assert answer.ready
    assert answer.decklist.default_loadout == Counter({PARRY: 1, BALL: 1})
    assert answer.decklist.side_equipment == Counter()
    confirmed = services.confirm_sync(
        staged,
        decklist=answer.decklist,
        loadout_choice=Counter(answer.choice) if answer.choice else None,
    )
    view = services.deck_view(confirmed.deck_id)
    assert view.loadout_pick is None
    equipment = next(z for z in view.zones if z.label == "Main-deck equipment")
    assert {line.key for line in equipment.lines} == {PARRY, BALL}


def test_saved_deck_loadout_rows(
    library: services.core.Library, text_export: Callable[..., str]
) -> None:
    """The saved deck's rows: worn and side chips; a stale choice waits."""
    text = text_export(arena="1x Talishar, the Lost Prince\n1x Parry Blade")
    staged = services.stage_sync(services.importing.parse_inputs(text, None), NEW_DECK)
    edited = deck_views.with_side(staged.decklist, library.cards, 1, {PARRY: 1})
    deck_id = services.confirm_sync(staged, decklist=edited).deck_id
    saved = services.stage_edit(deck_id)
    state = services.initial_worn(saved.decklist, saved.kept_choice)
    hands = services.equipment_view(saved.decklist, state).rows[0]
    assert [(c.key, c.worn) for c in hands.chips] == [
        (PARRY, False),
        (TALISHAR, True),
    ]
    # Main equipment that overflows with a saved choice naming a card no longer
    # in it: the choice is stale and the contested items wait for a click.
    text = text_export(
        name="Stale", arena="1x Talishar, the Lost Prince\n1x Parry Blade"
    )
    staged = services.stage_sync(services.importing.parse_inputs(text, None), NEW_DECK)
    deck_id = services.confirm_sync(staged, loadout_choice=Counter({PARRY: 1})).deck_id
    with get_session(library.engine) as session:
        deck = repo.get_deck(session, deck_id)
        deck.default_loadout_choice = [["Ball Breaker", 0, 1]]
        session.commit()
    stale = services.deck_view(deck_id)
    assert stale.loadout_pick is LoadoutPick.STALE
    saved = services.stage_edit(deck_id)
    state = services.initial_worn(saved.decklist, saved.kept_choice)
    hands = services.equipment_view(saved.decklist, state).rows[0]
    assert hands.pending
    assert not any(c.worn for c in hands.chips)
