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


CC_RULES = FormatRules(
    max_decklist=80,
    min_match_deck=60,
    exact_match_deck=None,
    max_copies=3,
    legendary_copies=1,
)


def rules_for(fmt: Format) -> FormatRules:
    """Return the rules for `fmt`.

    Raises:
        NotImplementedError: for formats whose rules are not defined yet (SAGE, #24).

    """
    if fmt is Format.CC:
        return CC_RULES
    msg = f"Rules for format {fmt.value} are not implemented yet (see issue #24)"
    raise NotImplementedError(msg)
