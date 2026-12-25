"""SQLModel tables for decks, their versions, sideboard plans and app settings.

A ``Deck`` has its own id (its identity); the Fabrary link is optional metadata;
several decks may share it. Every import or sync adds a ``DeckVersion`` holding the
decklist by zone as ``DeckVersionCard`` rows. Nothing else stored points at a
specific version, and the hero, name and format live on the deck only.

A deck's sideboard plan (``store/plans.py`` reads and writes it) is its tags
(``RoleTagRow``, ``CoreCardRow``, ``RankingRow``, ``OpponentTagRow``), its
match-deck statistic tags (``StatTagRow``), its
rules (``RuleRow``, the whole rule as its JSON), its matchups (``MatchupRow``
with ``DisabledRuleRow`` and ``AckFingerprintRow``) and its acknowledged
stacking pairs (``PairAckRow``). Every one is deleted with its deck
(``ON DELETE CASCADE``), and deleting a rule deletes its disabled-set and
pair rows.

Storage rules: enums are stored as their stable string values, card pitch as an
int 0-4 (never NULL; ``Pitch.WHITE`` is 0), timestamps as UTC. The default
loadout choice is JSON, ``None`` when there is none.

Tables keep their default names (``deck``, ``deckversion``): an explicit
``__tablename__`` fails pyrefly.
"""

from collections import Counter
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

import sqlalchemy as sa
from sqlmodel import Field, SQLModel

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList, DeckZone
from fab_sideboard_companion.domain.enums import (
    Choice,
    EquipZone,
    FixKind,
    Format,
    NoticeKind,
    PdfSplitMode,
    Pitch,
    PlanKind,
    TurnOrder,
)
from fab_sideboard_companion.domain.loadout import sorted_zones

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping
    from enum import StrEnum

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.loadout import ModularZones

_PITCH_BOUNDS = f"BETWEEN {min(Pitch)} AND {max(Pitch)}"

# Set before the tables below so every constraint gets a stable, explicit name.
# Give a unique or check constraint a short name: the table name is prefixed.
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


def _enum_column(
    enum: type[StrEnum], name: str, *, nullable: bool = False
) -> sa.Column[Any]:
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
        nullable=nullable,
    )


def _utc_now() -> datetime:
    return datetime.now(UTC)


