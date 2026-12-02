"""Services: matchups."""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from fab_sideboard_companion.cards.database import (
    UnknownCardError,
)
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckListError
from fab_sideboard_companion.domain.matchup import Matchup
from fab_sideboard_companion.domain.rules import RulePair
from fab_sideboard_companion.engine.deck_resolution import LoadoutChoiceNeededError
from fab_sideboard_companion.formats.rules import rules_for
from fab_sideboard_companion.store import plans, repo
from fab_sideboard_companion.store.resolution import (
    not_started,
    resolve_all,
    resolve_matchup,
)
from fab_sideboard_companion.ui import (
    matchup_views,
)
from fab_sideboard_companion.ui.services.core import _cards, _session, today
from fab_sideboard_companion.ui.services.importing import deck_format
from fab_sideboard_companion.ui.services.pdf_export import _hero_namer
from fab_sideboard_companion.ui.services.rules import _deck_rule

if TYPE_CHECKING:
    from collections.abc import Callable

    from sqlmodel import Session

    from fab_sideboard_companion.domain.enums import (
        TurnOrder,
    )
    from fab_sideboard_companion.store.models import Deck


# --- Matchups (#20) -----------------------------------------------------------


def matchup_rules(deck_id: int, hero: str) -> matchup_views.MatchupRulesView:
    """Return the matchup page's rules section for ``hero``.

    A ``hero`` gone from the card data still lists its own rules; general rules
    are then matched by its opponent tags only.

    Raises:
        DeckNotFoundError: no deck has ``deck_id``.
        MatchupNotFoundError: the deck has no matchup against ``hero``.

    """
    cards = _cards()
    key = CardKey(hero)
    with _session() as session:
        deck = repo.get_deck(session, deck_id)
        matchup = plans.get_matchup(session, deck, key)
        if matchup is None:
            msg = f"Deck {deck_id} has no matchup against {hero!r}"
            raise plans.MatchupNotFoundError(msg)
        rules = plans.list_rules(session, deck)
        tags = plans.load_tags(session, deck)
    try:
        hero_card = cards.get(key)
    except UnknownCardError:
        hero_card = None
    return matchup_views.rule_rows(matchup, rules, tags, hero_card)


@dataclass(frozen=True)
class MatchupDeleteImpact:
    """What deleting a matchup takes along besides the matchup itself."""

    hero_rules: int
    """Rules scoped to the hero; they are deleted with the matchup."""
    pairs: int
    """Acknowledged stacking pairs that name one of those rules."""
    unreleased: bool = False
    """The hero is not released yet: it goes back to Unreleased, not Not started."""


def set_turn_order_default(deck_id: int, order: TurnOrder) -> None:
    """Save the deck's turn-order default.

    Raises:
        DeckNotFoundError: the deck was deleted.

    """
    with _session() as session:
        repo.set_turn_order_default(session, repo.get_deck(session, deck_id), order)
        session.commit()


def create_matchup(deck_id: int, hero: str) -> None:
    """Create an empty matchup against ``hero``.

    Raises:
        ValueError: ``hero`` is not a hero without a matchup that is legal in
            the deck's format.
        DeckNotFoundError: the deck was deleted.

    """
    with _session() as session:
        deck = repo.get_deck(session, deck_id)
        key = CardKey(hero)
        if key not in {c.key for c in not_started(session, deck_id, _cards())}:
            msg = f"{hero} is not a hero that can get a new matchup in this deck"
            raise ValueError(msg)
        plans.create_matchup(session, deck, Matchup(hero=key))
        session.commit()


def _edit_matchup(deck_id: int, hero: str, **changes: object) -> None:
    with _session() as session:
        deck = repo.get_deck(session, deck_id)
        key = CardKey(hero)
        matchup = plans.get_matchup(session, deck, key)
        if matchup is None:
            msg = f"Deck {deck_id} has no matchup against {hero!r}"
            raise plans.MatchupNotFoundError(msg)
        plans.save_matchup(session, deck, matchup.replace(**changes))
        session.commit()


def set_matchup_turn_order(deck_id: int, hero: str, order: TurnOrder | None) -> None:
    """Save the matchup's turn order (``None``: the deck default applies).

    Raises:
        MatchupNotFoundError: the deck has no matchup against ``hero``.

    """
    _edit_matchup(deck_id, hero, turn_order=order)


