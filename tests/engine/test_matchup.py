"""Tests for resolved matchups: acknowledgments and status."""

import datetime as dt
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import (
    FlagLevel,
    Format,
    MatchupStatus,
    TurnOrder,
)
from fab_sideboard_companion.domain.flags import Flag, FlagSet
from fab_sideboard_companion.domain.loadout import Loadout
from fab_sideboard_companion.domain.matchup import Matchup
from fab_sideboard_companion.domain.rules import (
    AddCut,
    ConcreteSwap,
    RulePair,
)
from fab_sideboard_companion.domain.tags import DeckTags
from fab_sideboard_companion.engine.config import Configuration
from fab_sideboard_companion.engine.matchup import (
    IMPORT_ADJUSTED,
    IMPORT_SUBJECT,
    ResolvedMatchup,
    matchup_status,
    open_flags,
    resolve_matchup,
)
from fab_sideboard_companion.engine.resolve import ResolveInputs
from fab_sideboard_companion.engine.stacking import STACKING
from fab_sideboard_companion.engine.validate import (
    MATCH_DECK_OVER,
    MATCH_DECK_TOO_SMALL,
    PITCH_SHIFT,
)
from tests.engine.helpers import AURORA, rule
from tests.factories import (
    CLEAN_LOADOUT,
    FILLERS,
    SIDE_FILLERS,
    clean_card_db,
    clean_decklist,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.decklist import DeckList
    from fab_sideboard_companion.domain.rules import Rule

TODAY = dt.date(2026, 11, 20)
KANO = CardKey("Kano")
RED_A, RED_B = FILLERS[0], FILLERS[1]
BLUE_SIDE = SIDE_FILLERS[1]
NOTE = "Keep the blades"
RULE_ID = "00000000-0000-4000-8000-0000000000a1"


def resolve_for(
    card_db: CardDatabase,
    rules: Sequence[Rule],
    hero: CardKey = AURORA,
    deck: DeckList | None = None,
) -> tuple[ResolvedMatchup, Matchup]:
    """Resolve ``rules`` against the clean deck for ``hero``."""
    decklist = deck or clean_decklist(clean_card_db(card_db))
    tags = DeckTags().add_opponent_tag(AURORA, "aggro").add_opponent_tag(KANO, "aggro")
    matchup = Matchup(hero=hero, short_note=NOTE)
    start = Configuration(decklist.main, CLEAN_LOADOUT)
    inputs = ResolveInputs(
        decklist, clean_card_db(card_db), tags, tuple(rules), matchup
    )
    resolved = resolve_matchup(start, inputs, fmt=Format.CC, today=TODAY)
    return resolved, matchup


def test_ack_holds_until_condition_changes(card_db: CardDatabase) -> None:
    swap = rule(
        ConcreteSwap.of({RED_A: 1}, {BLUE_SIDE: 1}),
        rule_id=RULE_ID,
    )
    resolved, matchup = resolve_for(card_db, [swap])
    (shift,) = resolved.config.flags
    assert shift.code == PITCH_SHIFT
    assert matchup_status(resolved, matchup, ()) is MatchupStatus.NEEDS_ATTENTION
    acked = matchup.replace(acknowledged_fingerprints=frozenset({shift.fingerprint}))
    assert matchup_status(resolved, acked, ()) is MatchupStatus.READY
    # A second swap changes the curve: the warning is back.
    again = rule(
        ConcreteSwap.of({RED_A: 1, RED_B: 1}, {BLUE_SIDE: 2}),
        rule_id=swap.id,
    )
    changed, _ = resolve_for(card_db, [again])
    (new_shift,) = changed.config.flags
    assert new_shift.fingerprint != shift.fingerprint
    assert [f.code for f in open_flags(changed, acked, ())] == [PITCH_SHIFT]
    assert matchup_status(changed, acked, ()) is MatchupStatus.NEEDS_ATTENTION


def test_stacking_pair_ack_global(card_db: CardDatabase) -> None:
    first = rule(AddCut(key=RED_A, delta=-1), priority=0)
    second = rule(AddCut(key=RED_A, delta=-1), priority=1)
    pair = RulePair.of(first.id, second.id)
    results = [resolve_for(card_db, [first, second], hero) for hero in (AURORA, KANO)]
    for resolved, matchup in results:
        assert [f.code for f in resolved.config.flags].count(STACKING) == 1
        assert STACKING in {f.code for f in open_flags(resolved, matchup, ())}
        assert STACKING not in {f.code for f in open_flags(resolved, matchup, [pair])}
        only_print = matchup.replace(
            acknowledged_fingerprints=frozenset({resolved.stacking[0].flag.fingerprint})
        )
        assert STACKING in {f.code for f in open_flags(resolved, only_print, ())}
    # Editing one rule's actions keeps the pair quiet.
    edited = rule(AddCut(key=RED_A, delta=-2), priority=0, rule_id=first.id)
    resolved, matchup = resolve_for(card_db, [edited, second])
    assert STACKING in {f.code for f in resolved.config.flags}
    assert STACKING not in {f.code for f in open_flags(resolved, matchup, [pair])}


def _flag(level: FlagLevel, code: str, key: object = 0) -> Flag:
    return Flag.create(level, code, "message", "subject", condition=key)


OVER_60 = _flag(FlagLevel.WARNING, MATCH_DECK_OVER)
UNDER_60 = _flag(FlagLevel.ERROR, MATCH_DECK_TOO_SMALL)
WARN = _flag(FlagLevel.WARNING, "x.warn")
ERR = _flag(FlagLevel.ERROR, "x.err")
INFO = _flag(FlagLevel.INFO, "x.info")
READY, ATTENTION = MatchupStatus.READY, MatchupStatus.NEEDS_ATTENTION


@pytest.mark.parametrize(
    ("flags", "settings", "expected"),
    [
        ([], {}, READY),
        ([], {"short_note": ""}, ATTENTION),
        ([ERR], {}, ATTENTION),
        ([ERR], {"acked": ERR}, ATTENTION),
        ([WARN], {}, ATTENTION),
        ([WARN], {"acked": WARN}, READY),
        ([INFO], {}, READY),
        ([OVER_60], {"fat_deck": True}, READY),
        ([OVER_60], {}, ATTENTION),
        ([UNDER_60], {"fat_deck": True}, ATTENTION),
        ([], {"turn_order": TurnOrder.FIRST}, READY),
        ([WARN], {"turn_order": TurnOrder.SECOND}, ATTENTION),
    ],
)
def test_status_table(
    flags: list[Flag], settings: dict[str, object], expected: MatchupStatus
) -> None:
    fields: dict[str, object] = {"short_note": NOTE}
    acked = settings.get("acked")
    if isinstance(acked, Flag):
        fields["acknowledged_fingerprints"] = frozenset({acked.fingerprint})
    fields |= {k: v for k, v in settings.items() if k != "acked"}
    matchup = Matchup.model_validate({"hero": AURORA} | fields)
    resolved = ResolvedMatchup(Configuration({}, Loadout(), FlagSet(flags)), ())
    assert matchup_status(resolved, matchup, ()) is expected


def _resolve_imported(
    card_db: CardDatabase, matchup: Matchup, rules: Sequence[Rule] = ()
) -> ResolvedMatchup:
    decklist = clean_decklist(clean_card_db(card_db))
    start = Configuration(decklist.main, CLEAN_LOADOUT)
    inputs = ResolveInputs(
        decklist, clean_card_db(card_db), DeckTags(), tuple(rules), matchup
    )
    return resolve_matchup(start, inputs, fmt=Format.CC, today=TODAY)


def test_import_warnings_flag(card_db: CardDatabase) -> None:
    """Each line the import changed is a WARNING, acknowledged one by one."""
    lines = ("-1x A: left out", "+3x B: adds 2 instead")
    matchup = Matchup(hero=AURORA, short_note=NOTE, import_warnings=lines)
    resolved = _resolve_imported(card_db, matchup)
    flags = [f for f in resolved.config.flags if f.code == IMPORT_ADJUSTED]
    assert [(f.level, f.subject) for f in flags] == [
        (FlagLevel.WARNING, IMPORT_SUBJECT)
    ] * 2
    assert {f.message for f in flags} == {
        f"Imported from Fabrary with changes: {line}" for line in lines
    }
    assert matchup_status(resolved, matchup, ()) is MatchupStatus.NEEDS_ATTENTION
    one = matchup.replace(acknowledged_fingerprints=frozenset({flags[0].fingerprint}))
    assert [f.code for f in open_flags(resolved, one, ())] == [IMPORT_ADJUSTED]
    both = matchup.replace(
        acknowledged_fingerprints=frozenset(f.fingerprint for f in flags)
    )
    assert matchup_status(resolved, both, ()) is MatchupStatus.READY


def test_dropped_add_leaves_the_size_error(card_db: CardDatabase) -> None:
    """A cut whose add was left out: the size Error comes with the warning."""
    matchup = Matchup(
        hero=AURORA, short_note=NOTE, import_warnings=("+1x X: left out",)
    )
    cut_only = rule(ConcreteSwap.of({RED_A: 1}, {}), rule_id=RULE_ID, hero=AURORA)
    resolved = _resolve_imported(card_db, matchup, [cut_only])
    codes = {(f.level, f.code) for f in resolved.config.flags}
    assert (FlagLevel.ERROR, MATCH_DECK_TOO_SMALL) in codes
    assert (FlagLevel.WARNING, IMPORT_ADJUSTED) in codes
