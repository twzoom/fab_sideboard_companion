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
from fab_sideboard_companion.domain.pitch_warning import (
    DEFAULT_PITCH_WARNING,
    ColorWarning,
    PitchWarningSettings,
)
from fab_sideboard_companion.engine.config import Configuration
from fab_sideboard_companion.engine.validate import (
    LEGALITY_CODES,
    MATCH_DECK_NOT_EXACT,
    MATCH_DECK_OVER,
    MATCH_DECK_SUBJECT,
    MATCH_DECK_TOO_SMALL,
    MATCHUP_HERO_NOT_LEGAL,
    OVER_DECKLIST,
    PITCH_SHIFT,
    PITCH_SUBJECT,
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
        [(MATCH_DECK_TOO_SMALL, ERROR)],
    ),
    "over_60": (
        lambda d: config(d + Counter({OUTSIDER: 1})),
        [(MATCH_DECK_OVER, WARNING), OVER],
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


def test_legality_codes_cover_ban_flags(
    deck_db: CardDatabase, decklist: DeckList
) -> None:
    """A banned card's error code is one that real-data checks may ignore."""
    start = CASES["banned_card"][0](decklist.main)
    errors = [f for f in run(deck_db, decklist, start).flags if f.level is ERROR]
    assert {f.code for f in errors} & LEGALITY_CODES == {"deck.card_banned"}
    assert MATCHUP_HERO_NOT_LEGAL in LEGALITY_CODES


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


BASE = _curve(red=20, yellow=20, blue=20)
OFF = ColorWarning(enabled=False, threshold=1)
ON = ColorWarning(enabled=True, threshold=1)
RED_AND_BLUE = PitchWarningSettings(red=ON)


def _shift(
    after: dict[Pitch, int],
    settings: PitchWarningSettings = DEFAULT_PITCH_WARNING,
    before: dict[Pitch, int] = BASE,
) -> Flag:
    found = pitch_shift_flag(before, after, settings)
    assert found is not None
    return found


def test_pitch_curve() -> None:
    assert pitch_curve({RED_A: 2, RED_B: 1}) == {Pitch.RED: 3}
    assert pitch_curve({CardKey("Soul", Pitch.PURPLE): 2}) == {Pitch.PURPLE: 2}


def test_pitch_warning_default_blue_only() -> None:
    settings = PitchWarningSettings()
    assert pitch_shift_flag(BASE, dict(BASE), settings) is None
    red_for_yellow = _curve(red=21, yellow=19, blue=20)
    assert pitch_shift_flag(BASE, red_for_yellow, settings) is None
    fewer = _shift(_curve(red=20, yellow=20, blue=19))
    assert (fewer.code, fewer.level) == (PITCH_SHIFT, WARNING)
    assert fewer.subject == PITCH_SUBJECT
    assert fewer.message == "Pitch counts changed: blue 20 before, 19 now"
    # A color with no cards left counts as 0.
    assert "blue 20 before, 0 now" in _shift(_curve(red=20, yellow=20)).message


def test_pitch_warning_threshold() -> None:
    settings = PitchWarningSettings(blue=ColorWarning(enabled=True, threshold=3))
    assert pitch_shift_flag(BASE, _curve(blue=22), settings) is None
    assert pitch_shift_flag(BASE, _curve(blue=18), settings) is None
    assert pitch_shift_flag(BASE, _curve(blue=23), settings) is not None
    assert pitch_shift_flag(BASE, _curve(blue=17), settings) is not None


def test_pitch_warning_global_off() -> None:
    settings = PitchWarningSettings(enabled=False, red=ON, yellow=ON)
    assert pitch_shift_flag(BASE, _curve(red=1), settings) is None


def test_pitch_warning_white_and_purple_never_warn() -> None:
    settings = PitchWarningSettings(red=ON, yellow=ON)
    after = {**BASE, Pitch.WHITE: 5, Pitch.PURPLE: 1}
    assert pitch_shift_flag(BASE, after, settings) is None
    assert pitch_shift_flag(after, BASE, settings) is None


def test_pitch_warning_combined() -> None:
    flag = _shift(_curve(red=23, yellow=20, blue=17), RED_AND_BLUE)
    assert flag.message == (
        "Pitch counts changed: red 20 before, 23 now; blue 20 before, 17 now"
    )
    expected = Flag.create(
        WARNING,
        PITCH_SHIFT,
        "",
        PITCH_SUBJECT,
        condition={"before": {1: 20, 3: 20}, "after": {1: 23, 3: 17}},
    )
    assert flag.fingerprint == expected.fingerprint


def test_pitch_warning_condition_only_triggering_colors() -> None:
    flag = _shift(_curve(red=20, yellow=20, blue=18))
    expected = Flag.create(
        WARNING,
        PITCH_SHIFT,
        "",
        PITCH_SUBJECT,
        condition={"before": {3: 20}, "after": {3: 18}},
    )
    assert flag.fingerprint == expected.fingerprint
    # Disabled colors change.
    others = _shift(_curve(red=25, yellow=13, blue=18))
    assert others.fingerprint == flag.fingerprint
    # An enabled color changes below its threshold.
    quiet_red = PitchWarningSettings(red=ColorWarning(enabled=True, threshold=3))
    below = _shift(_curve(red=22, yellow=20, blue=18), quiet_red)
    assert below.fingerprint == flag.fingerprint
    # Another threshold, the same triggering colors.
    higher = PitchWarningSettings(blue=ColorWarning(enabled=True, threshold=2))
    again = _shift(_curve(red=20, yellow=20, blue=18), higher)
    assert again.fingerprint == flag.fingerprint


@pytest.mark.parametrize(
    ("pitch", "name", "threshold"),
    [(Pitch.RED, "red", 2), (Pitch.YELLOW, "yellow", 3), (Pitch.BLUE, "blue", 4)],
)
def test_pitch_warning_per_color(pitch: Pitch, name: str, threshold: int) -> None:
    only = ColorWarning(enabled=True, threshold=threshold)
    settings = PitchWarningSettings(
        red=only if pitch is Pitch.RED else OFF,
        yellow=only if pitch is Pitch.YELLOW else OFF,
        blue=only if pitch is Pitch.BLUE else OFF,
    )
    flag = _shift({**BASE, pitch: 20 + threshold}, settings)
    assert flag.message == (
        f"Pitch counts changed: {name} 20 before, {20 + threshold} now"
    )
    below = {**BASE, pitch: 20 + threshold - 1}
    assert pitch_shift_flag(BASE, below, settings) is None
    for other in (Pitch.RED, Pitch.YELLOW, Pitch.BLUE):
        if other is not pitch:
            assert pitch_shift_flag(BASE, {**BASE, other: 30}, settings) is None


def test_pitch_warning_blue_disabled_is_quiet() -> None:
    settings = PitchWarningSettings(blue=OFF)
    assert pitch_shift_flag(BASE, _curve(red=1, yellow=2, blue=3), settings) is None


def test_pitch_warning_combined_fingerprint() -> None:
    after = _curve(red=23, yellow=20, blue=17)
    flag = _shift(after, RED_AND_BLUE)
    other_after = _shift({**after, Pitch.BLUE: 16}, RED_AND_BLUE)
    assert other_after.fingerprint != flag.fingerprint
    other_before = _shift(after, RED_AND_BLUE, before={**BASE, Pitch.RED: 19})
    assert other_before.fingerprint != flag.fingerprint
    one_color = _shift(after, PitchWarningSettings(red=ON, blue=OFF))
    assert one_color.fingerprint != flag.fingerprint
