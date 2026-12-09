"""Tests for the one-time matchup import: stage, answer, confirm, re-run."""

import dataclasses
import datetime as dt
from collections import Counter
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.cards.database import CardDatabase
from fab_sideboard_companion.changes import matchup_import
from fab_sideboard_companion.changes.matchup_import import (
    ALREADY_THERE,
    NAME_IMPORTED,
    SKIPPED_BY_USER,
    HeroAnswer,
    LeftOut,
    LeftOutHero,
    MatchupImportError,
    StagedMatchupImport,
    StaleMatchupImportError,
    confirm_matchup_import,
    stage_matchup_import,
)
from fab_sideboard_companion.changes.sync_confirm import confirm_sync
from fab_sideboard_companion.changes.sync_stage import stage_sync
from fab_sideboard_companion.changes.sync_target import NEW_DECK
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.domain.enums import (
    FlagLevel,
    Format,
    MatchupStatus,
    Pitch,
    PlanKind,
    TurnOrder,
)
from fab_sideboard_companion.domain.hero_names import HeroNicknames
from fab_sideboard_companion.domain.loadout import NeedsChoice
from fab_sideboard_companion.domain.matchup import Matchup, PlanKey
from fab_sideboard_companion.domain.rule_pairs import ItemKind, kind_of
from fab_sideboard_companion.domain.rules import HeroScope, Line, Side
from fab_sideboard_companion.engine.deck_resolution import LoadoutChoiceNeededError
from fab_sideboard_companion.engine.validate import LEGALITY_CODES
from fab_sideboard_companion.importers import (
    ImportedDeck,
    ParsedExports,
    build_deck,
    parse_exports,
)
from fab_sideboard_companion.importers.fabrary.pdf import (
    ChangeAction,
    FabraryMatchup,
    FabraryPdfExport,
    MatchupChange,
    PdfCardLine,
    PdfTurnOrder,
    SheetColumn,
)
from fab_sideboard_companion.store import plans, repo
from fab_sideboard_companion.store.resolution import resolve_all
from tests.factories import cut, make_card, put, swap_lines

if TYPE_CHECKING:
    from sqlmodel import Session

    from fab_sideboard_companion.domain.rules import Rule

VERSION = "sample-1"
DORINTHEA = CardKey("Dorinthea Ironsong")
BRAVO = CardKey("Bravo, Star of the Show")
GRAVY = CardKey("Gravy Bones, Shipwrecked Looter")
SINK = CardKey("Sink Below", Pitch.RED)
STEELBLADE = CardKey("Glistening Steelblade", Pitch.YELLOW)
BLOOD = CardKey("Blood on Her Hands", Pitch.YELLOW)
HALA = CardKey("Hala Goldenhelm")
TALISHAR = CardKey("Talishar, the Lost Prince")
ANOTHOS = CardKey("Anothos")
BALL_BREAKER = CardKey("Ball Breaker")
FABRARY_DIR = Path(__file__).parents[1] / "fixtures" / "fabrary"
TODAY = dt.date(2026, 11, 21)

SHEET: list[tuple[int, str, SheetColumn]] = [
    (1, "Talishar, the Lost Prince", SheetColumn.EQUIPMENT),
    (1, "Anothos", SheetColumn.EQUIPMENT),
    (1, "Ball Breaker", SheetColumn.EQUIPMENT),
    (3, "Sink Below", SheetColumn.WHITE_OR_RED),
    (1, "Hala Goldenhelm", SheetColumn.WHITE_OR_RED),
    (2, "Glistening Steelblade", SheetColumn.YELLOW),
    (2, "Blood on Her Hands", SheetColumn.YELLOW),
]
"""The saved deck as PDF sheet lines."""


@pytest.fixture(scope="module")
def db(card_db: CardDatabase) -> CardDatabase:
    """Return the sample card database with a version, as ``load`` gives it."""
    return CardDatabase({card.key: card for card in card_db}, version=VERSION)


def make_deck(
    session: Session,
    db: CardDatabase,
    deck_format: Format = Format.CC,
    **zones: dict[CardKey, int],
) -> int:
    """Save a Dorinthea deck (Talishar worn, Anothos and Ball Breaker spare); commit."""
    decklist = DeckList(
        DORINTHEA,
        db,
        main=zones.get("main", {SINK: 2, STEELBLADE: 2, BLOOD: 2, HALA: 1}),
        side_cards=zones.get("side_cards", {SINK: 1}),
        default_loadout=zones.get("default_loadout", {TALISHAR: 1}),
        side_equipment=zones.get("side_equipment", {ANOTHOS: 1, BALL_BREAKER: 1}),
    )
    deck = repo.create_deck(
        session,
        name="Dori",
        deck_format=deck_format,
        decklist=decklist,
        card_db_version=VERSION,
    )
    session.commit()
    assert deck.id is not None
    return deck.id


def change(delta: int, key: CardKey) -> MatchupChange:
    """Return a ``+Nx``/``-Nx`` change line."""
    action = ChangeAction.ADD if delta > 0 else ChangeAction.REMOVE
    return MatchupChange(key=key, count=abs(delta), action=action)


