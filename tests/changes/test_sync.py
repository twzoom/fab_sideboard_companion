"""Tests for the sync service: target pick, stage, confirm (T26)."""

import dataclasses
import json
from collections import Counter
from pathlib import Path
from typing import TYPE_CHECKING, TypedDict, Unpack

import pytest
from sqlmodel import Session, select

from fab_sideboard_companion.cards.database import CardDatabase
from fab_sideboard_companion.changes import sync
from fab_sideboard_companion.changes.diff import Move
from fab_sideboard_companion.changes.sync import (
    NEW_DECK,
    ChoiceReason,
    DeckChoice,
    DeckRef,
    LinkChange,
    OptionKind,
    StagedSync,
    StaleSyncError,
    SyncError,
    SyncTarget,
    TargetOption,
    confirm_sync,
    pick_target,
    stage_sync,
)
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList, DeckZone
from fab_sideboard_companion.domain.enums import Format, Pitch
from fab_sideboard_companion.domain.loadout import DerivedLoadout, NeedsChoice
from fab_sideboard_companion.importers import ParsedExports, parse_exports
from fab_sideboard_companion.importers.fabrary.deck import SplitNoteKind
from fab_sideboard_companion.importers.fabrary.pdf import (
    ChangeAction,
    FabraryMatchup,
    FabraryPdfExport,
    MatchupChange,
    PdfCardLine,
    PdfTurnOrder,
    SheetColumn,
)
from fab_sideboard_companion.store.models import Deck, DeckVersion, decode_choice
from fab_sideboard_companion.store.repo import (
    create_deck,
    get_deck,
    latest_version,
    set_link,
    update_deck,
)

if TYPE_CHECKING:
    from fab_sideboard_companion.domain.cards import Card

LINK = "01ARZ3NDEKTSV4RRFFQ69G5FAV"
OTHER_LINK = "01ARZ3NDEKTSV4RRFFQ69G5FAW"
THIRD_LINK = "01ARZ3NDEKTSV4RRFFQ69G5FAX"
VERSION = "sample-1"
DORINTHEA = CardKey("Dorinthea Ironsong")
GRAVY = CardKey("Gravy Bones, Shipwrecked Looter")
SINK = CardKey("Sink Below", Pitch.RED)
STEELBLADE = CardKey("Glistening Steelblade", Pitch.YELLOW)
BLOOD = CardKey("Blood on Her Hands", Pitch.YELLOW)
HALA = CardKey("Hala Goldenhelm")
TALISHAR = CardKey("Talishar, the Lost Prince")
PARRY = CardKey("Parry Blade")
MAIN, SIDE = DeckZone.MAIN, DeckZone.SIDE_CARDS
FABRARY_DIR = Path(__file__).parents[1] / "fixtures" / "fabrary"

DECK_CARDS = """3x Sink Below (red)
2x Glistening Steelblade (yellow)
2x Blood on Her Hands (yellow)
1x Hala Goldenhelm"""


class TextFields(TypedDict, total=False):
    """Fields of ``text_export`` (defaults: the test deck with ``LINK``)."""

    name: str
    hero: str
    fmt: str
    link: str | None
    cards: str


def text_export(**fields: Unpack[TextFields]) -> str:
    """Return a text export of sample cards: 2 weapons and 8 deck cards."""
    name = fields.get("name", "Test deck")
    hero = fields.get("hero", "Dorinthea Ironsong")
    fmt = fields.get("fmt", "Classic Constructed")
    link = fields.get("link", LINK)
    cards = fields.get("cards", DECK_CARDS)
    footer = (
        ""
        if link is None
        else f"\nSee the full deck @ https://fabrary.net/decks/{link}\n"
    )
    return f"""Name: {name}
Hero: {hero}
Format: {fmt}

Arena cards
1x Talishar, the Lost Prince
1x Parry Blade

Deck cards
{cards}
{footer}"""


