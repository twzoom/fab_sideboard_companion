"""What the new sideboard card routes send and take."""

from pydantic import BaseModel

from fab_sideboard_companion.api.matchup_schemas import PlanIn, PlanOut
from fab_sideboard_companion.api.schemas import CardOut


class NewCardMatchupOut(BaseModel):
    """A matchup suggested for a new card: why, and the matchup page's info text."""

    plan: PlanOut
    label: str
    reasons: list[str]
    flag: str


class NewCardOut(BaseModel):
    """A new sideboard card with the matchups suggested for it."""

    key: CardOut
    matchups: list[NewCardMatchupOut]


class NewCardsOut(BaseModel):
    """The new sideboard cards that have a matchup to suggest."""

    cards: list[NewCardOut]


class DismissIn(BaseModel):
    """Dismiss this card."""

    card: CardOut


class DismissMatchupIn(DismissIn):
    """Dismiss this card for one matchup."""

    plan: PlanIn