def block(
    name: str,
    *changes: MatchupChange,
    size: int = 7,
    turn_order: PdfTurnOrder = PdfTurnOrder.NO_PREFERENCE,
    note: str = "",
) -> FabraryMatchup:
    """Return a matchup block of the PDF."""
    return FabraryMatchup(
        name=name, turn_order=turn_order, deck_size=size, changes=changes, note=note
    )


SWAP = (change(+1, SINK), change(-1, BLOOD))
"""Bring in the sideboard Sink Below for a Blood on Her Hands."""


def parsed_pdf(*matchups: FabraryMatchup, hero: CardKey = DORINTHEA) -> ParsedExports:
    """Return parsed exports of a decklist registration pdf of ``SHEET``."""
    lines = tuple(
        PdfCardLine(name=name, count=count, column=column, page=1, line=number)
        for number, (count, name, column) in enumerate(SHEET, start=1)
    )
    pdf = FabraryPdfExport(hero=hero.name, lines=lines, matchups=matchups)
    return ParsedExports(
        text=None,
        pdf=pdf,
        hero=hero.name,
        deck_link=None,
        hero_key=hero,
        format=None,
        format_options=(Format.CC, Format.LL),
    )


DEFAULT_PDF = (
    block("Bravo", *SWAP, turn_order=PdfTurnOrder.FIRST, note="Keep Sink Below."),
    block("Aggro", *SWAP),
    block("Gravy Bones", change(+1, ANOTHOS), size=7),
)


def stage(
    session: Session, db: CardDatabase, deck_id: int, *matchups: FabraryMatchup
) -> StagedMatchupImport:
    """Stage the import of a PDF with ``matchups`` (default ``DEFAULT_PDF``)."""
    return stage_matchup_import(
        session, db, deck_id, parsed_pdf(*(matchups or DEFAULT_PDF))
    )


def deck_rules(session: Session, deck_id: int) -> tuple[Rule, ...]:
    return plans.list_rules(session, repo.get_deck(session, deck_id))


def deck_matchups(session: Session, deck_id: int) -> dict[CardKey, Matchup]:
    deck = repo.get_deck(session, deck_id)
    return {matchup.hero: matchup for matchup in plans.list_matchups(session, deck)}


def test_stage_and_confirm(session: Session, db: CardDatabase) -> None:
    deck_id = make_deck(session, db)
    staged = stage(session, db, deck_id)
    assert [(item.name, item.hero) for item in staged.ready] == [
        ("Bravo", BRAVO),
        ("Gravy Bones", GRAVY),
    ]
    (question,) = staged.hero_questions
    assert (question.index, question.name, question.preselected) == (1, "Aggro", ())
    assert question.draft is not None
    assert question.draft.lines == (
        cut(BLOOD),
        put(SINK),
    )
    assert staged.loadout_questions == ()
    assert set(staged.offered) == {BRAVO, DORINTHEA, GRAVY}
    result = confirm_matchup_import(
        session, db, staged, hero_answers={1: HeroAnswer()}, loadout_answers={}
    )
    session.commit()
    assert result.created == (PlanKey(BRAVO), PlanKey(GRAVY))
    assert [(s.name, s.why) for s in result.skipped] == [("Aggro", SKIPPED_BY_USER)]
    matchups = deck_matchups(session, deck_id)
    assert matchups[BRAVO] == Matchup(
        hero=BRAVO,
        turn_order=TurnOrder.FIRST,
        note="Keep Sink Below.",
        fabrary_name="Bravo",
    )
    rules = {rule.hero: rule for rule in deck_rules(session, deck_id)}
    assert rules[BRAVO].lines == (
        cut(BLOOD),
        put(SINK),
    )
    assert rules[GRAVY].lines == swap_lines(TALISHAR, ANOTHOS)
    results = resolve_all(session, deck_id, db, today=TODAY)
    statuses = {r.matchup.hero: r.status for r in results}
    # The 7-card sample deck is too small: each has an open flag.
    assert all(r.open_flags for r in results)
    assert statuses == {
        BRAVO: MatchupStatus.NEEDS_ATTENTION,
        GRAVY: MatchupStatus.NEEDS_ATTENTION,
    }


def test_several_heroes_copy_rules(session: Session, db: CardDatabase) -> None:
    deck_id = make_deck(session, db)
    staged = stage(session, db, deck_id, block("Aggro", *SWAP))
    result = confirm_matchup_import(
        session,
        db,
        staged,
        hero_answers={
            0: HeroAnswer(
                (
                    DORINTHEA,
                    GRAVY,
                )
            )
        },
        loadout_answers={},
    )
    assert result.created == (PlanKey(DORINTHEA), PlanKey(GRAVY))
    rules = deck_rules(session, deck_id)
    assert len({rule.id for rule in rules}) == 2
    assert {rule.scope for rule in rules} == {
        HeroScope(hero=DORINTHEA),
        HeroScope(hero=GRAVY),
    }
    assert rules[0].lines == rules[1].lines
    assert set(deck_matchups(session, deck_id)) == {DORINTHEA, GRAVY}


