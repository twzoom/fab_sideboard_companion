"""Tests for the sync service: target pick, stage, confirm."""

import dataclasses
import json
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, TypedDict, Unpack

import pytest
from sqlmodel import Session, select

from fab_sideboard_companion.cards.database import CardDatabase
from fab_sideboard_companion.changes import sync_confirm
from fab_sideboard_companion.changes.diff import Move
from fab_sideboard_companion.changes.sync_confirm import confirm_sync
from fab_sideboard_companion.changes.sync_stage import (
    FormatNeededError,
    LinkChange,
    StagedSync,
    StaleSyncError,
    SyncError,
    stage_hero_change,
    stage_sync,
)
from fab_sideboard_companion.changes.sync_target import (
    NEW_DECK,
    ChoiceReason,
    DeckChoice,
    DeckRef,
    HeroMismatch,
    OptionKind,
    SyncTarget,
    TargetOption,
    pick_target,
)
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList, DeckZone
from fab_sideboard_companion.domain.enums import EquipZone, Format, PdfSplitMode, Pitch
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
from fab_sideboard_companion.store import repo
from fab_sideboard_companion.store.models import Deck, DeckVersion, decode_choice
from fab_sideboard_companion.store.repo import (
    create_deck,
    delete_deck,
    get_deck,
    latest_version,
    latest_version_id,
    set_fabrary_name,
    set_link,
    set_loadout_choice,
    set_modular_zones,
    set_pdf_split_mode,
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
    arena: str


TWO_WEAPONS = """1x Talishar, the Lost Prince
1x Parry Blade"""
"""Arena cards that overflow Dorinthea's hands (a 2H and a 1H weapon)."""


def text_export(**fields: Unpack[TextFields]) -> str:
    """Return a card list txt of sample cards: Talishar and 8 deck cards."""
    name = fields.get("name", "Test deck")
    hero = fields.get("hero", "Dorinthea Ironsong")
    fmt = fields.get("fmt", "Classic Constructed")
    link = fields.get("link", LINK)
    cards = fields.get("cards", DECK_CARDS)
    arena = fields.get("arena", "1x Talishar, the Lost Prince")
    footer = (
        ""
        if link is None
        else f"\nSee the full deck @ https://fabrary.net/decks/{link}\n"
    )
    return f"""Name: {name}
Hero: {hero}
Format: {fmt}

Arena cards
{arena}

Deck cards
{cards}
{footer}"""


SHEET: list[tuple[int, str, SheetColumn]] = [
    (1, "Talishar, the Lost Prince", SheetColumn.EQUIPMENT),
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


def pdf_parsed(
    *matchups: FabraryMatchup,
    hero: str = DORINTHEA.name,
    sheet: list[tuple[int, str, SheetColumn]] | None = None,
) -> ParsedExports:
    """Return parsed exports of only a decklist registration pdf of ``sheet`` (``SHEET``) with the matchups."""
    lines = tuple(
        PdfCardLine(name=name, count=count, column=column, page=1, line=number)
        for number, (count, name, column) in enumerate(sheet or SHEET, start=1)
    )
    pdf = FabraryPdfExport(hero=hero, lines=lines, matchups=matchups)
    return ParsedExports(
        text=None,
        pdf=pdf,
        hero=hero,
        deck_link=None,
        hero_key=CardKey(hero),
        format=None,
        format_options=(Format.CC, Format.LL),
    )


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
        default_loadout={TALISHAR: 1},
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


def name_at_fabrary(session: Session, deck_id: int, name: str) -> int:
    """Give the deck a Fabrary name; return its id."""
    set_fabrary_name(session, get_deck(session, deck_id), name)
    session.commit()
    return deck_id


def stamp(session: Session, deck_id: int, day: int) -> None:
    """Set a deck's ``modified_at`` to 2026-02-``day`` (order of link matches)."""
    get_deck(session, deck_id).modified_at = datetime(2026, 2, day, tzinfo=UTC)
    session.commit()


def sync_into(
    session: Session, db: CardDatabase, parsed: ParsedExports, target: SyncTarget
) -> sync_confirm.SyncResult:
    """Stage and confirm a sync, then commit."""
    result = confirm_sync(session, db, stage_sync(session, db, parsed, target))
    session.commit()
    return result


def first_pick(needs: NeedsChoice) -> dict[CardKey, int]:
    """Return a loadout choice: the fixed items plus each conflict's first one."""
    picks = Counter(needs.fixed)
    picks.update(option.candidates[0] for option in needs.options)
    return dict(picks)


def deck_rows(session: Session) -> list[Deck]:
    return list(session.exec(select(Deck)).all())


def version_count(session: Session) -> int:
    return len(session.exec(select(DeckVersion)).all())


def links(session: Session) -> dict[str, str | None]:
    return {deck.name: deck.fabrary_link for deck in deck_rows(session)}


# --- Target -----------------------------------------------------------------

GRAVY_LIST = {SINK: 3, STEELBLADE: 2, BLOOD: 2, HALA: 1}


def make_gravy_deck(session: Session, db: CardDatabase, name: str) -> int:
    """Save a Gravy Bones deck (another hero than the exports'); return its id."""
    return make_deck(session, db, name, decklist=DeckList(GRAVY, db, main=GRAVY_LIST))


def saved(deck_id: int, name: str, fmt: Format = Format.CC) -> TargetOption:
    """Return a saved-deck option with a fixed time (for tests without a store)."""
    at = datetime(2026, 1, 1, tzinfo=UTC)
    return TargetOption(
        OptionKind.SAVED, SyncTarget(deck_id), name, fmt, modified_at=at
    )


def saved_deck(
    session: Session, deck_id: int, *, link_match: bool = False
) -> TargetOption:
    """Return the option ``pick_target`` builds for the stored deck."""
    deck = get_deck(session, deck_id)
    return TargetOption(
        OptionKind.SAVED,
        SyncTarget(deck_id),
        deck.name,
        deck.format,
        link_match=link_match,
        modified_at=deck.modified_at,
    )


NEW_OPTION = TargetOption(OptionKind.NEW, NEW_DECK)


def test_sync_target(session: Session, db: CardDatabase) -> None:
    """A link match, nothing saved, or new deck vs a same-hero (same-format) deck."""
    with_link = text_parsed(db)
    without_link = text_parsed(db, link=None)
    pdf_only = pdf_parsed()

    # Nothing saved: simply a new deck (an open deck id changes nothing).
    assert pick_target(session, with_link) == NEW_DECK
    assert pick_target(session, pdf_only, 42) == NEW_DECK

    alpha = make_deck(session, db, "Alpha")
    beta = make_deck(session, db, "beta", link=OTHER_LINK)
    sage = make_deck(session, db, "Silver")
    update_deck(session, get_deck(session, sage), deck_format=Format.SAGE)
    session.commit()
    make_gravy_deck(session, db, "Gravy")

    # No deck holds the link (or there is none): new deck or a deck with the
    # hero and the card list txt's format (beta's own link doesn't matter).
    options = (NEW_OPTION, saved_deck(session, beta), saved_deck(session, alpha))
    no_match = DeckChoice(ChoiceReason.NO_MATCH, options)
    assert pick_target(session, with_link) == no_match
    assert "link" in no_match.message
    assert no_match.deck_options == options[1:]
    no_link = DeckChoice(ChoiceReason.NO_LINK, options)
    assert pick_target(session, without_link) == no_link
    assert no_link.message == (
        "The export has no Fabrary link, so it can't be matched to a saved deck."
    )
    sage_text = text_parsed(db, fmt="Silver Age")
    assert pick_target(session, sage_text) == DeckChoice(
        ChoiceReason.NO_MATCH, (NEW_OPTION, saved_deck(session, sage))
    )

    # decklist registration pdf only: it states no format, so every deck with the hero is listed.
    assert pick_target(session, pdf_only) == DeckChoice(
        ChoiceReason.NO_LINK, (NEW_OPTION, saved_deck(session, sage), *options[1:])
    )

    # No deck with the hero: the only answer is "new deck", still asked.
    kano = text_parsed(db, hero="Kano", fmt="Silver Age", link=None)
    only_new = pick_target(session, kano)
    assert only_new == DeckChoice(ChoiceReason.NO_LINK, (NEW_OPTION,))
    assert isinstance(only_new, DeckChoice)
    assert only_new.deck_options == ()

    # A saved deck holds the link: that deck, whatever is open, even when the
    # card list txt states another format (a staged format change).
    gamma = make_deck(session, db, "Gamma", link=LINK)
    assert pick_target(session, with_link) == SyncTarget(gamma)
    assert pick_target(session, with_link, alpha) == SyncTarget(gamma)
    assert pick_target(session, sage_text, sage) == SyncTarget(gamma)


def test_open_deck_only_preselects(session: Session, db: CardDatabase) -> None:
    """The open deck is preselected when it is an option; it never decides."""
    alpha = make_deck(session, db, "Alpha")
    beta = make_deck(session, db, "Beta")
    gravy = make_gravy_deck(session, db, "Gravy")
    for parsed in (pdf_parsed(), text_parsed(db)):
        choice = pick_target(session, parsed, beta)
        assert isinstance(choice, DeckChoice)
        assert choice.preselected == SyncTarget(beta)
        assert choice.options == (
            NEW_OPTION,
            saved_deck(session, beta),
            saved_deck(session, alpha),
        )
        for not_an_option in (None, gravy, 42):
            choice = pick_target(session, parsed, not_an_option)
            assert isinstance(choice, DeckChoice)
            assert choice.preselected is None


def test_link_match_with_another_hero_asks_for_a_new_deck(
    session: Session, db: CardDatabase
) -> None:
    """No hero swap on sync (owner decision 2026-11-13): only "new deck"."""
    deck_id = make_deck(session, db, "Dori", link=LINK)
    make_gravy_deck(session, db, "Gravy")  # same hero as the export: not offered
    parsed = text_parsed(db, hero=GRAVY.name)
    mismatch = HeroMismatch(DeckRef(deck_id, "Dori"), DORINTHEA, GRAVY)
    choice = pick_target(session, parsed, deck_id)
    assert choice == DeckChoice(
        ChoiceReason.LINK_OTHER_HERO, (NEW_OPTION,), hero_mismatch=mismatch
    )
    assert isinstance(choice, DeckChoice)
    assert choice.deck_options == ()
    assert choice.message == (
        "The export's Fabrary link belongs to Dori, a Dorinthea Ironsong deck, "
        "but the export's hero is Gravy Bones, Shipwrecked Looter. A sync can't "
        "change a deck's hero: import it as a new deck. The new deck takes the "
        "link; Dori is not changed."
    )
    # "Import as a new deck": the new deck takes the link by the link rule.
    staged = stage_sync(session, db, parsed, choice.options[0].target)
    assert staged.link_change == LinkChange(LINK)
    assert staged.link_warning is None  # a new deck replaces no link of its own
    result = confirm_sync(session, db, staged)
    session.commit()
    assert links(session) == {"Dori": LINK, "Gravy": None, "Test deck": LINK}
    assert get_deck(session, result.deck_id).hero_key == GRAVY
    dori = get_deck(session, deck_id)
    assert (dori.name, dori.hero_key) == ("Dori", DORINTHEA)
    assert version_count(session) == 3


def test_choice_labels_and_messages() -> None:
    assert NEW_OPTION.label == "New deck"
    assert saved(1, "A").label == "A (Classic Constructed)"
    assert saved(1, "A", Format.SAGE).label == "A (Silver Age)"
    assert NEW_DECK.is_new
    assert not SyncTarget(1).is_new
    for reason in (ChoiceReason.NO_MATCH, ChoiceReason.NO_LINK):
        assert DeckChoice(reason, ()).message


def test_preselected_must_be_a_saved_deck_option() -> None:
    options = (NEW_OPTION, saved(1, "A"))
    assert DeckChoice(ChoiceReason.NO_LINK, options, SyncTarget(1)).preselected
    for preselected in (SyncTarget(2), NEW_DECK):
        with pytest.raises(ValueError, match="not a saved-deck option"):
            DeckChoice(ChoiceReason.NO_LINK, options, preselected)


def test_hero_mismatch_only_with_its_reason() -> None:
    mismatch = HeroMismatch(DeckRef(1, "A"), DORINTHEA, GRAVY)
    other = ChoiceReason.LINK_OTHER_HERO
    with pytest.raises(ValueError, match="exactly for LINK_OTHER_HERO"):
        DeckChoice(other, (NEW_OPTION,))
    with pytest.raises(ValueError, match="exactly for LINK_OTHER_HERO"):
        DeckChoice(ChoiceReason.NO_LINK, (NEW_OPTION,), hero_mismatch=mismatch)
    with pytest.raises(ValueError, match='only "new deck"'):
        DeckChoice(other, (NEW_OPTION, saved(1, "A")), hero_mismatch=mismatch)


@pytest.mark.parametrize(
    ("kind", "target", "name", "fmt"),
    [
        (OptionKind.NEW, SyncTarget(1), None, None),
        (OptionKind.SAVED, NEW_DECK, None, None),
        (OptionKind.SAVED, SyncTarget(1), None, Format.CC),
        (OptionKind.SAVED, SyncTarget(1), "A", None),
        (OptionKind.NEW, NEW_DECK, "A", None),
        (OptionKind.NEW, NEW_DECK, None, Format.CC),
    ],
)
def test_target_option_rejects_mismatches(
    kind: OptionKind, target: SyncTarget, name: str | None, fmt: Format | None
) -> None:
    with pytest.raises(ValueError, match="option"):
        TargetOption(kind, target, name, fmt)


def test_saved_option_needs_a_modified_time() -> None:
    with pytest.raises(ValueError, match="modified time"):
        TargetOption(OptionKind.SAVED, SyncTarget(1), "A", Format.CC)
    with pytest.raises(ValueError, match="link match"):
        TargetOption(OptionKind.NEW, NEW_DECK, link_match=True)


def test_pick_target_single_link_match_syncs_directly(
    session: Session, db: CardDatabase
) -> None:
    make_deck(session, db, "Other")
    only = make_deck(session, db, "Only", link=LINK)
    assert pick_target(session, text_parsed(db)) == SyncTarget(only)


def test_pick_target_lists_link_matches_first_newest_first(
    session: Session, db: CardDatabase
) -> None:
    plain = make_deck(session, db, "Aaa plain")
    old = make_deck(session, db, "Old", link=LINK)
    new = make_deck(session, db, "New", link=LINK)
    sage = make_deck(session, db, "Sage", link=LINK)
    update_deck(session, get_deck(session, sage), deck_format=Format.SAGE)
    stamp(session, old, 1)
    stamp(session, new, 3)
    stamp(session, sage, 2)
    choice = pick_target(session, text_parsed(db))
    assert isinstance(choice, DeckChoice)
    assert choice.reason is ChoiceReason.LINK_MATCH
    # The Sage link match bypasses the stated-format filter.
    assert choice.options == (
        NEW_OPTION,
        saved_deck(session, new, link_match=True),
        saved_deck(session, sage, link_match=True),
        saved_deck(session, old, link_match=True),
        saved_deck(session, plain),
    )
    assert choice.message == (
        "3 saved decks have this export's Fabrary link. The most recently "
        "modified one is preselected."
    )


def test_pick_target_preselects_newest_link_match_over_open_deck(
    session: Session, db: CardDatabase
) -> None:
    open_id = make_deck(session, db, "Open")
    old = make_deck(session, db, "Old", link=LINK)
    new = make_deck(session, db, "New", link=LINK)
    stamp(session, old, 1)
    stamp(session, new, 2)
    choice = pick_target(session, text_parsed(db), open_id)
    assert isinstance(choice, DeckChoice)
    assert choice.preselected == SyncTarget(new)
    # With no link match the open deck is preselected as before.
    other = pick_target(session, text_parsed(db, link=OTHER_LINK), open_id)
    assert isinstance(other, DeckChoice)
    assert other.reason is ChoiceReason.NO_MATCH
    assert other.preselected == SyncTarget(open_id)


def test_pick_target_link_only_other_hero(session: Session, db: CardDatabase) -> None:
    older = make_gravy_deck(session, db, "Older")
    newer = make_gravy_deck(session, db, "Newer")
    for deck_id, link in ((older, LINK), (newer, LINK)):
        set_link(session, get_deck(session, deck_id), link)
    stamp(session, older, 1)
    stamp(session, newer, 2)
    choice = pick_target(session, text_parsed(db))
    assert isinstance(choice, DeckChoice)
    assert choice.reason is ChoiceReason.LINK_OTHER_HERO
    assert choice.options == (NEW_OPTION,)
    assert choice.hero_mismatch is not None
    assert choice.hero_mismatch.deck == DeckRef(newer, "Newer")


def test_pick_target_link_match_ignores_other_hero_decks(
    session: Session, db: CardDatabase
) -> None:
    gravy = make_gravy_deck(session, db, "Gravy")
    set_link(session, get_deck(session, gravy), LINK)
    mine = make_deck(session, db, "Mine", link=LINK)
    stamp(session, mine, 1)
    assert pick_target(session, text_parsed(db)) == SyncTarget(mine)
    second = make_deck(session, db, "Second", link=LINK)
    stamp(session, second, 9)
    choice = pick_target(session, text_parsed(db))
    assert isinstance(choice, DeckChoice)
    assert [o.target.deck_id for o in choice.deck_options] == [second, mine]


def test_pick_target_no_saved_deck_is_new_deck(
    session: Session, db: CardDatabase
) -> None:
    assert pick_target(session, text_parsed(db)) == NEW_DECK
    assert pick_target(session, pdf_parsed(), 3) == NEW_DECK


def test_link_match_choice_invariants() -> None:
    first, second = saved(1, "A"), saved(2, "B")
    first_hit = dataclasses.replace(first, link_match=True)
    second_hit = dataclasses.replace(second, link_match=True)
    reason = ChoiceReason.LINK_MATCH
    options = (NEW_OPTION, first_hit, second_hit)
    ok = DeckChoice(reason, options, first_hit.target)
    assert ok.preselected == SyncTarget(1)
    with pytest.raises(ValueError, match="preselects its first link match"):
        DeckChoice(reason, options, second_hit.target)
    with pytest.raises(ValueError, match="preselects its first link match"):
        DeckChoice(reason, options)
    with pytest.raises(ValueError, match="two or more link matches first"):
        DeckChoice(reason, (NEW_OPTION, first_hit), first_hit.target)
    with pytest.raises(ValueError, match="two or more link matches first"):
        DeckChoice(reason, (NEW_OPTION, first, first_hit, second_hit), first.target)
    with pytest.raises(ValueError, match="Only a LINK_MATCH"):
        DeckChoice(ChoiceReason.NO_MATCH, (NEW_OPTION, first_hit))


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

    result = confirm_sync(session, db, staged)
    session.commit()
    assert version_count(session) == 2
    deck = get_deck(session, deck_id)
    assert (deck.name, deck.fabrary_name) == ("Old", "Renamed")
    assert deck.fabrary_link == LINK
    assert deck.card_db_version == VERSION
    assert latest_version(session, deck, db).main[SINK] == 2
    assert result.deck_id == deck_id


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
    }
    assert not staged.diff.cut
    assert (staged.fabrary_name_change, staged.format_change) == (None, None)
    assert staged.deck_changes() == ()
    assert staged.link_change == LinkChange(LINK)
    result = sync_into(session, db, text_parsed(db), NEW_DECK)
    deck = get_deck(session, result.deck_id)
    assert (deck.name, deck.format, deck.fabrary_link) == ("Test deck", Format.CC, LINK)
    assert deck.fabrary_name == "Test deck"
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

    confirm_sync(session, db, staged)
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
    assert staged.split_mode is None
    assert staged.split_label == "Split: kept from your saved split"


CHANGED_SHEET: list[tuple[int, str, SheetColumn]] = [
    (1, "Talishar, the Lost Prince", SheetColumn.EQUIPMENT),
    (2, "Sink Below", SheetColumn.WHITE_OR_RED),
    (1, "Hala Goldenhelm", SheetColumn.WHITE_OR_RED),
    (1, "Ball Lightning", SheetColumn.WHITE_OR_RED),
    (3, "Glistening Steelblade", SheetColumn.YELLOW),
    (2, "Blood on Her Hands", SheetColumn.YELLOW),
]
"""``SHEET`` with one Sink Below less, one Steelblade more and a Ball Lightning."""

BALL = CardKey("Ball Lightning", Pitch.RED)
STEEL_SIDE = matchup("Steel", 7, (1, STEELBLADE), (-1, BLOOD))
"""Inferred: 1 Steelblade is sideboard; the size gives an UNUSED_SIDEBOARD gap."""


def test_pdf_split_mode_keep(session: Session, db: CardDatabase) -> None:
    """KEEP: a decklist registration pdf sync carries the saved split over like a card list txt sync."""
    deck_id = make_deck(session, db, "My deck", link=LINK)
    sync_into(session, db, pdf_parsed(SINK_SIDE), SyncTarget(deck_id))  # 1 Sink side
    set_pdf_split_mode(session, get_deck(session, deck_id), PdfSplitMode.KEEP)
    session.commit()

    parsed = pdf_parsed(STEEL_SIDE, sheet=CHANGED_SHEET)
    staged = stage_sync(session, db, parsed, SyncTarget(deck_id))
    assert staged.split_mode is PdfSplitMode.KEEP
    assert staged.split_label == "Split: kept from your saved split"
    # The removed Sink Below leaves the sideboard first; the added Steelblade
    # and the new Ball Lightning go to main. The matchups move nothing.
    assert staged.decklist.main == Counter(
        {SINK: 2, STEELBLADE: 3, BLOOD: 2, HALA: 1, BALL: 1}
    )
    assert not staged.decklist.side_cards
    assert not staged.diff.moves
    assert staged.split_notes == ()  # carry-over notes dropped, no size notes
    confirm_sync(session, db, staged)
    session.commit()
    stored = latest_version(session, get_deck(session, deck_id), db)
    assert stored == staged.decklist

    # INFER (the default) infers again from the same PDF and proposes moves.
    set_pdf_split_mode(session, get_deck(session, deck_id), PdfSplitMode.INFER)
    session.commit()
    staged = stage_sync(session, db, parsed, SyncTarget(deck_id))
    assert staged.split_mode is PdfSplitMode.INFER
    assert staged.split_label == "Split: inferred from Fabrary's matchups"
    assert staged.diff.moves == (Move(STEELBLADE, MAIN, SIDE, 1),)
    assert [note.kind for note in staged.split_notes] == [
        SplitNoteKind.UNUSED_SIDEBOARD
    ]


def test_pdf_without_matchups_has_its_own_label(
    session: Session, db: CardDatabase
) -> None:
    """INFER with a PDF without matchups keeps the saved split (existing deck)."""
    deck_id = make_deck(session, db, "My deck")
    sync_into(session, db, pdf_parsed(SINK_SIDE), SyncTarget(deck_id))
    staged = stage_sync(session, db, pdf_parsed(), SyncTarget(deck_id))
    assert staged.split_mode is PdfSplitMode.INFER
    assert not staged.pdf_has_matchups
    assert staged.split_label == (
        "Split: kept from your saved split (the decklist registration pdf has no matchups)"
    )
    assert not staged.diff.moves
    new = stage_sync(session, db, pdf_parsed(), NEW_DECK, fmt=Format.CC)
    assert new.split_label == (
        "Split: the decklist registration pdf has no matchups, everything in main"
    )
    with_matchups = stage_sync(
        session, db, pdf_parsed(SINK_SIDE), NEW_DECK, fmt=Format.CC
    )
    assert with_matchups.pdf_has_matchups
    text_only = stage_sync(session, db, text_parsed(db), SyncTarget(deck_id))
    assert not text_only.pdf_has_matchups


def test_stage_refuses_another_hero(session: Session, db: CardDatabase) -> None:
    """Only ``stage_hero_change`` (the hidden engine path) stages a hero swap."""
    deck_id = make_deck(session, db, "Dori")
    for parsed in (text_parsed(db, hero=GRAVY.name), pdf_parsed(hero=GRAVY.name)):
        with pytest.raises(SyncError) as raised:
            stage_sync(session, db, parsed, SyncTarget(deck_id))
        assert not isinstance(raised.value, StaleSyncError)
        assert str(raised.value) == (
            "Dori is a Dorinthea Ironsong deck, but the export's hero is Gravy "
            "Bones, Shipwrecked Looter. A sync can't change a deck's hero: import "
            "it as a new deck."
        )
    assert stage_sync(session, db, text_parsed(db, hero=GRAVY.name), NEW_DECK)


def test_new_deck_infers_and_saves_keep(session: Session, db: CardDatabase) -> None:
    staged = stage_sync(session, db, pdf_parsed(SINK_SIDE), NEW_DECK, fmt=Format.CC)
    assert staged.split_mode is PdfSplitMode.INFER
    assert staged.split_mode_change is None
    assert staged.other_split is None
    assert staged.decklist.side_cards == Counter({SINK: 1})
    result = confirm_sync(session, db, staged)
    deck = get_deck(session, result.deck_id)
    assert deck.pdf_split_mode is PdfSplitMode.KEEP
    assert latest_version(session, deck, db).side_cards == Counter({SINK: 1})
    staged = stage_sync(session, db, text_parsed(db), NEW_DECK)
    assert staged.split_mode is None
    assert staged.split_label.startswith("Split: everything in main")
    result = confirm_sync(session, db, staged)
    assert get_deck(session, result.deck_id).pdf_split_mode is PdfSplitMode.KEEP


def test_stage_new_deck_ignores_the_split_mode(
    session: Session, db: CardDatabase
) -> None:
    parsed = pdf_parsed(SINK_SIDE)
    staged = stage_sync(
        session, db, parsed, NEW_DECK, fmt=Format.CC, split_mode=PdfSplitMode.KEEP
    )
    assert staged.split_mode is PdfSplitMode.INFER
    assert staged.split_label == "Split: inferred from Fabrary's matchups"
    assert staged.deck_changes() == ()


@pytest.mark.parametrize("mode", [PdfSplitMode.INFER, PdfSplitMode.KEEP])
def test_stage_holds_the_other_split_when_it_differs(
    session: Session, db: CardDatabase, mode: PdfSplitMode
) -> None:
    deck_id = make_deck(session, db, "My deck", link=LINK)
    set_pdf_split_mode(session, get_deck(session, deck_id), mode)
    session.commit()
    staged = stage_sync(session, db, pdf_parsed(SINK_SIDE), SyncTarget(deck_id))
    other = staged.other_split
    assert other is not None
    assert staged.split_mode is mode
    assert other.mode is not mode
    inferred = staged.decklist if mode is PdfSplitMode.INFER else other.decklist
    kept = other.decklist if mode is PdfSplitMode.INFER else staged.decklist
    assert inferred.side_cards == Counter({SINK: 1})
    assert not kept.side_cards
    # The same stage built with the other mode is exactly the other option.
    restaged = stage_sync(
        session, db, pdf_parsed(SINK_SIDE), SyncTarget(deck_id), split_mode=other.mode
    )
    assert restaged.decklist == other.decklist
    assert restaged.other_split is not None
    assert restaged.other_split.decklist == staged.decklist


def test_stage_without_a_differing_split_has_no_other(
    session: Session, db: CardDatabase
) -> None:
    deck_id = make_deck(session, db, "My deck", link=LINK)
    sync_into(session, db, pdf_parsed(SINK_SIDE), SyncTarget(deck_id))  # 1 Sink side
    for parsed in (pdf_parsed(SINK_SIDE), pdf_parsed(), text_parsed(db)):
        assert stage_sync(session, db, parsed, SyncTarget(deck_id)).other_split is None


def test_stage_split_mode_override_keep_carries_saved_split(
    session: Session, db: CardDatabase
) -> None:
    deck_id = make_deck(session, db, "My deck", link=LINK)
    sync_into(session, db, pdf_parsed(SINK_SIDE), SyncTarget(deck_id))  # 1 Sink side
    staged = stage_sync(
        session,
        db,
        pdf_parsed(STEEL_SIDE, sheet=CHANGED_SHEET),
        SyncTarget(deck_id),
        split_mode=PdfSplitMode.KEEP,
    )
    assert staged.split_mode is PdfSplitMode.KEEP
    assert staged.before is not None
    assert staged.before.pdf_split_mode is PdfSplitMode.INFER
    assert staged.split_label == "Split: kept from your saved split"
    assert not staged.decklist.side_cards
    assert not staged.diff.moves


def test_stage_split_mode_override_infer_on_keep_deck(
    session: Session, db: CardDatabase
) -> None:
    deck_id = make_deck(session, db, "My deck", link=LINK)
    set_pdf_split_mode(session, get_deck(session, deck_id), PdfSplitMode.KEEP)
    session.commit()
    parsed = pdf_parsed(SINK_SIDE)
    assert not stage_sync(session, db, parsed, SyncTarget(deck_id)).diff.moves
    staged = stage_sync(
        session, db, parsed, SyncTarget(deck_id), split_mode=PdfSplitMode.INFER
    )
    assert staged.split_mode is PdfSplitMode.INFER
    assert staged.diff.moves == (Move(SINK, MAIN, SIDE, 1),)


def test_stage_split_mode_override_ignored_without_pdf(
    session: Session, db: CardDatabase
) -> None:
    deck_id = make_deck(session, db, "My deck", link=LINK)
    staged = stage_sync(
        session, db, text_parsed(db), SyncTarget(deck_id), split_mode=PdfSplitMode.KEEP
    )
    assert staged.split_mode is None
    assert staged.split_mode_change is None
    assert not any("split mode" in line for line in staged.deck_changes())


def test_split_mode_change_is_a_deck_change(session: Session, db: CardDatabase) -> None:
    deck_id = make_deck(session, db, "My deck", link=LINK)
    parsed = pdf_parsed()
    assert stage_sync(session, db, parsed, SyncTarget(deck_id)).is_empty
    staged = stage_sync(
        session, db, parsed, SyncTarget(deck_id), split_mode=PdfSplitMode.KEEP
    )
    assert staged.deck_changes() == ("PDF split mode changed to Keep my saved split",)
    assert not staged.is_empty
    set_pdf_split_mode(session, get_deck(session, deck_id), PdfSplitMode.KEEP)
    session.commit()
    staged = stage_sync(
        session, db, parsed, SyncTarget(deck_id), split_mode=PdfSplitMode.INFER
    )
    assert staged.deck_changes() == (
        "PDF split mode changed to Infer from Fabrary's matchups",
    )
    assert not staged.is_empty


def test_confirm_saves_split_mode_existing_deck(
    session: Session, db: CardDatabase
) -> None:
    deck_id = make_deck(session, db, "My deck", link=LINK)
    staged = stage_sync(
        session, db, pdf_parsed(), SyncTarget(deck_id), split_mode=PdfSplitMode.KEEP
    )
    result = confirm_sync(session, db, staged)
    session.commit()
    assert not result.version_added
    assert version_count(session) == 1
    assert get_deck(session, deck_id).pdf_split_mode is PdfSplitMode.KEEP
    # Without a PDF the mode stays whatever it was.
    staged = stage_sync(
        session, db, text_parsed(db), SyncTarget(deck_id), split_mode=PdfSplitMode.INFER
    )
    confirm_sync(session, db, staged)
    session.commit()
    assert get_deck(session, deck_id).pdf_split_mode is PdfSplitMode.KEEP


def test_pdf_only_sync_keeps_the_name(session: Session, db: CardDatabase) -> None:
    deck_id = make_deck(session, db, "My deck", link=LINK)
    staged = stage_sync(session, db, pdf_parsed(SINK_SIDE), SyncTarget(deck_id))
    assert (staged.name, staged.format) == ("My deck", Format.CC)
    assert (staged.fabrary_name_change, staged.format_change) == (None, None)
    confirm_sync(session, db, staged)
    session.commit()
    assert get_deck(session, deck_id).name == "My deck"


def test_pdf_only_sync_keeps_fabrary_name(session: Session, db: CardDatabase) -> None:
    deck_id = name_at_fabrary(
        session, make_deck(session, db, "Own", link=LINK), "Theirs"
    )
    staged = stage_sync(session, db, pdf_parsed(SINK_SIDE), SyncTarget(deck_id))
    assert (staged.fabrary_name, staged.fabrary_name_change) == ("Theirs", None)
    confirm_sync(session, db, staged)
    session.commit()
    deck = get_deck(session, deck_id)
    assert (deck.name, deck.fabrary_name) == ("Own", "Theirs")
    new = stage_sync(session, db, pdf_parsed(), NEW_DECK, fmt=Format.CC)
    assert new.fabrary_name is None
    created = get_deck(session, confirm_sync(session, db, new).deck_id)
    assert (created.name, created.fabrary_name) == ("Dorinthea Ironsong", None)


def test_new_deck_name_starts_as_fabrary_name(
    session: Session, db: CardDatabase
) -> None:
    staged = stage_sync(session, db, text_parsed(db, name="Their deck"), NEW_DECK)
    assert (staged.name, staged.fabrary_name) == ("Their deck", "Their deck")
    deck = get_deck(session, confirm_sync(session, db, staged).deck_id)
    assert (deck.name, deck.fabrary_name) == ("Their deck", "Their deck")


def test_sync_updates_fabrary_name_not_own_name(
    session: Session, db: CardDatabase
) -> None:
    deck_id = name_at_fabrary(
        session, make_deck(session, db, "Own name", link=LINK), "Old"
    )
    staged = stage_sync(session, db, text_parsed(db, name="New"), SyncTarget(deck_id))
    assert staged.name == "Own name"
    assert staged.fabrary_name_change == ("Old", "New")
    assert staged.deck_changes() == ("Fabrary name changed from Old to New",)
    confirm_sync(session, db, staged)
    session.commit()
    deck = get_deck(session, deck_id)
    assert (deck.name, deck.fabrary_name) == ("Own name", "New")
    # A first Fabrary name on an older deck reads "set".
    other = make_deck(session, db, "Other", link=OTHER_LINK)
    staged = stage_sync(session, db, text_parsed(db, name="First"), SyncTarget(other))
    assert staged.deck_changes()[0] == "Fabrary name set to First"


def test_rename_after_stage_is_not_stale(session: Session, db: CardDatabase) -> None:
    deck_id = name_at_fabrary(
        session, make_deck(session, db, "X", link=LINK), "Test deck"
    )
    staged = stage_sync(session, db, pdf_parsed(SINK_SIDE), SyncTarget(deck_id))
    update_deck(session, get_deck(session, deck_id), name="Renamed")
    session.commit()
    confirm_sync(session, db, staged)
    session.commit()
    assert get_deck(session, deck_id).name == "Renamed"


def test_pdf_only_sync_keeps_the_format(session: Session, db: CardDatabase) -> None:
    """The PDF has no format: kept, even with another hero (owner 2026-11-13)."""
    deck_id = make_deck(session, db, "My deck")
    update_deck(session, get_deck(session, deck_id), deck_format=Format.SAGE)
    session.commit()
    staged = stage_sync(session, db, pdf_parsed(), SyncTarget(deck_id))
    assert (staged.format, staged.format_change) == (Format.SAGE, None)
    staged = stage_hero_change(
        session,
        db,
        pdf_parsed(hero=GRAVY.name),
        SyncTarget(deck_id),
    )
    assert (staged.format, staged.format_change) == (Format.SAGE, None)
    assert (staged.fabrary_name_change, staged.hero_change) == (
        None,
        (DORINTHEA, GRAVY),
    )
    confirm_sync(session, db, staged)
    session.commit()
    deck = get_deck(session, deck_id)
    assert (deck.format, deck.hero_key) == (Format.SAGE, GRAVY)


def test_pdf_only_new_deck_is_named_after_the_hero(
    session: Session, db: CardDatabase
) -> None:
    staged = stage_sync(session, db, pdf_parsed(), NEW_DECK, fmt=Format.CC)
    assert (staged.name, staged.format) == ("Dorinthea Ironsong", Format.CC)
    assert staged.link_change is None
    result = confirm_sync(session, db, staged)
    assert get_deck(session, result.deck_id).fabrary_link is None


def test_name_hero_and_format_changes_staged_then_applied(
    session: Session, db: CardDatabase
) -> None:
    deck_id = make_deck(session, db, "My deck", link=LINK)
    parsed = text_parsed(
        db, name="Gravy deck", hero=GRAVY.name, fmt="Silver Age", link=LINK
    )
    target = SyncTarget(deck_id)
    with pytest.raises(SyncError, match="can't change a deck's hero"):
        stage_sync(session, db, parsed, target)
    staged = stage_hero_change(session, db, parsed, target)
    assert staged.fabrary_name_change == (None, "Gravy deck")
    assert staged.format_change == (Format.CC, Format.SAGE)
    assert staged.hero_change == (DORINTHEA, GRAVY)
    assert staged.deck_changes() == (
        "Fabrary name set to Gravy deck",
        "Format changed from Classic Constructed to Silver Age",
    )
    assert staged.diff.human_summary()[0] == (
        "Hero changed from Dorinthea Ironsong to Gravy Bones, Shipwrecked Looter"
    )
    session.commit()
    deck = get_deck(session, deck_id)
    assert (deck.name, deck.format, deck.hero_key) == ("My deck", Format.CC, DORINTHEA)

    confirm_sync(session, db, staged)
    session.commit()
    deck = get_deck(session, deck_id)
    assert (deck.name, deck.fabrary_name) == ("My deck", "Gravy deck")
    assert (deck.format, deck.hero_key) == (Format.SAGE, GRAVY)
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
        session,
        db,
        pdf_parsed(matchup("Aggro", 7, (1, SINK), (-1, BLOOD))),
        NEW_DECK,
        fmt=Format.CC,
    )
    assert unused.split_notes == ()
    gap = matchup("Aggro", 6, (1, SINK), (-1, BLOOD))
    staged = stage_sync(session, db, pdf_parsed(gap), NEW_DECK, fmt=Format.CC)
    assert [note.kind for note in staged.split_notes] == [
        SplitNoteKind.UNUSED_SIDEBOARD
    ]
    mismatch = (gap, matchup("Control", 7))
    staged = stage_sync(session, db, pdf_parsed(*mismatch), NEW_DECK, fmt=Format.CC)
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
    blank = CardDatabase({card.key: card for card in db}, version="")
    with pytest.raises(ValueError, match="no version"):
        stage_sync(session, blank, text_parsed(db), NEW_DECK)


