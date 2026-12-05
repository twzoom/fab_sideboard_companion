"""Matchup lifecycle (#33): archive and restore, new-hero suggestions, creation.

``sync_archive`` archives a deck's matchups whose hero is no longer legal (or
is banned) in the deck's format and restores archived ones whose hero is legal
again, leaving a notice for each. Nothing is ever deleted. ``suggest_new_heroes``
leaves a ``suggested`` notice per released new hero; ``create_matchups`` creates
the chosen ones. Same conventions as ``store/repo.py``: the ``Session`` comes
first, writes flush and never commit, ``modified_at`` is not stamped.
A hero missing from the card data is neither archived nor restored.

A card update runs this per deck, after resolving its old state and before
moving it: ``sync_archive`` (needs only card data), then
``suggest_new_heroes`` (released new heroes; none when the old data won't
load), then the new state is resolved.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from fab_sideboard_companion.cards.database import UnknownCardError
from fab_sideboard_companion.domain.cards import type_targets
from fab_sideboard_companion.domain.enums import NoticeKind
from fab_sideboard_companion.domain.matchup import Matchup
from fab_sideboard_companion.domain.tags import TURN_ORDER_TAGS
from fab_sideboard_companion.domain.targets import (
    Target,
    TargetKind,
    parse_target,
    targeted_tags,
)
from fab_sideboard_companion.engine.matching import covering_targets
from fab_sideboard_companion.engine.validate import hero_legality_reason
from fab_sideboard_companion.store import plans

if TYPE_CHECKING:
    import datetime as dt
    from collections.abc import Collection, Iterable

    from sqlmodel import Session

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.cards import Card, CardKey
    from fab_sideboard_companion.domain.matchup import PlanKey
    from fab_sideboard_companion.store.models import Deck


@dataclass(frozen=True, slots=True)
class Lifecycle:
    """What ``sync_archive`` did, heroes sorted."""

    archived: tuple[CardKey, ...] = ()
    restored: tuple[CardKey, ...] = ()


def sync_archive(session: Session, deck: Deck, cards: CardDatabase) -> Lifecycle:
    """Archive and restore the deck's matchups to match ``cards``; flush.

    A hero's plans are archived and restored together; they change when any of
    them differs from the hero's legality.
    """
    archived: list[CardKey] = []
    restored: list[CardKey] = []
    states: dict[CardKey, set[bool]] = {}
    for matchup in plans.list_matchups(session, deck):
        states.setdefault(matchup.hero, set()).add(matchup.archived)
    for hero, found in states.items():
        try:
            card = cards.get(hero)
        except UnknownCardError:
            continue
        illegal = hero_legality_reason(card, deck.format) is not None
        if found == {illegal}:
            continue
        plans.set_archived(session, deck, hero, archived=illegal)
        now, gone = (
            (NoticeKind.ARCHIVED, NoticeKind.RESTORED)
            if illegal
            else (NoticeKind.RESTORED, NoticeKind.ARCHIVED)
        )
        plans.delete_notices(session, deck, (gone,), hero)
        plans.add_notices(session, deck, now, [hero])
        (archived if illegal else restored).append(hero)
    return Lifecycle(tuple(archived), tuple(restored))


def archive_reason(cards: CardDatabase, hero: CardKey, deck: Deck) -> str | None:
    """Return why ``hero``'s matchup is archived now (live), or ``None``."""
    try:
        return hero_legality_reason(cards.get(hero), deck.format)
    except UnknownCardError:
        return None


def suggest_new_heroes(
    session: Session,
    deck: Deck,
    new_heroes: Iterable[CardKey],
    cards: CardDatabase,
    today: dt.date,
) -> tuple[CardKey, ...]:
    """Add a ``suggested`` notice for each released new hero the deck can get.

    A hero qualifies when it is legal in the deck's format, released by
    ``today``, has no matchup yet and no class or tag matchup covers it.
    Returns the heroes noticed.
    """
    open_heroes = _open_heroes(session, deck, cards)
    matchups = plans.list_matchups(session, deck)
    tags = plans.load_tags(session, deck)
    found = sorted(
        key
        for key in set(new_heroes)
        if key in open_heroes
        and open_heroes[key].released_by(today)
        and not covering_targets(matchups, tags, open_heroes[key])
    )
    plans.add_notices(session, deck, NoticeKind.SUGGESTED, found)
    return tuple(found)


