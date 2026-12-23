"""What the matchup routes send and take: the matchup views as pydantic models.

Same rules as ``schemas.py`` (no default on a field sent, dict keys as lists,
views never used as schemas). A plan travels as ``PlanOut``/``PlanIn``: the
opponent's full name, the kind and, for a custom plan, its name.
"""

import datetime as dt
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, field_validator
from pydantic.functional_validators import BeforeValidator

from fab_sideboard_companion.api.schemas import CardCountOut, CardOut
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import (
    FlagLevel,
    MatchupStatus,
    PlanKind,
    TurnOrder,
)
from fab_sideboard_companion.domain.matchup import PlanKey

FINGERPRINT = r"^[0-9a-f]{64}$"
RULE_ID = r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
"""The shapes the library checks (a fingerprint, a rule id): a bad one is a 422 here."""


class _Out(BaseModel):
    """Built from a view with ``model_validate``."""

    model_config = ConfigDict(from_attributes=True)


def _hero_name(value: object) -> object:
    return value.name if isinstance(value, CardKey) else value


def _counted(value: object) -> object:
    """Turn the views' ``(count, key)`` pairs into ``CardCountOut`` rows."""
    if not isinstance(value, (list, tuple)):
        return value
    return [
        {"card": pair[1], "count": pair[0]} if isinstance(pair, tuple) else pair
        for pair in value
    ]


type Counted = Annotated[list[CardCountOut], BeforeValidator(_counted)]


class PlanOut(_Out):
    """A plan (``PlanKey``): the opponent's full name, the kind, a custom name."""

    hero: Annotated[str, BeforeValidator(_hero_name)]
    kind: PlanKind
    name: str


class PlanIn(BaseModel):
    """A plan sent by the caller: validated like ``PlanKey``."""

    hero: str
    kind: PlanKind = PlanKind.PLAIN
    name: str = ""

    def key(self) -> PlanKey:
        """Return the plan key.

        Raises:
            ValueError: a custom plan without a valid name, or a name on another
                kind.

        """
        return PlanKey(CardKey(self.hero), self.kind, self.name)


class HeroOut(_Out):
    """A hero without a matchup: ``hero`` is the full name, ``label`` what is shown."""

    hero: str
    label: str
    traits: list[str]


class UnreleasedOut(_Out):
    """A hero not released yet (``UnreleasedHero``)."""

    hero: str
    label: str
    release_date: dt.date | None
    traits: list[str]


class CoveredHeroOut(_Out):
    """A hero a class or tag matchup covers (``CoveredHero``)."""

    hero: str
    label: str
    by: str
    traits: list[str]


class ArchiveSuggestionOut(_Out):
    """A hero whose live matchups are illegal now (``ArchiveSuggestionRow``)."""

    hero: str
    label: str
    reason: str
    plans: int


class ArchivedRowOut(_Out):
    """One archived plan (``ArchivedRow``)."""

    plan: PlanOut
    label: str
    reason: str
    traits: list[str]


class RowFlagOut(_Out):
    """One open flag of a list row (``RowFlag``)."""

    level: FlagLevel
    code: str
    short: str
    message: str


class MatchupRowOut(_Out):
    """One row of the matchup list (``MatchupRowView``)."""

    plan: PlanOut
    label: str
    status: MatchupStatus
    reasons: list[str]
    turn_order: str
    deck_size: int
    changes: str
    note: str
    preferred: str
    marker: str
    covers: str
    without_hero: bool
    flags: list[RowFlagOut]
    traits: list[str]


class MatchupsOut(_Out):
    """The Matchups tab (``MatchupsTabView``)."""

    rows: list[MatchupRowOut]
    not_started: list[HeroOut]
    unreleased: list[UnreleasedOut]
    message: str | None
    suggested: list[HeroOut]
    archived: list[ArchivedRowOut]
    archive_notices: list[str]
    restore_notices: list[str]
    covered: list[CoveredHeroOut]
    archive_suggestions: list[ArchiveSuggestionOut]
    deck_target: int
    living_legend_missing: int | None