def test_stage_of_a_deck_without_versions(session: Session, db: CardDatabase) -> None:
    deck = Deck(
        name="Bare", format=Format.CC, hero_name=DORINTHEA.name, card_db_version="v0"
    )
    session.add(deck)
    session.commit()
    assert deck.id is not None
    with pytest.raises(SyncError, match="no saved version"):
        stage_sync(session, db, text_parsed(db), SyncTarget(deck.id))


def test_stage_of_a_deleted_deck_is_stale(session: Session, db: CardDatabase) -> None:
    with pytest.raises(StaleSyncError, match="no longer exists"):
        stage_sync(session, db, text_parsed(db), SyncTarget(42))


def newer_data(db: CardDatabase) -> tuple[CardDatabase, CardKey]:
    """Return older card data with one card more than ``db``, and its key."""
    extra = CardKey("Sink Below Again", Pitch.RED)
    copy: Card = db.get(SINK).model_copy(update={"key": extra})
    cards = {**{c.key: c for c in db}, extra: copy}
    return CardDatabase(cards, version="v0"), extra


def deck_with_a_left_out_card(
    session: Session, db: CardDatabase, main: dict[CardKey, int] | None = None
) -> tuple[int, CardKey]:
    """Save a deck holding ``main`` plus one card that ``db`` lacks.

    Without ``main`` the rest is the text export's decklist.
    """
    older, extra = newer_data(db)
    exported = stage_sync(session, db, text_parsed(db), NEW_DECK).decklist
    decklist = DeckList(
        DORINTHEA,
        older,
        main={**(main or exported.main), extra: 1},
        default_loadout=exported.default_loadout,
    )
    return make_deck(session, older, "Old", decklist=decklist), extra


