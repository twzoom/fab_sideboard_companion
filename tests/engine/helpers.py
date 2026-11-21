"""Shared helpers for the engine resolution tests: sample cards and a resolver."""

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.domain.enums import Pitch
from fab_sideboard_companion.domain.loadout import Loadout
from fab_sideboard_companion.domain.matchup import Matchup
from fab_sideboard_companion.domain.rules import (
    GENERAL,
    Condition,
    HeroScope,
    Rule,
)
from fab_sideboard_companion.domain.tags import DeckTags
from fab_sideboard_companion.engine.config import Configuration
from fab_sideboard_companion.engine.resolve import (
    ResolveInputs,
    TracedResolution,
    resolve_traced,
)

if TYPE_CHECKING:
    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.rules import Action

HERO = CardKey("Dorinthea Ironsong")
AURORA = CardKey("Aurora, Shooting Star")
LIGHTNING = CardKey("Ball Lightning", Pitch.RED)
FLARE = CardKey("Aether Flare", Pitch.RED)
OCEAN = CardKey("A Drop in the Ocean", Pitch.BLUE)
HEAD = CardKey("Teklo Base Head")
CHEST = CardKey("Alluvion Constellas")
ARMS = CardKey("Aether Bindings of the Third Age")
PLATING = CardKey("Adaptive Plating")
LANTERN = CardKey("Arcane Lantern")
SINK = CardKey("Sink Below", Pitch.RED)
AGGRO = Condition(opponent_tags=frozenset({"aggro"}))
SLOW = Condition(opponent_tags=frozenset({"slow"}))

_ids = iter(range(1, 10_000))


def rule(
    *actions: Action,
    hero: CardKey | None = None,
    priority: int = 0,
    name: str | None = None,
    condition: Condition = AGGRO,
    rule_id: str | None = None,
) -> Rule:
    """Build a rule: general with ``condition``, or scoped to ``hero``."""
    n = next(_ids)
    return Rule(
        id=rule_id or f"00000000-0000-4000-8000-{n:012d}",
        name=name,
        scope=GENERAL if hero is None else HeroScope(hero=hero),
        condition=condition if hero is None else None,
        actions=actions,
        priority=priority,
    )


@dataclass(frozen=True)
class Setup:
    """Optional parts of the sample resolution (see ``run_traced``)."""

    tags: DeckTags = field(default_factory=DeckTags)
    loadout: Loadout = field(default_factory=Loadout)
    matchup: Matchup = field(default_factory=lambda: Matchup(hero=AURORA))
    side_cards: dict[CardKey, int] = field(default_factory=lambda: {OCEAN: 2})


def run_traced(
    card_db: CardDatabase, rules: list[Rule], setup: Setup | None = None
) -> TracedResolution:
    """Resolve ``rules`` against the sample deck with the applied-rule records."""
    setup = setup or Setup()
    decklist = DeckList(
        HERO,
        card_db,
        main={LIGHTNING: 3, FLARE: 2},
        side_cards=setup.side_cards,
        default_loadout={HEAD: 1, CHEST: 1, ARMS: 1, PLATING: 1, LANTERN: 1},
    )
    tags = setup.tags.add_opponent_tag(AURORA, "aggro")
    start = Configuration(decklist.main, setup.loadout)
    inputs = ResolveInputs(decklist, card_db, tags, tuple(rules), setup.matchup)
    return resolve_traced(start, inputs)


def run(
    card_db: CardDatabase,
    rules: list[Rule],
    *,
    tags: DeckTags | None = None,
    loadout: Loadout | None = None,
    disabled: frozenset[str] = frozenset(),
) -> tuple[Configuration, Configuration]:
    """Resolve ``rules`` against the sample deck; return the two phases."""
    setup = Setup(
        tags or DeckTags(),
        loadout or Loadout(),
        Matchup(hero=AURORA, disabled_rule_ids=disabled),
    )
    traced = run_traced(card_db, rules, setup)
    return traced.after_general, traced.config


def codes(config: Configuration) -> list[str]:
    """Return the flag codes of ``config``."""
    return sorted(flag.code for flag in config.flags)