SHEET: list[tuple[int, str, SheetColumn]] = [
    (1, "Talishar, the Lost Prince", SheetColumn.EQUIPMENT),
    (1, "Parry Blade", SheetColumn.EQUIPMENT),
    (3, "Sink Below", SheetColumn.WHITE_OR_RED),
    (1, "Hala Goldenhelm", SheetColumn.WHITE_OR_RED),
    (2, "Glistening Steelblade", SheetColumn.YELLOW),
    (2, "Blood on Her Hands", SheetColumn.YELLOW),
]
"""The deck of ``text_export()`` as PDF sheet lines."""


def matchup(name: str, size: int, *changes: tuple[int, CardKey]) -> FabraryMatchup:
    """Return a matchup; each change is ``(+N or -N, key)``."""
    return FabraryMatchup(
        name=name,
        turn_order=PdfTurnOrder.NO_PREFERENCE,
        deck_size=size,
        changes=tuple(
            MatchupChange(
                key=key,
                count=abs(delta),
                action=ChangeAction.ADD if delta > 0 else ChangeAction.REMOVE,
            )
            for delta, key in changes
        ),
        note="",
    )


SINK_SIDE = matchup("Aggro", 7, (1, SINK), (-1, BLOOD))
"""A matchup bringing in 1 Sink Below for 1 Blood: 1 Sink Below is sideboard."""


def pdf_parsed(*matchups: FabraryMatchup, hero: str = DORINTHEA.name) -> ParsedExports:
    """Return parsed PDF-only exports of ``SHEET`` with the matchups."""
    lines = tuple(
        PdfCardLine(name=name, count=count, column=column, page=1, line=number)
        for number, (count, name, column) in enumerate(SHEET, start=1)
    )
    pdf = FabraryPdfExport(hero=hero, lines=lines, matchups=matchups)
    return ParsedExports(text=None, pdf=pdf, hero=hero, deck_link=None)


@pytest.fixture(scope="module")
def db(card_db: CardDatabase) -> CardDatabase:
    """Return the sample card database with a version, as ``load`` gives it."""
    return CardDatabase({card.key: card for card in card_db}, version=VERSION)


def text_parsed(db: CardDatabase, **fields: Unpack[TextFields]) -> ParsedExports:
    """Return parsed exports of ``text_export(**fields)``."""
    return parse_exports(db, text=text_export(**fields))


def make_deck(
    session: Session,
    db: CardDatabase,
    name: str,
    link: str | None = None,
    decklist: DeckList | None = None,
) -> int:
    """Save a deck of ``text_export()``'s cards (all main); return its id."""
    decklist = decklist or DeckList(
        DORINTHEA,
        db,
        main={SINK: 3, STEELBLADE: 2, BLOOD: 2, HALA: 1},
        default_loadout={TALISHAR: 1, PARRY: 1},
    )
    deck = create_deck(
        session,
        name=name,
        deck_format=Format.CC,
        decklist=decklist,
        card_db_version="v0",
    )
    if link is not None:
        set_link(session, deck, link)
    session.commit()
    assert deck.id is not None
    return deck.id


def sync_into(
    session: Session, db: CardDatabase, parsed: ParsedExports, target: SyncTarget
) -> sync.SyncResult:
    """Stage and confirm a sync, then commit."""
    result = confirm_sync(session, stage_sync(session, db, parsed, target))
    session.commit()
    return result


def deck_rows(session: Session) -> list[Deck]:
    return list(session.exec(select(Deck)).all())


def version_count(session: Session) -> int:
    return len(session.exec(select(DeckVersion)).all())


def links(session: Session) -> dict[str, str | None]:
    return {deck.name: deck.fabrary_link for deck in deck_rows(session)}


# --- Target -----------------------------------------------------------------


