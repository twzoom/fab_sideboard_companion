"""Tests for applying new card data to every deck."""

import datetime as dt
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.cards.database import CardDatabase, CardDataMissingError
from fab_sideboard_companion.changes.card_update import (
    CardChanges,
    CardUpdateSummary,
    FlaggedDeck,
    FormatChanges,
    MovedDeck,
    NewFlag,
    NewHero,
    _merge,
    apply_card_data,
    card_changes,
    dismiss_summary,
    pending_summary,
    summary_lines,
)
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import (
    EquipZone,
    FlagLevel,
    Format,
    Pitch,
    PlanKind,
)
from fab_sideboard_companion.domain.matchup import Matchup
from fab_sideboard_companion.engine import deck_resolution
from fab_sideboard_companion.store import plans, repo
from fab_sideboard_companion.store.plans import create_matchup
from tests.factories import (
    FILLERS,
    LOADOUT_ARMS,
    cc_legal_heroes,
    clean_decklist,
    make_card,
    sage_card_db,
    sage_decklist,
    write_pre_living_legend_data,
)

if TYPE_CHECKING:
    from pathlib import Path

    from sqlmodel import Session

    from fab_sideboard_companion.domain.cards import Card
    from fab_sideboard_companion.domain.decklist import DeckList
    from fab_sideboard_companion.engine.deck_resolution import (
        DeckInputs,
        MatchupResult,
    )
    from fab_sideboard_companion.store.models import Deck

TODAY = dt.date(2026, 11, 20)
AURORA = CardKey("Aurora, Shooting Star")
BANNED = FILLERS[0]
GONE = FILLERS[5]


def versioned(
    db: CardDatabase,
    version: str,
    *,
    without: tuple[CardKey, ...] = (),
    add: tuple[Card, ...] = (),
    update: dict[CardKey, dict[str, object]] | None = None,
) -> CardDatabase:
    """Return ``db`` as ``version``; ``update`` replaces card fields."""
    updates = update or {}
    cards = {
        card.key: card.model_copy(update=updates.get(card.key, {}))
        for card in db
        if card.key not in without
    }
    cards |= {card.key: card for card in add}
    return CardDatabase(cards, version=version)


def banned_in(fmt: Format) -> dict[str, object]:
    return {"banned": {fmt: True}}


@pytest.fixture
def base(card_db: CardDatabase) -> CardDatabase:
    return cc_legal_heroes(sage_card_db(card_db), AURORA.name)


@pytest.fixture
def old(base: CardDatabase) -> CardDatabase:
    return versioned(base, "v1")


@pytest.fixture
def banned(base: CardDatabase) -> CardDatabase:
    return versioned(base, "v2", update={BANNED: banned_in(Format.CC)})


def loader(*databases: CardDatabase) -> dict[str, CardDatabase]:
    return {db.version: db for db in databases if db.version is not None}


def apply(
    session: Session, new: CardDatabase, *known: CardDatabase
) -> CardUpdateSummary | None:
    versions = loader(*known)

    def load_old(version: str) -> CardDatabase:
        if version not in versions:
            msg = f"no card data {version}"
            raise CardDataMissingError(msg)
        return versions[version]

    return apply_card_data(session, new, load_old=load_old, today=TODAY)


def saved_deck(
    session: Session,
    name: str,
    decklist: DeckList,
    deck_format: Format = Format.CC,
) -> Deck:
    return repo.create_deck(
        session,
        name=name,
        deck_format=deck_format,
        decklist=decklist,
        card_db_version="v1",
    )


def two_decks(session: Session, cards: CardDatabase) -> tuple[Deck, Deck]:
    """Return a CC deck with a Ready matchup and a SAGE deck without one."""
    dash = saved_deck(session, "Dash Classic", clean_decklist(cards))
    create_matchup(session, dash, Matchup(hero=AURORA, note="Keep"))
    kano = saved_deck(session, "Kano Silver", sage_decklist(cards), Format.SAGE)
    return dash, kano


# --- card_changes -------------------------------------------------------------


