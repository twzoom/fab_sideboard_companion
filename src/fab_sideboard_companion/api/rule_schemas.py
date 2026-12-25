"""What the shared rule routes send and take.

Same rules as ``schemas.py`` (no default on a field sent, dict keys as lists,
views never used as schemas). A plan travels as ``PlanOut``/``PlanIn``.
"""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from fab_sideboard_companion.api.matchup_schemas import (
    Counted,
    PlanIn,
    PlanOut,
)
from fab_sideboard_companion.domain.enums import FlagLevel
from fab_sideboard_companion.domain.rules import Side

MAX_COUNT = 99
"""More than any rule line holds; the library says what the real limit is."""


class _Out(BaseModel):
    """Built from a view with ``model_validate``."""

    model_config = ConfigDict(from_attributes=True)


class SpanOut(_Out):
    """A piece of a suggestion's text; ``strong`` ones are shown bold."""

    text: str
    strong: bool


class OfferOut(_Out):
    """One way to accept a suggestion: ``key`` names its pattern, for the preview.

    A dismissal stores ``dismiss_key``; either stored key hides the offer.
    """

    key: str
    dismiss_key: str
    text: list[SpanOut]
    needs_name: bool


class SuggestionOut(_Out):
    """An entry of the suggestions (``SuggestionEntry``).

    ``text`` is shown with two offers; a lone one shows its own.
    """

    text: list[SpanOut]
    heroes: str
    hero_names: list[str]
    offers: list[OfferOut]


class ReachOut(_Out):
    """A matchup a rule applies to; ``on`` is false where it is switched off."""

    plan: PlanOut
    label: str
    on: bool


class LineOut(_Out):
    """One line of a rule; only an ``editable`` one can change its count."""

    index: int
    text: str
    side: Side
    count: int
    editable: bool


class SharedRuleOut(_Out):
    """A general rule (``SharedRuleView``)."""

    rule_id: str
    title: str
    condition: str
    lines: list[LineOut]
    heroes: list[str]
    opponent_tags: list[str]
    classes_talents: list[str]
    reach: list[ReachOut]
    is_swap: bool


class OptionOut(BaseModel):
    """A choice: the stored ``name`` and the ``label`` shown."""

    name: str
    label: str


class GroupOut(BaseModel):
    """An opponent group (tag) with its heroes."""

    name: str
    heroes: list[str]


class SharedRulesOut(BaseModel):
    """The shared rules page: rules, suggestions, groups and the choice lists."""

    rules: list[SharedRuleOut]
    suggestions: list[SuggestionOut]
    hero_options: list[OptionOut]
    groups: list[GroupOut]
    group_hero_options: list[str]
    class_options: list[str]


class WhoIn(BaseModel):
    """Whom a rule applies to."""

    heroes: list[Annotated[str, Field(max_length=200)]] = Field(max_length=500)
    opponent_tags: list[Annotated[str, Field(max_length=100)]] = Field(max_length=200)
    classes_talents: list[Annotated[str, Field(max_length=100)]] = Field(max_length=50)


class CountIn(BaseModel):
    """A new count for the line at ``index``."""

    index: int = Field(ge=0, le=200)
    count: int = Field(ge=1, le=MAX_COUNT)


class EditRuleIn(WhoIn):
    """An edit of a rule: whom it applies to and the lines' new counts."""

    counts: list[CountIn] = Field(max_length=200)


class ReachIn(WhoIn):
    """A condition not saved yet, to see whom it reaches."""


class ReachedOut(BaseModel):
    """The heroes a condition matches."""

    heroes: list[str]


class MoveRuleIn(BaseModel):
    """Move a rule one place: -1 up, 1 down."""

    step: int = Field(ge=-1, le=1)


class RulePlanIn(BaseModel):
    """Switch a rule on or off in one matchup."""

    plan: PlanIn
    on: bool


type GroupName = Annotated[str, Field(min_length=1, max_length=100)]
"""The name of a group the deck has. In a body, never the address: it may hold a "/"."""


class GroupIn(BaseModel):
    """A new group: its name and at least one hero."""

    name: str = Field(max_length=100)
    heroes: list[Annotated[str, Field(max_length=200)]] = Field(max_length=500)


class GroupHeroesIn(BaseModel):
    """The heroes group ``name`` has from now on (none: the group is gone)."""

    name: GroupName
    heroes: list[Annotated[str, Field(max_length=200)]] = Field(max_length=500)


class GroupNameIn(BaseModel):
    """The new name of group ``name``."""

    name: GroupName
    new_name: str = Field(max_length=100)


class PreviewIn(BaseModel):
    """Preview a suggestion; ``tag_name`` names the group of a missing-tag one."""

    key: str = Field(max_length=2000)
    tag_name: str | None = Field(default=None, max_length=100)


class NewFlagOut(BaseModel):
    """A flag the matchup gains."""

    level: FlagLevel
    message: str


class SideOut(BaseModel):
    """One side of a previewed matchup."""

    outs: Counted
    ins: Counted
    match_deck_count: int
    new_flags: list[NewFlagOut]


class EntryOut(BaseModel):
    """A matchup of the preview."""

    plan: PlanOut
    label: str
    in_pattern: bool
    default_keep: bool
    now: SideOut
    after: SideOut


class PreviewOut(BaseModel):
    """What accepting a suggestion would change; ``draft`` goes back to apply it."""

    draft: str
    title: str
    caption: str
    blocked: str
    entries: list[EntryOut]


class ApplyIn(BaseModel):
    """Apply a previewed suggestion; ``keep`` are the matchups to leave as they are."""

    draft: str = Field(max_length=100)
    keep: list[PlanIn] = Field(max_length=2000)
