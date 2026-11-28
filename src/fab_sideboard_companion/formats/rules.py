"""Deckbuilding limits per format."""

from dataclasses import dataclass

from fab_sideboard_companion.domain.enums import Format


@dataclass(frozen=True, slots=True)
class FormatRules:
    """Size and copy limits of one format.

    `exact_match_deck` is set only for formats that require a fixed match-deck
    size (SAGE); for those `min_match_deck` equals it. `legendary_copies` applies
    to the decklist and to every match deck.
    """

    max_decklist: int
    min_match_deck: int
    exact_match_deck: int | None
    max_copies: int
    legendary_copies: int

    @property
    def allows_fat_deck(self) -> bool:
        """Whether matchups may be fat decks: only without an exact match-deck size."""
        return self.exact_match_deck is None


CC_RULES = FormatRules(
    max_decklist=80,
    min_match_deck=60,
    exact_match_deck=None,
    max_copies=3,
    legendary_copies=1,
)

SAGE_RULES = FormatRules(
    max_decklist=55,
    min_match_deck=40,
    exact_match_deck=40,
    max_copies=2,
    legendary_copies=1,
)

LL_RULES = FormatRules(
    max_decklist=80,
    min_match_deck=60,
    exact_match_deck=None,
    max_copies=3,
    legendary_copies=1,
)

_RULES = {Format.CC: CC_RULES, Format.SAGE: SAGE_RULES, Format.LL: LL_RULES}


def rules_for(fmt: Format) -> FormatRules:
    """Return the rules for `fmt`."""
    return _RULES[fmt]