def test_sync_target(session: Session, db: CardDatabase) -> None:
    """Each unambiguous case, no deck open and no match, open vs linked, a fork."""
    with_link = text_parsed(db)
    without_link = text_parsed(db, link=None)
    pdf_only = pdf_parsed()

    # Nothing saved: simply a new deck.
    assert pick_target(session, with_link, None) == NEW_DECK
    assert pick_target(session, pdf_only, None) == NEW_DECK

    alpha = make_deck(session, db, "Alpha")
    beta = make_deck(session, db, "beta", link=OTHER_LINK)

    # No deck open and no deck holds the link (or there is none): choose.
    expected = DeckChoice(
        ChoiceReason.NO_MATCH,
        (
            TargetOption(OptionKind.NEW, NEW_DECK),
            TargetOption(OptionKind.SAVED, SyncTarget(alpha), "Alpha"),
            TargetOption(OptionKind.SAVED, SyncTarget(beta), "beta"),
        ),
    )
    assert pick_target(session, with_link, None) == expected
    assert pick_target(session, without_link, None) == expected
    assert pick_target(session, pdf_only, None) == expected

    # A deck open and the export has no link: the open deck.
    assert pick_target(session, pdf_only, beta) == SyncTarget(beta)
    assert pick_target(session, without_link, beta) == SyncTarget(beta)
    # The open deck has no link and no deck holds the export's: the open deck.
    assert pick_target(session, with_link, alpha) == SyncTarget(alpha)
    # A fork: the open deck has another link, no deck holds the export's.
    assert pick_target(session, with_link, beta) == DeckChoice(
        ChoiceReason.FORK,
        (
            TargetOption(OptionKind.OPEN, SyncTarget(beta), "beta"),
            TargetOption(OptionKind.NEW, NEW_DECK),
        ),
    )

    gamma = make_deck(session, db, "Gamma", link=LINK)
    # The export's link is the open deck's: the open deck.
    assert pick_target(session, with_link, gamma) == SyncTarget(gamma)
    # No deck open and a saved deck holds the link: that deck.
    assert pick_target(session, with_link, None) == SyncTarget(gamma)
    # Open deck vs the deck holding the link (open with no link or another).
    for open_id, name in ((alpha, "Alpha"), (beta, "beta")):
        assert pick_target(session, with_link, open_id) == DeckChoice(
            ChoiceReason.LINK_ELSEWHERE,
            (
                TargetOption(OptionKind.OPEN, SyncTarget(open_id), name),
                TargetOption(OptionKind.LINKED, SyncTarget(gamma), "Gamma"),
                TargetOption(OptionKind.NEW, NEW_DECK),
            ),
        )


def test_sync_target_unknown_open_deck(session: Session, db: CardDatabase) -> None:
    with pytest.raises(StaleSyncError, match="open deck"):
        pick_target(session, text_parsed(db), 42)


def test_choice_labels_and_messages() -> None:
    option = TargetOption(OptionKind.LINKED, SyncTarget(3), "Gamma")
    assert option.label == "Update Gamma (holds the export's Fabrary link)"
    assert TargetOption(OptionKind.NEW, NEW_DECK).label == "New deck"
    assert TargetOption(OptionKind.OPEN, SyncTarget(1), "A").label == (
        "Update A (the open deck)"
    )
    assert TargetOption(OptionKind.SAVED, SyncTarget(1), "A").label == "Update A"
    assert NEW_DECK.is_new
    assert not SyncTarget(1).is_new
    for reason in ChoiceReason:
        assert DeckChoice(reason, ()).message


@pytest.mark.parametrize(
    ("kind", "target", "name"),
    [
        (OptionKind.NEW, SyncTarget(1), None),
        (OptionKind.OPEN, NEW_DECK, None),
        (OptionKind.SAVED, SyncTarget(1), None),
        (OptionKind.NEW, NEW_DECK, "A"),
    ],
)
def test_target_option_rejects_mismatches(
    kind: OptionKind, target: SyncTarget, name: str | None
) -> None:
    with pytest.raises(ValueError, match="option"):
        TargetOption(kind, target, name)


# --- Stage ------------------------------------------------------------------


