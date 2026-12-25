"""Pending reviews already in a user's database keep loading.

The literals are what ``submit_sync`` stored before the staged types were
split: change them only together with a conversion of the stored stages.
"""

import json
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.cards.database import CardDatabase
from fab_sideboard_companion.changes.review import open_review
from fab_sideboard_companion.changes.review_apply import apply_review
from fab_sideboard_companion.changes.sync_stage import ExportFacts, StagedChange
from fab_sideboard_companion.domain.enums import PdfSplitMode
from fab_sideboard_companion.importers.fabrary.deck import (
    SplitNote,
    SplitNoteKind,
    UnsidedReport,
)
from fab_sideboard_companion.store import pending, repo
from tests.changes import deck_edit_helpers, review_helpers
from tests.changes.sync_helpers import BLOOD, OTHER_LINK, SINK, VERSION

if TYPE_CHECKING:
    from sqlmodel import Session

TODAY = review_helpers.TODAY
NEWER = "sample-2"

SYNC_STAGE = """{
"before": {"deck_id": 1, "version_id": 1, "fabrary_name": null, "format": "CC",
  "hero": {"name": "Dorinthea Ironsong", "pitch": 0}, "fabrary_link": null,
  "loadout_choice": null, "card_db_version": "sample-1", "pdf_split_mode": "keep",
  "modular_zones": []},
"name": "Deck", "fabrary_name": null, "format": "CC",
"hero": {"name": "Dorinthea Ironsong", "pitch": 0},
"cards": [
  {"zone": "main", "key": {"name": "Blood on Her Hands", "pitch": 2}, "count": 2},
  {"zone": "main", "key": {"name": "Glistening Steelblade", "pitch": 2}, "count": 2},
  {"zone": "main", "key": {"name": "Hala Goldenhelm", "pitch": 0}, "count": 1},
  {"zone": "main", "key": {"name": "Sink Below", "pitch": 1}, "count": 2},
  {"zone": "default_loadout",
    "key": {"name": "Talishar, the Lost Prince", "pitch": 0}, "count": 1},
  {"zone": "side_cards", "key": {"name": "Sink Below", "pitch": 1}, "count": 1}],
"split_mode": "infer", "pdf_has_matchups": true,
"deck_link": "01ARZ3NDEKTSV4RRFFQ69G5FAW", "card_db_version": "sample-1",
"warnings": ["An import warning"],
"split_notes": [{"kind": "unused_sideboard", "message": "A split note",
  "key": null, "count": 1}],
"loadout_choice": null, "modular_zones": null}"""

EDIT_STAGE = """{
"before": {"deck_id": 1, "version_id": 1, "fabrary_name": null, "format": "CC",
  "hero": {"name": "Dorinthea Ironsong", "pitch": 0}, "fabrary_link": null,
  "loadout_choice": [[{"name": "Talishar, the Lost Prince", "pitch": 0}, 1]],
  "card_db_version": "sample-1", "pdf_split_mode": "infer", "modular_zones": []},
"name": "Deck", "fabrary_name": null, "format": "CC",
"hero": {"name": "Dorinthea Ironsong", "pitch": 0},
"cards": [
  {"zone": "main", "key": {"name": "Blood on Her Hands", "pitch": 2}, "count": 2},
  {"zone": "main", "key": {"name": "Glistening Steelblade", "pitch": 2}, "count": 2},
  {"zone": "main", "key": {"name": "Hala Goldenhelm", "pitch": 0}, "count": 1},
  {"zone": "main", "key": {"name": "Sink Below", "pitch": 1}, "count": 2},
  {"zone": "default_loadout", "key": {"name": "Parry Blade", "pitch": 0}, "count": 1},
  {"zone": "default_loadout",
    "key": {"name": "Talishar, the Lost Prince", "pitch": 0}, "count": 1},
  {"zone": "side_cards", "key": {"name": "Sink Below", "pitch": 1}, "count": 1}],
"split_mode": "keep", "pdf_has_matchups": false, "deck_link": null,
"card_db_version": "sample-1", "warnings": [], "split_notes": [],
"loadout_choice": null, "modular_zones": null}"""


@pytest.fixture(scope="module")
def db(card_db: CardDatabase) -> CardDatabase:
    return CardDatabase({card.key: card for card in card_db}, version=VERSION)


SYNC_STAGE_WITH_REPORT = (
    SYNC_STAGE.removesuffix("}")
    + """,
"unsided": {"surplus": 1, "default_size": 6,
  "cards": [[{"name": "Blood on Her Hands", "pitch": 2}, 2]]}}"""
)
"""``SYNC_STAGE`` of an import that gave an ``UnsidedReport``."""


