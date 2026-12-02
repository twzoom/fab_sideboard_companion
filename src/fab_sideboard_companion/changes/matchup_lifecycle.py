"""Matchup lifecycle (#33): archive and restore, new-hero suggestions, creation.

``sync_archive`` archives a deck's matchups whose hero is no longer legal (or
is banned) in the deck's format and restores archived ones whose hero is legal
again, leaving a notice for each. Nothing is ever deleted. ``suggest_new_heroes``
leaves a ``suggested`` notice per released new hero; ``create_matchups`` creates
the chosen ones. Same conventions as ``store/repo.py``: the ``Session`` comes
first, writes flush and never commit, ``modified_at`` is not stamped.
A hero missing from the card data is neither archived nor restored.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from fab_sideboard_companion.cards.database import UnknownCardError
from fab_sideboard_companion.domain.enums import NoticeKind
from fab_sideboard_companion.domain.matchup import Matchup
from fab_sideboard_companion.engine.validate import hero_legality_reason
from fab_sideboard_companion.store import plans

if TYPE_CHECKING:
    import datetime as dt
    from collections.abc import Iterable

    from sqlmodel import Session

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.cards import Card, CardKey
    from fab_sideboard_companion.store.models import Deck


@dataclass(frozen=True, slots=True)
class Lifecycle:
    """What ``sync_archive`` did, heroes sorted."""

    archived: tuple[CardKey, ...] = ()
    restored: tuple[CardKey, ...] = ()


def sync_archive(session: Session, deck: Deck, cards: CardDatabase) -> Lifecycle:
    """Archive and restore the deck's matchups to match ``cards``; flush."""
    archived: list[CardKey] = []
    restored: list[CardKey] = []
    for matchup in plans.list_matchups(session, deck):
        try:
            card = cards.get(matchup.hero)
        except UnknownCardError:
            continue
        illegal = hero_legality_reason(card, deck.format) is not None
        if illegal == matchup.archived:
            continue
        plans.set_archived(session, deck, matchup.hero, archived=illegal)
        now, gone = (
            (NoticeKind.ARCHIVED, NoticeKind.RESTORED)
            if illegal
            else (NoticeKind.RESTORED, NoticeKind.ARCHIVED)
        )
        plans.delete_notices(session, deck, (gone,), matchup.hero)
        plans.add_notices(session, deck, now, [matchup.hero])
        (archived if illegal else restored).append(matchup.hero)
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
    ``today`` and has no matchup yet. Returns the heroes noticed.
    """
    open_heroes = _open_heroes(session, deck, cards)
    found = sorted(
        key
        for key in set(new_heroes)
        if key in open_heroes and open_heroes[key].released_by(today)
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