def test_nothing_saved_until_confirm(session: Session, db: CardDatabase) -> None:
    staged = stage_sync(session, db, text_parsed(db, name="New"), NEW_DECK)
    assert staged.is_new
    assert not deck_rows(session)
    assert not session.new
    assert not session.dirty

    deck_id = make_deck(session, db, "Old", link=OTHER_LINK)
    cards = DECK_CARDS.replace("3x Sink", "2x Sink")
    staged = stage_sync(
        session, db, text_parsed(db, name="Renamed", cards=cards), SyncTarget(deck_id)
    )
    assert staged.diff.count_changed
    assert not session.new
    assert not session.dirty
    session.commit()
    assert version_count(session) == 1
    deck = get_deck(session, deck_id)
    assert (deck.name, deck.fabrary_link) == ("Old", OTHER_LINK)
    assert latest_version(session, deck, db).main[SINK] == 3

    result = confirm_sync(session, staged)
    session.commit()
    assert version_count(session) == 2
    deck = get_deck(session, deck_id)
    assert (deck.name, deck.fabrary_link) == ("Renamed", LINK)
    assert deck.card_db_version == VERSION
    assert latest_version(session, deck, db).main[SINK] == 2
    assert (result.deck_id, result.link_note) == (deck_id, None)


def test_new_deck_from_text(session: Session, db: CardDatabase) -> None:
    """A new deck's diff lists every card as added; turn order default SECOND."""
    staged = stage_sync(session, db, text_parsed(db), NEW_DECK)
    assert staged.diff.hero_changed is None
    assert {change.key for change in staged.diff.added} == {
        SINK,
        STEELBLADE,
        BLOOD,
        HALA,
        TALISHAR,
        PARRY,
    }
    assert not staged.diff.cut
    assert (staged.name_change, staged.format_change) == (None, None)
    assert staged.deck_changes() == ()
    assert staged.link_change == LinkChange(LINK)
    result = sync_into(session, db, text_parsed(db), NEW_DECK)
    deck = get_deck(session, result.deck_id)
    assert (deck.name, deck.format, deck.fabrary_link) == ("Test deck", Format.CC, LINK)
    assert deck.card_db_version == VERSION
    assert deck.turn_order_default.name == "SECOND"
    assert latest_version(session, deck, db) == staged.decklist


def test_pdf_sync_proposes_split(session: Session, db: CardDatabase) -> None:
    """A PDF re-infers the split; the moves are staged, applied on confirm."""
    deck_id = make_deck(session, db, "My deck", link=LINK)
    staged = stage_sync(session, db, pdf_parsed(SINK_SIDE), SyncTarget(deck_id))
    assert staged.diff.moves == (Move(SINK, MAIN, SIDE, 1),)
    assert not staged.diff.added
    assert not staged.diff.count_changed
    assert staged.diff.human_summary() == (
        "Sink Below (red): 1 copy moved from main to sideboard",
    )
    assert staged.link_change is None
    assert latest_version(session, get_deck(session, deck_id), db).main[SINK] == 3

    confirm_sync(session, staged)
    session.commit()
    deck = get_deck(session, deck_id)
    stored = latest_version(session, deck, db)
    assert (stored.main[SINK], stored.side_cards[SINK]) == (2, 1)
    assert deck.fabrary_link == LINK


def test_text_sync_carries_the_split_over(session: Session, db: CardDatabase) -> None:
    deck_id = make_deck(session, db, "My deck", link=LINK)
    sync_into(session, db, pdf_parsed(SINK_SIDE), SyncTarget(deck_id))
    staged = stage_sync(session, db, text_parsed(db), SyncTarget(deck_id))
    assert staged.diff.is_empty
    assert staged.decklist.side_cards == Counter({SINK: 1})


def test_pdf_only_sync_keeps_the_name(session: Session, db: CardDatabase) -> None:
    deck_id = make_deck(session, db, "My deck", link=LINK)
    staged = stage_sync(session, db, pdf_parsed(SINK_SIDE), SyncTarget(deck_id))
    assert (staged.name, staged.format) == ("My deck", Format.CC)
    assert (staged.name_change, staged.format_change) == (None, None)
    confirm_sync(session, staged)
    session.commit()
    assert get_deck(session, deck_id).name == "My deck"


def test_pdf_only_sync_format(session: Session, db: CardDatabase) -> None:
    """The PDF has no format: kept, unless the hero changes (then inferred)."""
    deck_id = make_deck(session, db, "My deck")
    update_deck(session, get_deck(session, deck_id), deck_format=Format.SAGE)
    session.commit()
    staged = stage_sync(session, db, pdf_parsed(), SyncTarget(deck_id))
    assert (staged.format, staged.format_change) == (Format.SAGE, None)
    staged = stage_sync(session, db, pdf_parsed(hero=GRAVY.name), SyncTarget(deck_id))
    assert staged.format_change == (Format.SAGE, Format.CC)
    assert (staged.name_change, staged.hero_change) == (None, (DORINTHEA, GRAVY))