def test_sync_of_a_deck_with_a_left_out_card(
    session: Session, db: CardDatabase
) -> None:
    deck_id, extra = deck_with_a_left_out_card(session, db, {SINK: 1})
    staged = stage_sync(session, db, text_parsed(db), SyncTarget(deck_id))
    assert [card.key for card in staged.left_out] == [extra]
    assert staged.previous is not None
    assert staged.previous.main == Counter({SINK: 1})
    result = confirm_sync(session, db, staged)
    assert result.version_added
    stored = repo.load_latest(session, get_deck(session, deck_id), db)
    assert stored.left_out == ()
    assert stored.decklist == staged.decklist


def test_sync_equal_to_the_lenient_list_adds_a_version_and_clears_the_errors(
    session: Session, db: CardDatabase
) -> None:
    deck_id, _ = deck_with_a_left_out_card(session, db)
    before = latest_version_id(session, get_deck(session, deck_id))
    staged = stage_sync(session, db, text_parsed(db), SyncTarget(deck_id))
    assert staged.decklist == staged.previous
    assert not staged.is_empty
    result = confirm_sync(session, db, staged)
    assert result.version_added
    assert result.version_id > before
    assert repo.load_latest(session, get_deck(session, deck_id), db).left_out == ()


def test_sync_review_names_the_dropped_card(session: Session, db: CardDatabase) -> None:
    deck_id, extra = deck_with_a_left_out_card(session, db)
    staged = stage_sync(session, db, text_parsed(db), SyncTarget(deck_id))
    (line,) = [line for line in staged.deck_changes() if str(extra) in line]
    assert line == (
        f"{extra}: dropped by this sync, 1 copy in the main deck is not in the "
        "card data sample-1"
    )


