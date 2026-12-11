"""Services: role and opponent tags."""

from dataclasses import replace
from typing import TYPE_CHECKING

from fab_sideboard_companion.cards.database import (
    CardDatabase,
    UnknownCardError,
)
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckListError
from fab_sideboard_companion.domain.tags import (
    TURN_ORDER_TAGS,
    opponent_tag_name,
    role_tag_name,
)
from fab_sideboard_companion.domain.targets import targeted_tags
from fab_sideboard_companion.engine.tags import inferred_tags
from fab_sideboard_companion.services.views import tag_views
from fab_sideboard_companion.store import plans, repo
from fab_sideboard_companion.store.resolution import (
    current_tags,
)
from fab_sideboard_companion.ui.services.core import _cards, _session

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from sqlmodel import Session

    from fab_sideboard_companion.domain.tags import DeckTags
    from fab_sideboard_companion.store.models import Deck


# --- Tags ---------------------------------------------------------------------


def tags_view(deck_id: int) -> tag_views.TagsView | None:
    """Return the Tags tab's view, or ``None`` when the decklist can't be read.

    Cards the card data can't read are not listed (``repo.load_latest``).

    Rankings come synced with the saved version (``current_tags``).

    Raises:
        DeckNotFoundError: no deck has ``deck_id``.

    """
    cards = _cards()
    with _session() as session:
        deck = repo.get_deck(session, deck_id)
        try:
            decklist = repo.load_latest(session, deck, cards).decklist
        except DeckListError, UnknownCardError, repo.NoDeckVersionError:
            return None
        tags = current_tags(session, deck, decklist, cards)
        inferred = {key: inferred_tags(cards.get(key)) for key in decklist.card_keys}
        rules = plans.list_rules(session, deck)
        targeted = targeted_tags(
            m.hero.name for m in plans.list_matchups(session, deck)
        )
        deck_format = deck.format
    heroes = [card.key.name for card in cards.heroes(deck_format)]
    view = tag_views.build(decklist, tags, inferred, rules, heroes)
    if not targeted:
        return view
    return replace(
        view, opponent=tag_views.opponent_section(tags, heroes, rules, targeted)
    )


def _synced(session: Session, deck: Deck, cards: CardDatabase) -> DeckTags:
    """Return the deck's tags with rankings synced to its saved version."""
    decklist = repo.load_latest(session, deck, cards).decklist
    return current_tags(session, deck, decklist, cards)


def _edit_tags(deck_id: int, change: Callable[[DeckTags], DeckTags]) -> None:
    """Apply one domain change to the synced tags and save at once.

    Rankings are synced again afterwards (a new or removed role tag changes
    them). Any error rolls back, so a refused edit writes nothing.
    """
    cards = _cards()
    with _session() as session:
        deck = repo.get_deck(session, deck_id)
        decklist = repo.load_latest(session, deck, cards).decklist
        changed = change(current_tags(session, deck, decklist, cards))
        inferred = {key: inferred_tags(cards.get(key)) for key in decklist.card_keys}
        plans.save_tags(session, deck, changed.sync_rankings(inferred))
        session.commit()


def set_role_tags(deck_id: int, key: CardKey, names: Sequence[str]) -> None:
    """Give ``key`` exactly the role tags ``names``; saved at once.

    Raises:
        ValueError, TypeError: a name is refused (blank, ``core``, looks like
            an inferred tag); nothing is written.
        DeckNotFoundError: the deck was deleted.

    """

    def change(tags: DeckTags) -> DeckTags:
        wanted = {role_tag_name(name) for name in names}
        for old in sorted(tags.role_tags(key) - wanted):
            tags = tags.remove_role_tag(key, old)
        for new in sorted(wanted - tags.role_tags(key)):
            tags = tags.add_role_tag(key, new)
        return tags

    _edit_tags(deck_id, change)


def set_core(deck_id: int, key: CardKey, *, locked: bool) -> None:
    """Lock or unlock ``key`` (the ``core`` tag); saved at once.

    Raises:
        DeckNotFoundError: the deck was deleted.

    """
    _edit_tags(deck_id, lambda t: t.lock(key) if locked else t.unlock(key))


