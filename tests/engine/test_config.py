"""Tests for the configuration, the default config and the available sideboard."""

from collections import Counter
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.domain.enums import Pitch
from fab_sideboard_companion.domain.flags import FlagSet
from fab_sideboard_companion.domain.loadout import (
    DerivedLoadout,
    Loadout,
    derive_default,
)
from fab_sideboard_companion.engine.config import (
    Configuration,
    available_sideboard,
    default_config,
)

if TYPE_CHECKING:
    from fab_sideboard_companion.cards.database import CardDatabase

HERO = CardKey("Dorinthea Ironsong")
HEAD = CardKey("Teklo Base Head")
CHEST = CardKey("Alluvion Constellas")
ANOTHOS = CardKey("Anothos")  # 2H hammer
PLATING = CardKey("Adaptive Plating")  # modular
LIGHTNING = CardKey("Ball Lightning", Pitch.RED)
FLARE = CardKey("Aether Flare", Pitch.RED)
OCEAN = CardKey("A Drop in the Ocean", Pitch.BLUE)


def build(card_db: CardDatabase) -> tuple[DeckList, DerivedLoadout]:
    """Build a decklist with a spare head copy, a spare modular item and a sideboard."""
    decklist = DeckList(
        HERO,
        card_db,
        main={LIGHTNING: 3, FLARE: 2},
        default_loadout={HEAD: 2, CHEST: 1, ANOTHOS: 1, PLATING: 1},
        side_cards={OCEAN: 2, FLARE: 1},
        side_equipment={CHEST: 1},
    )
    choice = {HEAD: 1, CHEST: 1, ANOTHOS: 1}  # leaves the modular item out
    derived = derive_default(decklist.default_loadout, card_db, HERO, choice)
    assert isinstance(derived, DerivedLoadout)
    return decklist, derived


def test_default_config_from_decklist(card_db: CardDatabase) -> None:
    decklist, derived = build(card_db)
    assert HEAD in derived.spares  # a spare copy
    assert PLATING in derived.spares  # a spare modular item
    config = default_config(decklist, derived)
    assert config.match_deck == decklist.main
    assert config.match_deck_count == 5
    assert config.loadout == derived.loadout
    assert config.flags == derived.flags
    side = available_sideboard(config, decklist)
    assert side.cards == decklist.side_cards
    assert side.equipment == decklist.side_equipment + Counter(derived.spares)
    assert side.equipment[PLATING] == 1


def test_sideboard_follows_the_config(card_db: CardDatabase) -> None:
    decklist, derived = build(card_db)
    config = default_config(decklist, derived)
    changed = config.with_match_deck({LIGHTNING: 1, FLARE: 2, OCEAN: 2}).with_loadout(
        Loadout()
    )
    side = available_sideboard(changed, decklist)
    assert side.cards == Counter({LIGHTNING: 2, FLARE: 1})
    assert side.equipment == decklist.default_loadout + decklist.side_equipment


def test_configuration_is_a_value() -> None:
    one = Configuration({LIGHTNING: 2, FLARE: 0}, Loadout(), FlagSet())
    two = Configuration(Counter({LIGHTNING: 2}), Loadout())
    assert one == two
    assert hash(one) == hash(two)
    assert one.match_deck == Counter({LIGHTNING: 2})
    one.match_deck[FLARE] = 5
    assert one.match_deck == Counter({LIGHTNING: 2})
    with pytest.raises(ValueError, match="count -1"):
        Configuration({LIGHTNING: -1}, Loadout())