def stored_sync(session: Session, db: CardDatabase, stage: str = SYNC_STAGE) -> int:
    """Save a deck and give it ``stage`` as its pending review."""
    deck_id = review_helpers.saved_deck(session, db)
    deck = repo.get_deck(session, deck_id)
    repo.set_pdf_split_mode(session, deck, PdfSplitMode.KEEP)
    pending.save_pending(session, deck, stage)
    session.commit()
    return deck_id


def stored_edit(session: Session, db: CardDatabase) -> int:
    """Save a deck and give it ``EDIT_STAGE`` as its pending review."""
    deck_id = deck_edit_helpers.saved_deck(session, db, matchup=True)
    pending.save_pending(session, repo.get_deck(session, deck_id), EDIT_STAGE)
    session.commit()
    return deck_id


def restaged(session: Session, db: CardDatabase, deck_id: int) -> object:
    """Open the review with newer card data and return what it stored again."""
    newer = CardDatabase({card.key: card for card in db}, version=NEWER)
    deck = repo.get_deck(session, deck_id)
    repo.set_card_db_version(session, deck, NEWER)
    session.commit()
    open_review(session, newer, deck_id, today=TODAY)
    return json.loads(pending.load_pending(session, deck) or "")


def moved_to_newer(stage: str) -> object:
    """Return ``stage`` with both card data versions moved to ``NEWER``."""
    old, new = (f'"card_db_version": "{version}"' for version in (VERSION, NEWER))
    assert stage.count(old) == 2
    return json.loads(stage.replace(old, new))


def test_a_stored_sync_review_applies(session: Session, db: CardDatabase) -> None:
    deck_id = stored_sync(session, db)
    opened = open_review(session, db, deck_id, today=TODAY)
    assert opened.staged.deck_changes() == (
        f"Fabrary link set to {OTHER_LINK}",
        "PDF split mode changed to Infer from Fabrary's matchups",
    )
    assert opened.staged.decklist.side_cards[SINK] == 1
    apply_review(session, db, deck_id, today=TODAY)
    deck = repo.get_deck(session, deck_id)
    assert deck.fabrary_link == OTHER_LINK
    assert deck.pdf_split_mode is PdfSplitMode.INFER


def test_a_stored_edit_review_applies(session: Session, db: CardDatabase) -> None:
    deck_id = stored_edit(session, db)
    opened = open_review(session, db, deck_id, today=TODAY)
    assert opened.staged.deck_changes() == (
        "PDF split mode changed to Keep my saved split",
    )
    assert opened.staged.decklist.side_cards[SINK] == 1
    apply_review(session, db, deck_id, today=TODAY)
    deck = repo.get_deck(session, deck_id)
    assert deck.fabrary_link is None
    assert deck.pdf_split_mode is PdfSplitMode.KEEP


def test_restaging_a_stored_sync_keeps_every_field(
    session: Session, db: CardDatabase
) -> None:
    deck_id = stored_sync(session, db)
    assert restaged(session, db, deck_id) == moved_to_newer(SYNC_STAGE)


def test_restaging_a_stored_edit_keeps_every_field(
    session: Session, db: CardDatabase
) -> None:
    deck_id = stored_edit(session, db)
    assert restaged(session, db, deck_id) == moved_to_newer(EDIT_STAGE)


def test_a_reloaded_sync_carries_its_export_facts(
    session: Session, db: CardDatabase
) -> None:
    staged = open_review(session, db, stored_sync(session, db), today=TODAY).staged
    assert type(staged) is StagedChange
    assert staged.export == ExportFacts(
        deck_link=OTHER_LINK,
        pdf_has_matchups=True,
        warnings=("An import warning",),
        split_notes=(
            SplitNote(SplitNoteKind.UNUSED_SIDEBOARD, "A split note", None, 1),
        ),
    )


def test_a_reloaded_edit_has_no_export_facts(
    session: Session, db: CardDatabase
) -> None:
    staged = open_review(session, db, stored_edit(session, db), today=TODAY).staged
    assert type(staged) is StagedChange
    assert staged.export is None


def test_unsided_report_round_trip(session: Session, db: CardDatabase) -> None:
    deck_id = stored_sync(session, db, SYNC_STAGE_WITH_REPORT)
    staged = open_review(session, db, deck_id, today=TODAY).staged
    assert staged.export is not None
    assert staged.export.unsided == UnsidedReport(1, 6, ((BLOOD, 2),))
    assert restaged(session, db, deck_id) == moved_to_newer(SYNC_STAGE_WITH_REPORT)


def test_review_without_a_report_loads(session: Session, db: CardDatabase) -> None:
    """A stage stored before the report existed has none, and stores none again."""
    deck_id = stored_sync(session, db)
    staged = open_review(session, db, deck_id, today=TODAY).staged
    assert staged.export is not None
    assert staged.export.unsided is None
    assert "unsided" not in json.dumps(restaged(session, db, deck_id))
