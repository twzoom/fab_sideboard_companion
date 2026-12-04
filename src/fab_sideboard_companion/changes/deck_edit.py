"""An edit of the saved deck's split and default loadout, saved like a sync.

``stage_edit`` builds a ``StagedSync`` from the stored deck, with no export
behind it; the deck page corrects its decklist and loadout choice and hands it
to ``review.submit_sync``, so a changed matchup is reviewed first. Stored cards
the card data can't read are dropped by the save, as by a sync.
"""

from dataclasses import replace
from typing import TYPE_CHECKING

from fab_sideboard_companion.changes.diff import diff
from fab_sideboard_companion.changes.sync_stage import (
    StagedSync,
    deck_state,
    load_deck,
    previous_of,
)
from fab_sideboard_companion.changes.sync_target import SyncTarget
from fab_sideboard_companion.domain.enums import PdfSplitMode
from fab_sideboard_companion.domain.loadout import derive_default

if TYPE_CHECKING:
    from sqlmodel import Session

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.decklist import DeckList


def stage_edit(session: Session, database: CardDatabase, deck_id: int) -> StagedSync:
    """Stage an edit of the deck as stored; save nothing.

    Raises:
        StaleSyncError: no such deck.
        SyncError: no version, or the hero no longer fits the card data.
        ValueError: ``database`` has no ``version``.

    """
    version = database.version
    if not version:
        msg = "The card database has no version; load it with CardDatabase.load"
        raise ValueError(msg)
    deck = load_deck(session, deck_id, "deck")
    before = deck_state(session, deck)
    stored = previous_of(session, deck, database)
    decklist = stored.decklist
    kept = None if before.loadout_choice is None else dict(before.loadout_choice)
    return StagedSync(
        target=SyncTarget(deck_id),
        before=before,
        previous=decklist,
        name=before.name,
        fabrary_name=before.fabrary_name,
        format=before.format,
        decklist=decklist,
        diff=diff(decklist, decklist),
        split_notes=(),
        warnings=(),
        split_mode=None,
        pdf_has_matchups=False,
        deck_link=None,
        loadout=derive_default(
            decklist.default_loadout,
            database,
            decklist.hero,
            kept,
            before.modular_zones,
        ),
        card_db_version=version,
        newest_deck_id=None,
        left_out=stored.left_out,
    )


def edited(staged: StagedSync, final: DeckList) -> StagedSync:
    """Return the edit stage to submit ``final`` with (as the corrected decklist).

    Moving cards between main and sideboard saves the PDF split mode ``KEEP``,
    so a later PDF sync preselects the edit.
    """
    if final == staged.decklist:
        return staged
    return replace(staged, split_mode=PdfSplitMode.KEEP)
