"""Shared cards, decks and builders of the change-cause and Ignore tests."""

import datetime as dt
from collections import Counter
from dataclasses import replace
from typing import TYPE_CHECKING

from fab_sideboard_companion.cards.database import CardDatabase
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList, DeckZone
from fab_sideboard_companion.domain.enums import Format
from fab_sideboard_companion.domain.matchup import Matchup
from fab_sideboard_companion.domain.rules import GENERAL, Condition, Line, Rule
from fab_sideboard_companion.domain.tags import DeckTags
from fab_sideboard_companion.engine.deck_resolution import DeckInputs
from tests.factories import FILLERS, SIDE_FILLERS, clean_decklist, cut, put

if TYPE_CHECKING:
    from collections.abc import Mapping


TODAY = dt.date(2026, 11, 20)


AURORA = CardKey("Aurora, Shooting Star")


DORINTHEA = CardKey("Dorinthea Ironsong")


F0, F1 = FILLERS[:2]


S0, S1 = SIDE_FILLERS


MAIN = DeckZone.MAIN


SIDE = DeckZone.SIDE_CARDS


GEAR = DeckZone.DEFAULT_LOADOUT


SIDE_GEAR = DeckZone.SIDE_EQUIPMENT


type Deltas = Mapping[tuple[DeckZone, CardKey], int]


def changed_cards(cards: CardDatabase, key: CardKey, **update: object) -> CardDatabase:
    """Return ``cards`` with fields of one card replaced."""
    found = {card.key: card for card in cards}
    found[key] = found[key].model_copy(update=update)
    return CardDatabase(found, version=cards.version)


def changed(deck: DeckList, cards: CardDatabase, deltas: Deltas) -> DeckList:
    """Return ``deck`` with the counts of ``deltas`` added."""
    zones = {zone: Counter(getattr(deck, zone.value)) for zone in DeckZone}
    for (zone, key), delta in deltas.items():
        zones[zone][key] += delta
        assert zones[zone][key] >= 0
    return DeckList(
        deck.hero,
        cards,
        main=+zones[MAIN],
        default_loadout=+zones[GEAR],
        side_cards=+zones[SIDE],
        side_equipment=+zones[SIDE_GEAR],
        demi_heroes=+zones[DeckZone.DEMI_HEROES],
    )


def rule(n: int, tag: str, *lines: Line) -> Rule:
    """Return a general rule for opponents tagged ``tag``."""
    return Rule(
        id=f"00000000-0000-4000-8000-{n:012d}",
        scope=GENERAL,
        condition=Condition(opponent_tags=frozenset({tag})),
        lines=lines,
        priority=n,
    )


def swap(out: tuple[CardKey, ...], into: tuple[CardKey, ...]) -> tuple[Line, ...]:
    """Return the lines that remove ``out`` and add ``into`` (deck cards)."""
    return tuple(cut(k, n) for k, n in sorted(Counter(out).items())) + tuple(
        put(k, n) for k, n in sorted(Counter(into).items())
    )


def states(
    cards: CardDatabase,
    deltas: Deltas,
    *rules: Rule,
    before: Deltas | None = None,
) -> tuple[DeckInputs, DeckInputs]:
    """Return old and new inputs: Aurora is tagged aggro, Dorinthea slow."""
    deck = changed(clean_decklist(cards), cards, before or {})
    tags = DeckTags().add_opponent_tag(AURORA, "aggro")
    old = DeckInputs(
        deck_id=1,
        name="In memory",
        format=Format.CC,
        decklist=deck,
        loadout_choice=None,
        tags=tags.add_opponent_tag(DORINTHEA, "slow"),
        rules=rules,
        matchups=(Matchup(hero=AURORA), Matchup(hero=DORINTHEA)),
        pair_acks=frozenset(),
    )
    return old, replace(old, decklist=changed(deck, cards, deltas))