def test_pdf_only_new_deck_is_named_after_the_hero(
    session: Session, db: CardDatabase
) -> None:
    staged = stage_sync(session, db, pdf_parsed(), NEW_DECK)
    assert (staged.name, staged.format) == ("Dorinthea Ironsong", Format.CC)
    assert staged.link_change is None
    result = confirm_sync(session, staged)
    assert get_deck(session, result.deck_id).fabrary_link is None


def test_name_hero_and_format_changes_staged_then_applied(
    session: Session, db: CardDatabase
) -> None:
    deck_id = make_deck(session, db, "My deck", link=LINK)
    parsed = text_parsed(
        db, name="Gravy deck", hero=GRAVY.name, fmt="Silver Age", link=LINK
    )
    staged = stage_sync(session, db, parsed, SyncTarget(deck_id))
    assert staged.name_change == ("My deck", "Gravy deck")
    assert staged.format_change == (Format.CC, Format.SAGE)
    assert staged.hero_change == (DORINTHEA, GRAVY)
    assert staged.deck_changes() == (
        "Name changed from My deck to Gravy deck",
        "Format changed from Classic Constructed to Silver Age",
    )
    assert staged.diff.human_summary()[0] == (
        "Hero changed from Dorinthea Ironsong to Gravy Bones, Shipwrecked Looter"
    )
    session.commit()
    deck = get_deck(session, deck_id)
    assert (deck.name, deck.format, deck.hero_key) == ("My deck", Format.CC, DORINTHEA)

    confirm_sync(session, staged)
    session.commit()
    deck = get_deck(session, deck_id)
    assert (deck.name, deck.format, deck.hero_key) == ("Gravy deck", Format.SAGE, GRAVY)
    assert latest_version(session, deck, db).hero == GRAVY


def test_split_notes_filtered(session: Session, db: CardDatabase) -> None:
    """Text-sync notes repeat the diff and are dropped; PDF size notes stay."""
    deck_id = make_deck(session, db, "My deck")
    cards = DECK_CARDS.replace("3x Sink", "2x Sink") + "\n1x Ball Lightning (red)"
    staged = stage_sync(session, db, text_parsed(db, cards=cards), SyncTarget(deck_id))
    assert staged.diff.added
    assert staged.diff.count_changed
    assert staged.split_notes == ()

    unused = stage_sync(
        session, db, pdf_parsed(matchup("Aggro", 7, (1, SINK), (-1, BLOOD))), NEW_DECK
    )
    assert unused.split_notes == ()
    gap = matchup("Aggro", 6, (1, SINK), (-1, BLOOD))
    staged = stage_sync(session, db, pdf_parsed(gap), NEW_DECK)
    assert [note.kind for note in staged.split_notes] == [
        SplitNoteKind.UNUSED_SIDEBOARD
    ]
    mismatch = (gap, matchup("Control", 7))
    staged = stage_sync(session, db, pdf_parsed(*mismatch), NEW_DECK)
    assert [note.kind for note in staged.split_notes] == [SplitNoteKind.SIZE_MISMATCH]


def test_import_warnings_kept(session: Session, db: CardDatabase) -> None:
    cards = DECK_CARDS + "\n1x Hala Goldenhelm"
    staged = stage_sync(session, db, text_parsed(db, cards=cards), NEW_DECK)
    assert staged.warnings
    assert staged.decklist.main[HALA] == 2


def test_stage_needs_a_versioned_card_db(
    session: Session, db: CardDatabase, card_db: CardDatabase
) -> None:
    with pytest.raises(ValueError, match="no version"):
        stage_sync(session, card_db, text_parsed(db), NEW_DECK)