def test_rerun_does_not_overwrite(session: Session, db: CardDatabase) -> None:
    deck_id = make_deck(session, db)
    staged = stage(session, db, deck_id)
    confirm_matchup_import(
        session,
        db,
        staged,
        hero_answers={1: HeroAnswer((DORINTHEA,))},
        loadout_answers={},
    )
    session.commit()
    deck = repo.get_deck(session, deck_id)
    edited = deck_matchups(session, deck_id)[BRAVO].replace(note="My own note")
    plans.save_matchup(session, deck, edited)
    session.commit()
    rules_before = deck_rules(session, deck_id)
    again = stage(session, db, deck_id)
    assert again.ready == ()
    assert again.hero_questions == ()
    assert [(s.heroes, s.why) for s in again.skipped] == [
        ((BRAVO,), NAME_IMPORTED),
        ((DORINTHEA,), NAME_IMPORTED),
        ((GRAVY,), NAME_IMPORTED),
    ]
    assert PlanKey(DORINTHEA) in again.taken
    result = confirm_matchup_import(
        session, db, again, hero_answers={}, loadout_answers={}
    )
    session.commit()
    assert result.created == ()
    assert deck_matchups(session, deck_id)[BRAVO].note == "My own note"
    assert deck_rules(session, deck_id) == rules_before


def test_hero_mismatch_fails(session: Session, db: CardDatabase) -> None:
    deck_id = make_deck(session, db)
    with pytest.raises(MatchupImportError) as info:
        stage_matchup_import(session, db, deck_id, parsed_pdf(hero=GRAVY))
    assert info.value.problems == (
        f"The decklist registration pdf is for {GRAVY}, but Dori is a {DORINTHEA} deck",
    )


