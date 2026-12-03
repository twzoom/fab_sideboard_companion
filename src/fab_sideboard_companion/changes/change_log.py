"""A deck's change log: what each approved sync and card data update did.

Entries are stored as JSON by ``store.pending`` (opaque there); this module owns
the models, so a changed model reads old rows as unreadable (logged, skipped).
Entries are written in the caller's transaction and never edited.

A ``SyncEntry`` holds the sync's change lines (decklist diff and deck facts),
every reviewed matchup with the cause texts and the choice taken, the fixes
applied and the breaks still open. Cause texts are ``review.cause_ref``.
A ``CardDataEntry`` holds one deck's lines of a card data update (#80: applied
at once, never reviewed). Nothing here may hold personal data from a decklist
registration pdf: lines are card, rule and matchup text only.
"""

import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING, Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Choice, FixKind, LogKind, PlanKind
from fab_sideboard_companion.domain.matchup import PlanKey
from fab_sideboard_companion.store import pending

if TYPE_CHECKING:
    import datetime as dt

    from sqlmodel import Session

    from fab_sideboard_companion.store.models import Deck

_LOG = logging.getLogger(__name__)


class _Stored(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")


class CauseEntry(_Stored):
    """One cause of a matchup and what the review chose for it."""

    cause: str
    choice: Choice


class MatchupEntry(_Stored):
    """One reviewed matchup (its hero and variant) and its causes."""

    hero: CardKey
    kind: PlanKind = PlanKind.PLAIN
    variant_name: str = ""
    causes: tuple[CauseEntry, ...]

    @property
    def plan(self) -> PlanKey:
        """Which matchup this entry is about."""
        return PlanKey(self.hero, self.kind, self.variant_name)


class FixEntry(_Stored):
    """A fix applied to a broken rule."""

    rule: str
    card: CardKey
    fix: FixKind
    replacement: CardKey | None = None


class BreakEntry(_Stored):
    """A rule still broken after the sync, with the reason."""

    rule: str
    card: CardKey
    kind: str
    asked: int
    available: int


class SyncEntry(_Stored):
    """An approved sync."""

    kind: Literal["sync"] = "sync"
    changes: tuple[str, ...] = ()
    matchups: tuple[MatchupEntry, ...] = ()
    fixes: tuple[FixEntry, ...] = ()
    open_breaks: tuple[BreakEntry, ...] = ()


class CardDataEntry(_Stored):
    """A card data update that moved this deck."""

    kind: Literal["card_data"] = "card_data"
    from_version: str | None
    to_version: str
    lines: tuple[str, ...] = ()


type LogEntry = SyncEntry | CardDataEntry
_ADAPTER: TypeAdapter[LogEntry] = TypeAdapter(
    Annotated[SyncEntry | CardDataEntry, Field(discriminator="kind")]
)


@dataclass(frozen=True, slots=True)
class LoggedEntry:
    """A log entry with its time."""

    at: dt.datetime
    entry: LogEntry


def add_entry(session: Session, deck: Deck, entry: LogEntry) -> None:
    """Append ``entry`` to the deck's log; flush, never commit."""
    pending.add_log_entry(
        session, deck, LogKind(entry.kind), _ADAPTER.dump_json(entry).decode()
    )


def read_log(session: Session, deck: Deck) -> list[LoggedEntry]:
    """Return the deck's readable entries, newest first (others are logged)."""
    found: list[LoggedEntry] = []
    for row in pending.list_log(session, deck):
        try:
            entry = _ADAPTER.validate_json(row.summary_json)
        except ValidationError:
            _LOG.warning("Unreadable change log entry of %s skipped", row.at)
            continue
        found.append(LoggedEntry(row.at, entry))
    return found