def test_card_changes_lists_new_heroes(card_db: CardDatabase) -> None:
    cc = card_db.heroes(Format.CC)[0]
    sage = card_db.heroes(Format.SAGE)[0]
    older = versioned(card_db, "v1", without=(cc.key, sage.key))
    found = card_changes(older, versioned(card_db, "v2")).new_heroes
    assert {hero.key: hero.formats for hero in found} == {
        cc.key: tuple(f for f in Format if cc.legality.get(f)),
        sage.key: tuple(f for f in Format if sage.legality.get(f)),
    }
    formats = {hero.key: hero.formats for hero in found}
    assert Format.LL in formats[cc.key]  # an adult hero
    assert Format.LL not in formats[sage.key]  # a young hero
    assert [hero.key for hero in found] == sorted((cc.key, sage.key))


def test_card_changes_lists_bans_and_legality_per_format(base: CardDatabase) -> None:
    both = {Format.CC: True, Format.SAGE: True}
    older = versioned(
        base,
        "v1",
        update={
            FILLERS[1]: banned_in(Format.SAGE),
            FILLERS[2]: {"legality": {Format.CC: True}},
        },
    )
    newer = versioned(
        base,
        "v2",
        update={
            FILLERS[0]: banned_in(Format.CC),
            FILLERS[2]: {"legality": both},
            FILLERS[3]: {"legality": {Format.SAGE: True}},
        },
    )
    assert card_changes(older, newer).formats == (
        FormatChanges(format=Format.CC, banned=(FILLERS[0],), not_legal=(FILLERS[3],)),
        FormatChanges(format=Format.SAGE, unbanned=(FILLERS[1],), legal=(FILLERS[2],)),
    )


def test_card_changes_counts_new_cards_and_lists_gone_ones(
    base: CardDatabase,
) -> None:
    added = (make_card("New One"), make_card("New Two"))
    changes = card_changes(
        versioned(base, "v1"),
        versioned(base, "v2", without=(FILLERS[5], FILLERS[4]), add=added),
    )
    assert changes.new_cards == 2
    assert changes.gone == tuple(sorted((FILLERS[4], FILLERS[5])))
    assert changes.formats == ()


def test_card_changes_of_equal_data_is_empty(base: CardDatabase) -> None:
    assert card_changes(base, versioned(base, "v2")) == CardChanges()


HERO = CardKey("Test Hero")
BACK = CardKey("Back Side")
DEMI = CardKey("Test Demi")
CARD = CardKey("Test Card", Pitch.RED)
_HERO_TYPES = frozenset({"hero"})


@pytest.mark.parametrize(
    ("older", "newer", "expected"),
    [
        pytest.param(
            (make_card(CARD.name),),
            (
                make_card(CARD.name),
                make_card(BACK.name, types=_HERO_TYPES, is_back_face=True),
            ),
            CardChanges(),
            id="new_back_face",
        ),
        pytest.param(
            (),
            (make_card(DEMI.name, Pitch.WHITE, types=frozenset({"demi-hero"})),),
            CardChanges(new_cards=1),
            id="demi_hero_is_no_new_hero",
        ),
        pytest.param(
            (make_card(HERO.name, Pitch.WHITE, types=_HERO_TYPES),),
            (
                make_card(
                    HERO.name,
                    Pitch.WHITE,
                    types=_HERO_TYPES,
                    living_legend=True,
                    legality={Format.CC: False},
                ),
            ),
            CardChanges(living_legends=(HERO,)),
            id="living_legend_only_once",
        ),
        pytest.param(
            (make_card(CARD.name),),
            (make_card(CARD.name, legality={}, banned={Format.CC: True}),),
            CardChanges(formats=(FormatChanges(format=Format.CC, banned=(CARD,)),)),
            id="banned_and_not_legal",
        ),
    ],
)
def test_card_changes_edge_cases(
    older: tuple[Card, ...], newer: tuple[Card, ...], expected: CardChanges
) -> None:
    found = card_changes(
        CardDatabase({card.key: card for card in older}),
        CardDatabase({card.key: card for card in newer}),
    )
    assert found == expected


# --- apply_card_data ----------------------------------------------------------


def test_apply_moves_every_deck(
    session: Session, old: CardDatabase, banned: CardDatabase
) -> None:
    two_decks(session, old)
    summary = apply(session, banned, old)
    assert summary is not None
    assert summary.deck_count == 2
    assert (summary.from_version, summary.to_version) == ("v1", "v2")
    assert {d.card_db_version for d in repo.list_decks(session)} == {"v2"}
    assert repo.get_card_data_applied(session) == "v2"


