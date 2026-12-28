"""What the API sends: the service views as pydantic models.

Built with ``Model.model_validate(view)`` (``from_attributes``). No field has
a default, so a generated client sees every field as present. Copies of cards
are sent as a list of ``CardCountOut``: JSON keys are strings only. Field types are imported at runtime; the views themselves are
dataclasses annotated under ``TYPE_CHECKING``, so never put one in a schema.
"""

from pathlib import Path
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict, Field

from fab_sideboard_companion.domain.enums import (
    FlagLevel,
    Format,
    PdfSplitMode,
    Pitch,
    TurnOrder,
)
from fab_sideboard_companion.domain.tag_formula import TagFormula
from fab_sideboard_companion.services.startup import ProblemCode
from fab_sideboard_companion.services.views.models import LoadoutPick, MatchupState

if TYPE_CHECKING:
    from fab_sideboard_companion.services.import_box import BoxState
    from fab_sideboard_companion.services.views.models import EditView
    from fab_sideboard_companion.services.views.tag_views import TagsView


class _Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class CardOut(_Out):
    """A card's identity: name and pitch (0 for a pitchless card)."""

    name: str
    pitch: Pitch


class CardCountOut(_Out):
    """Copies of one card."""

    card: CardOut
    count: int


class DeckSummaryOut(_Out):
    """One deck of the deck list (``DeckSummary``)."""

    deck_id: int
    name: str
    hero: str
    format: Format
    review_pending: bool
    pitch_counts: list[int]


class MetricOut(_Out):
    """One deck count with its breakdown (``Metric``)."""

    label: str
    value: int
    caption: str


class FlagOut(_Out):
    """One finding on the deck (``Flag``)."""

    level: FlagLevel
    code: str
    message: str
    fingerprint: str


class ZoneLineOut(_Out):
    """One card of a zone (``ZoneLine``)."""

    count: int
    key: CardOut
    icon: str


class ZoneOut(_Out):
    """One zone of the decklist (``ZoneList``)."""

    label: str
    total: int
    lines: list[ZoneLineOut]


class DeckOut(_Out):
    """The deck page (``DeckView``); ``problem`` when its version can't be read."""

    deck_id: int
    name: str
    hero: str
    format: Format
    link: str | None
    fabrary_name: str | None
    turn_order: str
    split_mode: PdfSplitMode
    metrics: list[MetricOut]
    flags: list[FlagOut]
    zones: list[ZoneOut]
    loadout_pick: LoadoutPick | None
    problem: str | None
    review_pending: bool


class ProblemOut(_Out):
    """Why the decks can't be used (``StartupProblem``)."""

    code: ProblemCode
    title: str
    message: str
    hint: str
    missing: bool


class StatusOut(_Out):
    """The app's database, card data and startup problem (``AppStatus``)."""

    database: str
    path: Path | None
    note: str | None
    problem: ProblemOut | None


class IconsOut(_Out):
    """The equipment and weapon icons (``domain/icons.py``): one filled path each."""

    view_box: str
    paths: dict[str, str]
    fallback: str
    credit: str


class BoxEntryIn(BaseModel):
    """One thing dropped, picked or pasted: a file (``name``, ``data``) or text.

    ``data`` is the file's bytes in base64; ``text`` the pasted text. Neither is
    ever shown in a repr or an error: a registration pdf holds personal data.
    """

    name: str | None = None
    size: int
    data: str | None = Field(default=None, repr=False)
    text: str | None = Field(default=None, repr=False)


class CheckIn(BaseModel):
    """The entries a drop box holds so far, oldest first."""

    entries: list[BoxEntryIn]


class BoxItemOut(BaseModel):
    """One thing the box holds, from the entry at index ``entry``."""

    kind: str
    name: str | None
    size: int
    entry: int


class BoxOut(BaseModel):
    """What the box holds, and why anything was refused."""

    items: list[BoxItemOut]
    problems: list[str]


class ImportIn(CheckIn):
    """An import of the box's entries as a new deck; ``format`` answers a ``format_needed``."""

    format: Format | None = None


class ImportedOut(_Out):
    """What importing a new deck did (``NewDeckImport``)."""

    deck_id: int
    matchups: MatchupState
    matchups_created: int
    unclear_names: int
    unsided_cards: int
    unsided_copies: int | None
    warnings: list[str]


def entry_payload(entries: list[BoxEntryIn]) -> list[dict[str, object]]:
    """Return the entries as the ``import_box`` payload (no unset field)."""
    return [entry.model_dump(exclude_none=True) for entry in entries]


def box_out(state: BoxState) -> BoxOut:
    """Return the box state as sent."""
    return BoxOut(
        items=[
            BoxItemOut(kind=item.kind.value, name=item.name, size=item.size, entry=at)
            for item, at in zip(state.items, state.kept, strict=True)
        ],
        problems=list(state.problems),
    )


class ItemChipOut(_Out):
    """One item of a slot row (``ItemChip``)."""

    key: CardOut
    icon: str
    worn: bool
    number: int = Field(validation_alias="copy")
    note: str
    reason: str
    left: int


class SlotRowOut(_Out):
    """One slot row of the default loadout (``SlotRow``)."""

    group: str
    chips: list[ItemChipOut]
    pending: bool
    leave_empty: str
    left_empty: bool