def move_ranked(deck_id: int, tag: str, key: CardKey, index: int) -> None:
    """Move ``key`` to ``index`` in the ranking of ``tag``; saved at once.

    Raises:
        ValueError, IndexError: ``key`` is not ranked or ``index`` is outside it.
        DeckNotFoundError: the deck was deleted.

    """
    _edit_tags(deck_id, lambda t: t.move(tag, key, index))


def _hero_keys(names: Sequence[str]) -> set[CardKey]:
    return {CardKey(name) for name in names}


def _turn_moves(before: DeckTags, after: DeckTags, name: str) -> tuple[str, ...]:
    """Return a line per hero that ``name`` took from the other turn-order tag."""
    if name not in TURN_ORDER_TAGS:
        return ()
    lost = sorted(
        (hero, old)
        for hero, old in before.opponent - after.opponent
        if old in TURN_ORDER_TAGS and old != name
    )
    return tuple(f'{hero.name} moved from "{old}" to "{name}".' for hero, old in lost)


def set_opponent_heroes(
    deck_id: int, tag: str, heroes: Sequence[str]
) -> tuple[str, ...]:
    """Give opponent tag ``tag`` exactly the heroes ``heroes`` (names); saved at once.

    Removing the last hero drops the tag. A built-in turn-order tag takes its
    heroes from the other one; one message per such hero is returned.

    Raises:
        ValueError: ``tag`` is blank.
        DeckNotFoundError: the deck was deleted.

    """
    moves: list[str] = []

    def change(tags: DeckTags) -> DeckTags:
        before = tags
        name = opponent_tag_name(tag)
        wanted = _hero_keys(heroes)
        have = {h for h, n in tags.opponent if n == name}
        for hero in sorted(have - wanted):
            tags = tags.remove_opponent_tag(hero, name)
        for hero in sorted(wanted - have):
            tags = tags.add_opponent_tag(hero, name)
        moves.extend(_turn_moves(before, tags, name))
        return tags

    _edit_tags(deck_id, change)
    return tuple(moves)


def add_opponent_tag(
    deck_id: int, name: str, heroes: Sequence[str]
) -> tuple[str, tuple[str, ...]]:
    """Give each hero in ``heroes`` the opponent tag ``name``.

    Return the stored name and the turn-order moves (as ``set_opponent_heroes``).

    Raises:
        ValueError: ``name`` is blank or no hero is given ("Pick at least one hero.").
        DeckNotFoundError: the deck was deleted.

    """
    stored = opponent_tag_name(name)
    if not heroes:
        msg = "Pick at least one hero."
        raise ValueError(msg)

    moves: list[str] = []

    def change(tags: DeckTags) -> DeckTags:
        before = tags
        for hero in sorted(_hero_keys(heroes)):
            tags = tags.add_opponent_tag(hero, stored)
        moves.extend(_turn_moves(before, tags, stored))
        return tags

    _edit_tags(deck_id, change)
    return stored, tuple(moves)


def rename_opponent_tag(deck_id: int, old: str, new: str) -> str:
    """Rename an opponent tag on its heroes and in every rule condition.

    Raises:
        ValueError: ``old`` is not in use, ``new`` is in use or blank; nothing is
            written.
        DeckNotFoundError: the deck was deleted.

    """
    cards = _cards()
    with _session() as session:
        deck = repo.get_deck(session, deck_id)
        plans.save_tags(session, deck, _synced(session, deck, cards))
        plans.rename_opponent_tag(session, deck, old, new)
        session.commit()
    return opponent_tag_name(new)


def rename_role_tag(deck_id: int, old: str, new: str) -> str:
    """Rename a role tag in tags, rankings and rules; return the stored name.

    Raises:
        ValueError: ``old`` is not a role tag in use, ``new`` is in use or
            invalid; nothing is written.
        DeckNotFoundError: the deck was deleted.

    """
    cards = _cards()
    with _session() as session:
        deck = repo.get_deck(session, deck_id)
        plans.save_tags(session, deck, _synced(session, deck, cards))
        plans.rename_role_tag(session, deck, old, new)
        session.commit()
    return role_tag_name(new)