def set_note(deck_id: int, hero: str, text: str) -> None:
    """Save the note exactly as typed.

    Raises:
        MatchupNotFoundError: the deck has no matchup against ``hero``.

    """
    _edit_matchup(deck_id, hero, note=text)


def set_fat_deck(deck_id: int, hero: str, *, fat: bool) -> None:
    """Save the fat-deck marker.

    Raises:
        ValueError: ``fat`` on a Silver Age deck.
        DeckNotFoundError: the deck was deleted.
        MatchupNotFoundError: the deck has no matchup against ``hero``.

    """
    if fat and not rules_for(deck_format(deck_id)).allows_fat_deck:
        msg = "Silver Age has no fat-deck matchups."
        raise ValueError(msg)
    _edit_matchup(deck_id, hero, fat_deck=fat)


def _change_set(
    deck_id: int,
    hero: str,
    field: str,
    change: Callable[[frozenset[str]], frozenset[str]],
    rule_id: str | None = None,
) -> None:
    with _session() as session:
        deck = repo.get_deck(session, deck_id)
        if rule_id is not None:
            _deck_rule(session, deck, rule_id)
        matchup = plans.get_matchup(session, deck, CardKey(hero))
        if matchup is None:
            msg = f"Deck {deck_id} has no matchup against {hero!r}"
            raise plans.MatchupNotFoundError(msg)
        current: frozenset[str] = getattr(matchup, field)
        plans.save_matchup(session, deck, matchup.replace(**{field: change(current)}))
        session.commit()


def set_rule_enabled(deck_id: int, hero: str, rule_id: str, *, enabled: bool) -> None:
    """Switch a rule on or off in the matchup.

    Raises:
        RuleNotFoundError: the deck has no such rule.
        MatchupNotFoundError: the deck has no matchup against ``hero``.

    """
    _change_set(
        deck_id,
        hero,
        "disabled_rule_ids",
        lambda s: s - {rule_id} if enabled else s | {rule_id},
        rule_id,
    )


def acknowledge(deck_id: int, hero: str, fingerprint: str) -> None:
    """Acknowledge the warning with ``fingerprint`` in the matchup (idempotent).

    Raises:
        ValueError: ``fingerprint`` is malformed.
        MatchupNotFoundError: the deck has no matchup against ``hero``.

    """
    _change_set(deck_id, hero, "acknowledged_fingerprints", lambda s: s | {fingerprint})


def withdraw_acknowledgment(deck_id: int, hero: str, fingerprint: str) -> None:
    """Withdraw an acknowledgment from the matchup (idempotent).

    Raises:
        MatchupNotFoundError: the deck has no matchup against ``hero``.

    """
    _change_set(deck_id, hero, "acknowledged_fingerprints", lambda s: s - {fingerprint})


def acknowledge_pair(deck_id: int, first_rule_id: str, second_rule_id: str) -> None:
    """Acknowledge the stacking of two rules, deck-wide.

    Raises:
        ValueError: a rule id is not a rule of the deck, or both are equal.

    """
    pair = RulePair.of(first_rule_id, second_rule_id)
    with _session() as session:
        plans.acknowledge_pair(session, repo.get_deck(session, deck_id), pair)
        session.commit()


def withdraw_pair(deck_id: int, first_rule_id: str, second_rule_id: str) -> None:
    """Withdraw the acknowledgment of a stacking pair (no-op if absent)."""
    pair = RulePair.of(first_rule_id, second_rule_id)
    with _session() as session:
        plans.withdraw_pair(session, repo.get_deck(session, deck_id), pair)
        session.commit()


def _hero_rule_ids(session: Session, deck: Deck, key: CardKey) -> set[str]:
    return {r.id for r in plans.list_rules(session, deck) if r.hero == key}


def matchup_delete_impact(deck_id: int, hero: str) -> MatchupDeleteImpact:
    """Return how many hero rules and acknowledged pairs go with the matchup.

    ``unreleased`` is ``False`` for a hero gone from the card data.

    Raises:
        MatchupNotFoundError: the deck has no matchup against ``hero``.

    """
    with _session() as session:
        deck = repo.get_deck(session, deck_id)
        key = CardKey(hero)
        if plans.get_matchup(session, deck, key) is None:
            msg = f"Deck {deck_id} has no matchup against {hero!r}"
            raise plans.MatchupNotFoundError(msg)
        ids = _hero_rule_ids(session, deck, key)
        pairs = [
            p for p in plans.load_pair_acks(session, deck) if {p.first, p.second} & ids
        ]
    cards = _cards()
    unreleased = key in cards and not cards.get(key).released_by(today())
    return MatchupDeleteImpact(len(ids), len(pairs), unreleased)