def test_matchups_import_into_cc_and_ll_decks(
    session: Session, db: CardDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One PDF of a CC + LL hero: each import builds with its deck's format."""
    used: list[Format | None] = []

    def spy(
        database: CardDatabase, parsed: ParsedExports, *, fmt: Format | None = None
    ) -> ImportedDeck:
        used.append(fmt)
        return build_deck(database, parsed, fmt=fmt)

    monkeypatch.setattr(matchup_import, "build_deck", spy)
    parsed = parsed_pdf(block("Bravo", *SWAP))
    for deck_format in (Format.CC, Format.LL):
        deck_id = make_deck(session, db, deck_format)
        staged = stage_matchup_import(session, db, deck_id, parsed)
        assert set(staged.offered) <= {hero.key for hero in db.heroes(deck_format)}
        result = confirm_matchup_import(
            session, db, staged, hero_answers={}, loadout_answers={}
        )
        assert result.created == (PlanKey(BRAVO),)
        assert set(deck_matchups(session, deck_id)) == {BRAVO}
    assert used == [Format.CC, Format.LL]


def test_no_pdf_fails(session: Session, db: CardDatabase) -> None:
    deck_id = make_deck(session, db)
    parsed = parsed_pdf()
    text_only = dataclasses.replace(parsed, pdf=None)
    with pytest.raises(MatchupImportError, match="needs a decklist registration pdf"):
        stage_matchup_import(session, db, deck_id, text_only)


def test_change_not_in_latest_decklist_imported_with_warning(
    session: Session, db: CardDatabase
) -> None:
    """Owner decision: the line is left out, the rest imports, a warning stays."""
    deck_id = make_deck(session, db, side_equipment={BALL_BREAKER: 1})
    staged = stage(session, db, deck_id, block("Bravo", *SWAP, change(+1, ANOTHOS)))
    (ready,) = staged.ready
    assert ready.draft is not None
    warning = f"+1x {ANOTHOS}: {ANOTHOS} is no longer in the decklist; left out"
    assert ready.draft.warnings == (warning,)
    confirm_matchup_import(session, db, staged, hero_answers={}, loadout_answers={})
    assert deck_matchups(session, deck_id)[BRAVO].import_warnings == (warning,)
    (rule,) = deck_rules(session, deck_id)
    assert rule.lines == (
        cut(BLOOD),
        put(SINK),
    )


def test_unanswered_question_refused(session: Session, db: CardDatabase) -> None:
    deck_id = make_deck(session, db)
    staged = stage(session, db, deck_id)
    with pytest.raises(MatchupImportError) as info:
        confirm_matchup_import(
            session, db, staged, hero_answers={7: HeroAnswer()}, loadout_answers={}
        )
    assert info.value.problems == (
        "matchup 7 has no hero question",
        "matchup 'Aggro': pick heroes or skip it",
    )
    assert deck_matchups(session, deck_id) == {}


def test_hero_picked_twice_refused(session: Session, db: CardDatabase) -> None:
    deck_id = make_deck(session, db)
    staged = stage(session, db, deck_id)
    with pytest.raises(MatchupImportError) as info:
        confirm_matchup_import(
            session,
            db,
            staged,
            hero_answers={1: HeroAnswer((BRAVO,))},
            loadout_answers={},
        )
    assert info.value.problems == (f"{BRAVO} is picked for more than one matchup",)
    with pytest.raises(MatchupImportError, match="not a hero legal"):
        confirm_matchup_import(
            session,
            db,
            staged,
            hero_answers={1: HeroAnswer((CardKey("Kano"),))},
            loadout_answers={},
        )
    assert deck_matchups(session, deck_id) == {}


def test_two_matchups_on_one_hero_preselect_it(
    session: Session, db: CardDatabase
) -> None:
    deck_id = make_deck(session, db)
    staged = stage(session, db, deck_id, block("Bravo", *SWAP), block("bravo", *SWAP))
    assert [(q.index, q.name, q.preselected) for q in staged.hero_questions] == [
        (0, "Bravo", (BRAVO,)),
        (1, "bravo", (BRAVO,)),
    ]


def test_stale_stage_refused(session: Session, db: CardDatabase) -> None:
    deck_id = make_deck(session, db)
    staged = stage(session, db, deck_id)
    deck = repo.get_deck(session, deck_id)
    repo.set_loadout_choice(session, deck, {TALISHAR: 1})
    session.commit()
    with pytest.raises(StaleMatchupImportError, match="stage it again"):
        confirm_matchup_import(
            session, db, staged, hero_answers={1: HeroAnswer()}, loadout_answers={}
        )
    other = CardDatabase({card.key: card for card in db}, version="sample-2")
    with pytest.raises(StaleMatchupImportError, match="staged with card data"):
        confirm_matchup_import(
            session, other, staged, hero_answers={1: HeroAnswer()}, loadout_answers={}
        )


def test_format_change_makes_the_stage_stale(
    session: Session, db: CardDatabase
) -> None:
    deck_id = make_deck(session, db)
    staged = stage(session, db, deck_id)
    repo.update_deck(session, repo.get_deck(session, deck_id), deck_format=Format.SAGE)
    session.commit()
    with pytest.raises(StaleMatchupImportError, match="or format"):
        confirm_matchup_import(
            session, db, staged, hero_answers={1: HeroAnswer()}, loadout_answers={}
        )


def test_cleared_choice_is_stale_not_a_missing_choice(
    session: Session, db: CardDatabase
) -> None:
    """The snapshot is compared before the default loadout is derived."""
    deck_id = make_deck(
        session, db, default_loadout={TALISHAR: 1, ANOTHOS: 1}, side_equipment={}
    )
    deck = repo.get_deck(session, deck_id)
    repo.set_loadout_choice(session, deck, {TALISHAR: 1})
    session.commit()
    staged = stage(session, db, deck_id, block("Bravo", *SWAP))
    repo.set_loadout_choice(session, repo.get_deck(session, deck_id), None)
    session.commit()
    with pytest.raises(StaleMatchupImportError):
        confirm_matchup_import(session, db, staged, hero_answers={}, loadout_answers={})
    with pytest.raises(LoadoutChoiceNeededError):
        stage(session, db, deck_id, block("Bravo", *SWAP))


def test_rerun_after_a_sync_dropped_a_used_card(
    session: Session, db: CardDatabase
) -> None:
    """Skipped matchups are not drafted; a new one imports with its warning."""
    deck_id = make_deck(session, db)
    imported = (block("Bravo", *SWAP), block("Gravy Bones", change(+1, ANOTHOS)))
    confirm_matchup_import(
        session,
        db,
        stage(session, db, deck_id, *imported),
        hero_answers={},
        loadout_answers={},
    )
    session.commit()
    without_blood = DeckList(
        DORINTHEA,
        db,
        main={SINK: 2, STEELBLADE: 2, HALA: 1},
        side_cards={SINK: 1},
        default_loadout={TALISHAR: 1},
        side_equipment={ANOTHOS: 1, BALL_BREAKER: 1},
    )
    repo.add_version(session, repo.get_deck(session, deck_id), without_blood)
    session.commit()
    again = stage(session, db, deck_id, *imported, block("Aggro", *SWAP))
    assert [(s.heroes, s.why) for s in again.skipped] == [
        ((BRAVO,), NAME_IMPORTED),
        ((GRAVY,), NAME_IMPORTED),
    ]
    warning = f"-1x {BLOOD}: {BLOOD} is no longer in the decklist; left out"
    (question,) = again.hero_questions
    assert question.draft is not None
    assert question.draft.warnings == (warning,)  # the UI marks it "with changes"
    confirm_matchup_import(
        session,
        db,
        again,
        hero_answers={2: HeroAnswer((DORINTHEA,))},
        loadout_answers={},
    )
    assert deck_matchups(session, deck_id)[DORINTHEA].import_warnings == (warning,)


def test_rerun_skips_hand_resolved_names(session: Session, db: CardDatabase) -> None:
    """Owner decision: a name answered by hand is skipped next time, naming its heroes."""
    deck_id = make_deck(session, db)
    staged = stage(session, db, deck_id, block("Aggro", *SWAP), block("Aggro", *SWAP))
    confirm_matchup_import(
        session,
        db,
        staged,
        hero_answers={
            0: HeroAnswer(
                (
                    DORINTHEA,
                    GRAVY,
                )
            ),
            1: HeroAnswer(),
        },
        loadout_answers={},
    )
    session.commit()
    stored = deck_matchups(session, deck_id)
    assert {stored[DORINTHEA].fabrary_name, stored[GRAVY].fabrary_name} == {"Aggro"}
    again = stage(session, db, deck_id, block(" Aggro ", *SWAP), block("Aggro", *SWAP))
    assert again.hero_questions == ()
    assert [(s.index, s.heroes, s.why) for s in again.skipped] == [
        (0, (DORINTHEA, GRAVY), NAME_IMPORTED),
        (1, (DORINTHEA, GRAVY), NAME_IMPORTED),
    ]


def test_loadout_answer_used(session: Session, db: CardDatabase) -> None:
    """Two added weapons that can't share the hands: asked, then answered."""
    deck_id = make_deck(session, db)
    staged = stage(
        session,
        db,
        deck_id,
        block("Bravo", change(+1, ANOTHOS), change(+1, BALL_BREAKER)),
    )
    (asked,) = staged.loadout_questions
    assert asked.index == 0
    assert [c.subject for c in asked.question.conflicts] == ["hands"]
    assert staged.ready[0].draft is None
    with pytest.raises(MatchupImportError, match="answer its loadout question"):
        confirm_matchup_import(session, db, staged, hero_answers={}, loadout_answers={})
    with pytest.raises(MatchupImportError, match="has no loadout question"):
        confirm_matchup_import(
            session, db, staged, hero_answers={}, loadout_answers={3: {TALISHAR: 1}}
        )
    confirm_matchup_import(
        session, db, staged, hero_answers={}, loadout_answers={0: {BALL_BREAKER: 1}}
    )
    (rule,) = deck_rules(session, deck_id)
    assert rule.lines == swap_lines(TALISHAR, BALL_BREAKER)


def test_mapped_hero_taken_since_stage_skipped(
    session: Session, db: CardDatabase
) -> None:
    deck_id = make_deck(session, db)
    staged = stage(session, db, deck_id)
    plans.create_matchup(session, repo.get_deck(session, deck_id), Matchup(hero=GRAVY))
    session.commit()
    result = confirm_matchup_import(
        session, db, staged, hero_answers={1: HeroAnswer()}, loadout_answers={}
    )
    assert result.created == (PlanKey(BRAVO),)
    assert ((GRAVY,), ALREADY_THERE) in [(s.heroes, s.why) for s in result.skipped]
    assert deck_matchups(session, deck_id)[GRAVY] == Matchup(hero=GRAVY)
    assert [rule.hero for rule in deck_rules(session, deck_id)] == [BRAVO]


# --- Real exports -------------------------------------------------------------

DECK1_ASKED = {
    "Aggro",
    "Fai and Cindra, Draconic",
    "Kassai",
    "Dash IO",
    "Arakni, Marionette",
}
"""Deck 1's matchup names that map to no single plan (plans 1 and 4)."""

DECK1_ALWAYS_ASKED = DECK1_ASKED - {"Kassai", "Arakni, Marionette"}
"""Those whatever the card data says about which heroes are legal."""


def _new_deck(
    session: Session, db: CardDatabase, parsed: ParsedExports, choice: dict[str, int]
) -> int:
    """Create a deck through the sync service with a default-loadout choice."""
    staged = stage_sync(session, db, parsed, NEW_DECK, fmt=Format.CC)
    loadout_choice = None
    if isinstance(staged.loadout, NeedsChoice):
        loadout_choice = {CardKey(name): count for name, count in choice.items()}
    result = confirm_sync(session, db, staged, loadout_choice=loadout_choice)
    session.commit()
    return result.deck_id


@pytest.mark.slow
@pytest.mark.parametrize("default_head", ["Crown of Providence", "Balance of Justice"])
def test_import_from_pdf_fixture(
    session: Session, pdf_card_db: CardDatabase, default_head: str
) -> None:
    db = pdf_card_db
    parsed = parse_exports(db, pdf=FABRARY_DIR / "deck1.pdf")
    choice = {
        default_head: 1,
        "Reality Refractor": 1,
        "Calming Gesture": 1,
        "Fyendal's Spring Tunic": 1,
        "Lightning Greaves": 1,
    }
    deck_id = _new_deck(session, db, parsed, choice)
    staged = stage_matchup_import(session, db, deck_id, parsed)
    # Names of heroes that retire (Kassai, Marionette) may map to one hero instead.
    assert {q.name for q in staged.hero_questions} >= DECK1_ALWAYS_ASKED
    assert {q.name for q in staged.hero_questions} <= DECK1_ASKED
    assert staged.loadout_questions == ()
    assert all(item.draft is not None for item in staged.ready)
    pdf = parsed.pdf
    assert pdf is not None
    # Drafts are hero-agnostic: "Dash IO" goes to any hero not otherwise used.
    used = {item.hero for item in staged.ready}
    stand_in = next(hero for hero in staged.offered if hero not in used)
    answers = {
        q.index: HeroAnswer((stand_in,) if q.name == "Dash IO" else ())
        for q in staged.hero_questions
    }
    result = confirm_matchup_import(
        session, db, staged, hero_answers=answers, loadout_answers={}
    )
    session.commit()
    assert len(result.created) == len(staged.ready) + 1
    rules = {rule.hero: rule for rule in deck_rules(session, deck_id)}

    def loadout(hero: str) -> tuple[Line, ...]:
        rule = rules.get(CardKey(hero))
        found = () if rule is None else rule.lines
        return tuple(
            line for line in found if line.key is not None and is_loadout(line.key)
        )

    def is_loadout(key: CardKey) -> bool:
        return kind_of(key, db) is not ItemKind.DECK

    def added(lines: tuple[Line, ...]) -> set[CardKey]:
        return {line.key for line in lines if line.side is Side.ADD and line.key}

    providence = CardKey("Crown of Providence")
    betsy = loadout("Betsy, Skin in the Game")
    assert added(betsy) == (set() if default_head == providence.name else {providence})
    oscilio = loadout("Oscilio, Forked Continuum")
    assert CardKey("Crown of Reflection") in added(oscilio)
    stand = loadout(stand_in.name)
    # Only swaps are written: every added item takes a removed one's place.
    assert added(stand) == {CardKey("Iris of Reality"), CardKey("Phantasmal Footsteps")}
    for lines in (betsy, oscilio, stand):
        for line in lines:
            assert (line.replaces is not None) == (line.side is Side.ADD)
    by_name = {matchup.name: matchup for matchup in pdf.matchups}
    plan_names = {item.plan: item.name for item in staged.ready}
    plan_names[PlanKey(stand_in)] = "Dash IO"
    results = resolve_all(session, deck_id, db, today=TODAY)
    assert {r.matchup.hero for r in results} == {plan.hero for plan in result.created}
    for found in results:
        name = plan_names[found.matchup.key]
        source = by_name[name]
        expected = (
            MatchupStatus.NEEDS_ATTENTION if found.open_flags else MatchupStatus.READY
        )
        assert found.status is expected, name
        assert found.matchup.note == source.note, name
        # Legality follows the card data (bans, restrictions, Living Legends move).
        errors = [
            f
            for f in found.resolved.config.flags
            if f.level is FlagLevel.ERROR and f.code not in LEGALITY_CODES
        ]
        assert errors == [], name
        assert found.resolved.config.match_deck.total() == source.deck_size, name
        # A going-first or going-second plan says its turn order by its kind.
        built_in = found.matchup.key.built_in
        assert found.matchup.turn_order is (
            None if built_in else source.turn_order.preference
        )
        assert found.matchup.fat_deck is (source.deck_size > 60)


@pytest.mark.slow
def test_sage_deck_import(session: Session, pinned_card_db: CardDatabase) -> None:
    """A SAGE deck imports its matchups."""
    db = pinned_card_db
    parsed = parse_exports(
        db,
        text=(FABRARY_DIR / "sage.txt").read_text(encoding="utf-8"),
        pdf=FABRARY_DIR / "sage.pdf",
    )
    staged_sync = stage_sync(session, db, parsed, NEW_DECK)
    choice = None
    if isinstance(staged_sync.loadout, NeedsChoice):
        picks = Counter(staged_sync.loadout.fixed)
        for conflict in staged_sync.loadout.options:
            picks[conflict.candidates[0]] = 1
        choice = dict(picks)
    deck_id = confirm_sync(session, db, staged_sync, loadout_choice=choice).deck_id
    session.commit()
    staged = stage_matchup_import(session, db, deck_id, parsed)
    answers = {q.index: HeroAnswer() for q in staged.hero_questions}
    loadout_answers = {}
    for asked in staged.loadout_questions:
        picks = Counter(asked.question.fixed)
        for conflict in asked.question.conflicts:
            picks[conflict.candidates[0]] = 1
        loadout_answers[asked.index] = dict(picks)
    result = confirm_matchup_import(
        session, db, staged, hero_answers=answers, loadout_answers=loadout_answers
    )
    session.commit()
    matchups = deck_matchups(session, deck_id)
    assert set(matchups) == {plan.hero for plan in result.created}
    assert all(not matchup.fat_deck for matchup in matchups.values())
    assert parsed.pdf is not None
    notes = {matchup.name: matchup.note for matchup in parsed.pdf.matchups}
    assert all(
        matchup.note == notes[str(matchup.fabrary_name)]
        for matchup in matchups.values()
    )
    for rule in deck_rules(session, deck_id):
        assert rule.hero in matchups
        assert rule.priority == 0


def test_import_into_a_deck_with_a_left_out_card(
    session: Session, db: CardDatabase
) -> None:
    extra = CardKey("Sink Below Again", Pitch.RED)
    cards = {c.key: c for c in db}
    cards[extra] = db.get(SINK).model_copy(update={"key": extra})
    older = CardDatabase(cards, version=VERSION)
    deck_id = make_deck(session, older, main={SINK: 2, BLOOD: 2, extra: 1})
    staged = stage(session, db, deck_id, block("Bravo", *SWAP))
    confirm_matchup_import(session, db, staged, hero_answers={}, loadout_answers={})
    assert BRAVO in deck_matchups(session, deck_id)


def as_suggested(staged: StagedMatchupImport) -> dict[int, HeroAnswer]:
    return {
        q.index: HeroAnswer(q.preselected, q.kind, q.variant_name)
        for q in staged.hero_questions
    }


def test_first_and_second_become_variants(session: Session, db: CardDatabase) -> None:
    deck_id = make_deck(session, db)
    staged = stage(
        session,
        db,
        deck_id,
        block("Bravo First", *SWAP, turn_order=PdfTurnOrder.FIRST),
        block("Bravo 2nd", *SWAP, turn_order=PdfTurnOrder.SECOND),
    )
    result = confirm_matchup_import(
        session, db, staged, hero_answers=as_suggested(staged), loadout_answers={}
    )
    first = PlanKey(BRAVO, PlanKind.FIRST)
    second = PlanKey(BRAVO, PlanKind.SECOND)
    assert result.created == (first, second)
    deck = repo.get_deck(session, deck_id)
    stored = plans.list_matchups(session, deck)
    assert [(m.key, m.turn_order) for m in stored] == [(first, None), (second, None)]
    rules = plans.list_hero_rules(session, deck, BRAVO)
    assert len(rules) == 2
    for matchup in stored:
        assert sum(matchup.is_enabled(r) for r in rules) == 1


def test_variant_slots(session: Session, db: CardDatabase) -> None:
    deck_id = make_deck(session, db)
    deck = repo.get_deck(session, deck_id)
    plans.create_matchup(session, deck, Matchup(hero=BRAVO))
    session.commit()
    staged = stage(
        session,
        db,
        deck_id,
        block("Bravo slow", *SWAP),
        block("Bravo SLOW", *SWAP),
    )
    assert PlanKey(BRAVO) in staged.taken
    same = {
        0: HeroAnswer((BRAVO,), PlanKind.CUSTOM, "Slow"),
        1: HeroAnswer((BRAVO,), PlanKind.CUSTOM, "SLOW"),
    }
    plain = {0: HeroAnswer((BRAVO,)), 1: HeroAnswer()}
    for answers in (same, plain):
        with pytest.raises(MatchupImportError):
            confirm_matchup_import(
                session, db, staged, hero_answers=answers, loadout_answers={}
            )
    assert [m.key for m in plans.list_matchups(session, deck)] == [PlanKey(BRAVO)]
    # A picked slot taken since the stage is refused, like a picked hero.
    plans.create_matchup(
        session, deck, Matchup(hero=BRAVO, kind=PlanKind.CUSTOM, variant_name="slow")
    )
    session.commit()
    taken = {0: HeroAnswer((BRAVO,), PlanKind.CUSTOM, "Slow"), 1: HeroAnswer()}
    with pytest.raises(MatchupImportError, match="already has a matchup"):
        confirm_matchup_import(
            session, db, staged, hero_answers=taken, loadout_answers={}
        )


def test_rerun_names_a_hero_with_two_plans_once(
    session: Session, db: CardDatabase
) -> None:
    deck_id = make_deck(session, db)
    deck = repo.get_deck(session, deck_id)
    for kind in (PlanKind.FIRST, PlanKind.SECOND):
        plans.create_matchup(
            session, deck, Matchup(hero=BRAVO, kind=kind, fabrary_name="Aggro")
        )
    session.commit()
    (skipped,) = stage(session, db, deck_id, block("Aggro", *SWAP)).skipped
    assert skipped.heroes == (BRAVO,)


AGGRO_TAG = CardKey("@tag:Aggro")


def test_import_into_a_target(session: Session, db: CardDatabase) -> None:
    deck_id = make_deck(session, db)
    staged = stage(session, db, deck_id, block("Aggro???", *SWAP))
    (question,) = staged.hero_questions
    assert (question.preselected, question.target) == ((), AGGRO_TAG)
    assert AGGRO_TAG in staged.offered_targets
    with pytest.raises(MatchupImportError, match="heroes or one class or tag"):
        confirm_matchup_import(
            session,
            db,
            staged,
            hero_answers={0: HeroAnswer((BRAVO, AGGRO_TAG))},
            loadout_answers={},
        )
    result = confirm_matchup_import(
        session,
        db,
        staged,
        hero_answers={0: HeroAnswer((AGGRO_TAG,))},
        loadout_answers={},
    )
    session.commit()
    assert result.created == (PlanKey(AGGRO_TAG),)
    (rule,) = deck_rules(session, deck_id)
    assert rule.scope == HeroScope(hero=AGGRO_TAG)
    again = stage(session, db, deck_id, block("Aggro???", *SWAP), block("aggro", *SWAP))
    assert [(s.name, s.why) for s in again.skipped] == [("Aggro???", NAME_IMPORTED)]
    (question,) = again.hero_questions
    assert question.target is None  # its plan is taken


# --- Names listing several heroes ----------------------------------------------


def with_heroes(db: CardDatabase) -> CardDatabase:
    """Return ``db`` plus two CC heroes called "Zed" and one legal nowhere."""
    cards = {card.key: card for card in db}
    for name, legality in (
        ("Zed, One", {Format.CC: True}),
        ("Zed, Two", {Format.CC: True}),
        ("Nope, Nowhere", {}),
    ):
        hero = make_card(
            name, Pitch.WHITE, types=frozenset({"hero"}), legality=legality
        )
        cards[hero.key] = hero
    return CardDatabase(cards, version=db.version)


def test_a_listed_name_preselects_its_heroes(
    session: Session, db: CardDatabase
) -> None:
    deck_id = make_deck(session, db)
    staged = stage(session, db, deck_id, block("Bravo and Gravy, Wide", *SWAP))
    (question,) = staged.hero_questions
    assert (question.preselected, question.kind, question.variant_name) == (
        (BRAVO, GRAVY),
        PlanKind.CUSTOM,
        "Wide",
    )
    assert (question.left_out, question.target) == ((), None)
    result = confirm_matchup_import(
        session, db, staged, hero_answers=as_suggested(staged), loadout_answers={}
    )
    assert result.created == tuple(
        PlanKey(hero, PlanKind.CUSTOM, "Wide") for hero in (BRAVO, GRAVY)
    )


def test_a_list_names_the_heroes_left_out(session: Session, db: CardDatabase) -> None:
    db = with_heroes(db)
    deck_id = make_deck(session, db)
    plans.create_matchup(
        session,
        repo.get_deck(session, deck_id),
        Matchup(hero=BRAVO, kind=PlanKind.CUSTOM, variant_name="wide"),
    )
    session.commit()
    staged = stage(
        session, db, deck_id, block("Zed, Nope, Bravo and Gravy, Wide", *SWAP)
    )
    (question,) = staged.hero_questions
    assert question.preselected == (GRAVY,)
    assert question.left_out == (
        LeftOutHero(
            "Zed", LeftOut.SHARED, candidates=(CardKey("Zed, One"), CardKey("Zed, Two"))
        ),
        LeftOutHero("Nope, Nowhere", LeftOut.ILLEGAL),
        LeftOutHero(f"{BRAVO} — Wide", LeftOut.TAKEN),
    )


def test_stage_uses_stored_nicknames(session: Session, db: CardDatabase) -> None:
    repo.set_hero_nicknames(session, HeroNicknames({str(BRAVO.name): "Brav"}))
    deck_id = make_deck(session, db)
    staged = stage(
        session, db, deck_id, block("Brav: Anthony", *SWAP), block("Brav: Luke", *SWAP)
    )
    assert staged.hero_questions == ()
    assert [item.plan for item in staged.ready] == [
        PlanKey(BRAVO, PlanKind.CUSTOM, "Anthony"),
        PlanKey(BRAVO, PlanKind.CUSTOM, "Luke"),
    ]
    result = confirm_matchup_import(
        session, db, staged, hero_answers={}, loadout_answers={}
    )
    session.commit()
    assert result.created == tuple(item.plan for item in staged.ready)
    plans_made = plans.list_matchups(session, repo.get_deck(session, deck_id))
    assert {m.key for m in plans_made} == set(result.created)


def test_stage_asks_shared_short_name(session: Session, db: CardDatabase) -> None:
    db = with_heroes(db)
    deck_id = make_deck(session, db)
    staged = stage(session, db, deck_id, block("Zed: Peter", *SWAP))
    (question,) = staged.hero_questions
    assert question.preselected == ()
    assert (question.kind, question.variant_name, question.name_guess) == (
        PlanKind.CUSTOM,
        "Peter",
        "Peter",
    )
    (item,) = question.left_out
    assert (item.why, item.candidates) == (
        LeftOut.SHARED,
        (CardKey("Zed, One"), CardKey("Zed, Two")),
    )


@pytest.mark.parametrize(
    ("name", "guess"),
    [
        ("Aggro first", "first"),  # a target question: the words after it
        ("Aggro", "Aggro"),
        ("Zed: Peter", "Peter"),
        ("Bravo and Zed, Wide", "Wide"),
        ("Some other name", "Some other name"),
    ],
)
def test_every_question_prefills_the_custom_name(
    session: Session, db: CardDatabase, name: str, guess: str
) -> None:
    db = with_heroes(db)
    deck_id = make_deck(session, db)
    staged = stage(session, db, deck_id, block(name, *SWAP))
    (question,) = staged.hero_questions
    assert question.name_guess == guess


def test_stage_skips_existing_variant(session: Session, db: CardDatabase) -> None:
    deck_id = make_deck(session, db)
    plans.create_matchup(
        session,
        repo.get_deck(session, deck_id),
        Matchup(hero=BRAVO, kind=PlanKind.CUSTOM, variant_name="wide"),
    )
    session.commit()
    staged = stage(session, db, deck_id, block("Bravo: Wide", *SWAP))
    assert staged.ready == ()
    assert [(s.name, s.why) for s in staged.skipped] == [("Bravo: Wide", ALREADY_THERE)]


def test_a_ready_name_fills_only_the_plain_plan(
    session: Session, db: CardDatabase
) -> None:
    deck_id = make_deck(session, db)
    staged = stage(
        session,
        db,
        deck_id,
        block("Bravo", *SWAP),
        block("Bravo and Gravy", *SWAP),
        block("Bravo and Gravy, Wide", *SWAP),
    )
    plain, wide = staged.hero_questions
    assert plain.preselected == (GRAVY,)
    assert plain.left_out == (LeftOutHero(str(BRAVO), LeftOut.READY, "Bravo"),)
    assert (wide.preselected, wide.left_out) == ((BRAVO, GRAVY), ())


def test_a_list_with_nothing_free(session: Session, db: CardDatabase) -> None:
    deck_id = make_deck(session, db)
    staged = stage(
        session,
        db,
        deck_id,
        block("Bravo", *SWAP),
        block("Gravy Bones", *SWAP),
        block("Bravo and Gravy", *SWAP),
    )
    (question,) = staged.hero_questions
    assert question.preselected == ()
    assert [item.why for item in question.left_out] == [LeftOut.READY] * 2


def test_names_to_confirm_may_preselect_the_same_plan(
    session: Session, db: CardDatabase
) -> None:
    deck_id = make_deck(session, db)
    staged = stage(
        session,
        db,
        deck_id,
        block("Bravo and Gravy, Wide", *SWAP),
        block("Gravy and Bravo, Wide", *SWAP),
    )
    first, second = staged.hero_questions
    assert BRAVO in first.preselected
    assert BRAVO in second.preselected
    assert (first.left_out, second.left_out) == ((), ())
