"""Tests for the core locks a sync review suggests."""

import datetime as dt
from dataclasses import replace
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.changes.core_suggestions import (
    CoreSuggestion,
    CoreWhy,
    suggest,
)
from fab_sideboard_companion.changes.preserve import PreserveResult
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.domain.enums import Format
from fab_sideboard_companion.domain.matchup import Matchup, PlanKey
from fab_sideboard_companion.domain.rules import HeroScope, Line, Rule
from fab_sideboard_companion.domain.tags import DeckTags
from fab_sideboard_companion.engine.deck_resolution import DeckInputs
from tests.factories import (
    FILLERS,
    OUTSIDER,
    SIDE_FILLERS,
    cc_legal_heroes,
    clean_card_db,
    clean_decklist,
    cut,
    put,
)

if TYPE_CHECKING:
    from collections.abc import Iterable

    from fab_sideboard_companion.cards.database import CardDatabase

TODAY = dt.date(2026, 12, 3)
BRAVO = CardKey("Bravo, Star of the Show")
OUT, IN = FILLERS[0], SIDE_FILLERS[0]


@pytest.fixture
def db(card_db: CardDatabase) -> CardDatabase:
    return cc_legal_heroes(clean_card_db(card_db), BRAVO.name)


def rule(number: int, *lines: Line) -> Rule:
    return Rule(
        id=f"00000000-0000-4000-8000-{number:012d}",
        scope=HeroScope(hero=BRAVO),
        condition=None,
        lines=lines,
        priority=number,
    )


def inputs(
    db: CardDatabase,
    *rules: Rule,
    extra_main: Iterable[CardKey] = (),
    core: Iterable[CardKey] = (),
) -> DeckInputs:
    clean = clean_decklist(db)
    decklist = DeckList(
        clean.hero,
        db,
        main={**clean.main, **dict.fromkeys(extra_main, 1)},
        side_cards=clean.side_cards,
        default_loadout=clean.default_loadout,
        side_equipment=clean.side_equipment,
    )
    tags = DeckTags()
    for key in core:
        tags = tags.lock(key)
    return DeckInputs(
        deck_id=1,
        name="Test",
        format=Format.CC,
        decklist=decklist,
        loadout_choice=None,
        tags=tags,
        rules=rules,
        matchups=(Matchup(hero=BRAVO),),
        pair_acks=frozenset(),
    )


def test_new_main_card_is_suggested(db: CardDatabase) -> None:
    old = inputs(db)
    new = inputs(db, extra_main=[OUTSIDER])

    assert suggest(old, new, (), db, today=TODAY) == (
        CoreSuggestion(OUTSIDER, core=True, why=CoreWhy.NEW),
    )


def test_card_that_became_untouched_is_suggested(db: CardDatabase) -> None:
    old = inputs(db, rule(1, cut(OUT)))
    new = inputs(db)

    assert suggest(old, new, (), db, today=TODAY) == (
        CoreSuggestion(OUT, core=True, why=CoreWhy.UNTOUCHED),
    )


def test_untouched_card_that_stays_so_is_not_suggested(db: CardDatabase) -> None:
    assert suggest(inputs(db), inputs(db), (), db, today=TODAY) == ()


def test_core_card_is_not_suggested_again(db: CardDatabase) -> None:
    new = inputs(db, extra_main=[OUTSIDER], core=[OUTSIDER])

    assert suggest(inputs(db), new, (), db, today=TODAY) == ()


def test_core_card_now_boarded_is_suggested_for_unlock(db: CardDatabase) -> None:
    old = inputs(db, core=[IN])
    new = inputs(db, rule(1, put(IN)), core=[IN])

    assert suggest(old, new, (), db, today=TODAY) == (
        CoreSuggestion(IN, core=False, why=CoreWhy.BOARDED, heroes=(BRAVO,)),
    )


def test_no_matchups_no_suggestions(db: CardDatabase) -> None:
    new = replace(inputs(db, extra_main=[OUTSIDER]), matchups=())

    assert suggest(inputs(db), new, (), db, today=TODAY) == ()


def test_ignore_cut_blocks_the_suggestion(db: CardDatabase) -> None:
    """An Ignore freezes the cut of OUT that the sync alone would have dropped."""
    old = inputs(db, rule(1, cut(OUT)))
    new = inputs(db)
    frozen = PreserveResult(
        plan=PlanKey(BRAVO),
        disabled=frozenset(),
        rules=(rule(2, cut(OUT)),),
        error=None,
    )

    assert suggest(old, new, (frozen,), db, today=TODAY) == ()
