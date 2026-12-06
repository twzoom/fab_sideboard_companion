"""Core enums shared across the domain, engine, store and UI."""

from enum import IntEnum, StrEnum


class Format(StrEnum):
    """A constructed format a deck is built for (one per deck)."""

    CC = "CC"
    SAGE = "SAGE"
    LL = "LL"


class Pitch(IntEnum):
    """Pitch value of a card; the member name is its color.

    WHITE (0) marks cards without pitch (most equipment and weapons, some deck
    cards), so card keys never carry ``None``. It is falsy: never test pitch
    with ``if pitch:``, compare against ``Pitch.WHITE`` instead.
    """

    WHITE = 0
    RED = 1
    YELLOW = 2
    BLUE = 3
    PURPLE = 4  # a single card in the game pitches for 4


DOT_COLORS: dict[Pitch, str] = {
    Pitch.RED: "#d01007",
    Pitch.YELLOW: "#fff000",
    Pitch.BLUE: "#1887b9",
    Pitch.PURPLE: "#be95be",
}
"""The pitch dot colors (owner's choice); a pitch's dot count is its value."""


class EquipZone(StrEnum):
    """Equipment zone an equipment card occupies (hands are `HandUse`)."""

    HEAD = "head"
    CHEST = "chest"
    ARMS = "arms"
    LEGS = "legs"


class HandUse(StrEnum):
    """How a weapon, off-hand or quiver uses the hand slots.

    QUIVER is Ranger-only equipment that takes a hand slot next to a bow
    (loadout rules for it live in the format/loadout validation).
    """

    ONE_HANDED = "one_handed"
    TWO_HANDED = "two_handed"
    OFF_HAND = "off_hand"
    QUIVER = "quiver"


class FlagLevel(StrEnum):
    """Severity of a flag: error blocks Ready, warning until acked, info never."""

    ERROR = "error"
    WARNING = "warning"
    INFO = "info"


class TurnOrder(StrEnum):
    """Whether to go first or second in a matchup, or either."""

    FIRST = "first"
    SECOND = "second"
    NO_PREFERENCE = "no_preference"


class PlanKind(StrEnum):
    """Which plan against a hero a matchup is, in list order."""

    PLAIN = "plain"
    FIRST = "first"
    """For when you are going first (a built-in variant)."""
    SECOND = "second"
    """For when you are going second (a built-in variant)."""
    CUSTOM = "custom"
    """A variant with a typed name (a deck type, a player, ...)."""


class MatchupStatus(StrEnum):
    """The computed status of a matchup."""

    READY = "ready"
    NEEDS_ATTENTION = "needs_attention"
    ARCHIVED = "archived"
    """Set from ``Matchup.archived`` (hero left the format); never printed."""


class PdfSplitMode(StrEnum):
    """How a deck's PDF re-sync treats the main/sideboard split (per deck)."""

    INFER = "infer"
    """Infer the split again from the decklist registration pdf's matchups and propose the moves."""
    KEEP = "keep"
    """Keep the last approved split, as a card list txt sync does (matchups unused)."""


class PitchDisplay(StrEnum):
    """How the UI shows a card's pitch (an app-wide setting, default TEXT)."""

    TEXT = "text"
    """The color in words after the name: "Sink Below (red)"."""
    DOTS = "dots"
    """Colored dots after the name: 1 red, 2 yellow, 3 blue, 4 purple."""


class Choice(StrEnum):
    """What a sync review does with a cause.

    ``FOLLOW`` is shown as "Apply" and ``PRESERVE`` as "Ignore" (owner
    decision); identifiers and stored values keep the older words.
    """

    FOLLOW = "follow"
    PRESERVE = "preserve"


class FixKind(StrEnum):
    """What a fix does to a broken rule."""

    REPLACE = "replace"
    CLAMP = "clamp"
    FILL = "fill"
    DROP = "drop"


class NoticeKind(StrEnum):
    """What a deck's matchup notice says."""

    SUGGESTED = "suggested"
    """A new hero the deck could get a matchup against."""
    ARCHIVED = "archived"
    """The matchup was archived by a card data update."""
    RESTORED = "restored"
    """The matchup was restored by a card data update."""