def test_stage_when_the_saved_hero_no_longer_fits(
    session: Session, db: CardDatabase
) -> None:
    deck_id = make_deck(session, db, "Old")
    fewer = CardDatabase(
        {c.key: c for c in db if c.key != DORINTHEA}, version="sample-2"
    )
    parsed = text_parsed(db)
    with pytest.raises(SyncError, match="no longer fits the card data sample-2"):
        stage_sync(session, fewer, parsed, SyncTarget(deck_id))


def test_staged_sync_is_immutable(session: Session, db: CardDatabase) -> None:
    staged = stage_sync(session, db, text_parsed(db), NEW_DECK)
    assert isinstance(staged, StagedSync)
    for value, attr in ((staged, "name"), (staged, "is_new"), (NEW_DECK, "is_new")):
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(value, attr, None)
    assert hash(staged) == hash(stage_sync(session, db, text_parsed(db), NEW_DECK))


# --- Link rule ----------------------------------------------------------------


def test_link_rule(session: Session, db: CardDatabase) -> None:
    """The synced or created deck takes the link; other decks keep theirs."""
    x_id = make_deck(session, db, "X")
    y_id = make_deck(session, db, "Y", link=LINK)
    parsed = text_parsed(db, name="X")
    assert pick_target(session, parsed, x_id) == SyncTarget(y_id)

    # Updating X leaves Y's link alone: both share it now.
    staged = stage_sync(session, db, parsed, SyncTarget(x_id))
    assert staged.link_change == LinkChange(LINK)
    assert staged.deck_changes()[1] == f"Fabrary link set to {LINK}"
    result = confirm_sync(session, db, staged)
    session.commit()
    assert result.link_change == staged.link_change
    assert links(session) == {"X": LINK, "Y": LINK}
    assert not result.version_added  # same decklist: only the link moved
    assert version_count(session) == 2

    # A new deck takes the link and the others keep it.
    staged = stage_sync(session, db, text_parsed(db, name="Z"), NEW_DECK)
    assert staged.link_change == LinkChange(LINK)
    result = confirm_sync(session, db, staged)
    session.commit()
    assert links(session) == {"X": LINK, "Y": LINK, "Z": LINK}

    # The link replaces X's own other link.
    set_link(session, get_deck(session, x_id), OTHER_LINK)
    session.commit()
    staged = stage_sync(session, db, text_parsed(db, name="X"), SyncTarget(x_id))
    assert staged.link_change == LinkChange(LINK, OTHER_LINK)
    assert staged.deck_changes()[-1] == (
        f"Fabrary link changed from {OTHER_LINK} to {LINK}"
    )
    assert staged.link_warning == (
        f"This deck's Fabrary link will change from {OTHER_LINK} to {LINK}"
    )
    confirm_sync(session, db, staged)
    session.commit()
    assert links(session) == {"X": LINK, "Y": LINK, "Z": LINK}


