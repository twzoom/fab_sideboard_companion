"""Services: role, combined and opponent tags."""

from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.tags import (
    TURN_ORDER_TAGS,
    combined_tag_name,
    is_inferred_name,
    opponent_tag_name,
    role_tag_name,
)
from fab_sideboard_companion.engine.deck_resolution import sync_tags
from fab_sideboard_companion.services.core import (
    DECK_UNREADABLE,
    _cards,
    _session,
    _write_session,
)
from fab_sideboard_companion.services.views import tag_views
from fab_sideboard_companion.store import plans, repo
from fab_sideboard_companion.store.resolution import (
    current_tags,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from sqlmodel import Session

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.tag_formula import TagFormula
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
        except DECK_UNREADABLE:
            return None
        tags = current_tags(session, deck, decklist, cards)
    return tag_views.build(decklist, tags)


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
    with _write_session() as session:
        deck = repo.get_deck(session, deck_id)
        decklist = repo.load_latest(session, deck, cards).decklist
        changed = change(current_tags(session, deck, decklist, cards))
        plans.save_tags(session, deck, sync_tags(changed, decklist, cards))
        session.commit()


def set_role_tags(deck_id: int, key: CardKey, names: Sequence[str]) -> None:
    """Give ``key`` exactly the role tags ``names``; saved at once.

    Raises:
        ValueError, TypeError: a name is refused (blank, ``core``, looks like
            an inferred tag, a combined tag's); nothing is written.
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


def _check_named(tags: DeckTags, formula: TagFormula, kept: frozenset[str]) -> None:
    """Refuse a formula naming a tag of your own the deck doesn't have (a typo).

    ``kept`` are the names the formula had before: a role tag taken off its last
    card may stay.
    """
    own = tags.own_tag_names | kept
    unknown = [n for n in sorted(formula.names() - own) if not is_inferred_name(n)]
    if unknown:
        msg = f"This deck has no tag {', '.join(map(repr, unknown))}"
        raise ValueError(msg)


def add_combined_tag(deck_id: int, name: str, formula: TagFormula) -> None:
    """Create the combined tag ``name``; saved at once.

    Raises:
        ValueError: the name is refused or in use, or the formula names an
            unknown tag or ``core``, or contains the tag itself; nothing is
            written.
        DeckNotFoundError: the deck was deleted.

    """

    def change(tags: DeckTags) -> DeckTags:
        if combined_tag_name(name) in tags.combined_names:
            msg = f"There is already a combined tag {combined_tag_name(name)!r}"
            raise ValueError(msg)
        changed = tags.set_combined(name, formula)
        _check_named(changed, formula, frozenset())
        return changed

    _edit_tags(deck_id, change)


def edit_combined_tag(
    deck_id: int, name: str, new_name: str, formula: TagFormula
) -> None:
    """Give the combined tag ``name`` a name and a formula; saved at once.

    A new name follows into formulas, rules, the ranking and the statistic list.

    Raises:
        ValueError: ``name`` is no combined tag, or as ``add_combined_tag``;
            nothing is written.
        DeckNotFoundError: the deck was deleted.

    """
    cards = _cards()
    with _write_session() as session:
        deck = repo.get_deck(session, deck_id)
        decklist = repo.load_latest(session, deck, cards).decklist
        tags = current_tags(session, deck, decklist, cards)
        kept = tags.combined_tag(name).formula.names()
        # The formula first: a name it no longer uses is free for the tag.
        tags = tags.set_combined(name, formula)
        _check_named(tags, formula, kept)
        tags = plans.rename_combined_tag(session, deck, tags, name, new_name)
        plans.save_tags(session, deck, sync_tags(tags, decklist, cards))
        session.commit()


def delete_combined_tag(deck_id: int, name: str) -> None:
    """Delete the combined tag ``name``; saved at once.

    Raises:
        ValueError: ``name`` is no combined tag, or a formula or a rule uses it
            (the message says which); nothing is written.
        DeckNotFoundError: the deck was deleted.

    """
    cards = _cards()
    with _write_session() as session:
        deck = repo.get_deck(session, deck_id)
        tags = _synced(session, deck, cards)
        plans.delete_combined_tag(session, deck, tags, name)
        session.commit()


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
    with _write_session() as session:
        deck = repo.get_deck(session, deck_id)
        plans.save_tags(session, deck, _synced(session, deck, cards))
        plans.rename_opponent_tag(session, deck, old, new)
        session.commit()
    return opponent_tag_name(new)
