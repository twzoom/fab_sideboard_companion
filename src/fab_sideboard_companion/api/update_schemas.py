"""What the update and review routes send and take (the views as pydantic models).

Same rules as ``schemas.py`` (no default on a field sent, views never used as
schemas). A plan travels as ``PlanOut``/``PlanIn``.
"""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict

from fab_sideboard_companion.api.matchup_schemas import PlanIn, PlanOut
from fab_sideboard_companion.api.schemas import CardOut, CheckIn
from fab_sideboard_companion.domain.enums import Choice, FixKind, PdfSplitMode


class _Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class ChangeGroupOut(_Out):
    """One kind of decklist change with its lines."""

    title: str
    lines: list[str]


class SplitChoiceOut(_Out):
    """One split the review offers."""

    mode: PdfSplitMode
    title: str
    caption: str
    chosen: bool


class UpdateViewOut(_Out):
    """The update review (``UpdateView``)."""

    sources: str
    hero: str
    format: str
    no_changes: bool
    changes: list[str]
    kept_name: str | None
    link_warning: str | None
    splits: list[SplitChoiceOut]
    differences: list[str]
    groups: list[ChangeGroupOut]
    notes: list[str]
    log: list[str]
    split_kept_note: str | None


class UpdateOut(BaseModel):
    """A staged update: its draft id and what the review shows."""

    draft: str
    view: UpdateViewOut


class UpdateIn(CheckIn):
    """The box's entries; ``replace`` is the earlier draft this one takes the place of."""

    replace: str | None = None


class SplitIn(BaseModel):
    """Stage the draft again with this PDF split mode."""

    draft: str
    split_mode: PdfSplitMode


class ConfirmIn(BaseModel):
    """Confirm this draft."""

    draft: str


class UpdatedOut(BaseModel):
    """What confirming an update, or finishing its review, did."""

    deck_id: int
    deck_name: str
    pending: bool
    version_added: bool
    matchups_created: int
    matchups_waiting: bool
    warnings: list[str]


class FixOptionOut(_Out):
    """One offered fix."""

    kind: FixKind
    card: CardOut | None
    text: str


class BreakOut(_Out):
    """A rule the update newly breaks."""

    rule_id: str
    card: CardOut
    text: str
    fixes: list[FixOptionOut]
    chosen: FixOptionOut | None
    heroes: list[str]


class RowOut(_Out):
    """One matchup under a cause."""

    plan: PlanOut
    label: str
    change: str
    offered: list[Choice]
    chosen: Choice
    error: str | None
    follow_only: bool


class CauseOut(_Out):
    """One cause with the matchups it affects."""

    ref: str
    title: str
    default: Choice
    rows: list[RowOut]
    can_preserve_all: bool


class CoreRowOut(_Out):
    """A suggested core lock; ``core`` is the state the card ends in."""

    card: CardOut
    core: bool
    why: str


class ReviewState(StrEnum):
    """What a pending sync waits for."""

    REVIEW = "review"
    NEEDS_PICK = "needs_pick"
    """A default loadout pick the app can't ask for."""


class ReviewOut(_Out):
    """The pending review (``ReviewView``); ``problem`` replaces the rest."""

    state: ReviewState
    name: str
    changes: list[str]
    breaks: list[BreakOut]
    causes: list[CauseOut]
    matchups: int
    preserving: int
    blockers: list[str]
    problem: str | None
    can_apply: bool
    core: list[CoreRowOut]


class CoreIn(BaseModel):
    """Choose whether a suggested card ends core."""

    card: CardOut
    core: bool


class ChoiceIn(BaseModel):
    """Choose Apply or Ignore of a cause for one matchup."""

    ref: str
    plan: PlanIn
    choice: Choice


class ChoiceAllIn(BaseModel):
    """Choose Apply or Ignore of a cause for every matchup that offers it."""

    ref: str
    choice: Choice


class FixIn(BaseModel):
    """Choose the fix of a break; no ``kind`` clears it."""

    rule_id: str
    card: CardOut
    kind: FixKind | None = None
    replacement: CardOut | None = None