def test_sync_with_shared_link_leaves_other_deck(
    session: Session, db: CardDatabase
) -> None:
    first = make_deck(session, db, "First", link=LINK)
    second = make_deck(session, db, "Second", link=LINK)
    before = get_deck(session, first).modified_at
    sync_into(session, db, text_parsed(db, name="Fresh"), SyncTarget(second))
    other = get_deck(session, first)
    assert (other.name, other.fabrary_link, other.fabrary_name) == ("First", LINK, None)
    assert other.modified_at == before
    assert get_deck(session, second).fabrary_name == "Fresh"


def test_link_swap_warning_on_a_dropdown_deck(
    session: Session, db: CardDatabase
) -> None:
    """A deck picked from the dropdown that has another link: the review warns."""
    deck_id = make_deck(session, db, "X", link=OTHER_LINK)
    parsed = text_parsed(db, name="X")  # LINK: no saved deck holds it
    choice = pick_target(session, parsed)
    assert isinstance(choice, DeckChoice)
    assert choice.deck_options == (saved_deck(session, deck_id),)
    staged = stage_sync(session, db, parsed, SyncTarget(deck_id))
    assert staged.link_warning == (
        f"This deck's Fabrary link will change from {OTHER_LINK} to {LINK}"
    )
    assert staged.link_change == LinkChange(LINK, OTHER_LINK)
    assert not staged.is_empty
    # Setting a first link, or keeping the same one, is no warning.
    no_link = make_deck(session, db, "Y")
    assert stage_sync(session, db, parsed, SyncTarget(no_link)).link_warning is None
    same = text_parsed(db, name="X", link=OTHER_LINK)
    assert stage_sync(session, db, same, SyncTarget(deck_id)).link_warning is None


