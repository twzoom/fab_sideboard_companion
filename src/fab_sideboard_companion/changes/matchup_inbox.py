"""Fabrary matchups that arrive with a deck or a sync, and wait to import.

A decklist registration pdf's matchups are stored with the deck
(``store/fabrary_inbox.py``) and imported by ``release_held`` once nothing
holds them back; every one becomes a matchup (``matchup_import``), so nothing
waits for an answer.

Rules (spec "Matchup import from Fabrary", owner decisions):

* ``hold`` stores a sync's matchups held for its review. A discarded review
  drops the held rows (``drop_held``) but keeps the ones only waiting for
  release (rows of the old inbox, moved there by migration ``0020``, and rows
  a release could not import).
* Once no review is pending, held rows wait for release like the others and
  replace the waiting rows of their names (the newer PDF wins). Trap: settle
  newer-wins here, never in ``hold`` or the migration, or a discarded review
  loses the older rows too.
* ``release_held`` imports every row once no review is pending and the
  default loadout is picked, in storage order; it is idempotent, so every
  path that can end a wait calls it, and the app calls it at start.
* It never raises into a deck's creation, a sync or the app's start: when
  the deck can't take the matchups (card data of another version, its hero
  gone from the card data), they keep waiting.
* A name the user skipped before (the old inbox's Skip) never comes back. A
  matchup deleted after its import does: only stored matchups block a name.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from fab_sideboard_companion.cards.database import UnknownCardError
from fab_sideboard_companion.changes import core_lock, matchup_import
from fab_sideboard_companion.changes.matchup_import import MatchupImportError
from fab_sideboard_companion.domain.decklist import DeckListError
from fab_sideboard_companion.domain.enums import PdfSplitMode
from fab_sideboard_companion.engine.deck_resolution import LoadoutChoiceNeededError
from fab_sideboard_companion.importers.fabrary.pdf import FabraryMatchup
from fab_sideboard_companion.store import fabrary_inbox, pending, plans
from fab_sideboard_companion.store.fabrary_inbox import StoredEntry
from fab_sideboard_companion.store.repo import NoDeckVersionError

if TYPE_CHECKING:
    import datetime as dt
    from collections.abc import Iterable

    from sqlmodel import Session

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.changes.sync_stage import StagedChange
    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.domain.matchup import PlanKey
    from fab_sideboard_companion.store.models import Deck

SKIPPED_BEFORE = "skipped by you before"


@dataclass(frozen=True, slots=True)
class SkippedName:
    """A Fabrary matchup name that was not imported, the heroes it stands for, why."""

    name: str
    heroes: tuple[CardKey, ...]
    why: str


@dataclass(frozen=True, slots=True)
class AutoImportResult:
    """What a run did: the plans created and the names skipped."""

    created: tuple[PlanKey, ...] = ()
    skipped: tuple[SkippedName, ...] = ()


def wants_import(staged: StagedChange) -> bool:
    """Return whether the sync's PDF matchups import: a new deck, or Infer mode.

    The mode is the one this sync saves (the review's pick, else the stored one);
    Keep imports nothing and holds nothing.
    """
    return staged.before is None or staged.split_mode is PdfSplitMode.INFER


def hold(session: Session, deck: Deck, matchups: Iterable[FabraryMatchup]) -> None:
    """Hold the PDF's matchups until ``release_held`` may import them; flush."""
    for matchup in matchups:
        entry = StoredEntry(matchup.name, matchup.model_dump_json())
        fabrary_inbox.put(session, deck, entry, held=True)


def drop_held(session: Session, deck: Deck) -> None:
    """Forget the held matchups (the review they waited for is gone); flush."""
    fabrary_inbox.drop_held(session, deck)


def release_held(
    session: Session, database: CardDatabase, deck: Deck, *, today: dt.date
) -> AutoImportResult | None:
    """Import the stored matchups when nothing holds them back; flush, never commit.

    Returns ``None`` when there is nothing stored, a review is pending, the
    default loadout needs a pick, the deck uses card data of another version or
    its hero is not in the card data (the matchups keep waiting).

    A deck with no stored matchup (archived ones count) before the import gets
    every main-deck card no matchup touches locked as ``core`` (owner decision;
    ``core_lock.tag_untouched``). A failure there leaves the deck untagged and
    the import done.
    """
    if (
        not fabrary_inbox.list_entries(session, deck)
        or pending.load_pending(session, deck) is not None
    ):
        return None
    fabrary_inbox.release(session, deck)
    entries = fabrary_inbox.list_entries(session, deck)
    matchups = [FabraryMatchup.model_validate_json(e.matchup_json) for e in entries]
    known = fabrary_inbox.skipped_names(session, deck)
    gone = tuple(
        dict.fromkeys(
            SkippedName(m.name.strip(), (), SKIPPED_BEFORE)
            for m in matchups
            if m.name.strip() in known
        )
    )
    fresh = [m for m in matchups if m.name.strip() not in known]
    first = not plans.list_matchups(session, deck)
    try:
        result = matchup_import.import_matchups(session, database, deck, fresh)
    except (
        LoadoutChoiceNeededError,
        MatchupImportError,
        UnknownCardError,
        DeckListError,
        NoDeckVersionError,
    ):
        return None
    fabrary_inbox.drop_all(session, deck)
    if first and result.created:
        _tag_untouched(session, database, deck, today)
    skipped = tuple(
        SkippedName(item.name.strip(), item.heroes, item.why) for item in result.skipped
    )
    return AutoImportResult(result.created, (*gone, *skipped))


def _tag_untouched(
    session: Session, database: CardDatabase, deck: Deck, today: dt.date
) -> None:
    """Lock what no matchup touches; the import stays done when that fails."""
    try:
        core_lock.tag_untouched(session, database, deck, today=today)
    except (
        LoadoutChoiceNeededError,
        UnknownCardError,
        DeckListError,
        NoDeckVersionError,
    ):
        return