def delete_matchup(deck_id: int, hero: str) -> str:
    """Delete the matchup and every rule scoped to ``hero``; return the hero name.

    Raises:
        MatchupNotFoundError: the deck has no matchup against ``hero``.

    """
    with _session() as session:
        deck = repo.get_deck(session, deck_id)
        key = CardKey(hero)
        ids = _hero_rule_ids(session, deck, key)
        plans.delete_matchup(session, deck, key)
        for rule_id in sorted(ids):
            plans.delete_rule(session, deck, rule_id)
        session.commit()
    return key.name


def matchups_tab(deck_id: int) -> matchup_views.MatchupsTabView | None:
    """Return the Matchups tab: rows, counts and the heroes without a matchup.

    Those are split into ``not_started`` (released by ``today()``) and
    ``unreleased``, which is empty when ``show_unreleased`` is off.

    A default loadout that needs a choice gives a view with a ``message`` and
    no rows. ``None`` when the decklist can't be read
    (like ``tags_view``). Resolves every matchup on every call.

    Raises:
        DeckNotFoundError: no deck has ``deck_id``.

    """
    cards = _cards()
    with _session() as session:
        deck = repo.get_deck(session, deck_id)
        default = deck.turn_order_default
        try:
            results = resolve_all(session, deck_id, cards, today=today())
        except LoadoutChoiceNeededError:
            return matchup_views.MatchupsTabView(message=matchup_views.CHOICE_MESSAGE)
        except DeckListError, UnknownCardError, repo.NoDeckVersionError:
            return None
        namer = _hero_namer(session, deck.format, cards)
        rows = tuple(
            sorted(
                (
                    matchup_views.list_row(
                        result, default, namer.label(result.matchup.hero.name)
                    )
                    for result in results
                    if not result.matchup.archived
                ),
                key=lambda row: namer.sort_key(row.hero),
            )
        )
        released, unreleased = matchup_views.split_by_release(
            not_started(session, deck_id, cards), today(), namer
        )
        if not repo.get_show_unreleased(session):
            unreleased = ()
    return matchup_views.MatchupsTabView(rows, released, unreleased)


def matchup_page(deck_id: int, hero: str) -> matchup_views.MatchupPageView | None:
    """Return the matchup page's view, or ``None`` when it can't be resolved.

    A default loadout that needs a choice gives a view with a ``message``.
    ``None`` for an unreadable decklist.

    Raises:
        DeckNotFoundError: no deck has ``deck_id``.
        MatchupNotFoundError: the deck has no matchup against ``hero``.

    """
    cards = _cards()
    key = CardKey(hero)
    with _session() as session:
        deck = repo.get_deck(session, deck_id)
        if plans.get_matchup(session, deck, key) is None:
            msg = f"Deck {deck_id} has no matchup against {hero!r}"
            raise plans.MatchupNotFoundError(msg)
        shown = _hero_namer(session, deck.format, cards).label(hero)
        title = f"{deck.name} vs. {shown}"
        full_name = hero if shown != hero else None
        default = deck.turn_order_default
        try:
            result = resolve_matchup(session, deck_id, key, cards, today=today())
        except LoadoutChoiceNeededError:
            return matchup_views.MatchupPageView(
                title,
                hero,
                shown,
                full_name,
                message=matchup_views.CHOICE_MESSAGE,
            )
        except DeckListError, UnknownCardError, repo.NoDeckVersionError:
            return None
        pair_acks = plans.load_pair_acks(session, deck)
        fat_deck_option = rules_for(deck.format).allows_fat_deck
    matchup = result.matchup
    return matchup_views.MatchupPageView(
        title=title,
        hero=hero,
        label=shown,
        full_name=full_name,
        status=result.status,
        reasons=matchup_views.status_reasons(result),
        turn_order=matchup.turn_order,
        deck_turn_default=default,
        note=matchup.note,
        fat_deck=matchup.fat_deck,
        fat_deck_option=fat_deck_option,
        fabrary_name=matchup.fabrary_name,
        result=matchup_views.result_view(result, cards, default),
        flags=matchup_views.flag_views(result, pair_acks),
    )