def test_stage_of_a_deleted_deck_is_stale(session: Session, db: CardDatabase) -> None:
    with pytest.raises(StaleSyncError, match="no longer exists"):
        stage_sync(session, db, text_parsed(db), SyncTarget(42))


def test_stage_when_the_saved_version_no_longer_fits(
    session: Session, db: CardDatabase
) -> None:
    extra = CardKey("Sink Below Again", Pitch.RED)
    copy: Card = db.get(SINK).model_copy(update={"key": extra})
    bigger = CardDatabase({**{c.key: c for c in db}, extra: copy}, version="v0")
    decklist = DeckList(DORINTHEA, bigger, main={extra: 1})
    deck_id = make_deck(session, bigger, "Old", decklist=decklist)
    with pytest.raises(SyncError, match="no longer fits the card data sample-1"):
        stage_sync(session, db, text_parsed(db), SyncTarget(deck_id))


def test_staged_sync_is_immutable(session: Session, db: CardDatabase) -> None:
    staged = stage_sync(session, db, text_parsed(db), NEW_DECK)
    assert isinstance(staged, StagedSync)
    for value, attr in ((staged, "name"), (staged, "is_new"), (NEW_DECK, "is_new")):
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(value, attr, None)
    assert hash(staged) == hash(stage_sync(session, db, text_parsed(db), NEW_DECK))


# --- Link rule ----------------------------------------------------------------


def test_link_rule(session: Session, db: CardDatabase) -> None:
    """Updating X moves the link from Y; a new deck takes it; X's own is replaced."""
    x_id = make_deck(session, db, "X")
    y_id = make_deck(session, db, "Y", link=LINK)
    parsed = text_parsed(db, name="X")

    # Updating X moves the link from Y (open deck X, user picks X).
    choice = pick_target(session, parsed, x_id)
    assert isinstance(choice, DeckChoice)
    target = choice.options[0].target
    staged = stage_sync(session, db, parsed, target)
    assert staged.link_change == LinkChange(LINK, None, DeckRef(y_id, "Y"))
    note = (
        "Y loses the Fabrary link 01ARZ3NDEKTSV4RRFFQ69G5FAV: the synced deck takes it."
    )
    assert staged.deck_changes()[0] == f"Fabrary link set to {LINK}"
    assert staged.deck_changes()[1].startswith(note)
    result = confirm_sync(session, staged)
    session.commit()
    assert result.link_change == staged.link_change
    assert result.link_note is not None
    assert result.link_note.startswith(note)
    assert links(session) == {"X": LINK, "Y": None}
    y = get_deck(session, y_id)
    assert (y.name, y.format) == ("Y", Format.CC)
    assert version_count(session) == 3

    # A new deck takes the link from X (open deck Y, user picks "new deck").
    choice = pick_target(session, text_parsed(db, name="Z"), y_id)
    assert isinstance(choice, DeckChoice)
    assert choice.options[-1].kind is OptionKind.NEW
    staged = stage_sync(session, db, text_parsed(db, name="Z"), NEW_DECK)
    assert staged.link_change == LinkChange(LINK, None, DeckRef(x_id, "X"))
    result = confirm_sync(session, staged)
    session.commit()
    assert links(session) == {"X": None, "Y": None, "Z": LINK}
    assert result.link_change is not None
    assert result.link_change.taken_from == DeckRef(x_id, "X")

    # A moved link replaces X's own link.
    set_link(session, get_deck(session, x_id), OTHER_LINK)
    session.commit()
    staged = stage_sync(session, db, text_parsed(db, name="X"), SyncTarget(x_id))
    z_id = result.deck_id
    assert staged.link_change == LinkChange(LINK, OTHER_LINK, DeckRef(z_id, "Z"))
    assert staged.deck_changes()[0] == (
        f"Fabrary link changed from {OTHER_LINK} to {LINK}"
    )
    confirm_sync(session, staged)
    session.commit()
    assert links(session) == {"X": LINK, "Y": None, "Z": None}