class RulePairOut(_Out):
    """The two rules of a stacking flag (``RulePair``)."""

    first: str
    second: str


class FlagViewOut(_Out):
    """One flag of the matchup page (``FlagView``); ``pair`` for stacking flags."""

    level: FlagLevel
    kind: str
    message: str
    fingerprint: str
    code: str
    short: str
    pair: RulePairOut | None


class FlagsOut(_Out):
    """Open flags, infos and the acknowledged warnings (``FlagsView``)."""

    open: list[FlagViewOut]
    infos: list[FlagViewOut]
    acknowledged: list[FlagViewOut]


class ResultOut(_Out):
    """A resolved matchup (``ResultView``)."""

    outs: Counted
    ins: Counted
    match_deck_count: int
    turn_order: str


class CoveredLineOut(_Out):
    """A hero a target page lists (``CoveredLine``)."""

    label: str
    own: bool


class TargetPageOut(_Out):
    """What the page of a class, talent or tag matchup shows (``TargetPage``)."""

    marker: str
    heroes: list[CoveredLineOut]


class EditorLineOut(_Out):
    """One deck card of the editor (``EditorLine``)."""

    key: CardOut
    main: int
    side: int
    now: int
    start: int
    min_now: int
    changed: bool
    shared: str


class EquipSlotOut(_Out):
    """One worn item and what can replace it (``EquipSlot``)."""

    group: str
    icon: str
    worn: CardOut
    options: list[CardOut]


class EditorOut(_Out):
    """What the editor lists (``PlanEditorView``)."""

    sideboard: list[EditorLineOut]
    main: list[EditorLineOut]
    equipment: list[EquipSlotOut]


class MatchupOut(_Out):
    """The matchup page (``MatchupPageView``); ``message`` replaces the rest."""

    title: str
    plan: PlanOut
    label: str
    full_name: str | None
    status: MatchupStatus | None
    archived_reason: str | None
    reasons: list[str]
    turn_order: TurnOrder | None
    deck_turn_default: TurnOrder
    tag_turn_order: TurnOrder | None
    note: str
    fat_deck: bool
    fat_deck_option: bool
    fabrary_name: str | None
    result: ResultOut | None
    flags: FlagsOut | None
    message: str | None
    plans: list[PlanOut]
    preference: str
    target: TargetPageOut | None
    editor: EditorOut | None
    without_hero: bool
    heroes_to_pick: list[HeroOut]
    deck_target: int

    @field_validator("plans", mode="before")
    @classmethod
    def _as_list(cls, value: object) -> object:
        return list(value) if isinstance(value, tuple) else value


# --- What the edit routes take ----------------------------------------------


class CodeIn(BaseModel):
    """A warning by its flag code, whatever its card or counts."""

    code: str


class CopiesIn(BaseModel):
    """Play ``count`` copies of ``card`` in ``plan``."""

    plan: PlanIn
    card: str
    pitch: int
    count: int


class EquipmentIn(BaseModel):
    """Wear ``replacement`` in place of ``worn`` in ``plan`` (both pitchless)."""

    plan: PlanIn
    worn: str
    replacement: str


class NoteIn(BaseModel):
    """Save ``text`` as the plan's note, exactly as typed."""

    plan: PlanIn
    text: str


class PlanTurnOrderIn(BaseModel):
    """Save the plan's turn order; ``None`` leaves it to the tag or the deck default."""

    plan: PlanIn
    order: TurnOrder | None


class FlagIn(BaseModel):
    """A warning of ``plan`` by its fingerprint."""

    plan: PlanIn
    fingerprint: str = Field(pattern=FINGERPRINT)


class PairIn(BaseModel):
    """The two rules of a stacking flag; ``plan`` is the page to answer with."""

    plan: PlanIn

    first: str = Field(pattern=RULE_ID)
    second: str = Field(pattern=RULE_ID)