def create_matchups(
    session: Session, deck: Deck, heroes: Iterable[CardKey], cards: CardDatabase
) -> tuple[CardKey, ...]:
    """Create an empty matchup per hero; flush.

    Each created hero's own suggestion goes with it; the rest of the deck's
    suggestion stays until ``skip_suggestion``.

    Unreleased heroes are allowed (the Unreleased list creates them too). A
    hero that got a matchup since is skipped.

    Raises:
        ValueError: a hero is not legal in the deck's format or not a hero.

    """
    open_keys = set(_open_heroes(session, deck, cards))
    wanted = sorted(set(heroes))
    legal = {card.key for card in cards.heroes(deck.format)}
    for key in wanted:
        if key not in legal:
            msg = f"{key.name} is not a hero legal in this deck's format"
            raise ValueError(msg)
    created = tuple(key for key in wanted if key in open_keys)
    for key in created:
        plans.create_matchup(session, deck, Matchup(hero=key))
    return created


def create_variant(
    session: Session,
    deck: Deck,
    key: PlanKey,
    use_rules: Collection[str],
    cards: CardDatabase,
) -> None:
    """Create the plan ``key``, using ``use_rules`` of the hero's rules; flush.

    The rules are shared with the hero's other plans; the ones not named are
    switched off in the new plan. ``key.hero`` may be a target that already has
    a plan (``create_target`` makes the first one).

    Raises:
        ValueError: the hero is not legal in the deck's format or not a hero
            (a target without a plan), or ``use_rules`` names a rule that is not
            a rule against it.
        plans.DuplicateMatchupError: the deck already has that plan.

    """
    if parse_target(key.hero.name) is None:
        known = {card.key for card in cards.heroes(deck.format)}
    else:
        known = {matchup.hero for matchup in plans.list_matchups(session, deck)}
    if key.hero not in known:
        msg = f"{key.hero} is not a hero legal in this deck's format"
        raise ValueError(msg)
    own = {rule.id for rule in plans.list_hero_rules(session, deck, key.hero)}
    unknown = sorted(set(use_rules) - own)
    if unknown:
        msg = f"Not rules against {key.hero}: {unknown}"
        raise ValueError(msg)
    plans.create_matchup(
        session,
        deck,
        Matchup(
            hero=key.hero,
            kind=key.kind,
            variant_name=key.name,
            disabled_rule_ids=frozenset(own - set(use_rules)),
        ),
    )


def offered_targets(
    session: Session, deck: Deck, cards: CardDatabase
) -> tuple[Target, ...]:
    """Return the targets a matchup of the deck can have, by title.

    The classes and talents of the format's legal heroes (Essence included) and
    the deck's opponent tags without the built-in turn-order ones.
    """
    tags = plans.load_tags(session, deck).opponent_tag_names
    names = (matchup.hero.name for matchup in plans.list_matchups(session, deck))
    own = (tags | targeted_tags(names)) - TURN_ORDER_TAGS.keys()
    found = (
        *type_targets(cards.heroes(deck.format)),
        *(Target(TargetKind.TAG, tag) for tag in own),
    )
    return tuple(sorted(found, key=lambda t: (t.title.casefold(), t.name)))


def create_target(
    session: Session, deck: Deck, key: CardKey, cards: CardDatabase
) -> None:
    """Create the plain matchup of the target ``key``; flush.

    Raises:
        ValueError: ``key`` is not a target the deck can have
            (``offered_targets``).
        plans.DuplicateMatchupError: the target already has a matchup.

    """
    target = parse_target(key.name)
    if target not in offered_targets(session, deck, cards):
        msg = f"{key} is not a class, talent or opponent tag of this deck"
        raise ValueError(msg)
    if any(matchup.hero == key for matchup in plans.list_matchups(session, deck)):
        msg = f"{key} already has a matchup"
        raise plans.DuplicateMatchupError(msg)
    plans.create_matchup(session, deck, Matchup(hero=key))


def skip_suggestion(session: Session, deck: Deck) -> None:
    """Forget the deck's new-hero suggestion; the heroes stay Not started."""
    plans.delete_notices(session, deck, (NoticeKind.SUGGESTED,))


def _open_heroes(
    session: Session, deck: Deck, cards: CardDatabase
) -> dict[CardKey, Card]:
    """Return the heroes legal in the deck's format without a matchup.

    Like ``store.resolution.not_started`` for any ``cards`` (a card update
    runs before the deck moves to them).
    """
    taken = {matchup.hero for matchup in plans.list_matchups(session, deck)}
    return {
        card.key: card for card in cards.heroes(deck.format) if card.key not in taken
    }