def test_no_link_change_without_a_link_or_when_held(
    session: Session, db: CardDatabase
) -> None:
    deck_id = make_deck(session, db, "X", link=OTHER_LINK)
    for parsed in (pdf_parsed(), text_parsed(db, name="X", link=None)):
        staged = stage_sync(session, db, parsed, SyncTarget(deck_id))
        assert staged.link_change is None
        assert confirm_sync(session, staged).link_change is None
        session.commit()
        assert links(session) == {"X": OTHER_LINK}
    staged = stage_sync(
        session, db, text_parsed(db, name="X", link=OTHER_LINK), SyncTarget(deck_id)
    )
    assert staged.link_holder == DeckRef(deck_id, "X")
    assert staged.link_change is None


# --- Confirm checks ---------------------------------------------------------


def test_stale_stage_refused(session: Session, db: CardDatabase) -> None:
    """A newer version, a changed deck, a moved link or a deleted deck."""
    deck_id = make_deck(session, db, "X")
    target = SyncTarget(deck_id)

    first = stage_sync(session, db, text_parsed(db, name="X"), target)
    second = stage_sync(session, db, pdf_parsed(SINK_SIDE), target)
    confirm_sync(session, second)
    session.commit()
    with pytest.raises(StaleSyncError, match="changed since"):
        confirm_sync(session, first)
    session.rollback()

    staged = stage_sync(session, db, pdf_parsed(), target)
    update_deck(session, get_deck(session, deck_id), name="Renamed")
    session.commit()
    with pytest.raises(StaleSyncError, match="changed since"):
        confirm_sync(session, staged)
    session.rollback()

    new = stage_sync(session, db, text_parsed(db, link=THIRD_LINK), NEW_DECK)
    set_link(session, get_deck(session, deck_id), THIRD_LINK)
    session.commit()
    with pytest.raises(StaleSyncError, match="link"):
        confirm_sync(session, new)
    session.rollback()

    staged = stage_sync(session, db, pdf_parsed(), target)
    session.delete(get_deck(session, deck_id))
    session.commit()
    with pytest.raises(StaleSyncError, match="no longer exists"):
        confirm_sync(session, staged)


def test_split_correction(session: Session, db: CardDatabase) -> None:
    deck_id = make_deck(session, db, "X")
    staged = stage_sync(session, db, pdf_parsed(SINK_SIDE), SyncTarget(deck_id))
    corrected = DeckList(
        DORINTHEA,
        db,
        main={SINK: 2, STEELBLADE: 1, BLOOD: 2, HALA: 1},
        side_cards={SINK: 1, STEELBLADE: 1},
        default_loadout={TALISHAR: 1},
        side_equipment={PARRY: 1},
    )
    confirm_sync(session, staged, decklist=corrected)
    session.commit()
    assert latest_version(session, get_deck(session, deck_id), db) == corrected


ALL_MAIN = {SINK: 3, STEELBLADE: 2, BLOOD: 2, HALA: 1}
WEAPONS = {TALISHAR: 1, PARRY: 1}


type Correction = tuple[CardKey, dict[CardKey, int], dict[CardKey, int]]
"""A corrected decklist: hero, main deck cards, main equipment."""


@pytest.mark.parametrize(
    ("correction", "match"),
    [
        ((DORINTHEA, {**ALL_MAIN, HALA: 0}, WEAPONS), "Hala Goldenhelm: 0 deck cards"),
        ((DORINTHEA, {**ALL_MAIN, HALA: 2}, WEAPONS), "Hala Goldenhelm: 2 deck cards"),
        ((DORINTHEA, ALL_MAIN, {TALISHAR: 1}), "Parry Blade: 0 equipment"),
        ((GRAVY, ALL_MAIN, WEAPONS), "hero"),
    ],
)
def test_bad_split_correction_refused(
    session: Session, db: CardDatabase, correction: Correction, match: str
) -> None:
    deck_id = make_deck(session, db, "X")
    staged = stage_sync(session, db, pdf_parsed(), SyncTarget(deck_id))
    hero, main, equipment = correction
    main = {key: count for key, count in main.items() if count}
    bad = DeckList(hero, db, main=main, default_loadout=equipment)
    with pytest.raises(SyncError, match=match):
        confirm_sync(session, staged, decklist=bad)
    assert not session.new
    assert not session.dirty
    assert version_count(session) == 1


