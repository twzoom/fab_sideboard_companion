"""Snapshots of resolved matchups for a realistic deck and rule set."""

import datetime as dt
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import EquipZone, Format, MatchupStatus
from fab_sideboard_companion.domain.matchup import Matchup
from fab_sideboard_companion.domain.rules import (
    AddCut,
    ConcreteSwap,
    TagSwap,
    ZoneChange,
)
from fab_sideboard_companion.domain.tags import DeckTags, TagRanking
from fab_sideboard_companion.engine.config import Configuration
from fab_sideboard_companion.engine.matchup import (
    matchup_status,
    resolve_matchup,
)
from fab_sideboard_companion.engine.resolve import ResolveInputs
from tests.engine.helpers import AGGRO, AURORA, SLOW, rule
from tests.factories import (
    CLEAN_LOADOUT,
    FILLERS,
    SIDE_FILLERS,
    cc_legal_heroes,
    clean_card_db,
    clean_decklist,
)

if TYPE_CHECKING:
    from syrupy.assertion import SnapshotAssertion

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.rules import Rule
    from fab_sideboard_companion.engine.stacking import StackingFlag

TODAY = dt.date(2026, 11, 20)
KANO = CardKey("Kano")
OLDHIM = CardKey("Oldhim")
HEROES = (AURORA, KANO, OLDHIM)


def _id(n: int) -> str:
    return f"00000000-0000-4000-8000-{n:012d}"


def _rules() -> list[Rule]:
    return [
        # Aggro heroes (Aurora, Kano): two general rules stack on one card.
        rule(
            ConcreteSwap.of({FILLERS[0]: 1}, {SIDE_FILLERS[1]: 1}),
            name="Anti aggro",
            rule_id=_id(1),
        ),
        rule(AddCut(key=FILLERS[0], delta=-1), priority=1, rule_id=_id(2)),
        rule(
            TagSwap(cut_tag="slow", add_tag="fast", count=1),
            priority=2,
            rule_id=_id(3),
        ),
        # Slow heroes (Oldhim): a same-pitch swap, nothing to flag.
        rule(
            ConcreteSwap.of({FILLERS[3]: 1}, {SIDE_FILLERS[0]: 1}),
            condition=SLOW,
            name="Vs slow",
            rule_id=_id(4),
        ),
        # Aurora: a hero rule protects a card a general rule would cut, and
        # empties the head slot.
        rule(AddCut(key=FILLERS[10], delta=-1), hero=AURORA, rule_id=_id(5)),
        rule(
            ZoneChange(zone=EquipZone.HEAD, item=None),
            hero=AURORA,
            priority=1,
            rule_id=_id(6),
        ),
        rule(
            ConcreteSwap.of({FILLERS[10]: 1}, {SIDE_FILLERS[0]: 1}),
            condition=AGGRO,
            priority=3,
            name="Cut yellow",
            rule_id=_id(7),
        ),
    ]


def _describe(
    config: Configuration,
    stacking: tuple[StackingFlag, ...],
    status: MatchupStatus,
) -> dict[str, object]:
    return {
        "match_deck": sorted((str(k), n) for k, n in config.match_deck.items()),
        "loadout": {
            **{
                z.value: None if (k := config.loadout.zone(z)) is None else str(k)
                for z in EquipZone
            },
            "hands": [str(k) for k in config.loadout.hands],
            "modular": [str(k) for k in config.loadout.modular],
        },
        "flags": [(f.level.value, f.code, f.subject, f.message) for f in config.flags],
        "stacking": sorted((s.pair.first, s.pair.second) for s in stacking),
        "status": status.value,
    }


@pytest.fixture(scope="module")
def resolved_matchups(
    card_db: CardDatabase,
) -> dict[str, tuple[dict[str, object], MatchupStatus]]:
    """Resolve each hero's matchup; return its description and its status."""
    db = cc_legal_heroes(clean_card_db(card_db), *(hero.name for hero in HEROES))
    decklist = clean_decklist(db)
    tags = (
        DeckTags(
            rankings=frozenset(
                {
                    TagRanking("slow", (FILLERS[2],)),
                    TagRanking("fast", (SIDE_FILLERS[0],)),
                }
            )
        )
        .add_opponent_tag(AURORA, "aggro")
        .add_opponent_tag(KANO, "aggro")
        .add_opponent_tag(OLDHIM, "slow")
    )
    start = Configuration(decklist.main, CLEAN_LOADOUT)
    out: dict[str, tuple[dict[str, object], MatchupStatus]] = {}
    for hero in HEROES:
        matchup = Matchup(hero=hero, short_note="Plan")
        inputs = ResolveInputs(decklist, db, tags, tuple(_rules()), matchup)
        resolved = resolve_matchup(start, inputs, fmt=Format.CC, today=TODAY)
        status = matchup_status(resolved, matchup, ())
        out[hero.name] = (_describe(resolved.config, resolved.stacking, status), status)
    return out


@pytest.mark.parametrize("hero", [h.name for h in HEROES])
def test_matchup_snapshot(
    resolved_matchups: dict[str, tuple[dict[str, object], MatchupStatus]],
    hero: str,
    snapshot: SnapshotAssertion,
) -> None:
    assert resolved_matchups[hero][0] == snapshot


def test_snapshot_statuses(
    resolved_matchups: dict[str, tuple[dict[str, object], MatchupStatus]],
) -> None:
    statuses = {h: s for h, (_, s) in resolved_matchups.items()}
    assert statuses[OLDHIM.name] is MatchupStatus.READY
    assert statuses[AURORA.name] is MatchupStatus.NEEDS_ATTENTION
    assert statuses[KANO.name] is MatchupStatus.NEEDS_ATTENTION