class Deck(SQLModel, table=True):
    """One deck: its own id is its identity, the Fabrary link is optional.

    Several decks may share a link. ``name`` is the tool's own deck name,
    ``fabrary_name`` the name Fabrary gave the deck (None when no import had
    one). ``modified_at`` is the last saved change to the deck: the deck writers
    of ``repo`` and the writers of ``plans`` stamp it (``repo.touch_deck``),
    except ``set_card_db_version``, ``plans.set_archived`` and the notice
    writers.

    ``hero_name`` and ``hero_pitch`` are the hero's ``CardKey`` (see
    ``hero_key``). ``default_loadout_choice`` is the ``LoadoutChoice`` as
    ``[[name, pitch, count], ...]`` (use ``encode_choice`` / ``decode_choice``),
    ``None`` for no choice. ``default_modular_zones`` holds the slots chosen
    for modular equipment as ``[[zone, name, pitch], ...]`` (``None``: none;
    ``encode_modular_zones`` / ``decode_modular_zones``). JSON edits in place are NOT persisted: always assign a
    fresh ``encode_choice(...)``. ``card_db_version`` is the card data version
    the deck was last reviewed against. ``pdf_split_mode`` is how a PDF re-sync
    treats the main/sideboard split (default ``INFER``).

    The id is ``AUTOINCREMENT``: a deleted deck's id is never given again, so a
    kept id can't come to mean another deck (``newest_deck_id``). That holds
    only while ``deck``'s ``sqlite_sequence`` row is kept. The primary key is inline and
    unnamed (there is no ``pk_deck``).
    """

    __table_args__ = (
        sa.CheckConstraint(f"hero_pitch {_PITCH_BOUNDS}", name="hero_pitch"),
        {"sqlite_autoincrement": True},
    )

    id: int | None = Field(default=None, primary_key=True)
    fabrary_link: str | None = Field(
        default=None, sa_column=sa.Column(sa.String, nullable=True, index=True)
    )
    name: str
    fabrary_name: str | None = Field(default=None)
    modified_at: datetime = Field(
        default_factory=_utc_now, sa_column=sa.Column(UtcDateTime, nullable=False)
    )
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
    default_modular_zones: list[list[Any]] | None = Field(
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

    Not per deck (no deck id). Read and write settings through the repo's typed
    functions (such as ``get_pitch_display`` / ``set_pitch_display``), which
    own the names.
    """

    name: str = Field(primary_key=True)
    value: str


def _deck_id_column(*, index: bool = False) -> sa.Column[Any]:
    """Return the ``deck_id`` column of a per-deck table (deleted with the deck)."""
    return sa.Column(
        sa.ForeignKey("deck.id", ondelete="CASCADE"), nullable=False, index=index
    )


def _rule_id_column() -> sa.Column[Any]:
    """Return a column naming a rule (its row is deleted with the rule)."""
    return sa.Column(sa.ForeignKey("rulerow.id", ondelete="CASCADE"), nullable=False)


class RoleTagRow(SQLModel, table=True):
    """One role tag on one card (name + pitch) of a deck."""

    __table_args__ = (
        sa.UniqueConstraint("deck_id", "name", "pitch", "tag", name="key"),
        sa.CheckConstraint(f"pitch {_PITCH_BOUNDS}", name="pitch"),
    )

    id: int | None = Field(default=None, primary_key=True)
    deck_id: int = Field(sa_column=_deck_id_column())
    name: str
    pitch: int
    tag: str


class CoreCardRow(SQLModel, table=True):
    """One card (name + pitch) in a deck's ``core`` lock."""

    __table_args__ = (
        sa.UniqueConstraint("deck_id", "name", "pitch", name="key"),
        sa.CheckConstraint(f"pitch {_PITCH_BOUNDS}", name="pitch"),
    )

    id: int | None = Field(default=None, primary_key=True)
    deck_id: int = Field(sa_column=_deck_id_column())
    name: str
    pitch: int


class RankingRow(SQLModel, table=True):
    """One ranked card of a tag's ranking: ``position`` 0 is the top."""

    __table_args__ = (
        sa.UniqueConstraint("deck_id", "tag", "position", name="position"),
        sa.UniqueConstraint("deck_id", "tag", "name", "pitch", name="card"),
        sa.CheckConstraint("position >= 0", name="position"),
        sa.CheckConstraint(f"pitch {_PITCH_BOUNDS}", name="pitch"),
    )

    id: int | None = Field(default=None, primary_key=True)
    deck_id: int = Field(sa_column=_deck_id_column())
    tag: str
    position: int
    name: str
    pitch: int


class StatTagRow(SQLModel, table=True):
    """One tag of a deck's statistic list: ``position`` 0 prints first (``0007``)."""

    __table_args__ = (
        sa.UniqueConstraint("deck_id", "position", name="position"),
        sa.UniqueConstraint("deck_id", "tag", name="tag"),
        sa.CheckConstraint("position >= 0", name="position"),
    )

    id: int | None = Field(default=None, primary_key=True)
    deck_id: int = Field(sa_column=_deck_id_column())
    position: int
    tag: str


class OpponentTagRow(SQLModel, table=True):
    """One opponent tag on an opponent hero (pitchless: no pitch column)."""

    __table_args__ = (sa.UniqueConstraint("deck_id", "hero_name", "tag", name="key"),)

    id: int | None = Field(default=None, primary_key=True)
    deck_id: int = Field(sa_column=_deck_id_column())
    hero_name: str
    tag: str


class RuleRow(SQLModel, table=True):
    """One rule of a deck: ``rule_json`` is ``Rule.to_json()``, ``id`` its id.

    The id is derived from the JSON (the repo writes both from one ``Rule``
    and checks they agree on load); scope and priority live only in the JSON.
    Edit a rule by updating ``rule_json`` in place: a delete and re-insert (or
    ``INSERT OR REPLACE``) would cascade away its disabled-set and pair rows.
    The column is TEXT, not ``sa.JSON``, so the JSON stays in its stable form.
    """

    id: str = Field(primary_key=True)
    deck_id: int = Field(sa_column=_deck_id_column(index=True))
    rule_json: str = Field(sa_column=sa.Column(sa.Text, nullable=False))


class MatchupRow(SQLModel, table=True):
    """One matchup: a plan against an opponent hero (pitchless, so its name).

    ``kind`` and ``variant_name`` tell a hero's plans apart (``0014``).
    ``hero_name`` may instead be a target's key name (``domain.targets``):
    renaming an opponent tag must move the matchups, rules, pending choices and
    new card dismissals keyed by it.

    ``turn_order`` is None while unset. Notes are stored exactly as typed.
    ``archived`` is set by the card data update.
    ``fabrary_name`` is the Fabrary matchup name it was imported from (None for
    a matchup made by hand).
    """

    __table_args__ = (
        sa.UniqueConstraint(
            "deck_id", "hero_name", "kind", "variant_name", name="plan"
        ),
    )

    id: int | None = Field(default=None, primary_key=True)
    deck_id: int = Field(sa_column=_deck_id_column())
    hero_name: str
    kind: PlanKind = Field(
        default=PlanKind.PLAIN, sa_column=_enum_column(PlanKind, "kind")
    )
    variant_name: str = ""
    turn_order: TurnOrder | None = Field(
        default=None,
        sa_column=_enum_column(TurnOrder, "turn_order", nullable=True),
    )
    note: str = Field(default="", sa_column=sa.Column(sa.Text, nullable=False))
    fat_deck: bool = False
    fabrary_name: str | None = None
    archived: bool = False


class DisabledRuleRow(SQLModel, table=True):
    """One rule switched off in one matchup."""

    __table_args__ = (sa.UniqueConstraint("matchup_id", "rule_id", name="key"),)

    id: int | None = Field(default=None, primary_key=True)
    matchup_id: int = Field(
        sa_column=sa.Column(
            sa.ForeignKey("matchuprow.id", ondelete="CASCADE"), nullable=False
        )
    )
    rule_id: str = Field(sa_column=_rule_id_column())


class AckFingerprintRow(SQLModel, table=True):
    """One acknowledged warning fingerprint of one matchup."""

    __table_args__ = (sa.UniqueConstraint("matchup_id", "fingerprint", name="key"),)

    id: int | None = Field(default=None, primary_key=True)
    matchup_id: int = Field(
        sa_column=sa.Column(
            sa.ForeignKey("matchuprow.id", ondelete="CASCADE"), nullable=False
        )
    )
    fingerprint: str


class ImportWarningRow(SQLModel, table=True):
    """One line the Fabrary import changed in one matchup, in order (``0006``)."""

    __table_args__ = (
        sa.UniqueConstraint("matchup_id", "position", name="position"),
        sa.CheckConstraint("position >= 0", name="position"),
    )

    id: int | None = Field(default=None, primary_key=True)
    matchup_id: int = Field(
        sa_column=sa.Column(
            sa.ForeignKey("matchuprow.id", ondelete="CASCADE"), nullable=False
        )
    )
    position: int
    message: str = Field(sa_column=sa.Column(sa.Text, nullable=False))


class PairAckRow(SQLModel, table=True):
    """One acknowledged stacking ``RulePair`` of a deck (smaller id first)."""

    __table_args__ = (
        sa.UniqueConstraint("deck_id", "first_rule_id", "second_rule_id", name="key"),
        sa.CheckConstraint("first_rule_id < second_rule_id", name="pair_order"),
    )

    id: int | None = Field(default=None, primary_key=True)
    deck_id: int = Field(sa_column=_deck_id_column())
    first_rule_id: str = Field(sa_column=_rule_id_column())
    second_rule_id: str = Field(sa_column=_rule_id_column())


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


def encode_modular_zones(zones: ModularZones) -> list[list[Any]] | None:
    """Return modular zones as JSON-ready ``[zone, name, pitch]`` rows."""
    if not zones:
        return None
    return [[zone.value, key.name, key.pitch.value] for zone, key in zones]


def decode_modular_zones(stored: list[list[Any]] | None) -> ModularZones:
    """Return the modular zones stored by ``encode_modular_zones``."""
    return sorted_zones(
        (EquipZone(zone), CardKey(name, Pitch(pitch)))
        for zone, name, pitch in stored or ()
    )


class PendingReviewRow(SQLModel, table=True):
    """A deck's pending sync review: the staged sync as JSON.

    One per deck. ``stage_json`` is opaque here, owned and validated by
    ``changes/review.py``. Nothing in it is the approved state.

    Trap: ``at`` is never read, but existing files have it as ``NOT NULL``
    without a default, so the model has to keep writing it.
    """

    __table_args__ = (sa.UniqueConstraint("deck_id", name="deck"),)

    id: int | None = Field(default=None, primary_key=True)
    deck_id: int = Field(sa_column=_deck_id_column())
    at: datetime = Field(
        default_factory=_utc_now, sa_column=sa.Column(UtcDateTime, nullable=False)
    )
    stage_json: str = Field(sa_column=sa.Column(sa.Text, nullable=False))


class PendingChoiceRow(SQLModel, table=True):
    """The choice for one cause in one matchup of a pending review (``0011``).

    ``cause_ref`` is the cause's stable text (``changes/review.py``). No row
    means the cause's default.
    """

    __table_args__ = (
        sa.UniqueConstraint(
            "deck_id", "hero_name", "kind", "variant_name", "cause_ref", name="key"
        ),
    )

    id: int | None = Field(default=None, primary_key=True)
    deck_id: int = Field(sa_column=_deck_id_column())
    hero_name: str
    kind: PlanKind = Field(
        default=PlanKind.PLAIN, sa_column=_enum_column(PlanKind, "kind")
    )
    variant_name: str = ""
    cause_ref: str
    choice: Choice = Field(sa_column=_enum_column(Choice, "choice"))


class PendingCoreRow(SQLModel, table=True):
    """The answer for one card's suggested core lock in a pending review (``0022``).

    ``core`` is the state the card ends in. No row means the suggestion; a row
    of a card no longer suggested is ignored.
    """

    __table_args__ = (
        sa.UniqueConstraint("deck_id", "name", "pitch", name="key"),
        sa.CheckConstraint(f"pitch {_PITCH_BOUNDS}", name="pitch"),
    )

    id: int | None = Field(default=None, primary_key=True)
    deck_id: int = Field(sa_column=_deck_id_column())
    name: str
    pitch: int
    core: bool


class PendingFixRow(SQLModel, table=True):
    """The fix chosen for one broken (rule, card) of a pending review (``0011``).

    ``rule_id`` is plain text, not a foreign key: a rule edited or deleted
    since the stage leaves the row unmatched, and it is then ignored.
    ``replacement_*`` is the card of a ``REPLACE`` or ``FILL``.
    """

    __table_args__ = (
        sa.UniqueConstraint(
            "deck_id", "rule_id", "card_name", "card_pitch", name="key"
        ),
        sa.CheckConstraint(f"card_pitch {_PITCH_BOUNDS}", name="card_pitch"),
        sa.CheckConstraint(
            f"replacement_pitch IS NULL OR replacement_pitch {_PITCH_BOUNDS}",
            name="replacement_pitch",
        ),
    )

    id: int | None = Field(default=None, primary_key=True)
    deck_id: int = Field(sa_column=_deck_id_column())
    rule_id: str
    card_name: str
    card_pitch: int
    fix: FixKind = Field(sa_column=_enum_column(FixKind, "fix"))
    replacement_name: str | None = None
    replacement_pitch: int | None = None


class MatchupNoticeRow(SQLModel, table=True):
    """A hint on a deck's Matchups tab until acted on or dismissed (``0012``).

    ``suggested``: a new hero the deck could get a matchup against;
    ``archived`` / ``restored``: what a card data update did to the matchup
    against ``hero_name``. Hints only: nothing is resolved or approved here.
    """

    __table_args__ = (sa.UniqueConstraint("deck_id", "kind", "hero_name", name="key"),)

    id: int | None = Field(default=None, primary_key=True)
    deck_id: int = Field(sa_column=_deck_id_column())
    kind: NoticeKind = Field(sa_column=_enum_column(NoticeKind, "kind"))
    hero_name: str


class NewCardRow(SQLModel, table=True):
    """A sideboard card a sync added that no matchup held (``0013``).

    Matchups with matching rules are computed on read; nothing about them is
    stored but the dismissals (``NewCardDismissalRow``).
    """

    __table_args__ = (
        sa.UniqueConstraint("deck_id", "name", "pitch", name="key"),
        sa.CheckConstraint(f"pitch {_PITCH_BOUNDS}", name="pitch"),
    )

    id: int | None = Field(default=None, primary_key=True)
    deck_id: int = Field(sa_column=_deck_id_column())
    name: str
    pitch: int


class NewCardDismissalRow(SQLModel, table=True):
    """A new card dismissed for one plan against ``hero_name`` (``0013``, ``0014``)."""

    __table_args__ = (
        sa.UniqueConstraint(
            "new_card_id", "hero_name", "kind", "variant_name", name="key"
        ),
    )

    id: int | None = Field(default=None, primary_key=True)
    new_card_id: int = Field(
        sa_column=sa.Column(
            sa.ForeignKey("newcardrow.id", ondelete="CASCADE"), nullable=False
        )
    )
    hero_name: str
    kind: PlanKind = Field(
        default=PlanKind.PLAIN, sa_column=_enum_column(PlanKind, "kind")
    )
    variant_name: str = ""


class FabraryMatchupRow(SQLModel, table=True):
    """A Fabrary matchup waiting to be imported (``0018``, ``0020``).

    ``matchup_json`` is the resolved ``FabraryMatchup`` of a decklist
    registration pdf (no personal data: only page 1 holds any). ``held`` rows
    wait for the deck's pending review (a discard drops them); the others only
    for release (an open loadout pick, or rows of the old inbox). ``name`` is
    stored stripped and may repeat; rows import in ``id`` order.
    """

    id: int | None = Field(default=None, primary_key=True)
    deck_id: int = Field(sa_column=_deck_id_column())
    name: str
    matchup_json: str = Field(sa_column=sa.Column(sa.Text, nullable=False))
    held: bool = False


class SkippedFabraryRow(SQLModel, table=True):
    """A Fabrary matchup name the user skipped; it never comes back (``0018``)."""

    __table_args__ = (sa.UniqueConstraint("deck_id", "name", name="key"),)

    id: int | None = Field(default=None, primary_key=True)
    deck_id: int = Field(sa_column=_deck_id_column())
    name: str