def test_no_link_change_without_a_link_or_when_held(
    session: Session, db: CardDatabase
) -> None:
    deck_id = make_deck(session, db, "X", link=OTHER_LINK)
    for parsed in (pdf_parsed(), text_parsed(db, name="X", link=None)):
        staged = stage_sync(session, db, parsed, SyncTarget(deck_id))
        assert staged.link_change is None
        assert confirm_sync(session, db, staged).link_change is None
        session.commit()
        assert links(session) == {"X": OTHER_LINK}
    staged = stage_sync(
        session, db, text_parsed(db, name="X", link=OTHER_LINK), SyncTarget(deck_id)
    )
    assert staged.link_change is None


# --- Confirm checks ---------------------------------------------------------


def test_stale_stage_refused(session: Session, db: CardDatabase) -> None:
    """A newer version, a changed deck, a moved link or a deleted deck."""
    deck_id = make_deck(session, db, "X")
    target = SyncTarget(deck_id)

    first = stage_sync(session, db, text_parsed(db, name="X"), target)
    second = stage_sync(session, db, pdf_parsed(SINK_SIDE), target)
    confirm_sync(session, db, second)
    session.commit()
    with pytest.raises(StaleSyncError, match="changed since"):
        confirm_sync(session, db, first)
    session.rollback()

    staged = stage_sync(session, db, pdf_parsed(), target)
    set_fabrary_name(session, get_deck(session, deck_id), "Renamed")
    session.commit()
    with pytest.raises(StaleSyncError, match="changed since"):
        confirm_sync(session, db, staged)
    session.rollback()

    staged = stage_sync(session, db, pdf_parsed(), target)
    set_link(session, get_deck(session, deck_id), THIRD_LINK)
    session.commit()
    with pytest.raises(StaleSyncError, match="changed since"):
        confirm_sync(session, db, staged)
    session.rollback()

    staged = stage_sync(session, db, pdf_parsed(), target)
    delete_deck(session, get_deck(session, deck_id))
    session.commit()
    with pytest.raises(StaleSyncError, match="no longer exists"):
        confirm_sync(session, db, staged)


def test_stale_when_the_split_mode_changed(session: Session, db: CardDatabase) -> None:
    """The stage was built with the old mode: confirming it is refused."""
    deck_id = make_deck(session, db, "X")
    staged = stage_sync(session, db, pdf_parsed(SINK_SIDE), SyncTarget(deck_id))
    set_pdf_split_mode(session, get_deck(session, deck_id), PdfSplitMode.KEEP)
    session.commit()
    with pytest.raises(StaleSyncError, match="PDF split mode"):
        confirm_sync(session, db, staged)
    session.rollback()

    # A card-list-txt-only stage doesn't depend on the mode: still current.
    staged = stage_sync(session, db, text_parsed(db, name="Y"), SyncTarget(deck_id))
    set_pdf_split_mode(session, get_deck(session, deck_id), PdfSplitMode.INFER)
    session.commit()
    confirm_sync(session, db, staged)
    session.commit()
    assert get_deck(session, deck_id).fabrary_name == "Y"


def test_stale_loadout_choice_or_card_data(session: Session, db: CardDatabase) -> None:
    deck_id = make_deck(session, db, "X")
    target = SyncTarget(deck_id)

    staged = stage_sync(session, db, pdf_parsed(), target)
    set_loadout_choice(session, get_deck(session, deck_id), {TALISHAR: 1})
    session.commit()
    with pytest.raises(StaleSyncError, match="loadout choice"):
        confirm_sync(session, db, staged)
    session.rollback()

    staged = stage_sync(session, db, pdf_parsed(), target)
    update_deck(session, get_deck(session, deck_id), card_db_version="v1")
    session.commit()
    with pytest.raises(StaleSyncError, match="changed since"):
        confirm_sync(session, db, staged)
    session.rollback()

    staged = stage_sync(session, db, pdf_parsed(), target)
    other = CardDatabase({card.key: card for card in db}, version="sample-2")
    with pytest.raises(StaleSyncError, match="card data sample-1, not sample-2"):
        confirm_sync(session, other, staged)


def test_new_deck_stage_confirmed_twice(session: Session, db: CardDatabase) -> None:
    """Without a link nothing else ties the stage to the store: deck ids do."""
    staged = stage_sync(session, db, pdf_parsed(), NEW_DECK, fmt=Format.CC)
    assert staged.newest_deck_id is None
    confirm_sync(session, db, staged)
    session.commit()
    with pytest.raises(StaleSyncError, match="confirmed already"):
        confirm_sync(session, db, staged)
    session.rollback()
    assert len(deck_rows(session)) == 1

    first = make_deck(session, db, "Other")
    staged = stage_sync(session, db, pdf_parsed(), NEW_DECK, fmt=Format.CC)
    assert staged.newest_deck_id == first
    confirm_sync(session, db, staged)
    session.commit()
    assert len(deck_rows(session)) == 3


