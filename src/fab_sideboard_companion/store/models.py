"""SQLModel tables for decks, their imported versions and the app settings.

A ``Deck`` has its own id (its identity); the Fabrary link is optional metadata,
unique when set. Every import or sync adds a ``DeckVersion`` holding the
decklist by zone as ``DeckVersionCard`` rows. Nothing else stored points at a
specific version, and the hero, name and format live on the deck only.

Storage rules: enums are stored as their stable string values, card pitch as an
int 0-4 (never NULL; ``Pitch.WHITE`` is 0), timestamps as UTC. The default
loadout choice is JSON, ``None`` when there is none.
"""

from collections import Counter
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

import sqlalchemy as sa
from sqlmodel import Field, SQLModel

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList, DeckZone
from fab_sideboard_companion.domain.enums import (
    Format,
    PdfSplitMode,
    Pitch,
    TurnOrder,
)

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping
    from enum import StrEnum

    from fab_sideboard_companion.cards.database import CardDatabase

_PITCH_BOUNDS = f"BETWEEN {min(Pitch)} AND {max(Pitch)}"

# Set before the tables below so every constraint gets a stable, explicit name.
SQLModel.metadata.naming_convention = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(constraint_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class UtcDateTime(sa.TypeDecorator[datetime]):
    """A timezone-aware datetime stored as UTC (SQLite drops the zone itself)."""

    impl = sa.DateTime
    cache_ok = True

    def process_bind_param(
        self, value: datetime | None, dialect: sa.Dialect
    ) -> datetime | None:
        """Convert to naive UTC; a naive datetime is rejected."""
        del dialect
        if value is None:
            return None
        if value.tzinfo is None or value.utcoffset() is None:
            msg = "datetime must be timezone-aware"
            raise ValueError(msg)
        return value.astimezone(UTC).replace(tzinfo=None)

    def process_result_value(
        self, value: datetime | None, dialect: sa.Dialect
    ) -> datetime | None:
        """Attach UTC to the stored value."""
        del dialect
        return None if value is None else value.replace(tzinfo=UTC)


def _enum_column(enum: type[StrEnum], name: str) -> sa.Column[Any]:
    """Return a VARCHAR column holding ``enum`` values, checked by the database."""
    return sa.Column(
        sa.Enum(
            enum,
            name=name,
            native_enum=False,
            create_constraint=True,
            values_callable=lambda members: [m.value for m in members],
            length=16,
        ),
        nullable=False,
    )


def _utc_now() -> datetime:
    return datetime.now(UTC)


class Deck(SQLModel, table=True):
    """One deck: its own id is its identity, the Fabrary link is optional.

    ``hero_name`` and ``hero_pitch`` are the hero's ``CardKey`` (see
    ``hero_key``). ``default_loadout_choice`` is the T13 ``LoadoutChoice`` as
    ``[[name, pitch, count], ...]`` (use ``encode_choice`` / ``decode_choice``),
    ``None`` for no choice. JSON edits in place are NOT persisted: always assign a
    fresh ``encode_choice(...)``. ``card_db_version`` is the pinned card data version
    the deck was last reviewed against. ``pdf_split_mode`` is how a PDF re-sync
    treats the main/sideboard split (default ``INFER``).

    The id is ``AUTOINCREMENT``: a deleted deck's id is never given again, so a
    kept id can't come to mean another deck (``newest_deck_id``). That holds
    only while every migration that recreates ``deck`` restores its
    ``sqlite_sequence`` row (``store/CLAUDE.md``, migration ``0002``).
    """

    __table_args__ = (
        sa.UniqueConstraint("fabrary_link", name="fabrary_link"),
        sa.CheckConstraint(f"hero_pitch {_PITCH_BOUNDS}", name="hero_pitch"),
        {"sqlite_autoincrement": True},
    )

    id: int | None = Field(default=None, primary_key=True)
    fabrary_link: str | None = Field(default=None)
    name: str
    format: Format = Field(sa_column=_enum_column(Format, "format"))
    hero_name: str
    hero_pitch: int = Field(default=Pitch.WHITE.value)
    turn_order_default: TurnOrder = Field(
        default=TurnOrder.SECOND,
        sa_column=_enum_column(TurnOrder, "turn_order_default"),
    )
    default_loadout_choice: list[list[Any]] | None = Field(
        default=None, sa_column=sa.Column(sa.JSON, nullable=True)
    )
    card_db_version: str
    pdf_split_mode: PdfSplitMode = Field(
        default=PdfSplitMode.INFER,
        sa_column=_enum_column(PdfSplitMode, "pdf_split_mode"),
    )

    @property
    def hero_key(self) -> CardKey:
        """The hero as a card key."""
        return CardKey(self.hero_name, Pitch(self.hero_pitch))


class DeckVersion(SQLModel, table=True):
    """One imported state of a deck's decklist (rows in ``DeckVersionCard``)."""

    id: int | None = Field(default=None, primary_key=True)
    deck_id: int = Field(
        sa_column=sa.Column(
            sa.ForeignKey("deck.id", ondelete="CASCADE"), nullable=False, index=True
        )
    )
    imported_at: datetime = Field(
        default_factory=_utc_now, sa_column=sa.Column(UtcDateTime, nullable=False)
    )


class DeckVersionCard(SQLModel, table=True):
    """``count`` copies of a card (name + pitch) in one zone of a version."""

    __table_args__ = (
        sa.UniqueConstraint("version_id", "zone", "name", "pitch", name="key"),
        sa.CheckConstraint("count > 0", name="count"),
        sa.CheckConstraint(f"pitch {_PITCH_BOUNDS}", name="pitch"),
    )

    id: int | None = Field(default=None, primary_key=True)
    version_id: int = Field(
        sa_column=sa.Column(
            sa.ForeignKey("deckversion.id", ondelete="CASCADE"),
            nullable=False,
        )
    )
    zone: DeckZone = Field(sa_column=_enum_column(DeckZone, "zone"))
    name: str
    pitch: int
    count: int


class AppSetting(SQLModel, table=True):
    """One app-wide setting: its ``name`` and its ``value`` as a string.

    Not per deck (no deck id). Read and write settings through the repo
    (``get_pitch_display`` / ``set_pitch_display``), which own the names and
    turn the strings into typed values.
    """

    name: str = Field(primary_key=True)
    value: str


def version_cards(decklist: DeckList) -> list[DeckVersionCard]:
    """Return the rows (without ``version_id``) holding ``decklist``'s zones."""
    return [
        DeckVersionCard(zone=zone, name=key.name, pitch=key.pitch.value, count=count)
        for zone in DeckZone
        for key, count in sorted(getattr(decklist, zone.value).items())
    ]


def decklist_from_rows(
    hero: CardKey, rows: Iterable[DeckVersionCard], db: CardDatabase
) -> DeckList:
    """Rebuild a ``DeckList`` from stored rows (validated against ``db``)."""
    zones: dict[str, Counter[CardKey]] = {zone.value: Counter() for zone in DeckZone}
    for row in rows:
        zones[DeckZone(row.zone).value][CardKey(row.name, Pitch(row.pitch))] += (
            row.count
        )
    return DeckList(hero, db, **zones)


def encode_choice(choice: Mapping[CardKey, int] | None) -> list[list[Any]] | None:
    """Return a loadout choice as JSON-ready ``[name, pitch, count]`` rows."""
    if choice is None:
        return None
    return [[key.name, key.pitch.value, count] for key, count in sorted(choice.items())]


def decode_choice(stored: list[list[Any]] | None) -> Counter[CardKey] | None:
    """Return the loadout choice stored by ``encode_choice``."""
    if stored is None:
        return None
    return Counter({CardKey(n, Pitch(p)): c for n, p, c in stored})
