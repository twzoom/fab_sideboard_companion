"""Tests for the cards the matchups leave alone or board in."""

import datetime as dt

import pytest

from fab_sideboard_companion.cards.database import CardDatabase
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.domain.enums import Format, Pitch
from fab_sideboard_companion.domain.matchup import Matchup
from fab_sideboard_companion.domain.rules import HeroScope, Rule
from fab_sideboard_companion.domain.tags import DeckTags
from fab_sideboard_companion.engine.core_candidates import (
    boarded,
    touched,
    untouched,
)
from fab_sideboard_companion.engine.deck_resolution import (
    DeckInputs,
    MatchupResult,
    resolve_deck,
)
from tests.factories import (
    FILLERS,
    SIDE_FILLERS,
    cc_legal_heroes,
    clean_card_db,
    clean_decklist,
    cut,
    make_card,
    put,
)

TODAY = dt.date(2026, 12, 3)
BRAVO = CardKey("Bravo, Star of the Show")
DORI = CardKey("Dorinthea Ironsong")
GONE = CardKey("Gone Hero")
PITCHLESS = CardKey("Pitchless Filler", Pitch.WHITE)
IN, OUT = SIDE_FILLERS[0], FILLERS[0]


@pytest.fixture
def db(card_db: CardDatabase) -> CardDatabase:
    base = cc_legal_heroes(clean_card_db(card_db), BRAVO.name, DORI.name)
    cards = {c.key: c for c in base} | {
        PITCHLESS: make_card(PITCHLESS.name, Pitch.WHITE, types=frozenset({"action"}))
    }
    return CardDatabase(cards, version=base.version)


def hero_rule(hero: CardKey, *lines: object) -> Rule:
    return Rule(
        id="00000000-0000-4000-8000-000000000001",
        scope=HeroScope(hero=hero),
        condition=None,
        lines=tuple(lines),  # type: ignore[arg-type]
        priority=1,
    )


def results(
    db: CardDatabase, matchups: tuple[Matchup, ...], rules: tuple[Rule, ...] = ()
) -> list[MatchupResult]:
    clean = clean_decklist(db)
    decklist = DeckList(
        clean.hero,
        db,
        main={**clean.main, PITCHLESS: 1},
        side_cards=clean.side_cards,
        default_loadout=clean.default_loadout,
        side_equipment=clean.side_equipment,
    )
    inputs = DeckInputs(
        deck_id=1,
        name="Test",
        format=Format.CC,
        decklist=decklist,
        loadout_choice=None,
        tags=DeckTags(),
        rules=rules,
        matchups=matchups,
        pair_acks=frozenset(),
    )
    return resolve_deck(inputs, db, today=TODAY)


def test_no_matchups_nothing_untouched(db: CardDatabase) -> None:
    assert untouched(results(db, ()), db) == frozenset()


def test_cut_and_added_cards_are_touched(db: CardDatabase) -> None:
    rule = hero_rule(BRAVO, cut(OUT), put(IN))
    found = results(db, (Matchup(hero=BRAVO),), (rule,))

    assert touched(found, db) == {OUT, IN}
    assert OUT not in untouched(found, db)
    assert IN not in untouched(found, db)  # a sideboard card is never untouched
    assert untouched(found, db) == set(FILLERS[1:]) | {PITCHLESS}
    assert boarded(found, db) == {IN}


def test_pitchless_card_is_untouched(db: CardDatabase) -> None:
    found = results(db, (Matchup(hero=BRAVO),))

    assert PITCHLESS in untouched(found, db)


def test_excluded_cards(db: CardDatabase) -> None:
    found = results(db, (Matchup(hero=BRAVO),))
    free = untouched(found, db)

    assert found[0].start.match_deck.keys() == free
    assert clean_decklist(db).hero not in free
    assert not free & set(found[0].start.loadout.items)


def test_archived_and_gone_heroes_count_for_nothing(db: CardDatabase) -> None:
    rules = (hero_rule(BRAVO, cut(OUT)), hero_rule(GONE, cut(FILLERS[1])))
    rules = (
        rules[0],
        rules[1].model_copy(update={"id": "00000000-0000-4000-8000-000000000002"}),
    )
    found = results(
        db,
        (Matchup(hero=BRAVO, archived=True), Matchup(hero=GONE), Matchup(hero=DORI)),
        rules,
    )

    assert OUT in untouched(found, db)
    assert FILLERS[1] in untouched(found, db)