class HeroesIn(BaseModel):
    """Full names of heroes."""

    heroes: list[str]


class PickIn(BaseModel):
    """The hero a matchup without a hero moves to."""

    plan: PlanIn
    hero: str


# --- The all-matchups grid ---------------------------------------------------


class GridColumnOut(_Out):
    """One plan of the grid (``GridColumn``)."""

    plan: PlanOut
    label: str
    deck_size: int


class GridRowOut(_Out):
    """One deck card of the grid (``GridRow``); ``now`` and ``shared`` run by column."""

    card: CardOut
    main: int
    side: int
    start: int
    floor: int
    most: int
    now: list[int]
    shared: list[int]


class GridSlotOut(_Out):
    """One place of the loadout (``GridSlot``); the lists run by column."""

    group: str
    default: CardOut | None
    worn: list[CardOut | None]
    options: list[list[CardOut]]


class SharedSwapOut(_Out):
    """A shared swap (``SharedSwapView``): where it is on, by plan."""

    id: str
    card: CardOut
    change: int
    heroes: list[str]
    plans: list[PlanOut]


class GridGroupOut(_Out):
    """A class, talent or tag of the column heroes (``GridGroup``)."""

    name: str
    kind: str
    plans: list[PlanOut]


class GridOut(_Out):
    """The grid (``GridView``); ``message`` replaces the rest."""

    columns: list[GridColumnOut]
    rows: list[GridRowOut]
    equipment: list[GridSlotOut]
    swaps: list[SharedSwapOut]
    groups: list[GridGroupOut]
    message: str | None
    deck_target: int

    @field_validator("columns", "rows", "equipment", "swaps", "groups", mode="before")
    @classmethod
    def _as_list(cls, value: object) -> object:
        return list(value) if isinstance(value, tuple) else value


class ShareIn(BaseModel):
    """Share ``change`` copies of ``card`` (from the default) with ``plans``.

    ``again`` instead names a shared swap: it is shared again with ``change``
    in the plans it is on in, and ``plans`` is ignored.
    """

    card: str
    pitch: int
    change: int
    plans: list[PlanIn]
    again: str | None = Field(default=None, pattern=RULE_ID)


# --- Plans and targets -------------------------------------------------------


class VariantRuleOut(_Out):
    """A hero rule a new plan can switch on (id and title)."""

    id: str
    title: str


class VariantOptionsOut(_Out):
    """What a new plan against a hero can be (``VariantOptions``)."""

    label: str
    kinds: list[PlanKind]
    rules: list[VariantRuleOut]

    @field_validator("kinds", mode="before")
    @classmethod
    def _kinds(cls, value: object) -> object:
        return list(value) if isinstance(value, tuple) else value

    @field_validator("rules", mode="before")
    @classmethod
    def _rules(cls, value: object) -> object:
        if not isinstance(value, (list, tuple)):
            return value
        return [{"id": pair[0], "title": pair[1]} for pair in value]


class VariantIn(BaseModel):
    """Create ``plan`` with the hero rules ``use_rules`` switched on."""

    plan: PlanIn
    use_rules: list[str]


class VariantNameIn(BaseModel):
    """Rename the custom plan ``plan`` to ``name``."""

    plan: PlanIn
    name: str


class DeleteDialogOut(_Out):
    """The delete confirmation (``DeleteDialog``), ready to show."""

    title: str
    text: str
    confirm: str


class TargetOptionOut(_Out):
    """A class, talent or tag that can get its first matchup (``TargetOption``)."""

    name: str
    label: str
    heroes: list[str]
    covers: str

    @field_validator("heroes", mode="before")
    @classmethod
    def _heroes(cls, value: object) -> object:
        return list(value) if isinstance(value, tuple) else value


class TargetIn(BaseModel):
    """The key name of a target (``@class:guardian``, ``@tag:Wall``)."""

    name: str
