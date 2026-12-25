"""Services: editing a matchup in place, archiving suggested heroes, picking a hero.

``matchups`` calls the view builders here (``editor_view``, ``heroes_to_pick``,
``archive_rows``), so this module never imports ``matchups``.
"""

from dataclasses import replace
from typing import TYPE_CHECKING

from fab_sideboard_companion.changes import matchup_assign, matchup_lifecycle, plan_edit
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import NoticeKind
from fab_sideboard_companion.domain.rules import shared_swap_line
from fab_sideboard_companion.engine.suggestions import read_shared_swaps
from fab_sideboard_companion.services import core
from fab_sideboard_companion.services.core import _cards, _write_session
from fab_sideboard_companion.services.views import deck_views, matchup_views
from fab_sideboard_companion.store import plans, repo, resolution

if TYPE_CHECKING:
    from collections.abc import Iterable

    from sqlmodel import Session

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.hero_names import HeroNamer
    from fab_sideboard_companion.domain.matchup import PlanKey
    from fab_sideboard_companion.engine.deck_resolution import MatchupResult
    from fab_sideboard_companion.store.models import Deck


def _target(session: Session, deck_id: int, plan: PlanKey) -> plan_edit.EditTarget:
    """Return what editing ``plan`` reads.

    Raises:
        DeckNotFoundError: no deck has ``deck_id``.
        MatchupNotFoundError: the deck has no matchup ``plan``.

    """
    deck = repo.get_deck(session, deck_id)
    if plans.get_matchup(session, deck, plan) is None:
        msg = f"Deck {deck_id} has no matchup {plan}"
        raise plans.MatchupNotFoundError(msg)
    return plan_edit.EditTarget(session, _cards(), deck, plan, core.today())


def set_plan_copies(deck_id: int, plan: PlanKey, card: CardKey, count: int) -> None:
    """Make the plan play ``count`` copies of the deck card ``card``.

    Raises:
        MatchupNotFoundError: the deck has no matchup ``plan``.
        PlanEditError: the card or count is refused, or the plan's rules don't
            allow it; nothing is written.
        LoadoutChoiceNeededError: the default loadout needs a choice.

    """
    with _write_session() as session:
        plan_edit.set_copies(_target(session, deck_id, plan), card, count)
        session.commit()


def set_plan_equipment(
    deck_id: int, plan: PlanKey, worn: CardKey, replacement: CardKey
) -> None:
    """Make the plan wear ``replacement`` in place of ``worn``.

    Raises like ``set_plan_copies``.
    """
    with _write_session() as session:
        plan_edit.set_equipment(_target(session, deck_id, plan), worn, replacement)
        session.commit()


def archive_suggested(deck_id: int, heroes: Iterable[str]) -> list[str]:
    """Archive every plan of the suggested ``heroes`` and return their names.

    Archiving is only ever a suggestion (owner decision), so the matchup lists
    show no notice for it: any archived notice of these heroes is dropped.

    Raises:
        NotSuggestedError: a hero has no archive suggestion (it was archived,
            deleted or is legal again); nothing is written.
        DeckNotFoundError: no deck has ``deck_id``.

    """
    with _write_session() as session:
        deck = repo.get_deck(session, deck_id)
        archived = matchup_lifecycle.archive_illegal(
            session, deck, [CardKey(name) for name in heroes], _cards()
        )
        for hero in archived:
            plans.delete_notices(session, deck, (NoticeKind.ARCHIVED,), hero)
        session.commit()
    return [hero.name for hero in archived]


def assign_hero(deck_id: int, plan: PlanKey, hero: str) -> PlanKey:
    """Move a matchup without a hero to the plain plan of ``hero``.

    One hero only (the screen offers one); the library can also copy the matchup
    to more. Note, turn order, swaps and acknowledgments stay.

    Returns:
        The plan's new key.

    Raises:
        AssignError: ``plan`` has no name target or has other plans, or ``hero``
            is no hero, not legal in the format or already has this plan.
        DeckNotFoundError: no deck has ``deck_id``.

    """
    with _write_session() as session:
        deck = repo.get_deck(session, deck_id)
        keys = matchup_assign.assign_matchup(
            session,
            _cards(),
            deck,
            plan,
            matchup_assign.HeroAnswer((CardKey(hero),)),
        )
        session.commit()
    return keys[0]