def test_new_deck_stage_stale_after_a_deck_came_and_went(
    session: Session, db: CardDatabase
) -> None:
    """Ids are never reused: a deck saved and deleted since the stage counts."""
    make_deck(session, db, "Old")
    staged = stage_sync(session, db, pdf_parsed(), NEW_DECK, fmt=Format.CC)
    newest = make_deck(session, db, "Newest")
    delete_deck(session, get_deck(session, newest))
    session.commit()
    with pytest.raises(StaleSyncError, match="confirmed already"):
        confirm_sync(session, db, staged)
    session.rollback()
    staged = stage_sync(session, db, pdf_parsed(), NEW_DECK, fmt=Format.CC)
    assert staged.newest_deck_id == newest
    result = confirm_sync(session, db, staged)
    assert result.deck_id > newest


def test_split_correction(session: Session, db: CardDatabase) -> None:
    deck_id = make_deck(session, db, "X")
    staged = stage_sync(session, db, pdf_parsed(SINK_SIDE), SyncTarget(deck_id))
    corrected = DeckList(
        DORINTHEA,
        db,
        main={SINK: 2, STEELBLADE: 1, BLOOD: 2, HALA: 1},
        side_cards={SINK: 1, STEELBLADE: 1},
        side_equipment={TALISHAR: 1},
    )
    confirm_sync(session, db, staged, decklist=corrected)
    session.commit()
    assert latest_version(session, get_deck(session, deck_id), db) == corrected


ALL_MAIN = {SINK: 3, STEELBLADE: 2, BLOOD: 2, HALA: 1}
WEAPONS = {TALISHAR: 1}


type Correction = tuple[CardKey, dict[CardKey, int], dict[CardKey, int]]
"""A corrected decklist: hero, main deck cards, main equipment."""