def test_default_loadout_passed_through(session: Session, db: CardDatabase) -> None:
    """Talishar (2H) + Parry Blade overflow the hands: the user picks."""
    staged = stage_sync(session, db, text_parsed(db), NEW_DECK)
    assert isinstance(staged.loadout, NeedsChoice)
    assert staged.stored_choice is None
    result = confirm_sync(session, staged, loadout_choice={PARRY: 1})
    session.commit()
    deck = get_deck(session, result.deck_id)
    assert decode_choice(deck.default_loadout_choice) == Counter({PARRY: 1})

    staged = stage_sync(session, db, text_parsed(db), SyncTarget(result.deck_id))
    assert staged.stored_choice == ((PARRY, 1),)
    assert isinstance(staged.loadout, DerivedLoadout)
    assert staged.loadout.loadout.hands == (PARRY,)
    assert staged.loadout.spares == (TALISHAR,)
    confirm_sync(session, staged)
    session.commit()
    deck = get_deck(session, result.deck_id)
    assert decode_choice(deck.default_loadout_choice) == Counter({PARRY: 1})


@pytest.mark.parametrize("choice", [{HALA: 1}, {PARRY: 2}, {PARRY: 0}])
def test_bad_loadout_choice_refused(
    session: Session, db: CardDatabase, choice: dict[CardKey, int]
) -> None:
    staged = stage_sync(session, db, text_parsed(db), NEW_DECK)
    with pytest.raises(SyncError, match="main-deck equipment"):
        confirm_sync(session, staged, loadout_choice=choice)
    assert not deck_rows(session)


def test_rollback_leaves_nothing(
    session: Session, db: CardDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failure after the first writes: the caller's rollback undoes them all."""
    deck_id = make_deck(session, db, "X")
    make_deck(session, db, "Y", link=LINK)

    def broken(*args: object) -> None:
        msg = "disk full"
        raise RuntimeError(msg)

    monkeypatch.setattr(sync, "set_link", broken)
    parsed = text_parsed(db, name="Renamed")
    for target in (SyncTarget(deck_id), NEW_DECK):
        staged = stage_sync(session, db, parsed, target)
        with pytest.raises(RuntimeError, match="disk full"):
            confirm_sync(session, staged)
        session.rollback()
        assert sorted(links(session).items()) == [("X", None), ("Y", LINK)]
        assert version_count(session) == 2
    assert get_deck(session, deck_id).card_db_version == "v0"


# --- Real exports (pinned card data) ----------------------------------------


@pytest.mark.slow
def test_pdf_sync_proposes_split_deck1(
    session: Session, pinned_card_db: CardDatabase
) -> None:
    """Deck 1's text import is all main; its PDF moves the true sideboard."""
    db = pinned_card_db
    text = (FABRARY_DIR / "deck1.txt").read_text(encoding="utf-8")
    result = sync_into(session, db, parse_exports(db, text=text), NEW_DECK)
    pdf = parse_exports(db, pdf=FABRARY_DIR / "deck1.pdf")
    target = pick_target(session, pdf, result.deck_id)
    assert isinstance(target, SyncTarget)
    assert target.deck_id == result.deck_id
    staged = stage_sync(session, db, pdf, target)

    data = json.loads((FABRARY_DIR / "deck1_split.json").read_text(encoding="utf-8"))
    side = {
        CardKey(str(row["name"]), Pitch(int(row["pitch"]))): int(row["side"])
        for row in data["cards"]
        if int(row["side"])
    }
    assert {move.key: move.count for move in staged.diff.moves} == side
    assert not staged.diff.added
    assert not staged.diff.cut
    assert not staged.diff.count_changed
    assert staged.name_change is None
    assert staged.link_change is None
    assert all(
        note.kind in {SplitNoteKind.UNUSED_SIDEBOARD, SplitNoteKind.SIZE_MISMATCH}
        for note in staged.split_notes
    )
    confirm_sync(session, staged)
    session.commit()
    deck = get_deck(session, result.deck_id)
    assert latest_version(session, deck, db).sideboard == Counter(side)
    assert deck.card_db_version == db.version
