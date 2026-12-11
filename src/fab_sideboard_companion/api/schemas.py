"""What the API sends: the service views as pydantic models.

Built with ``Model.model_validate(view)`` (``from_attributes``). No field has
a default, so a generated client sees every field as present. A dict keyed by
card is sent as a list of ``CardCountOut`` (``card_counts``): JSON keys are
strings only. Field types are imported at runtime; the views themselves are
dataclasses annotated under ``TYPE_CHECKING``, so never put one in a schema.
"""

from pathlib import Path
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict, Field

from fab_sideboard_companion.domain.enums import FlagLevel, Format, PdfSplitMode, Pitch
from fab_sideboard_companion.services.importing import MatchupState
from fab_sideboard_companion.services.startup import ProblemCode
from fab_sideboard_companion.services.views.models import LoadoutPick

if TYPE_CHECKING:
    from collections.abc import Mapping

    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.services.import_box import BoxState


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


def card_counts(counts: Mapping[CardKey, int]) -> list[CardCountOut]:
    """Return the counts as a list sorted by card (name, then pitch)."""
    return [
        CardCountOut(card=CardOut.model_validate(key), count=count)
        for key, count in sorted(counts.items())
    ]


class DeckSummaryOut(_Out):
    """One deck of the deck list (``DeckSummary``)."""

    deck_id: int
    name: str
    hero: str
    format: Format
    modified: str
    review_pending: bool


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
    subject: str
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
    modified: str
    turn_order: str
    card_db_version: str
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
    backup: Path | None


class StatusOut(_Out):
    """The app's database, card data and startup problem (``AppStatus``)."""

    database: str
    path: Path | None
    note: str | None
    backup: Path | None
    card_data: str | None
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
    deck_name: str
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