# --- Views ------------------------------------------------------------------


def archive_rows(
    session: Session, deck: Deck, cards: CardDatabase, namer: HeroNamer
) -> tuple[matchup_views.ArchiveSuggestionRow, ...]:
    """Return the heroes whose live matchups are illegal now, by label."""
    rows = [
        matchup_views.ArchiveSuggestionRow(
            found.hero.name,
            namer.label(found.hero.name),
            found.reason,
            len(found.plans),
        )
        for found in matchup_lifecycle.archive_suggestions(session, deck, cards)
    ]
    return tuple(sorted(rows, key=lambda row: namer.sort_key(row.hero)))


def heroes_to_pick(
    session: Session, deck: Deck, cards: CardDatabase, namer: HeroNamer
) -> tuple[matchup_views.HeroEntry, ...]:
    """Return the heroes that can take a plain plan: legal and without a matchup.

    Released or not, covered by a class or tag matchup or not, by label.
    """
    deck_id = deck.id
    if deck_id is None:
        return ()
    found = [
        *resolution.not_started(session, deck_id, cards),
        *(card for card, _ in resolution.covered(session, deck_id, cards)),
    ]
    entries = [
        matchup_views.HeroEntry(
            c.key.name, namer.label(c.key.name), matchup_views.hero_traits(c)
        )
        for c in found
    ]
    return tuple(sorted(entries, key=lambda entry: namer.sort_key(entry.hero)))


def editor_view(
    session: Session, deck: Deck, cards: CardDatabase, result: MatchupResult
) -> matchup_views.PlanEditorView:
    """Return what the editor lists for the resolved plan ``result``.

    The equipment options resolve the plan once more (``equipment_options``).
    """
    deck_id = deck.id
    if deck_id is None:
        msg = "The deck must be saved first"
        raise ValueError(msg)
    inputs = resolution.load_inputs(session, deck_id, cards)
    decklist = inputs.decklist
    sideboard, main = matchup_views.editor_lines(
        decklist.main,
        decklist.side_cards,
        result.resolved.config.match_deck,
        result.start.match_deck,
        result.tags.core,
    )
    shared = {
        line.key: rule.id
        for rule in read_shared_swaps(inputs.rules, result.matchup)
        if (line := shared_swap_line(rule)) is not None and line.key is not None
    }
    sideboard = tuple(replace(x, shared=shared.get(x.key, "")) for x in sideboard)
    main = tuple(replace(x, shared=shared.get(x.key, "")) for x in main)
    target = plan_edit.EditTarget(
        session, cards, deck, result.matchup.key, core.today()
    )
    options = plan_edit.equipment_options(target)
    slots = [
        matchup_views.EquipSlot(
            line.group, line.icon, line.key, options.get(line.key, ())
        )
        for line in deck_views.loadout_lines(result.resolved.config.loadout, cards)
        if line.key is not None
    ]
    return matchup_views.PlanEditorView(sideboard, main, tuple(slots))


def create_matchups(deck_id: int, heroes: Iterable[str]) -> list[str]:
    """Create an empty matchup for each of ``heroes`` and return the ones created.

    A hero that got a matchup meanwhile is skipped. The deck's new-hero
    suggestion is kept (``skip_suggestion`` forgets it).

    Raises:
        ValueError: a hero is not a hero legal in the deck's format; nothing is
            written.
        DeckNotFoundError: no deck has ``deck_id``.

    """
    with _write_session() as session:
        deck = repo.get_deck(session, deck_id)
        made = matchup_lifecycle.create_matchups(
            session, deck, [CardKey(name) for name in heroes], _cards()
        )
        session.commit()
    return [key.name for key in made]