def test_apply_card_data_resolves_before_moving(
    session: Session,
    old: CardDatabase,
    banned: CardDatabase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    two_decks(session, old)
    moving = [deck.id for deck in repo.list_decks(session)]
    events: list[tuple[object, ...]] = []
    resolve_deck = deck_resolution.resolve_deck
    set_version = repo.set_card_db_version

    def resolving(
        inputs: DeckInputs, cards: CardDatabase, *, today: dt.date
    ) -> list[MatchupResult]:
        stored = repo.get_deck(session, inputs.deck_id).card_db_version
        events.append(("resolve", cards.version, stored))
        return resolve_deck(inputs, cards, today=today)

    def moved(session: Session, deck: Deck, version: str) -> None:
        events.append(("move", deck.id))
        set_version(session, deck, version)

    monkeypatch.setattr(deck_resolution, "resolve_deck", resolving)
    monkeypatch.setattr(repo, "set_card_db_version", moved)
    apply(session, banned, old)

    assert events == [
        event
        for deck_id in moving
        for event in (
            ("resolve", "v1", "v1"),
            ("resolve", "v2", "v1"),
            ("move", deck_id),
        )
    ]


def test_apply_keeps_modified_at(
    session: Session, old: CardDatabase, banned: CardDatabase
) -> None:
    two_decks(session, old)
    before = [(d.id, d.modified_at) for d in repo.list_decks(session)]
    apply(session, banned, old)
    session.commit()
    assert [(d.id, d.modified_at) for d in repo.list_decks(session)] == before


def test_apply_twice_is_a_no_op(
    session: Session, old: CardDatabase, banned: CardDatabase
) -> None:
    two_decks(session, old)
    first = apply(session, banned, old)
    session.commit()
    assert apply(session, banned, old) is None
    assert not session.new
    assert not session.dirty
    assert pending_summary(session) == first


def test_first_apply_without_a_previous_version_stores_no_summary(
    session: Session, banned: CardDatabase
) -> None:
    assert apply(session, banned) is None
    assert repo.get_card_data_applied(session) == "v2"
    assert repo.get_card_update_summary(session) is None


def test_apply_needs_versioned_data(session: Session, base: CardDatabase) -> None:
    unversioned = CardDatabase({card.key: card for card in base})
    with pytest.raises(ValueError, match="versioned"):
        apply(session, unversioned)


def test_apply_lists_newly_flagged_decks(
    session: Session, old: CardDatabase, banned: CardDatabase
) -> None:
    dash, _ = two_decks(session, old)
    summary = apply(session, banned, old)
    assert summary is not None
    (flagged,) = summary.flagged
    assert (flagged.deck_id, flagged.name) == (dash.id, "Dash Classic")
    (flag,) = flagged.flags
    assert flag.level is FlagLevel.ERROR
    assert str(BANNED) in flag.message
    assert flagged.not_ready == (AURORA.name,)
    assert flagged.reason is None
    assert summary.unflagged == ("Kano Silver",)
    assert summary.cards is not None
    assert summary.cards.formats[0].banned == (BANNED,)


def test_apply_with_a_missing_card_moves_the_deck_and_flags_it(
    session: Session, old: CardDatabase, base: CardDatabase
) -> None:
    dash = saved_deck(session, "Dash Classic", clean_decklist(old))
    summary = apply(session, versioned(base, "v2", without=(GONE,)), old)
    assert summary is not None
    assert dash.card_db_version == "v2"
    (flagged,) = summary.flagged
    assert any("not in the card data v2" in f.message for f in flagged.flags)
    assert summary.cards is not None
    assert summary.cards.gone == (GONE,)


def test_apply_with_unloadable_old_data(
    session: Session, old: CardDatabase, banned: CardDatabase
) -> None:
    two_decks(session, old)
    summary = apply(session, banned)
    assert summary is not None
    assert summary.cards is None
    flagged = {deck.name: deck for deck in summary.flagged}
    dash = flagged["Dash Classic"]
    assert any(f.level is FlagLevel.ERROR for f in dash.flags)
    # Warnings both decks had before count as new too.
    assert any(f.level is FlagLevel.WARNING for f in dash.flags)
    assert [f.level for f in flagged["Kano Silver"].flags] == [FlagLevel.WARNING]
    assert all(deck.not_ready == () for deck in summary.flagged)
    assert summary.unflagged == ()


def test_apply_with_old_data_from_before_living_legend(
    session: Session,
    old: CardDatabase,
    banned: CardDatabase,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    two_decks(session, old)
    version = write_pre_living_legend_data(tmp_path)

    def load_old(_: str) -> CardDatabase:
        return CardDatabase.load(version, base_dir=tmp_path)

    summary = apply_card_data(session, banned, load_old=load_old, today=TODAY)
    assert summary is not None
    assert summary.cards is None
    assert "made before Living Legend support" in caplog.text


def test_apply_lists_a_deck_that_became_unreadable(
    session: Session, old: CardDatabase, base: CardDatabase
) -> None:
    dash = saved_deck(session, "Dash Classic", clean_decklist(old))
    create_matchup(session, dash, Matchup(hero=AURORA, note="Keep"))
    hero = dash.hero_key
    without = versioned(base, "v2", without=(hero,))
    summary = apply(session, without, old)
    assert summary is not None
    (flagged,) = summary.flagged
    assert flagged.reason is not None
    assert hero.name in flagged.reason
    assert flagged.not_ready == (AURORA.name,)
    dismiss_summary(session)
    # Already unreadable before: nothing new.
    again = apply(session, versioned(without, "v3"), without)
    assert again is not None
    assert again.flagged == ()
    assert again.unflagged == ("Dash Classic",)


def overflowing(db: CardDatabase, version: str) -> CardDatabase:
    """Return ``db`` with the arms item now a second head item."""
    head: dict[str, object] = {
        "equip_zone": EquipZone.HEAD,
        "types": frozenset({"equipment", "head"}),
    }
    return versioned(db, version, update={LOADOUT_ARMS: head})


def test_apply_lists_a_deck_that_needs_a_loadout_choice(
    session: Session, old: CardDatabase, banned: CardDatabase
) -> None:
    two_decks(session, old)
    newer = overflowing(banned, "v2")
    summary = apply(session, newer, old)
    assert summary is not None
    flagged, kano = sorted(summary.flagged, key=lambda deck: deck.name)
    assert (flagged.name, kano.name) == ("Dash Classic", "Kano Silver")
    assert flagged.reason == kano.reason == "needs a default loadout choice"
    assert flagged.not_ready == (AURORA.name,)
    (flag,) = [f for f in flagged.flags if f.level is FlagLevel.ERROR]
    assert str(BANNED) in flag.message
    (line,) = [x for x in summary_lines(summary) if x.startswith("  Dash")]
    assert line.endswith("; needs a default loadout choice")
    dismiss_summary(session)
    # Already needing the choice before: nothing new.
    again = apply(session, versioned(newer, "v3"), newer)
    assert again is not None
    assert again.flagged == ()
    assert again.unflagged == ("Dash Classic", "Kano Silver")


@pytest.mark.parametrize("newer_needs_choice", [False, True])
def test_second_apply_combines_a_deck_flagged_twice(
    session: Session,
    old: CardDatabase,
    banned: CardDatabase,
    *,
    newer_needs_choice: bool,
) -> None:
    dash, _ = two_decks(session, old)
    new = overflowing(banned, "v2") if newer_needs_choice else banned
    first = apply(session, new, old)
    assert first is not None
    (entry,) = [deck for deck in first.flagged if deck.deck_id == dash.id]
    warning = NewFlag(level=FlagLevel.WARNING, message="earlier warning")
    error = NewFlag(level=FlagLevel.ERROR, message="earlier error")
    earlier = entry.model_copy(
        update={
            "flags": (error, *entry.flags, warning),
            "not_ready": ("Zed", AURORA.name),
            "reason": "earlier reason",
        }
    )
    pending = first.model_copy(update={"flagged": (earlier,)})
    repo.set_card_update_summary(session, pending.model_dump_json())
    # Flag the deck again, with the same flags as the first time.
    repo.set_card_db_version(session, dash, "v1")
    repo.set_card_data_applied(session, "v1")
    merged = apply(session, new, old)
    assert merged is not None
    (combined,) = [deck for deck in merged.flagged if deck.deck_id == dash.id]
    errors = [f for f in entry.flags if f.level is FlagLevel.ERROR]
    warnings = [f for f in entry.flags if f.level is FlagLevel.WARNING]
    assert combined.flags == (*errors, error, *warnings, warning)
    assert combined.not_ready == (AURORA.name, "Zed")
    expected = "needs a default loadout choice" if newer_needs_choice else None
    assert combined.reason == (expected or "earlier reason")


def test_second_apply_merges_the_pending_summary(
    session: Session, old: CardDatabase, banned: CardDatabase
) -> None:
    dash, kano = two_decks(session, old)
    first = apply(session, banned, old)
    assert first is not None
    newer = versioned(banned, "v3", add=(make_card("New One"),))
    merged = apply(session, newer, old, banned)
    assert merged is not None
    assert (merged.from_version, merged.to_version) == ("v1", "v3")
    assert merged.moved == tuple(sorted((dash.id or 0, kano.id or 0)))
    assert merged.flagged == first.flagged
    assert merged.unflagged == ("Kano Silver",)
    assert merged.cards == card_changes(old, newer)
    assert pending_summary(session) == merged


FLAG = NewFlag(level=FlagLevel.ERROR, message="e")


@pytest.mark.parametrize("flagged_first", [True, False])
@pytest.mark.parametrize(
    ("first", "second", "expected"),
    [
        (((), ()), (("Kano",), ()), (("Kano",), ())),
        ((("Kano",), ()), ((), ()), (("Kano",), ())),
        ((("Kano",), ()), ((), ("Kano",)), ((), ())),
        (((), ("Kano",)), (("Kano", "Zed"), ()), (("Zed",), ())),
    ],
    ids=["later only", "earlier only", "cancel", "cancel one"],
)
def test_merge_keeps_archived_and_restored_of_a_deck_flagged_once(
    *,
    flagged_first: bool,
    first: tuple[tuple[str, ...], tuple[str, ...]],
    second: tuple[tuple[str, ...], tuple[str, ...]],
    expected: tuple[tuple[str, ...], tuple[str, ...]],
) -> None:
    def summary(
        moves: tuple[tuple[str, ...], tuple[str, ...]], *, flagged: bool
    ) -> CardUpdateSummary:
        archived, restored = moves
        base = CardUpdateSummary(from_version="a", to_version="b", cards=None)
        if flagged:
            deck = FlaggedDeck(
                deck_id=1,
                name="Deck",
                flags=(FLAG,),
                archived=archived,
                restored=restored,
            )
            return base.model_copy(update={"flagged": (deck,)})
        moved = MovedDeck(deck_id=1, name="Deck", archived=archived, restored=restored)
        return base.model_copy(update={"unflagged_decks": (moved,)})

    merged = _merge(
        summary(first, flagged=flagged_first),
        summary(second, flagged=not flagged_first),
    )

    (deck,) = merged.flagged
    assert merged.unflagged_decks == ()
    assert deck.flags == (FLAG,)
    assert (deck.archived, deck.restored) == expected


def test_second_apply_keeps_the_newer_comparison_without_the_first_data(
    session: Session, old: CardDatabase, banned: CardDatabase
) -> None:
    two_decks(session, old)
    apply(session, banned, old)
    newer = versioned(banned, "v3", add=(make_card("New One"),))
    merged = apply(session, newer, banned)
    assert merged is not None
    assert merged.from_version == "v1"
    assert merged.cards == card_changes(banned, newer)


def test_apply_with_no_decks_records_card_changes(
    session: Session, old: CardDatabase, banned: CardDatabase
) -> None:
    repo.set_card_data_applied(session, "v1")
    summary = apply(session, banned, old)
    assert summary is not None
    assert summary.deck_count == 0
    assert summary.cards == card_changes(old, banned)
    assert repo.get_card_data_applied(session) == "v2"
    assert pending_summary(session) == summary


# --- The pending summary ------------------------------------------------------


def test_pending_summary_round_trip(
    session: Session, old: CardDatabase, banned: CardDatabase
) -> None:
    assert pending_summary(session) is None
    dash, kano = two_decks(session, old)
    summary = apply(session, banned, old)
    session.commit()
    assert pending_summary(session) == summary
    repo.delete_deck(session, dash)
    repo.delete_deck(session, kano)
    left = pending_summary(session)
    assert left is not None
    assert (left.flagged, left.unflagged, left.deck_count) == ((), (), 2)
    dismiss_summary(session)
    assert pending_summary(session) is None


@pytest.mark.parametrize("stored", ["not json", '{"from_version": "v1"}'])
def test_unreadable_stored_summary_reads_as_none(
    session: Session, caplog: pytest.LogCaptureFixture, stored: str
) -> None:
    repo.set_card_update_summary(session, stored)
    assert pending_summary(session) is None
    assert "Unreadable card update summary" in caplog.text


# --- summary_lines ------------------------------------------------------------


def test_summary_lines() -> None:
    error = NewFlag(level=FlagLevel.ERROR, message="e")
    warning = NewFlag(level=FlagLevel.WARNING, message="w")
    summary = CardUpdateSummary(
        from_version="v1",
        to_version="v2",
        cards=CardChanges(
            new_heroes=(
                NewHero(key=CardKey("Example Hero, the First"), formats=(Format.CC,)),
                NewHero(key=CardKey("Example Hero (young)"), formats=(Format.SAGE,)),
            ),
            formats=(
                FormatChanges(
                    format=Format.CC, banned=(CardKey("Sink Below", Pitch.RED),)
                ),
                FormatChanges(
                    format=Format.SAGE,
                    not_legal=(CardKey("Command and Conquer", Pitch.RED),),
                ),
            ),
            living_legends=(CardKey("Bravo, Showstopper"),),
            new_cards=214,
            gone=(CardKey("Old Card Name", Pitch.YELLOW),),
        ),
        moved=(1, 2, 3),
        flagged=(
            FlaggedDeck(
                deck_id=1,
                name="Dash Classic",
                flags=(error, error),
                not_ready=("Kano, Dracai of Aether", "Briar, Warden of Thorns"),
            ),
            FlaggedDeck(deck_id=2, name="Bravo Practice", flags=(warning,)),
        ),
        unflagged_decks=(MovedDeck(deck_id=3, name="Kano Silver"),),
    )
    assert summary_lines(summary) == [
        "Card data v1 -> v2, applied to 3 decks (214 new cards, 1 card gone)",
        "New heroes: Example Hero, the First (CC); Example Hero (young) (SAGE)",
        "CC: banned Sink Below (red)",
        "SAGE: no longer legal Command and Conquer (red)",
        "Living Legend: Bravo, Showstopper",
        "Gone from the card data: Old Card Name (yellow)",
        "Newly flagged decks:",
        (
            "  Dash Classic: 2 new errors; no longer Ready: Kano, Dracai of Aether; "
            "Briar, Warden of Thorns"
        ),
        "  Bravo Practice: 1 new warning",
        "Kano Silver: nothing new.",
    ]


def test_summary_lines_without_changes() -> None:
    summary = CardUpdateSummary(from_version="v1", to_version="v2", cards=CardChanges())
    assert summary_lines(summary) == [
        "Card data v1 -> v2, applied to 0 decks",
        "Nothing else changed.",
    ]
    unknown = summary.model_copy(update={"cards": None, "moved": (1,)})
    header, note = summary_lines(unknown)
    assert header.endswith("applied to 1 deck")
    assert "could not be loaded" in note


def test_not_ready_plan(
    session: Session, old: CardDatabase, banned: CardDatabase
) -> None:
    dash, _ = two_decks(session, old)
    create_matchup(session, dash, Matchup(hero=AURORA, kind=PlanKind.FIRST))
    summary = apply(session, banned, old)
    assert summary is not None
    (flagged,) = summary.flagged
    assert flagged.not_ready == (AURORA.name, f"{AURORA.name} — Going first")


def test_summary_names_a_target_by_its_label(
    session: Session, old: CardDatabase, banned: CardDatabase
) -> None:
    dash, _ = two_decks(session, old)
    create_matchup(session, dash, Matchup(hero=CardKey("@tag:Aggro")))
    summary = apply(session, banned, old)
    assert summary is not None
    (flagged,) = summary.flagged
    assert flagged.not_ready == ("Aggro (tag)", AURORA.name)
    assert flagged.archived == ()
    assert plans.list_notices(session, dash) == []