class EquipmentOut(_Out):
    """The default loadout section (``EquipmentView``); ``open_titles`` name its open groups."""

    rows: list[SlotRowOut]
    open_titles: list[str]


class SplitRowOut(_Out):
    """One deck card of the split (``SplitRow``)."""

    key: CardOut
    total: int
    side: int
    main: int
    differs: bool


class EditOut(_Out):
    """The Deck screen's edit (``EditView``); ``draft`` is set while it differs."""

    draft: str | None
    deck_id: int
    hero: str
    rows: list[SplitRowOut]
    main: int
    side: int
    metrics: list[MetricOut]
    equipment: EquipmentOut
    dirty: bool
    can_save: bool
    locked: bool
    notice: str | None
    missing: list[str]
    problems: list[str]
    left_out: list[str]


def edit_out(view: EditView, draft: str | None) -> EditOut:
    """Return the edit view as sent."""
    equipment = EquipmentOut(
        rows=[SlotRowOut.model_validate(row) for row in view.equipment.rows],
        open_titles=[group.title for group in view.equipment.open_groups],
    )
    return EditOut(
        draft=draft,
        deck_id=view.deck_id,
        hero=view.hero,
        rows=[SplitRowOut.model_validate(row) for row in view.rows],
        main=view.main,
        side=view.side,
        metrics=[MetricOut.model_validate(metric) for metric in view.metrics],
        equipment=equipment,
        dirty=view.dirty,
        can_save=view.can_save,
        locked=view.locked,
        notice=view.notice,
        missing=list(view.missing),
        problems=list(view.problems),
        left_out=list(view.left_out),
    )


class EditIn(BaseModel):
    """An action on the open edit; ``draft`` is its id, ``None`` for the saved deck."""

    draft: str | None = None


class MoveIn(EditIn):
    """Move one copy of a deck card."""

    name: str
    pitch: Pitch
    to_sideboard: bool


class RowIn(EditIn):
    """Put one deck card's row back at the saved split."""

    name: str
    pitch: Pitch


class ItemIn(EditIn):
    """Click an item of a slot row (``copy`` numbers the Hands row's copies)."""

    row: str
    name: str
    pitch: Pitch
    number: int = 0


class LeaveEmptyIn(EditIn):
    """Answer a pending equipment group with nothing."""

    subject: str


class SavedOut(BaseModel):
    """What saving an edit did."""

    message: str
    pending: bool
    version_added: bool


class CardTagRowOut(_Out):
    """One card of the deck with its tags (``CardTagRow``)."""

    key: CardOut
    main: int
    side: int
    core: bool
    roles: list[str]


class RankingOptionOut(_Out):
    """One tag with cards to order (``RankingOption``); ``label`` is how it reads."""

    tag: str
    kind: str
    cards: int
    label: str


class RankingRowOut(_Out):
    """One ranked card (``RankingRow``)."""

    key: CardOut
    main: int | None
    side: int
    locked: bool


class RankingOut(BaseModel):
    """The cards of one tag, in order."""

    tag: str
    rows: list[RankingRowOut]


class FormulaOptionOut(_Out):
    """One tag a formula can name (``FormulaOption``); ``label`` is how it reads."""

    tag: str
    kind: str
    label: str


class CombinedTagOut(_Out):
    """One combined tag; its cards are the ranking of its name (none: no card)."""

    name: str
    formula: TagFormula
    missing: list[FormulaOptionOut]


class TagsOut(BaseModel):
    """The deck's tags (``TagsView``): per card, the options and each tag's order."""

    rows: list[CardTagRowOut]
    options: list[RankingOptionOut]
    rankings: list[RankingOut]
    combined: list[CombinedTagOut]
    formula_options: list[FormulaOptionOut]


def tags_out(view: TagsView) -> TagsOut:
    """Return the tags view as sent."""
    return TagsOut(
        rows=[CardTagRowOut.model_validate(row) for row in view.rows],
        options=[RankingOptionOut.model_validate(o) for o in view.options],
        rankings=[
            RankingOut(tag=tag, rows=[RankingRowOut.model_validate(r) for r in rows])
            for tag, rows in sorted(view.rankings.items())
        ],
        combined=[CombinedTagOut.model_validate(c) for c in view.combined],
        formula_options=[
            FormulaOptionOut.model_validate(o) for o in view.formula_options
        ],
    )


class CardRolesIn(BaseModel):
    """Give a card exactly these role tags."""

    name: str
    pitch: Pitch
    tags: list[str]


class CombinedTagIn(BaseModel):
    """Create a combined tag."""

    name: str
    formula: TagFormula


class CombinedTagEditIn(BaseModel):
    """Give the combined tag ``name`` a name (the same one keeps it) and a formula."""

    name: str
    new_name: str
    formula: TagFormula


class CardCoreIn(BaseModel):
    """Lock or unlock a card (the ``core`` tag)."""

    name: str
    pitch: Pitch
    locked: bool


class RankIn(BaseModel):
    """Move a card to ``index`` in the order of ``tag``."""

    tag: str
    name: str
    pitch: Pitch
    index: int


class NameIn(BaseModel):
    """The deck's own name."""

    name: str


class TurnOrderIn(BaseModel):
    """The deck's default turn order."""

    turn_order: TurnOrder


class SplitModeIn(BaseModel):
    """The deck's PDF split mode."""

    split_mode: PdfSplitMode