@pytest.mark.parametrize(
    ("correction", "match"),
    [
        ((DORINTHEA, {**ALL_MAIN, HALA: 0}, WEAPONS), "Hala Goldenhelm: 0 deck cards"),
        ((DORINTHEA, {**ALL_MAIN, HALA: 2}, WEAPONS), "Hala Goldenhelm: 2 deck cards"),
        ((DORINTHEA, ALL_MAIN, {}), "Talishar, the Lost Prince: 0 equipment"),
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
        confirm_sync(session, db, staged, decklist=bad)
    assert not session.new
    assert not session.dirty
    assert version_count(session) == 1


def test_default_loadout_passed_through(session: Session, db: CardDatabase) -> None:
    """Talishar (2H) + Parry Blade overflow the hands: the user picks."""
    parsed = text_parsed(db, arena=TWO_WEAPONS)
    staged = stage_sync(session, db, parsed, NEW_DECK)
    assert isinstance(staged.loadout, NeedsChoice)
    assert staged.kept_choice is None
    result = confirm_sync(session, db, staged, loadout_choice={PARRY: 1})
    session.commit()
    deck = get_deck(session, result.deck_id)
    assert decode_choice(deck.default_loadout_choice) == Counter({PARRY: 1})

    staged = stage_sync(session, db, parsed, SyncTarget(result.deck_id))
    assert staged.kept_choice == {PARRY: 1}
    assert isinstance(staged.loadout, DerivedLoadout)
    assert staged.loadout.loadout.hands == (PARRY,)
    assert staged.loadout.spares == (TALISHAR,)
    confirm_sync(session, db, staged)
    session.commit()
    deck = get_deck(session, result.deck_id)
    assert decode_choice(deck.default_loadout_choice) == Counter({PARRY: 1})


@pytest.mark.parametrize(
    "choice",
    [{HALA: 1}, {PARRY: 2}, {PARRY: 0}, {}, {TALISHAR: 1, PARRY: 1}],
    ids=["not-equipment", "too-many", "zero", "empty", "does-not-fit"],
)
def test_bad_loadout_choice_refused(
    session: Session, db: CardDatabase, choice: dict[CardKey, int]
) -> None:
    staged = stage_sync(session, db, text_parsed(db, arena=TWO_WEAPONS), NEW_DECK)
    with pytest.raises(SyncError, match="loadout choice"):
        confirm_sync(session, db, staged, loadout_choice=choice)
    assert not deck_rows(session)


def test_hero_change_clears_the_loadout_choice(
    session: Session, db: CardDatabase
) -> None:
    """The new hero starts without a choice (owner decision 2026-11-13)."""
    two = DeckList(
        DORINTHEA, db, main=ALL_MAIN, default_loadout={TALISHAR: 1, PARRY: 1}
    )
    deck_id = make_deck(session, db, "X", decklist=two)
    set_loadout_choice(session, get_deck(session, deck_id), {PARRY: 1})
    session.commit()
    gravy = text_parsed(db, hero=GRAVY.name, arena=TWO_WEAPONS)
    staged = stage_hero_change(session, db, gravy, SyncTarget(deck_id))
    assert staged.kept_choice is None
    assert isinstance(staged.loadout, NeedsChoice)
    confirm_sync(session, db, staged, loadout_choice={TALISHAR: 1})
    session.commit()
    deck = get_deck(session, deck_id)
    assert decode_choice(deck.default_loadout_choice) == Counter({TALISHAR: 1})

    staged = stage_hero_change(session, db, text_parsed(db), SyncTarget(deck_id))
    assert staged.hero_change == (GRAVY, DORINTHEA)
    assert isinstance(staged.loadout, DerivedLoadout)
    confirm_sync(session, db, staged)
    session.commit()
    assert get_deck(session, deck_id).default_loadout_choice is None


def test_hero_change_clears_zones(session: Session, db: CardDatabase) -> None:
    """The new hero starts without chosen modular slots."""
    deck_id = make_deck(session, db, "X")
    zones = ((EquipZone.LEGS, CardKey("Adaptive Plating")),)
    set_modular_zones(session, get_deck(session, deck_id), zones)
    session.commit()
    gravy = text_parsed(db, hero=GRAVY.name, arena=TWO_WEAPONS)
    staged = stage_hero_change(session, db, gravy, SyncTarget(deck_id))
    assert staged.kept_zones == ()
    confirm_sync(session, db, staged, loadout_choice={TALISHAR: 1})
    assert get_deck(session, deck_id).default_modular_zones is None


def test_unchanged_sync_adds_no_version(session: Session, db: CardDatabase) -> None:
    """Same decklist: no version, but deck facts and card data version apply."""
    deck_id = name_at_fabrary(
        session, make_deck(session, db, "Test deck", link=LINK), "Test deck"
    )
    version = latest_version_id(session, get_deck(session, deck_id))
    staged = stage_sync(session, db, text_parsed(db), SyncTarget(deck_id))
    assert staged.is_empty
    result = confirm_sync(session, db, staged)
    session.commit()
    assert (result.version_id, result.version_added) == (version, False)
    assert version_count(session) == 1
    assert get_deck(session, deck_id).card_db_version == VERSION

    staged = stage_sync(session, db, text_parsed(db, name="New"), SyncTarget(deck_id))
    assert not staged.is_empty
    assert staged.diff.is_empty
    result = confirm_sync(session, db, staged)
    session.commit()
    assert (result.version_id, result.version_added) == (version, False)
    deck = get_deck(session, deck_id)
    assert (deck.name, deck.fabrary_name) == ("Test deck", "New")

    staged = stage_sync(session, db, pdf_parsed(SINK_SIDE), SyncTarget(deck_id))
    assert not staged.is_empty
    result = confirm_sync(session, db, staged)
    assert result.version_added
    assert result.version_id > version
    assert not stage_sync(session, db, pdf_parsed(), NEW_DECK, fmt=Format.CC).is_empty


def test_rollback_leaves_nothing(
    session: Session, db: CardDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failure after the first writes: the caller's rollback undoes them all."""
    deck_id = make_deck(session, db, "X")
    make_deck(session, db, "Y", link=LINK)

    def broken(*args: object) -> None:
        msg = "disk full"
        raise RuntimeError(msg)

    monkeypatch.setattr(sync_confirm, "set_link", broken)
    parsed = text_parsed(db, name="Renamed")
    for target in (SyncTarget(deck_id), NEW_DECK):
        staged = stage_sync(session, db, parsed, target)
        with pytest.raises(RuntimeError, match="disk full"):
            confirm_sync(session, db, staged)
        session.rollback()
        assert sorted(links(session).items()) == [("X", None), ("Y", LINK)]
        assert version_count(session) == 2
    assert get_deck(session, deck_id).card_db_version == "v0"


# --- Format of a registration-pdf-only sync ---------------------------------


def test_new_pdf_only_deck_needs_a_format(session: Session, db: CardDatabase) -> None:
    with pytest.raises(FormatNeededError, match="Living Legend") as info:
        stage_sync(session, db, pdf_parsed(), NEW_DECK)
    assert info.value.options == (Format.CC, Format.LL)


def test_new_pdf_only_deck_with_chosen_format(
    session: Session, db: CardDatabase
) -> None:
    staged = stage_sync(session, db, pdf_parsed(), NEW_DECK, fmt=Format.LL)
    assert (staged.format, staged.format_options) == (Format.LL, (Format.CC, Format.LL))
    result = confirm_sync(session, db, staged)
    assert get_deck(session, result.deck_id).format is Format.LL


def test_chosen_format_must_be_an_option(session: Session, db: CardDatabase) -> None:
    with pytest.raises(SyncError, match="Silver Age is not one of") as info:
        stage_sync(session, db, pdf_parsed(), NEW_DECK, fmt=Format.SAGE)
    assert not isinstance(info.value, FormatNeededError)


def test_chosen_format_ignored_without_a_choice(
    session: Session, db: CardDatabase
) -> None:
    text = stage_sync(session, db, text_parsed(db), NEW_DECK, fmt=Format.LL)
    inferred = dataclasses.replace(pdf_parsed(), format=Format.CC, format_options=())
    pdf = stage_sync(session, db, inferred, NEW_DECK, fmt=Format.LL)
    for staged in (text, pdf):
        assert (staged.format, staged.format_options) == (Format.CC, ())
    deck_id = make_deck(session, db, "Dori")
    existing = stage_sync(session, db, pdf_parsed(), SyncTarget(deck_id), fmt=Format.LL)
    assert (existing.format, existing.format_options) == (Format.CC, ())


def test_pdf_only_sync_keeps_the_deck_format(
    session: Session, db: CardDatabase
) -> None:
    """The saved CC deck's hero is a Living Legend now: the sync keeps CC."""
    deck_id = make_deck(session, db, "Dori")
    cards = {card.key: card for card in db}
    cards[DORINTHEA] = db.get(DORINTHEA).model_copy(
        update={"legality": {fmt: fmt is Format.LL for fmt in Format}}
    )
    newer = CardDatabase(cards, version=VERSION)
    parsed = dataclasses.replace(pdf_parsed(), format=Format.LL, format_options=())
    staged = stage_sync(session, newer, parsed, SyncTarget(deck_id))
    assert staged.format is Format.CC
    assert staged.format_change is None
    confirm_sync(session, newer, staged)
    assert get_deck(session, deck_id).format is Format.CC


# --- Real exports (pinned card data) ----------------------------------------


@pytest.mark.slow
def test_pdf_only_living_legend_deck(
    session: Session, pinned_card_db: CardDatabase
) -> None:
    """A Living Legend's PDF alone: a new deck is LL, a saved CC deck stays CC."""
    db = pinned_card_db
    parsed = parse_exports(db, pdf=FABRARY_DIR / "cindra_overflow.pdf")
    assert (parsed.format, parsed.format_options) == (Format.LL, ())
    new = stage_sync(session, db, parsed, NEW_DECK)
    assert new.format is Format.LL
    deck = create_deck(
        session,
        name="Cindra",
        deck_format=Format.CC,
        decklist=new.decklist,
        card_db_version="v0",
    )
    session.commit()
    assert deck.id is not None
    staged = stage_sync(session, db, parsed, SyncTarget(deck.id))
    assert (staged.format, staged.format_change) == (Format.CC, None)


def _import_deck1_text(
    session: Session, db: CardDatabase
) -> tuple[sync_confirm.SyncResult, dict[CardKey, int]]:
    """Import Deck 1's card list txt as a new deck (all main); commit."""
    text = (FABRARY_DIR / "deck1.txt").read_text(encoding="utf-8")
    staged = stage_sync(session, db, parse_exports(db, text=text), NEW_DECK)
    assert isinstance(staged.loadout, NeedsChoice)
    choice = first_pick(staged.loadout)
    result = confirm_sync(session, db, staged, loadout_choice=choice)
    session.commit()
    return result, choice


@pytest.mark.slow
def test_pdf_sync_keeps_split_deck1(
    session: Session, pinned_card_db: CardDatabase
) -> None:
    """KEEP: Deck 1's PDF re-sync keeps the all-main split; nothing changes."""
    db = pinned_card_db
    result, _ = _import_deck1_text(session, db)
    set_pdf_split_mode(session, get_deck(session, result.deck_id), PdfSplitMode.KEEP)
    session.commit()
    pdf = parse_exports(db, pdf=FABRARY_DIR / "deck1.pdf")
    staged = stage_sync(session, db, pdf, SyncTarget(result.deck_id))
    assert staged.split_mode is PdfSplitMode.KEEP
    assert staged.diff.is_empty
    assert staged.split_notes == ()
    assert staged.is_empty
    assert not staged.decklist.sideboard


@pytest.mark.slow
def test_pdf_sync_proposes_split_deck1(
    session: Session, pinned_card_db: CardDatabase
) -> None:
    """Deck 1's text import is all main; its PDF moves the true sideboard."""
    db = pinned_card_db
    result, choice = _import_deck1_text(session, db)
    set_pdf_split_mode(session, get_deck(session, result.deck_id), PdfSplitMode.INFER)
    session.commit()
    pdf = parse_exports(db, pdf=FABRARY_DIR / "deck1.pdf")
    # A PDF has no link: the user picks the deck (the open one is preselected).
    picked = pick_target(session, pdf, result.deck_id)
    assert isinstance(picked, DeckChoice)
    assert picked.preselected == SyncTarget(result.deck_id)
    staged = stage_sync(session, db, pdf, SyncTarget(result.deck_id))
    assert staged.split_mode is PdfSplitMode.INFER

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
    assert staged.fabrary_name_change is None
    assert staged.link_change is None
    assert all(
        note.kind in {SplitNoteKind.UNUSED_SIDEBOARD, SplitNoteKind.SIZE_MISMATCH}
        for note in staged.split_notes
    )
    confirm_sync(session, db, staged)
    session.commit()
    deck = get_deck(session, result.deck_id)
    assert latest_version(session, deck, db).sideboard == Counter(side)
    assert deck.card_db_version == db.version
    assert decode_choice(deck.default_loadout_choice) == Counter(choice)


def test_pdf_without_matchups_keeps_split_in_infer_mode(
    session: Session, db: CardDatabase
) -> None:
    deck_id = make_deck(session, db, "My deck", link=LINK)
    sync_into(session, db, pdf_parsed(SINK_SIDE), SyncTarget(deck_id))
    staged = stage_sync(session, db, pdf_parsed(), SyncTarget(deck_id))
    assert staged.split_mode is PdfSplitMode.INFER
    assert staged.decklist.side_cards == Counter({SINK: 1})
    assert staged.diff.is_empty


def test_first_import_pdf_without_matchups_all_main(
    session: Session, db: CardDatabase
) -> None:
    staged = stage_sync(session, db, pdf_parsed(), NEW_DECK, fmt=Format.CC)
    assert not staged.decklist.side_cards
    assert staged.split_label == (
        "Split: the decklist registration pdf has no matchups, everything in main"
    )


def test_open_loadout_pick_can_be_confirmed(session: Session, db: CardDatabase) -> None:
    result = confirm_sync(
        session,
        db,
        stage_sync(session, db, text_parsed(db, arena=TWO_WEAPONS), NEW_DECK),
    )
    deck = get_deck(session, result.deck_id)
    assert deck.default_loadout_choice is None
    assert latest_version(session, deck, db).default_loadout[PARRY] == 1


def test_confirm_stamps_modified_at(
    session: Session, db: CardDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    deck_id = name_at_fabrary(
        session, make_deck(session, db, "Test deck", link=LINK), "Test deck"
    )
    staged = stage_sync(session, db, text_parsed(db), SyncTarget(deck_id))
    assert staged.is_empty  # no version, no deck fact: only the card data version
    later = datetime(2035, 1, 1, tzinfo=UTC)
    monkeypatch.setattr(repo, "_now", lambda: later)
    assert get_deck(session, deck_id).modified_at != later
    confirm_sync(session, db, staged)
    assert get_deck(session, deck_id).modified_at == later
