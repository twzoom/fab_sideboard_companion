"""Tests for matchup validation (resolution step 5)."""

import dataclasses
import datetime as dt
from collections import Counter
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.cards.database import CardDatabase
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Format, Pitch
from fab_sideboard_companion.domain.flags import Flag, FlagLevel, FlagSet
from fab_sideboard_companion.engine.config import Configuration
from fab_sideboard_companion.engine.validate import (
    MATCH_DECK_NOT_EXACT,
    MATCH_DECK_OVER,
    MATCH_DECK_SUBJECT,
    MATCH_DECK_TOO_SMALL,
    MATCHUP_HERO_NOT_LEGAL,
    OVER_DECKLIST,
    PITCH_SHIFT,
    ValidationInputs,
    hero_legality_flag,
    match_deck_size_flags,
    pitch_curve,
    pitch_shift_flag,
    validate_matchup,
)
from fab_sideboard_companion.formats.rules import rules_for
from tests.factories import (
    BANNED_HEAD,
    CLEAN_LOADOUT,
    FILLERS,
    FUTURE,
    FUTURE_DATE,
    FUTURE_HEAD,
    LOADOUT_HEAD,
    OUTSIDER,
    OUTSIDER_HEAD,
    SIDE_FILLERS,
    UNDATED,
    clean_card_db,
    clean_decklist,
    sage_card_db,
    sage_decklist,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from fab_sideboard_companion.domain.decklist import DeckList
    from fab_sideboard_companion.domain.loadout import Loadout

TODAY = dt.date(2026, 11, 20)
LIGHTNING = CardKey("Ball Lightning", Pitch.RED)  # banned in CC (sample data)
FABRIC = CardKey("Fabric of Spring", Pitch.YELLOW)  # not CC legal (sample data)
RED_A, RED_B = FILLERS[0], FILLERS[1]
YELLOW = FILLERS[8]
LOADOUT = CLEAN_LOADOUT
ERROR, WARNING = FlagLevel.ERROR, FlagLevel.WARNING
OVER = (OVER_DECKLIST, ERROR)
SHIFT = (PITCH_SHIFT, WARNING)

type Codes = list[tuple[str, FlagLevel]]
type Build = Callable[[Counter[CardKey]], Configuration]


@pytest.fixture(scope="module")
def deck_db(card_db: CardDatabase) -> CardDatabase:
    """Return the sample data with the filler cards."""
    return clean_card_db(card_db)


@pytest.fixture(scope="module")
def decklist(deck_db: CardDatabase) -> DeckList:
    """Return the clean decklist."""
    return clean_decklist(deck_db)


def config(deck: Counter[CardKey], loadout: Loadout = LOADOUT) -> Configuration:
    """Return a configuration with ``deck`` and ``loadout`` (default: full)."""
    return Configuration(deck, loadout)


def swap(deck: Counter[CardKey], cut: CardKey, add: CardKey) -> Counter[CardKey]:
    """Return ``deck`` with one ``cut`` replaced by one ``add``."""
    return deck - Counter({cut: 1}) + Counter({add: 1})


def run(
    deck_db: CardDatabase, decklist: DeckList, result: Configuration
) -> Configuration:
    """Validate ``result`` against the clean deck's default configuration."""
    default = config(decklist.main)
    return validate_matchup(
        result, default, ValidationInputs(decklist, deck_db, Format.CC, TODAY)
    )


def codes(result: Configuration) -> Codes:
    """Return the (code, level) of the flags, sorted."""
    return sorted((f.code, f.level) for f in result.flags)


CASES: dict[str, tuple[Build, Codes]] = {
    "clean": (config, []),
    "too_small": (
        lambda d: config(d - Counter({RED_A: 1})),
        [(MATCH_DECK_TOO_SMALL, ERROR), SHIFT],
    ),
    "over_60": (
        lambda d: config(d + Counter({OUTSIDER: 1})),
        [(MATCH_DECK_OVER, WARNING), OVER, SHIFT],
    ),
    "copy_limit": (
        lambda d: config(swap(d, RED_B, RED_A)),
        [("deck.too_many_copies", ERROR), OVER],
    ),
    "over_decklist_card": (lambda d: config(swap(d, RED_A, OUTSIDER)), [OVER]),
    "over_decklist_item": (
        lambda d: config(d, dataclasses.replace(LOADOUT, head=OUTSIDER_HEAD)),
        [OVER],
    ),
    "illegal_loadout": (
        lambda d: config(d, dataclasses.replace(LOADOUT, modular=(LOADOUT_HEAD,))),
        [("loadout.modular_overflow", ERROR), ("loadout.wrong_zone", ERROR), OVER],
    ),
    "empty_slot_from_sideboard": (
        lambda d: config(d, dataclasses.replace(LOADOUT, head=None)),
        [("loadout.empty_slot", WARNING)],
    ),
    "banned_card": (
        lambda d: config(swap(d, RED_A, LIGHTNING)),
        [("deck.card_banned", ERROR), OVER],
    ),
    "not_legal_card": (
        lambda d: config(swap(d, YELLOW, FABRIC)),
        [("deck.card_not_legal", ERROR), OVER],
    ),
    "unreleased_dated": (
        lambda d: config(swap(d, RED_A, FUTURE)),
        [("deck.cards_unreleased", WARNING)],
    ),
    "unreleased_undated": (
        lambda d: config(swap(d, RED_A, UNDATED)),
        [("deck.cards_unreleased", WARNING)],
    ),
    "banned_item": (
        lambda d: config(d, dataclasses.replace(LOADOUT, head=BANNED_HEAD)),
        [("deck.card_banned", ERROR)],
    ),
    "unreleased_item": (
        lambda d: config(d, dataclasses.replace(LOADOUT, head=FUTURE_HEAD)),
        [("deck.cards_unreleased", WARNING)],
    ),
    "pitch_shift": (lambda d: config(swap(d, RED_A, SIDE_FILLERS[1])), [SHIFT]),
}


@pytest.mark.parametrize("case", CASES)
def test_matchup_validation(
    deck_db: CardDatabase, decklist: DeckList, case: str
) -> None:
    build, expected = CASES[case]
    start = build(decklist.main)
    result = run(deck_db, decklist, start)
    assert codes(result) == sorted(expected)
    assert result.match_deck == start.match_deck
    assert result.loadout == start.loadout


def test_matchup_restricted_copies(deck_db: CardDatabase, decklist: DeckList) -> None:
    ll = {Format.LL: True}
    cards = CardDatabase(
        {
            card.key: card.model_copy(
                update={"legality": ll, "restricted": ll if card.key == RED_A else {}}
            )
            for card in deck_db
        }
    )
    start = config(decklist.main)
    inputs = ValidationInputs(decklist, cards, Format.LL, TODAY)
    result = validate_matchup(start, start, inputs)
    assert codes(result) == [("deck.too_many_restricted", ERROR)]
    (flag,) = result.flags
    assert flag.subject == RED_A.name


def test_unreleased_names(deck_db: CardDatabase, decklist: DeckList) -> None:
    dated = run(deck_db, decklist, config(swap(decklist.main, RED_A, FUTURE)))
    (flag,) = dated.flags
    assert flag.subject == MATCH_DECK_SUBJECT
    assert FUTURE_DATE.isoformat() in flag.message
    undated = run(deck_db, decklist, config(swap(decklist.main, RED_A, UNDATED)))
    (flag,) = undated.flags
    assert "release date unknown" in flag.message
    assert str(UNDATED) in flag.message


def test_start_loadout_warnings_replaced(
    deck_db: CardDatabase, decklist: DeckList
) -> None:
    loadout = dataclasses.replace(LOADOUT, head=None)
    stale = Flag.create(
        WARNING, "loadout.empty_slot", "stale", "head", condition={"slot": "head"}
    )
    kept = Flag.create(WARNING, "loadout.choice_dropped", "kept", "x", condition=1)
    start = Configuration(decklist.main, loadout, FlagSet([stale, kept]))
    result = run(deck_db, decklist, start)
    assert stale not in result.flags
    assert kept in result.flags
    assert [f.code for f in result.flags].count("loadout.empty_slot") == 1


@pytest.mark.parametrize(
    ("fmt", "count", "expected"),
    [
        (Format.CC, 59, [(MATCH_DECK_TOO_SMALL, ERROR)]),
        (Format.CC, 60, []),
        (Format.CC, 61, [(MATCH_DECK_OVER, WARNING)]),
        (Format.SAGE, 39, [(MATCH_DECK_NOT_EXACT, ERROR)]),
        (Format.SAGE, 40, []),
        (Format.SAGE, 41, [(MATCH_DECK_NOT_EXACT, ERROR)]),
    ],
)
def test_match_deck_size_per_format(
    fmt: Format, count: int, expected: Sequence[tuple[str, FlagLevel]]
) -> None:
    flags = match_deck_size_flags(count, rules_for(fmt))
    assert [(f.code, f.level) for f in flags] == list(expected)
    assert all(f.subject == MATCH_DECK_SUBJECT for f in flags)


def test_living_legend_opponent_heroes(card_db: CardDatabase) -> None:
    young = card_db.get(CardKey("Kano"))
    flag = hero_legality_flag(young, Format.LL)
    assert flag is not None
    assert (flag.code, flag.level) == (MATCHUP_HERO_NOT_LEGAL, ERROR)
    assert flag.message == "Opponent hero Kano is not legal in LL"
    legend = card_db.get(CardKey("Kayo, Armed and Dangerous"))
    assert legend.living_legend
    assert hero_legality_flag(legend, Format.CC) is not None
    assert hero_legality_flag(legend, Format.LL) is None


def test_sage_default_configuration_is_clean(card_db: CardDatabase) -> None:
    db = sage_card_db(card_db)
    deck = sage_decklist(db)
    default = config(deck.main)
    checks = ValidationInputs(deck, db, Format.SAGE, TODAY)
    assert codes(validate_matchup(default, default, checks)) == []


def _curve(
    red: int = 0, yellow: int = 0, blue: int = 0, white: int = 0
) -> dict[Pitch, int]:
    curve = {
        Pitch.RED: red,
        Pitch.YELLOW: yellow,
        Pitch.BLUE: blue,
        Pitch.WHITE: white,
    }
    return {p: n for p, n in curve.items() if n}


def test_pitch_shift_warning() -> None:
    before = _curve(red=20, yellow=20, blue=20)
    assert pitch_shift_flag(before, dict(before)) is None
    # A same-pitch swap leaves the curve alone.
    assert pitch_curve({RED_A: 2, RED_B: 1}) == pitch_curve({RED_A: 1, RED_B: 2})
    # Red for blue.
    shifted = pitch_shift_flag(before, _curve(red=21, yellow=20, blue=19))
    assert shifted is not None
    assert shifted.level is FlagLevel.WARNING
    assert shifted.code == PITCH_SHIFT
    # A white (pitchless) card for a red one.
    white = _curve(red=20, yellow=20, blue=19, white=1)
    assert pitch_shift_flag(white, _curve(red=21, yellow=20, blue=19)) is not None
    # The same shares at another size.
    assert pitch_shift_flag(before, _curve(red=40, yellow=40, blue=40)) is None
    # The fingerprint follows the after curve, not the message.
    other = pitch_shift_flag(before, _curve(red=22, yellow=20, blue=18))
    assert other is not None
    assert other.fingerprint != shifted.fingerprint
    again = pitch_shift_flag(before, _curve(red=21, yellow=20, blue=19))
    assert again is not None
    assert again.fingerprint == shifted.fingerprint
    # An empty curve has nothing to compare.
    assert pitch_shift_flag(before, {}) is None
    assert pitch_shift_flag({}, before) is None
    # Purple is its own group.
    with_purple = _curve(red=20, yellow=20, blue=19)
    with_purple[Pitch.PURPLE] = 1
    purple = pitch_shift_flag(before, with_purple)
    assert purple is not None
    assert pitch_shift_flag(with_purple, dict(with_purple)) is None
    assert pitch_curve({CardKey("Soul", Pitch.PURPLE): 2}) == {Pitch.PURPLE: 2}
    # Shares under half a percent apart still show in the message.
    close = pitch_shift_flag(_curve(red=1000, blue=999), _curve(red=999, blue=1000))
    assert close is not None
    assert "red 1000" in close.message
    assert "red 999" in close.message
