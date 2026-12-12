"""Tests for turning Fabrary exports into a DeckList (split inference)."""

from collections import Counter
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.cards.database import CardDatabase
from fab_sideboard_companion.changes.loadout_pick import pick_default
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.domain.enums import EquipZone, Format, Pitch
from fab_sideboard_companion.domain.hero_names import HeroNicknames
from fab_sideboard_companion.domain.loadout import DerivedLoadout, derive_default
from fab_sideboard_companion.importers.fabrary.deck import (
    MAX_ROTATED_HEROES,
    FabraryDeckError,
    ImportedDeck,
    SplitNoteKind,
    UnsidedReport,
    deck_from_exports,
    format_options,
    hero_formats,
    resolve_sheet_line,
)
from fab_sideboard_companion.importers.fabrary.name_images import printed_as_text
from fab_sideboard_companion.importers.fabrary.pdf import (
    YELLOW_PITCHLESS_NAMES,
    ChangeAction,
    FabraryMatchup,
    FabraryPdfExport,
    MatchupChange,
    PdfCardLine,
    PdfTurnOrder,
    PicturedChange,
    SheetColumn,
    compare_decklists,
    split_sheet_name,
)
from fab_sideboard_companion.importers.fabrary.text import parse_text_export

if TYPE_CHECKING:
    from pathlib import Path

    from syrupy.assertion import SnapshotAssertion

    from fab_sideboard_companion.domain.cards import Card
    from fab_sideboard_companion.importers.fabrary.text import FabraryTextExport
    from tests.importers.conftest import PdfExport

DORINTHEA = CardKey("Dorinthea Ironsong")
SINK = CardKey("Sink Below", Pitch.RED)
STEELBLADE = CardKey("Glistening Steelblade", Pitch.YELLOW)
BLOOD = CardKey("Blood on Her Hands", Pitch.YELLOW)
HALA = CardKey("Hala Goldenhelm")
TALISHAR = CardKey("Talishar, the Lost Prince")
PARRY = CardKey("Parry Blade")
LINK = "01ARZ3NDEKTSV4RRFFQ69G5FAV"

TEXT = f"""Name: Test deck
Hero: Dorinthea Ironsong
Format: Classic Constructed

Arena cards
1x Talishar, the Lost Prince
1x Parry Blade

Deck cards
3x Sink Below (red)
2x Glistening Steelblade (yellow)
2x Blood on Her Hands (yellow)
1x Hala Goldenhelm

See the full deck @ https://fabrary.net/decks/{LINK}
"""
"""A small CC deck of sample cards: 2 loadout cards and 8 deck cards."""

SHEET: list[tuple[int, str, SheetColumn]] = [
    (1, "Talishar, the Lost Prince", SheetColumn.EQUIPMENT),
    (1, "Parry Blade", SheetColumn.EQUIPMENT),
    (3, "Sink Below", SheetColumn.WHITE_OR_RED),
    (1, "Hala Goldenhelm", SheetColumn.WHITE_OR_RED),
    (2, "Glistening Steelblade", SheetColumn.YELLOW),
    (2, "Blood on Her Hands", SheetColumn.YELLOW),
]
"""The same deck as ``TEXT``, as PDF sheet lines."""


def sheet_line(
    name: str, column: SheetColumn, count: int = 1, line: int = 1
) -> PdfCardLine:
    """Return a sheet line on page 1; a name ending in dots may be cut."""
    name, truncated = split_sheet_name(name)
    return PdfCardLine(
        name=name, count=count, column=column, page=1, line=line, truncated=truncated
    )


def change(delta: int, key: CardKey) -> MatchupChange:
    """Return a ``+Nx``/``-Nx`` change line."""
    action = ChangeAction.ADD if delta > 0 else ChangeAction.REMOVE
    return MatchupChange(key=key, count=abs(delta), action=action)


def matchup(name: str, size: int, *changes: MatchupChange) -> FabraryMatchup:
    """Return a matchup block without a note."""
    return FabraryMatchup(
        name=name,
        turn_order=PdfTurnOrder.NO_PREFERENCE,
        deck_size=size,
        changes=changes,
        note="",
    )


def pdf_export(
    *matchups: FabraryMatchup,
    hero: str = "Dorinthea Ironsong",
    lines: list[tuple[int, str, SheetColumn]] | None = None,
    warnings: tuple[str, ...] = (),
) -> FabraryPdfExport:
    """Return a decklist registration pdf of ``SHEET`` (or ``lines``) with the matchups."""
    sheet = [
        sheet_line(name, column, count, number)
        for number, (count, name, column) in enumerate(lines or SHEET, start=1)
    ]
    return FabraryPdfExport(
        hero=hero, lines=tuple(sheet), matchups=matchups, warnings=warnings
    )


def with_cards(card_db: CardDatabase, *cards: Card) -> CardDatabase:
    """Return the sample database plus extra cards."""
    return CardDatabase(
        {**{card.key: card for card in card_db}, **{c.key: c for c in cards}}
    )


def copy_card(card_db: CardDatabase, key: CardKey, new: CardKey) -> Card:
    """Return a copy of a sample card under another key."""
    return card_db.get(key).model_copy(update={"key": new})


def errors_of(
    card_db: CardDatabase,
    *,
    text: FabraryTextExport | None = None,
    pdf: FabraryPdfExport | None = None,
) -> tuple[str, ...]:
    """Return the errors of exports that must fail."""
    with pytest.raises(FabraryDeckError) as info:
        deck_from_exports(card_db, text=text, pdf=pdf)
    return info.value.errors


def dropped_of(
    card_db: CardDatabase,
    *,
    text: FabraryTextExport | None = None,
    pdf: FabraryPdfExport | None = None,
) -> tuple[str, ...]:
    """Return the matchup warnings of exports that import with lines left out."""
    deck = deck_from_exports(card_db, text=text, pdf=pdf)
    return tuple(warning for m in deck.matchups for warning in m.warnings)


def zones(deck: DeckList) -> dict[str, list[tuple[str, int]]]:
    """Return the decklist's zones as sorted (key, count) lists."""
    return {
        name: sorted((str(key), count) for key, count in counts.items())
        for name, counts in (
            ("main", deck.main),
            ("default_loadout", deck.default_loadout),
            ("side_cards", deck.side_cards),
            ("side_equipment", deck.side_equipment),
            ("demi_heroes", deck.demi_heroes),
        )
    }


# --- Deck facts and zones -----------------------------------------------------


def test_no_pdf_all_main(card_db: CardDatabase) -> None:
    deck = deck_from_exports(card_db, text=parse_text_export(TEXT))
    assert (deck.name, deck.format, deck.deck_link) == ("Test deck", Format.CC, LINK)
    assert deck.decklist.hero == DORINTHEA
    assert deck.decklist.main == Counter({SINK: 3, STEELBLADE: 2, BLOOD: 2, HALA: 1})
    assert deck.decklist.default_loadout == Counter({TALISHAR: 1, PARRY: 1})
    assert not deck.decklist.sideboard
    assert not deck.split_notes
    assert not deck.warnings


def test_pdf_only_same_decklist_as_text(card_db: CardDatabase) -> None:
    from_pdf = deck_from_exports(card_db, pdf=pdf_export(), fmt=Format.CC)
    from_text = deck_from_exports(card_db, text=parse_text_export(TEXT))
    assert from_pdf.decklist == from_text.decklist
    assert (from_pdf.name, from_pdf.format) == ("Dorinthea Ironsong", Format.CC)
    assert from_pdf.deck_link is None


EVO = CardKey("Evo Battery Pack", Pitch.YELLOW)
POLLY = CardKey("Polly Cranka")
QUIVER = CardKey("Driftwood Quiver")
PURPLE = CardKey("Soul of Purple", Pitch.PURPLE)


@pytest.mark.parametrize(
    ("key", "column", "zone_names", "added_deck_cards"),
    [
        (EVO, SheetColumn.YELLOW, ("main", "side_cards"), 1),
        (POLLY, SheetColumn.EQUIPMENT, ("default_loadout", "side_equipment"), 0),
        (QUIVER, SheetColumn.EQUIPMENT, ("default_loadout", "side_equipment"), 0),
        (PURPLE, SheetColumn.PURPLE, ("main", "side_cards"), 1),
    ],
)
def test_routing_through_split_inference(
    card_db: CardDatabase,
    key: CardKey,
    column: SheetColumn,
    zone_names: tuple[str, str],
    added_deck_cards: int,
) -> None:
    """Deck equipment, perched companions, quivers and purple cards (2 copies).

    A matchup adds one copy, so one is main and one side. Only deck cards
    count in the sizes: the default is the 8 sample deck cards plus the main
    copy of a deck card, and the matchup adds the side copy.
    """
    database = with_cards(card_db, copy_card(card_db, SINK, PURPLE))
    lines = [*SHEET, (2, key.name, column)]
    default = 8 + added_deck_cards
    pdf = pdf_export(
        matchup("Kano", default + added_deck_cards, change(+1, key)), lines=lines
    )
    deck = deck_from_exports(database, pdf=pdf)
    found = zones(deck.decklist)
    main_zone, side_zone = zone_names
    assert (str(key), 1) in found[main_zone]
    assert found[side_zone] == [(str(key), 1)]
    assert deck.decklist.match_deck_count == default
    assert not deck.split_notes


EXTRA_CARDS = """1x Parry Blade
1x Levia, Redeemed
1x Blasmophet, Levia Consumed
1x Agility
1x Kano
1x Marked
"""
"""A Demi-Hero, a back face, a token, a hero and a non-deck entry."""


def test_demi_hero_tokens_and_back_faces_routed(card_db: CardDatabase) -> None:
    text = TEXT.replace("1x Parry Blade\n", EXTRA_CARDS)
    deck = deck_from_exports(card_db, text=parse_text_export(text))
    assert deck.decklist.demi_heroes == Counter({CardKey("Levia, Redeemed"): 1})
    assert deck.warnings == (
        "1x Agility dropped: a token",
        "1x Blasmophet, Levia Consumed dropped: a back face (only front faces count)",
        "1x Kano dropped: a hero card",
        "1x Marked dropped: not a playable card",
    )


def test_no_export_given(card_db: CardDatabase) -> None:
    assert errors_of(card_db) == (
        "no export given: give the card list txt, the decklist registration pdf or both",
    )


def hero_legal_in(card_db: CardDatabase, *formats: Format) -> CardDatabase:
    """Return the sample database plus "Twin Hero", legal in ``formats`` only."""
    hero = copy_card(card_db, DORINTHEA, CardKey("Twin Hero")).model_copy(
        update={"legality": {fmt: fmt in formats for fmt in Format}}
    )
    return with_cards(card_db, hero)


@pytest.mark.parametrize(
    ("hero", "legal", "options"),
    [
        ("Dorinthea Ironsong", (Format.CC, Format.LL), (Format.CC, Format.LL)),
        ("Kayo, Armed and Dangerous", (Format.LL,), ()),  # a Living Legend
        ("Kano", (Format.SAGE,), ()),
        ("Chane", (Format.SAGE,), ()),  # SAGE-banned (benched): still Silver Age
        ("Oscilio", (Format.SAGE,), ()),
    ],
)
def test_hero_formats(
    card_db: CardDatabase,
    hero: str,
    legal: tuple[Format, ...],
    options: tuple[Format, ...],
) -> None:
    card = card_db.get(CardKey(hero))
    assert (hero_formats(card), format_options(card)) == (legal, options)
    deck = deck_from_exports(card_db, pdf=pdf_export(hero=hero))
    expected = legal[0] if len(legal) == 1 else None
    assert (deck.format, deck.format_options, deck.name) == (expected, options, hero)


def test_pdf_only_cc_hero_leaves_cc_or_ll(card_db: CardDatabase) -> None:
    deck = deck_from_exports(card_db, pdf=pdf_export())
    assert deck.format is None
    assert deck.format_options == (Format.CC, Format.LL)


def test_pdf_only_hero_legal_nowhere_offers_every_format(
    card_db: CardDatabase,
) -> None:
    database = hero_legal_in(card_db)
    assert hero_formats(database.get(CardKey("Twin Hero"))) == ()
    deck = deck_from_exports(database, pdf=pdf_export(hero="Twin Hero"))
    assert (deck.format, deck.format_options) == (None, tuple(Format))


def test_pdf_only_hero_legal_in_several_offers_those(card_db: CardDatabase) -> None:
    database = hero_legal_in(card_db, Format.CC, Format.SAGE)
    deck = deck_from_exports(database, pdf=pdf_export(hero="Twin Hero"))
    assert (deck.format, deck.format_options) == (None, (Format.CC, Format.SAGE))


ROTATED = ["Zeta Rot", "Yodel Rot", "Xylo Rot", "Wren Rot", "Vex Rot"]
"""Made-up heroes legal in Living Legend only, each with its own first word."""


def with_rotated(card_db: CardDatabase, *extra: Card) -> CardDatabase:
    """Return the sample database plus ``ROTATED`` and ``extra`` cards."""
    rotated = [
        copy_card(card_db, DORINTHEA, CardKey(name)).model_copy(
            update={"legality": {fmt: fmt is Format.LL for fmt in Format}}
        )
        for name in ROTATED
    ]
    return with_cards(card_db, *rotated, *extra)


def inferred(
    database: CardDatabase,
    names: list[str],
    *,
    fmt: Format | None = None,
    nicknames: HeroNicknames | None = None,
) -> tuple[Format | None, tuple[Format, ...]]:
    """Return the format and options of a PDF-only import with matchups of ``names``."""
    pdf = pdf_export(*(matchup(name, 40) for name in names))
    deck = deck_from_exports(database, pdf=pdf, fmt=fmt, nicknames=nicknames)
    return deck.format, deck.format_options


@pytest.mark.parametrize("rotated", range(len(ROTATED) + 1))
def test_pdf_only_format_inferred_from_matchup_heroes(
    card_db: CardDatabase, rotated: int
) -> None:
    names = ["Bravo", *ROTATED[:rotated]]
    expected = Format.CC if rotated <= MAX_ROTATED_HEROES else Format.LL
    assert inferred(with_rotated(card_db), names) == (expected, ())


def test_pdf_only_format_counts_heroes_not_matchups(card_db: CardDatabase) -> None:
    names = [
        "Zeta Rot",
        "Zeta Rot First",
        "Zeta Rot Second",
        "Zeta Rot vs aggro",
        "Zeta",
    ]
    assert inferred(with_rotated(card_db), names) == (Format.CC, ())


def test_pdf_only_format_matchups_naming_no_hero_give_cc(card_db: CardDatabase) -> None:
    assert inferred(card_db, ["Aggro", "Tempo"]) == (Format.CC, ())


def test_pdf_only_format_shared_short_name_counts_nobody(card_db: CardDatabase) -> None:
    shared = [
        copy_card(card_db, DORINTHEA, CardKey("Shared One")),
        copy_card(card_db, DORINTHEA, CardKey("Shared Two")).model_copy(
            update={"legality": {fmt: fmt is Format.LL for fmt in Format}}
        ),
    ]
    database = with_rotated(card_db, *shared)
    names = ["Shared", *ROTATED[:3]]
    assert inferred(database, names) == (Format.CC, ())


def test_pdf_only_format_hero_list_counts_each_hero(card_db: CardDatabase) -> None:
    names = ["Zeta Rot and Bravo", *ROTATED[1:4]]
    assert inferred(with_rotated(card_db), names) == (Format.LL, ())


def test_pdf_only_format_reads_nicknames(card_db: CardDatabase) -> None:
    database = with_rotated(card_db)
    names = ["Zed", *ROTATED[1:4]]
    nicknames = HeroNicknames({"Zeta Rot": "Zed"})
    assert inferred(database, names) == (Format.CC, ())
    assert inferred(database, names, nicknames=nicknames) == (Format.LL, ())


def test_pdf_only_format_without_matchups_stays_open(card_db: CardDatabase) -> None:
    assert inferred(card_db, []) == (None, (Format.CC, Format.LL))


def test_pdf_only_format_other_options_stay_open(card_db: CardDatabase) -> None:
    database = hero_legal_in(card_db, Format.CC, Format.SAGE)
    pdf = pdf_export(matchup("Aggro", 40), hero="Twin Hero")
    deck = deck_from_exports(database, pdf=pdf)
    assert (deck.format, deck.format_options) == (None, (Format.CC, Format.SAGE))


def test_pdf_only_format_cc_banned_hero_stays_open(card_db: CardDatabase) -> None:
    banned = copy_card(card_db, DORINTHEA, CardKey("Twin Hero")).model_copy(
        update={"banned": {Format.CC: True}}
    )
    database = with_cards(card_db, banned)
    pdf = pdf_export(matchup("Aggro", 40), hero="Twin Hero")
    deck = deck_from_exports(database, pdf=pdf)
    assert (deck.format, deck.format_options) == (None, (Format.CC, Format.LL))


def test_pdf_only_format_fmt_wins(card_db: CardDatabase) -> None:
    assert inferred(card_db, ["Bravo"], fmt=Format.LL) == (Format.LL, ())


def test_pdf_only_format_txt_wins(card_db: CardDatabase) -> None:
    database = with_rotated(card_db)
    pdf = pdf_export(*(matchup(name, 40) for name in ROTATED))
    deck = deck_from_exports(database, text=parse_text_export(TEXT), pdf=pdf)
    assert (deck.format, deck.format_options) == (Format.CC, ())


@pytest.mark.parametrize("hero", ["Dorinthea Ironsong", "Kayo, Armed and Dangerous"])
def test_pdf_only_fmt_is_used(card_db: CardDatabase, hero: str) -> None:
    deck = deck_from_exports(card_db, pdf=pdf_export(hero=hero), fmt=Format.CC)
    assert (deck.format, deck.format_options) == (Format.CC, ())


def test_fmt_is_ignored_with_a_card_list_txt(card_db: CardDatabase) -> None:
    deck = deck_from_exports(card_db, text=parse_text_export(TEXT), fmt=Format.LL)
    assert (deck.format, deck.format_options) == (Format.CC, ())


def test_card_errors_of_a_hero_legal_nowhere(card_db: CardDatabase) -> None:
    lines = [*SHEET, (1, "Nope One", SheetColumn.BLUE)]
    pdf = pdf_export(hero="Twin Hero", lines=lines)
    (error,) = errors_of(hero_legal_in(card_db), pdf=pdf)
    assert error.startswith("page 1, line 7: unknown card: Nope One")


def test_card_list_txt_hero_legality_not_used(card_db: CardDatabase) -> None:
    """With a card list txt, its format wins (no inference from the hero)."""
    text = TEXT.replace("Dorinthea Ironsong", "Kayo, Armed and Dangerous")
    deck = deck_from_exports(card_db, text=parse_text_export(text))
    assert deck.format is Format.CC


@pytest.mark.parametrize(
    ("hero", "expected"),
    [
        ("Nobody Known", "page 1: hero unknown card: Nobody Known"),
        ("Sink Below", "page 1: 'Sink Below' is not a hero"),
    ],
)
def test_bad_hero(card_db: CardDatabase, hero: str, expected: str) -> None:
    (error,) = errors_of(card_db, pdf=pdf_export(hero=hero))
    assert error.startswith(expected)


def test_loose_names_take_the_card_key(card_db: CardDatabase) -> None:
    """Text lines and matchup changes naming a card loosely count as that card."""
    text = TEXT.replace("1x Hala Goldenhelm", "1x hala goldenhelm")
    deck = deck_from_exports(card_db, text=parse_text_export(text))
    assert deck.decklist.total_copies(CardKey("Hala Goldenhelm")) == 1
    loose = change(-1, CardKey("hala goldenhelm"))
    deck = deck_from_exports(card_db, pdf=pdf_export(matchup("Vs", 7, loose)))
    assert deck.decklist.total_copies(CardKey("Hala Goldenhelm")) == 1


def test_unknown_decklist_card_still_fails(card_db: CardDatabase) -> None:
    text = TEXT.replace("1x Hala Goldenhelm", "1x Shadow of Nonexistence (purple)")
    (error,) = errors_of(card_db, text=parse_text_export(text))
    assert error.startswith("line 13: unknown card: Shadow of Nonexistence (purple)")
    assert "not in the card data" in error
    lines = [*SHEET[:3], (1, "Shadow of Nonexistence", SheetColumn.PURPLE)]
    (error,) = errors_of(card_db, pdf=pdf_export(lines=lines))
    assert error.startswith("page 1, line 4: unknown card: Shadow of Nonexistence")


def test_export_warnings_carried(card_db: CardDatabase) -> None:
    text = parse_text_export(TEXT + "\nMore cards\n1x Hala Goldenhelm\n")
    assert text.warnings
    pdf = pdf_export(warnings=("page 1, line 9: 'Foo' (yellow) is listed again",))
    deck = deck_from_exports(card_db, text=text, pdf=pdf)
    assert deck.warnings == (*text.warnings, *pdf.warnings)
    assert deck.decklist.main[HALA] == 2


# --- PDF sheet lines ------------------------------------------------------------


def test_white_or_red_rule(card_db: CardDatabase) -> None:
    """Pitchless or red, whichever exists and is not a token."""
    column = SheetColumn.WHITE_OR_RED
    assert resolve_sheet_line(sheet_line("Sink Below", column), card_db) == SINK
    assert resolve_sheet_line(sheet_line("Goldfin Harpoon", column), card_db) == (
        CardKey("Goldfin Harpoon")
    )
    red_driver = copy_card(card_db, SINK, CardKey("Hyper Driver", Pitch.RED))
    database = with_cards(card_db, red_driver)
    line = sheet_line("Hyper Driver", column)
    assert resolve_sheet_line(line, database) == red_driver.key


def test_token_only_name_resolves_to_the_token(card_db: CardDatabase) -> None:
    """Every version a token: take the token; routing drops it with a warning."""
    line = sheet_line("Hyper Driver", SheetColumn.WHITE_OR_RED)
    assert resolve_sheet_line(line, card_db) == CardKey("Hyper Driver")
    lines = [*SHEET, (1, "Hyper Driver", SheetColumn.WHITE_OR_RED)]
    deck = deck_from_exports(card_db, pdf=pdf_export(lines=lines))
    assert deck.warnings == ("1x Hyper Driver dropped: a token",)


@pytest.mark.parametrize(
    ("name", "column", "expected"),
    [
        (
            "Two Tokens",
            SheetColumn.WHITE_OR_RED,
            (
                "page 1, line 1: 'Two Tokens' exists as Two Tokens, Two Tokens (red); "
                "the decklist registration pdf can't tell which (import the card list txt too)"
            ),
        ),
        (
            "Sink Below",
            SheetColumn.BLUE,
            (
                "page 1, line 1: 'Sink Below' is listed in the blue column, but has no "
                "such version (versions: Sink Below (red))"
            ),
        ),
        (
            "Two Faced",
            SheetColumn.WHITE_OR_RED,
            (
                "page 1, line 1: 'Two Faced' exists as Two Faced, Two Faced (red); the "
                "decklist registration pdf can't tell which (import the card list txt too)"
            ),
        ),
    ],
)
def test_white_or_red_errors(
    card_db: CardDatabase, name: str, column: SheetColumn, expected: str
) -> None:
    database = with_cards(
        card_db,
        copy_card(card_db, HALA, CardKey("Two Faced")),
        copy_card(card_db, SINK, CardKey("Two Faced", Pitch.RED)),
        copy_card(card_db, CardKey("Agility"), CardKey("Two Tokens")),
        copy_card(card_db, CardKey("Agility"), CardKey("Two Tokens", Pitch.RED)),
    )
    with pytest.raises(FabraryDeckError) as info:
        resolve_sheet_line(sheet_line(name, column), database)
    assert info.value.errors == (expected,)


def test_truncated_name_resolution(card_db: CardDatabase) -> None:
    database = with_cards(
        card_db,
        copy_card(card_db, SINK, CardKey("And Again...", Pitch.RED)),
        copy_card(card_db, SINK, CardKey("And Again and Again", Pitch.RED)),
    )
    column = SheetColumn.WHITE_OR_RED

    def resolve(name: str, col: SheetColumn = column) -> CardKey:
        return resolve_sheet_line(sheet_line(name, col), database)

    assert resolve("Talishar, the Lo...", SheetColumn.EQUIPMENT) == TALISHAR
    assert resolve("Talishar, the Lo…", SheetColumn.EQUIPMENT) == TALISHAR
    # Only the blue "Hyper" card fits the blue column.
    assert resolve("Hyper...", SheetColumn.BLUE) == CardKey(
        "Hyper Scrapper", Pitch.BLUE
    )
    # The exact name wins over the prefix (real names end in dots too).
    assert resolve("And Again...") == CardKey("And Again...", Pitch.RED)
    for name, col, expected in [
        (
            "Teklo...",
            SheetColumn.EQUIPMENT,
            (
                "'Teklo...' looks cut short and could be any of 'Teklo Base Head', "
                "'Teklo Blaster'; import the card list txt too"
            ),
        ),
        (
            "And Ag...",
            column,
            (
                "'And Ag...' looks cut short and could be any of 'And Again and "
                "Again', 'And Again...'"
            ),
        ),
        (
            "Zzz...",
            column,
            "'Zzz...' looks cut short, but no card name starts with 'Zzz'",
        ),
    ]:
        with pytest.raises(FabraryDeckError) as info:
            resolve(name, col)
        assert expected in info.value.errors[0]


def test_sheet_errors_collected(card_db: CardDatabase) -> None:
    lines = [*SHEET, (1, "Nope One", SheetColumn.BLUE), (1, "Zzz...", SheetColumn.BLUE)]
    errors = errors_of(card_db, pdf=pdf_export(lines=lines))
    assert [error.split(":")[0] for error in errors] == [
        "page 1, line 7",
        "page 1, line 8",
    ]


# --- Split inference --------------------------------------------------------------


def test_split_inferred_from_matchups(card_db: CardDatabase) -> None:
    """Side = most copies one matchup adds; the sizes agree (default 5)."""
    pdf = pdf_export(
        matchup("Kano", 6, change(+2, SINK), change(-1, HALA), change(+1, PARRY)),
        matchup(
            "Chane", 5, change(+1, SINK), change(+1, BLOOD), change(-2, STEELBLADE)
        ),
    )
    deck = deck_from_exports(card_db, pdf=pdf)
    assert deck.decklist.side_cards == Counter({SINK: 2, BLOOD: 1})
    assert deck.decklist.side_equipment == Counter({PARRY: 1})
    assert deck.decklist.main == Counter({SINK: 1, STEELBLADE: 2, BLOOD: 1, HALA: 1})
    assert deck.decklist.default_loadout == Counter({TALISHAR: 1})
    assert deck.decklist.match_deck_count == 5
    assert not deck.split_notes


HEAD = CardKey("Teklo Base Head")
HEAD_B = CardKey("Spare Head B")
HEAD_C = CardKey("Spare Head C")
DECK_LINES = [line for line in SHEET if line[2] is not SheetColumn.EQUIPMENT]


def rival_db(card_db: CardDatabase, copies: tuple[CardKey, ...] = ()) -> CardDatabase:
    """Return the sample database plus two spare heads and spare one-handed weapons."""
    cards = [copy_card(card_db, HEAD, key) for key in (HEAD_B, HEAD_C)]
    cards += [copy_card(card_db, PARRY, key) for key in copies]
    return with_cards(card_db, *cards)


def rivals(
    card_db: CardDatabase,
    heads: dict[CardKey, int],
    *changes: MatchupChange,
    extra: tuple[CardKey, ...] = (),
    copies: tuple[CardKey, ...] = (),
) -> DeckList:
    """Import a PDF-only deck with head pieces (one zone) and one matchup."""
    lines = [(count, key.name, SheetColumn.EQUIPMENT) for key, count in heads.items()]
    lines += [(1, key.name, SheetColumn.EQUIPMENT) for key in (*extra, *copies)]
    pdf = pdf_export(matchup("Kano", 8, *changes), lines=[*lines, *DECK_LINES])
    return deck_from_exports(rival_db(card_db, copies), pdf=pdf).decklist


def test_untouched_rival_equipment_goes_to_side(card_db: CardDatabase) -> None:
    """The head a matchup cuts is main; the untouched one is not (one slot)."""
    deck = rivals(card_db, {HEAD: 1, HEAD_B: 1}, change(-1, HEAD))
    assert deck.default_loadout == Counter({HEAD: 1})
    assert deck.side_equipment == Counter({HEAD_B: 1})
    derived = derive_default(deck.default_loadout, rival_db(card_db), deck.hero)
    assert isinstance(derived, DerivedLoadout)
    assert derived.loadout.zone(EquipZone.HEAD) == HEAD


def test_rival_equipment_import_needs_no_loadout_pick(card_db: CardDatabase) -> None:
    """The import picks nothing: the cut head is equipped, no choice is asked."""
    cards = rival_db(card_db)
    cut = matchup("Kano", 8, change(-1, HEAD))
    lines = [(1, key.name, SheetColumn.EQUIPMENT) for key in (HEAD, HEAD_B)]
    pdf = pdf_export(cut, lines=[*lines, *DECK_LINES])
    deck = deck_from_exports(cards, pdf=pdf)
    assert pick_default(deck.decklist, deck.matchups, cards, None) is None


def test_rival_equipment_keep_split_carries_the_previous_split(
    card_db: CardDatabase,
) -> None:
    cards = rival_db(card_db)
    lines = [(1, key.name, SheetColumn.EQUIPMENT) for key in (HEAD, HEAD_B)]
    previous = deck_from_exports(
        cards, pdf=pdf_export(lines=[*lines, *DECK_LINES])
    ).decklist
    pdf = pdf_export(matchup("Kano", 8, change(-1, HEAD)), lines=[*lines, *DECK_LINES])
    deck = deck_from_exports(cards, pdf=pdf, previous=previous, keep_split=True)
    assert deck.decklist.default_loadout == Counter({HEAD: 1, HEAD_B: 1})
    assert not deck.decklist.side_equipment


def test_untouched_rivals_without_evidence_stay_main(card_db: CardDatabase) -> None:
    deck = rivals(card_db, {HEAD: 1, HEAD_B: 1}, change(-1, SINK))
    assert deck.default_loadout == Counter({HEAD: 1, HEAD_B: 1})
    assert not deck.side_equipment


def test_cut_rivals_stay_main(card_db: CardDatabase) -> None:
    deck = rivals(
        card_db, {HEAD: 1, HEAD_B: 1, HEAD_C: 1}, change(-1, HEAD), change(-1, HEAD_B)
    )
    assert deck.default_loadout == Counter({HEAD: 1, HEAD_B: 1})
    assert deck.side_equipment == Counter({HEAD_C: 1})


def test_rival_equipment_all_untouched_and_copies_go_to_side(
    card_db: CardDatabase,
) -> None:
    deck = rivals(card_db, {HEAD: 1, HEAD_B: 2, HEAD_C: 1}, change(-1, HEAD))
    assert deck.default_loadout == Counter({HEAD: 1})
    assert deck.side_equipment == Counter({HEAD_B: 2, HEAD_C: 1})


def test_added_equipment_keeps_its_inferred_side(card_db: CardDatabase) -> None:
    deck = rivals(card_db, {HEAD: 1, HEAD_B: 1}, change(+1, HEAD_B))
    assert deck.default_loadout == Counter({HEAD: 1})
    assert deck.side_equipment == Counter({HEAD_B: 1})


def test_hands_conflict_is_left_alone(card_db: CardDatabase) -> None:
    """Hands hold several items: an untouched weapon may be main."""
    spare = (CardKey("Spare Blade B"), CardKey("Spare Blade C"))
    deck = rivals(card_db, {}, change(-1, spare[0]), extra=(PARRY,), copies=spare)
    assert not deck.side_equipment
    assert sum(deck.default_loadout.values()) == 3


def test_unused_sideboard_gap_reported(card_db: CardDatabase) -> None:
    """Sizes say default 5, but 6 deck cards look like main: a gap of 1."""
    pdf = pdf_export(
        matchup("Kano", 5, change(+2, SINK), change(-2, STEELBLADE)),
        matchup("Chane", 4, change(-1, HALA)),
    )
    deck = deck_from_exports(card_db, pdf=pdf)
    (note,) = deck.split_notes
    assert (note.kind, note.count, note.key) == (
        SplitNoteKind.UNUSED_SIDEBOARD,
        1,
        None,
    )
    assert "default deck of 5 cards, but 6 deck cards are in main" in note.message


def test_size_mismatch_reported(card_db: CardDatabase) -> None:
    pdf = pdf_export(
        matchup("Kano", 6, change(+2, SINK), change(-2, STEELBLADE)),
        matchup("Chane", 4, change(-1, HALA)),
    )
    (note,) = deck_from_exports(card_db, pdf=pdf).split_notes
    assert note.kind is SplitNoteKind.SIZE_MISMATCH
    assert "'Kano' 6, 'Chane' 5" in note.message


GAP = (
    matchup("Kano", 5, change(+2, SINK), change(-2, STEELBLADE)),
    matchup("Chane", 4, change(-1, HALA)),
)
"""Both give a default size of 5, but 6 deck cards are in main; no matchup
mentions Blood on Her Hands."""


def test_unsided_report(card_db: CardDatabase) -> None:
    """The surplus and the main deck cards no matchup mentions; nothing moves."""
    deck = deck_from_exports(card_db, pdf=pdf_export(*GAP))
    assert deck.unsided == UnsidedReport(1, 5, ((BLOOD, 2),))
    assert deck.decklist.main[BLOOD] == 2


@pytest.mark.parametrize(
    "matchups",
    [
        pytest.param(
            (matchup("Kano", 6, change(+2, SINK), change(-2, STEELBLADE)), GAP[1]),
            id="sizes disagree",
        ),
        pytest.param(
            (
                matchup(
                    "Kano",
                    5,
                    change(+2, SINK),
                    change(-2, STEELBLADE),
                    change(+1, CardKey("Foo Bar", Pitch.RED)),
                ),
                GAP[1],
            ),
            id="a matchup lost a line",
        ),
    ],
)
def test_unsided_report_claims_no_surplus_when_sizes_disagree(
    card_db: CardDatabase, matchups: tuple[FabraryMatchup, ...]
) -> None:
    deck = deck_from_exports(card_db, pdf=pdf_export(*matchups))
    assert deck.unsided == UnsidedReport(None, None, ((BLOOD, 2),))


@pytest.mark.parametrize(
    ("matchups", "keep_split"),
    [
        pytest.param((), False, id="no matchups"),
        pytest.param(
            (
                matchup("Kano", 6, change(+2, SINK), change(-1, HALA)),
                matchup(
                    "Chane",
                    5,
                    change(+1, SINK),
                    change(+1, BLOOD),
                    change(-2, STEELBLADE),
                ),
            ),
            False,
            id="no surplus",
        ),
        pytest.param(
            (matchup("Kano", 9, change(+2, SINK), change(-2, STEELBLADE)),),
            False,
            id="main smaller than the default",
        ),
        pytest.param(GAP, True, id="kept split"),
    ],
)
def test_no_unsided_report(
    card_db: CardDatabase, matchups: tuple[FabraryMatchup, ...], *, keep_split: bool
) -> None:
    previous = DeckList(DORINTHEA, card_db, main={SINK: 1}, side_cards={SINK: 2})
    deck = deck_from_exports(
        card_db,
        pdf=pdf_export(*matchups),
        previous=previous,
        keep_split=keep_split,
    )
    assert deck.unsided is None


def test_unsided_report_lists_match_deck_cards_only(card_db: CardDatabase) -> None:
    """Loadout equipment, a Demi-Hero and a token are never listed; deck equipment is."""
    lines = [
        *LEVIA_LINES,
        (1, "Agility", SheetColumn.WHITE_OR_RED),
        (1, POLLY.name, SheetColumn.EQUIPMENT),
        (1, EVO.name, SheetColumn.YELLOW),
    ]
    every_deck_card = (change(-2, STEELBLADE), change(-1, HALA), change(-1, BLOOD))
    kano = matchup("Kano", 4, change(+2, SINK), *every_deck_card)
    deck = deck_from_exports(card_db, pdf=pdf_export(kano, lines=lines))
    assert deck.unsided == UnsidedReport(1, 6, ((EVO, 1),))


def test_pdf_without_matchups_all_main(card_db: CardDatabase) -> None:
    deck = deck_from_exports(card_db, pdf=pdf_export())
    assert not deck.decklist.sideboard
    assert not deck.split_notes


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        (
            [change(+1, CardKey("Foo Bar", Pitch.RED))],
            "matchup 'Kano': '+1x Foo Bar (red)': unknown card: Foo Bar (red)",
        ),
        (
            [change(+1, CardKey("Ball Lightning", Pitch.RED))],
            (
                "matchup 'Kano': '+1x Ball Lightning (red)': the card is not in the "
                "decklist"
            ),
        ),
        (
            [change(+4, SINK)],
            "matchup 'Kano': adds 4x Sink Below (red), but the decklist has 3",
        ),
        (
            [change(+1, SINK), change(-3, SINK)],
            ("matchup 'Kano': cuts 3x Sink Below (red), but the main deck can hold 2"),
        ),
    ],
)
def test_bad_change_line_is_dropped_with_a_warning(
    card_db: CardDatabase, changes: list[MatchupChange], expected: str
) -> None:
    """The line is left out or cut to what fits; the rest of the matchup imports."""
    pdf = pdf_export(matchup("Kano", 8, change(-1, HALA), *changes))
    deck = deck_from_exports(card_db, pdf=pdf)
    (kano,) = deck.matchups
    (warning,) = kano.warnings
    assert warning.startswith(expected)
    assert "start of the matchup's note" in warning
    assert change(-1, HALA) in kano.changes
    assert not deck.split_notes  # a matchup that lost a line is not size-checked


def test_change_on_unsideboardable_card(card_db: CardDatabase) -> None:
    """A token in the decklist can't be sideboarded."""
    lines = [*SHEET, (1, "Agility", SheetColumn.WHITE_OR_RED)]
    pdf = pdf_export(matchup("Kano", 8, change(-1, CardKey("Agility"))), lines=lines)
    assert dropped_of(card_db, pdf=pdf) == (
        (
            "matchup 'Kano': '-1x Agility': the card can't be sideboarded; the line is "
            "left out"
        ),
    )


def test_dropped_line_does_not_shape_the_split(card_db: CardDatabase) -> None:
    """Lines left out or cut down give the split of the matchups without them."""
    good = (change(+1, SINK), change(-1, HALA))
    bad = (
        change(+1, CardKey("Foo Bar", Pitch.RED)),
        change(+1, CardKey("Ball Lightning", Pitch.RED)),
        change(-3, SINK),
    )
    with_bad = deck_from_exports(
        card_db, pdf=pdf_export(matchup("Kano", 5, *good, *bad))
    )
    plain = deck_from_exports(card_db, pdf=pdf_export(matchup("Kano", 5, *good)))
    assert with_bad.decklist == plain.decklist
    assert len(with_bad.matchups[0].warnings) == len(bad)


LEVIA = CardKey("Levia, Redeemed")
LEVIA_LINES = [*SHEET, (1, "Levia, Redeemed", SheetColumn.EQUIPMENT)]


@pytest.mark.parametrize("delta", [1, -1])
def test_demi_hero_change_is_no_move(card_db: CardDatabase, delta: int) -> None:
    """A Demi-Hero add or cut (owner decision) moves nothing and says nothing."""
    base = pdf_export(
        matchup("Kano", 5, change(+2, SINK), change(-2, STEELBLADE)),
        lines=LEVIA_LINES,
    )
    with_demi = pdf_export(
        matchup(
            "Kano", 5, change(+2, SINK), change(-2, STEELBLADE), change(delta, LEVIA)
        ),
        lines=LEVIA_LINES,
    )
    deck = deck_from_exports(card_db, pdf=with_demi)
    plain = deck_from_exports(card_db, pdf=base)
    assert deck.decklist == plain.decklist
    assert deck.split_notes == plain.split_notes
    assert deck.warnings == plain.warnings
    assert deck.decklist.demi_heroes == Counter({LEVIA: 1})
    assert not deck.decklist.side_cards.get(LEVIA)


def test_demi_hero_change_missing_from_the_decklist_is_dropped(
    card_db: CardDatabase,
) -> None:
    pdf = pdf_export(matchup("Kano", 5, change(-1, LEVIA)))
    (error,) = dropped_of(card_db, pdf=pdf)
    assert error.startswith(
        "matchup 'Kano': '-1x Levia, Redeemed': the card is not in the decklist; "
    )


def test_deck_card_flipping_into_a_demi_hero_still_moves(
    card_db: CardDatabase,
) -> None:
    """Only a card that is itself a Demi-Hero is dropped from a matchup."""
    flip = card_db.get(CardKey("Singularity", Pitch.RED))
    key = flip.key
    column = SheetColumn.WHITE_OR_RED
    lines = [*SHEET, (1, key.name, column)]
    pdf = pdf_export(matchup("Kano", 6, change(+1, key)), lines=lines)
    assert deck_from_exports(card_db, pdf=pdf).decklist.side_cards[key] == 1


def test_previous_split_carries_over(card_db: CardDatabase) -> None:
    """Added copies go to main; removed ones leave the sideboard first."""
    previous = DeckList(
        DORINTHEA,
        card_db,
        main={SINK: 2, HALA: 1},
        side_cards={SINK: 1, STEELBLADE: 2},
        default_loadout={TALISHAR: 1},
        side_equipment={PARRY: 1},
    )
    text = TEXT.replace("2x Glistening Steelblade", "1x Glistening Steelblade")
    text = text.replace("3x Sink Below", "2x Sink Below")
    text = text.replace("1x Hala Goldenhelm", "3x Hala Goldenhelm")
    text = text.replace("1x Parry Blade\n", "1x Parry Blade\n1x Levia, Redeemed\n")
    deck = deck_from_exports(card_db, text=parse_text_export(text), previous=previous)
    assert deck.decklist.main == Counter({SINK: 2, HALA: 3, BLOOD: 2})
    assert deck.decklist.side_cards == Counter({STEELBLADE: 1})
    assert deck.decklist.side_equipment == Counter({PARRY: 1})
    notes = [(note.kind, note.key, note.count) for note in deck.split_notes]
    assert notes == [
        (SplitNoteKind.NEW_CARD, BLOOD, 2),
        (SplitNoteKind.COUNT_CHANGED, STEELBLADE, 1),
        (SplitNoteKind.COUNT_CHANGED, HALA, 3),
        (SplitNoteKind.COUNT_CHANGED, SINK, 2),
    ]
    assert [note.message for note in deck.split_notes] == [
        "Blood on Her Hands (yellow): new, 2 copies in main",
        "Glistening Steelblade (yellow): 1 copy, was 2; 0 in main, 1 in the sideboard",
        "Hala Goldenhelm: 3 copies, was 1; 3 in main, 0 in the sideboard",
        "Sink Below (red): 2 copies, was 3; 2 in main, 0 in the sideboard",
    ]


def test_pdf_ignores_previous_split(card_db: CardDatabase) -> None:
    previous = DeckList(DORINTHEA, card_db, side_cards={SINK: 3})
    pdf = pdf_export(matchup("Kano", 8, change(+1, SINK)))
    deck = deck_from_exports(card_db, pdf=pdf, previous=previous)
    assert deck.decklist.side_cards == Counter({SINK: 1})
    assert not deck.split_notes


def test_keep_split_carries_previous_with_a_pdf(card_db: CardDatabase) -> None:
    """KEEP mode: the matchups don't set the split and give no size notes."""
    previous = DeckList(DORINTHEA, card_db, main={SINK: 1}, side_cards={SINK: 2})
    gap = matchup("Kano", 1, change(+1, SINK))  # inferred: an UNUSED_SIDEBOARD gap
    assert deck_from_exports(card_db, pdf=pdf_export(gap)).split_notes
    deck = deck_from_exports(card_db, pdf=pdf_export(gap), previous=previous)
    assert deck.decklist.side_cards == Counter({SINK: 1})
    kept = deck_from_exports(
        card_db, pdf=pdf_export(gap), previous=previous, keep_split=True
    )
    assert kept.decklist.side_cards == Counter({SINK: 2})
    assert kept.decklist.main[SINK] == 1
    assert kept.decklist.main[HALA] == 1  # a new card starts in main
    # Only the carry-over notes (new cards here), never the size notes.
    assert {note.kind for note in kept.split_notes} == {SplitNoteKind.NEW_CARD}


def test_keep_split_still_checks_the_matchups(card_db: CardDatabase) -> None:
    previous = DeckList(DORINTHEA, card_db, side_cards={SINK: 3})
    bad = pdf_export(matchup("Kano", 8, change(+5, SINK)))
    kept = deck_from_exports(card_db, pdf=bad, previous=previous, keep_split=True)
    (warning,) = kept.matchups[0].warnings
    assert "adds 5x" in warning
    assert kept.decklist.side_cards == Counter({SINK: 3})
    with pytest.raises(ValueError, match="keep_split needs the previous"):
        deck_from_exports(card_db, pdf=bad, keep_split=True)


# --- Fixtures on the pinned card data (slow) --------------------------------------


def _deck1(
    database: CardDatabase, deck1_text: str, deck1_pdf_path: Path, pdf_export: PdfExport
) -> ImportedDeck:
    return deck_from_exports(
        database,
        text=parse_text_export(deck1_text),
        pdf=pdf_export(deck1_pdf_path),
    )


@pytest.mark.slow
def test_deck1_split_matches_api(
    pinned_card_db: CardDatabase,
    deck1_text: str,
    deck1_pdf_path: Path,
    deck1_split_counts: tuple[Counter[CardKey], Counter[CardKey]],
    pdf_export: PdfExport,
) -> None:
    deck = _deck1(pinned_card_db, deck1_text, deck1_pdf_path, pdf_export)
    main, side = deck1_split_counts
    assert deck.decklist.main + deck.decklist.default_loadout == +main
    assert deck.decklist.sideboard == +side
    assert deck.decklist.match_deck_count == 63
    assert not deck.split_notes


@pytest.mark.slow
def test_pdf_only_deck(
    pinned_card_db: CardDatabase,
    deck1_text: str,
    deck1_pdf_path: Path,
    pdf_export: PdfExport,
) -> None:
    both = _deck1(pinned_card_db, deck1_text, deck1_pdf_path, pdf_export)
    deck = deck_from_exports(
        pinned_card_db, pdf=pdf_export(deck1_pdf_path), fmt=Format.CC
    )
    assert deck.decklist == both.decklist
    assert (deck.format, deck.name, deck.deck_link) == (
        Format.CC,
        "Zyggy Starlight",
        None,
    )


@pytest.mark.slow
def test_no_pdf_all_main_deck1(pinned_card_db: CardDatabase, deck1_text: str) -> None:
    deck = deck_from_exports(pinned_card_db, text=parse_text_export(deck1_text))
    assert not deck.decklist.sideboard
    assert deck.decklist.decklist_total == 80
    assert deck.deck_link == LINK


@pytest.mark.slow
@pytest.mark.parametrize(
    ("pdf_name", "text_name"),
    [("deck1.pdf", "deck1.txt"), ("levia.pdf", "deck2.txt"), ("sage.pdf", "sage.txt")],
)
def test_white_or_red_resolved(
    pinned_card_db: CardDatabase,
    fabrary_dir: Path,
    pdf_name: str,
    text_name: str,
    pdf_export: PdfExport,
) -> None:
    """The PDF sheet alone gives the same keys as the card list txt."""
    pdf = pdf_export(fabrary_dir / pdf_name)
    text = parse_text_export((fabrary_dir / text_name).read_text(encoding="utf-8"))
    pdf_only = pdf.model_copy(update={"matchups": ()})
    from_pdf = deck_from_exports(pinned_card_db, pdf=pdf_only)
    from_text = deck_from_exports(pinned_card_db, text=text)
    assert from_pdf.decklist == from_text.decklist


@pytest.mark.slow
def test_levia_demi_hero(
    pinned_card_db: CardDatabase, levia_pdf_path: Path, pdf_export: PdfExport
) -> None:
    deck = deck_from_exports(pinned_card_db, pdf=pdf_export(levia_pdf_path))
    assert deck.decklist.demi_heroes == Counter({CardKey("Levia, Redeemed"): 1})
    assert deck.decklist.decklist_total == 80


@pytest.mark.slow
def test_white_or_red_rule_covers_pinned_names(pinned_card_db: CardDatabase) -> None:
    """Every pitchless-or-red name resolves: the non-token, else the token."""
    versions: dict[str, list[Card]] = {}
    for card in pinned_card_db:
        versions.setdefault(card.key.name, []).append(card)
    resolved = token_only = 0
    for name, cards in versions.items():
        white_or_red = [c for c in cards if c.key.pitch in {Pitch.WHITE, Pitch.RED}]
        if not white_or_red:
            continue
        line = sheet_line(name, SheetColumn.WHITE_OR_RED)
        expected = [card.key for card in white_or_red if not card.is_token]
        if not expected:
            expected = [card.key for card in white_or_red]
            token_only += 1
        assert [resolve_sheet_line(line, pinned_card_db)] == expected
        resolved += 1
    # Most such names resolve to a deck card; a few exist only as tokens.
    assert resolved > token_only > 0
    hyper = sheet_line("Hyper Driver", SheetColumn.WHITE_OR_RED)
    assert resolve_sheet_line(hyper, pinned_card_db) == CardKey(
        "Hyper Driver", Pitch.RED
    )


@pytest.mark.slow
def test_unknown_card_fails(
    db_without_soul: CardDatabase,
    soul_pdf_path: Path,
    soul_text: str,
    pdf_export: PdfExport,
) -> None:
    """A card missing from the card data fails the import, named."""
    pdf_errors = errors_of(db_without_soul, pdf=pdf_export(soul_pdf_path))
    text_errors = errors_of(db_without_soul, text=parse_text_export(soul_text))
    for errors in (pdf_errors, text_errors):
        assert any("Soul of Existence" in error for error in errors)
        assert all("not in the card data" in error for error in errors)


@pytest.mark.slow
def test_soul_of_existence_imports(
    pinned_card_db: CardDatabase,
    soul_pdf_path: Path,
    soul_text: str,
    pdf_export: PdfExport,
) -> None:
    """The purple card is in the vault card data."""
    soul = CardKey("Soul of Existence", Pitch.PURPLE)
    text = deck_from_exports(pinned_card_db, text=parse_text_export(soul_text))
    pdf = deck_from_exports(pinned_card_db, pdf=pdf_export(soul_pdf_path))
    for deck in (text, pdf):
        assert deck.decklist.total_copies(soul) == 1


@pytest.mark.slow
def test_deck_from_exports(
    pinned_card_db: CardDatabase,
    deck1_text: str,
    deck1_pdf_path: Path,
    pdf_export: PdfExport,
    snapshot: SnapshotAssertion,
) -> None:
    deck = _deck1(pinned_card_db, deck1_text, deck1_pdf_path, pdf_export)
    assert deck.format is not None
    assert {
        "hero": str(deck.decklist.hero),
        "name": deck.name,
        "format": deck.format.value,
        "zones": zones(deck.decklist),
    } == snapshot


@pytest.mark.slow
def test_dot_style_pdf_builds_the_same_deck(
    pdf_card_db: CardDatabase,
    cindra_dots_pdf_path: Path,
    cindra_pdf_path: Path,
    cindra_text: str,
    pdf_export: PdfExport,
) -> None:
    """Pitch dots give the matchup lines the decklist's keys (no unknown cards)."""
    dots = deck_from_exports(pdf_card_db, pdf=pdf_export(cindra_dots_pdf_path))
    words = deck_from_exports(pdf_card_db, pdf=pdf_export(cindra_pdf_path))
    assert dots == words
    assert dots.decklist.sideboard[CardKey("Breaking Point", Pitch.RED)] == 3
    both = deck_from_exports(
        pdf_card_db,
        text=parse_text_export(cindra_text),
        pdf=pdf_export(cindra_dots_pdf_path),
    )
    assert both.decklist == dots.decklist


def pictured(
    column: SheetColumn, reading: str | None, problem: str = ""
) -> PdfCardLine:
    """Return a sheet line whose name is an image that OCR read as ``reading``."""
    return PdfCardLine(
        name="",
        count=1,
        column=column,
        page=1,
        line=7,
        name_as_image=True,
        image_box=(223.4, 322.9, 269.2, 283.95),
        image_text=reading,
        image_problem=problem,
    )


RICHES = CardKey("Riches of Trōpal-Dhani", Pitch.YELLOW)
KASAYA = CardKey("Twelve Petal Kāṣāya")
TREMOR = CardKey("Tremor of íArathael", Pitch.YELLOW)


@pytest.fixture
def image_db(card_db: CardDatabase) -> CardDatabase:
    """Return the sample cards plus copies named like the image-name cards.

    Riches and Tremor are copies of a yellow deck card, Kāṣāya of an
    equipment; "Ōna" and "Ŏna" (both outside Windows-1252) read the same.
    """
    deck_card = card_db.get(STEELBLADE)
    equipment = card_db.get(CardKey("Arcane Lantern"))
    copies = {
        RICHES: deck_card,
        TREMOR: deck_card,
        CardKey("Ōna", Pitch.YELLOW): deck_card,
        CardKey("Ŏna", Pitch.YELLOW): deck_card,
        KASAYA: equipment,
    }
    cards = {card.key: card for card in card_db}
    cards |= {key: card.model_copy(update={"key": key}) for key, card in copies.items()}
    return CardDatabase(cards)


def _image_error(line: PdfCardLine, database: CardDatabase) -> str:
    with pytest.raises(FabraryDeckError) as info:
        resolve_sheet_line(line, database)
    (error,) = info.value.errors
    return error


TEXT_TOO = (
    "import the card list txt together with the decklist registration pdf (Fabrary prints a name with "
    "letters its PDF font lacks, such as 'ō', as an image)"
)


def test_name_image_resolved_by_its_reading(image_db: CardDatabase) -> None:
    """The reading must equal one candidate after normalizing (owner decision)."""
    yellow = SheetColumn.YELLOW
    assert resolve_sheet_line(pictured(yellow, "Riches of Tropal-Dhani"), image_db) == (
        RICHES
    )
    en_dash = chr(0x2013)
    loose = pictured(yellow, f"  riches OF  TRŌPAL{en_dash}dhani ")
    assert resolve_sheet_line(loose, image_db) == RICHES
    equipment = pictured(SheetColumn.EQUIPMENT, "Twelve Petal Kasaya")
    assert resolve_sheet_line(equipment, image_db) == KASAYA


@pytest.mark.parametrize(
    ("column", "reading", "end"),
    [
        # A made-up (newer) name: no candidate reads like it.
        (SheetColumn.YELLOW, "Riches of Tropal-Dhanu", "matches no known card"),
        # "í" is in Windows-1252, so Tremor prints as text: never a candidate.
        (SheetColumn.YELLOW, "Tremor of iArathael", "matches no known card"),
        # The column bounds pitch and kind: equipment is no pitch-column card.
        (SheetColumn.WHITE_OR_RED, "Twelve Petal Kasaya", "matches no known card"),
        (SheetColumn.EQUIPMENT, "Riches of Tropal-Dhani", "matches no known card"),
    ],
)
def test_name_image_without_a_match_fails(
    image_db: CardDatabase, column: SheetColumn, reading: str, end: str
) -> None:
    error = _image_error(pictured(column, reading), image_db)
    assert error == (
        f"page 1, line 7: the card name in the {column} column is printed as an "
        f"image that reads {reading!r}, which {end} (a card newer than the card "
        f"data?); {TEXT_TOO}"
    )


def test_name_image_matching_several_cards_fails(image_db: CardDatabase) -> None:
    error = _image_error(pictured(SheetColumn.YELLOW, "Ona"), image_db)
    assert error == (
        "page 1, line 7: the card name in the yellow column is printed as an image "
        f"that reads 'Ona', which matches several cards ('Ōna', 'Ŏna'); {TEXT_TOO}"
    )


def test_unread_name_image_fails(image_db: CardDatabase) -> None:
    line = pictured(SheetColumn.YELLOW, None, "no text could be read in it")
    assert _image_error(line, image_db) == (
        "page 1, line 7: the card name in the yellow column is printed as an image "
        f"that can't be read (no text could be read in it); {TEXT_TOO}"
    )
    assert "(it was not read)" in _image_error(
        pictured(SheetColumn.YELLOW, None), image_db
    )


@pytest.mark.slow
def test_name_images_in_the_pinned_data(pinned_card_db: CardDatabase) -> None:
    """Riches and Kāṣāya fall outside Windows-1252 (and newer cards may)."""
    yellow = pictured(SheetColumn.YELLOW, "Riches of Tropal-Dhani")
    assert resolve_sheet_line(yellow, pinned_card_db) == RICHES
    equipment = pictured(SheetColumn.EQUIPMENT, "Twelve Petal Kasaya")
    assert resolve_sheet_line(equipment, pinned_card_db) == KASAYA
    tremor = pictured(SheetColumn.YELLOW, "Tremor of iArathael")
    assert "matches no known card" in _image_error(tremor, pinned_card_db)
    outside = {
        card.key.name for card in pinned_card_db if not printed_as_text(card.key.name)
    }
    assert {RICHES.name, KASAYA.name} <= outside


# --- Matchup change lines naming a card by an image ---------------------------------


def pictured_change(
    reading: str | None, problem: str = "", pitch: Pitch = Pitch.YELLOW
) -> PicturedChange:
    """Return the line ``+1x (Yellow)`` + image that OCR read as ``reading``."""
    return PicturedChange(
        count=1,
        action=ChangeAction.ADD,
        pitch=pitch,
        page=2,
        where="page 2, left column, line 4",
        text="+1x (Yellow)",
        image_box=(48.2, 147.7, 130.0, 144.8),
        image_text=reading,
        image_problem=problem,
    )


def pictured_exports(
    *extra_cards: str, pictured: PicturedChange
) -> tuple[FabraryTextExport, FabraryPdfExport]:
    """Return ``TEXT`` plus cards and a PDF with one matchup holding ``pictured``."""
    text = TEXT.replace(
        "1x Hala Goldenhelm", "\n".join(["1x Hala Goldenhelm", *extra_cards])
    )
    block = FabraryMatchup(
        name="Kano",
        turn_order=PdfTurnOrder.NO_PREFERENCE,
        deck_size=5,
        changes=(),
        note="",
        pictured=(pictured,),
    )
    return parse_text_export(text), pdf_export(block)


def pictured_dropped(
    image_db: CardDatabase, *extra_cards: str, pictured: PicturedChange
) -> tuple[str, ...]:
    text, pdf = pictured_exports(*extra_cards, pictured=pictured)
    return dropped_of(image_db, text=text, pdf=pdf)


RICHES_LINE = "1x Riches of Trōpal-Dhani (yellow)"
CHANGE_START = (
    "page 2, left column, line 4: matchup 'Kano': change line '+1x (Yellow)': "
    "the card name is printed as an image"
)


def test_pictured_change_is_resolved(image_db: CardDatabase) -> None:
    """The reading names a decklist card of the line's pitch: an ordinary change."""
    text, pdf = pictured_exports(
        RICHES_LINE, pictured=pictured_change(" riches OF Tropal-Dhani ")
    )
    deck = deck_from_exports(image_db, text=text, pdf=pdf)
    assert deck.decklist.side_cards[RICHES] == 1


def test_pictured_change_reads_a_trailing_color_word(image_db: CardDatabase) -> None:
    """A line without a color takes it from a reading that ends in one."""
    text, pdf = pictured_exports(
        RICHES_LINE,
        pictured=pictured_change("Riches of Tropal-Dhani (Yellow)", pitch=Pitch.WHITE),
    )
    assert deck_from_exports(image_db, text=text, pdf=pdf).decklist.side_cards[RICHES]


@pytest.mark.parametrize(
    ("reading", "pitch"),
    [
        ("Riches of Tropal-Dhanu", Pitch.YELLOW),  # newer or misread name
        ("Riches of Tropal-Dhani", Pitch.BLUE),  # the pitch must fit
    ],
)
def test_pictured_change_matching_nothing_is_dropped(
    image_db: CardDatabase, reading: str, pitch: Pitch
) -> None:
    errors = pictured_dropped(
        image_db, RICHES_LINE, pictured=pictured_change(reading, pitch=pitch)
    )
    message = (
        f"{CHANGE_START} that reads {reading!r}, which matches no decklist card "
        "of that pitch; the line is left out"
    )
    assert errors == (message,)


def test_pictured_change_matching_two_cards_is_dropped(
    image_db: CardDatabase,
) -> None:
    errors = pictured_dropped(
        image_db,
        "1x Ōna (yellow)",
        "1x Ŏna (yellow)",
        pictured=pictured_change("Ona"),
    )
    message = (
        f"{CHANGE_START} that reads 'Ona', which matches several decklist cards "
        "('Ōna (yellow)', 'Ŏna (yellow)'); the line is left out"
    )
    assert errors == (message,)


def test_unread_pictured_change_is_dropped(image_db: CardDatabase) -> None:
    errors = pictured_dropped(
        image_db,
        RICHES_LINE,
        pictured=pictured_change(None, "no text could be read in it"),
    )
    assert errors == (
        (
            f"{CHANGE_START} that can't be read (no text could be read in it); the "
            "line is left out"
        ),
    )


@pytest.mark.parametrize("keep_split", [False, True])
def test_imported_deck_keeps_resolved_matchups(
    image_db: CardDatabase, *, keep_split: bool
) -> None:
    """The matchups come back as the split inference saw them, in PDF order."""
    text = parse_text_export(
        TEXT.replace(
            "1x Hala Goldenhelm",
            f"1x Hala Goldenhelm\n{RICHES_LINE}\n1x Levia, Redeemed",
        )
    )
    kano = FabraryMatchup(
        name="Kano",
        turn_order=PdfTurnOrder.FIRST,
        deck_size=7,
        changes=(
            change(-1, CardKey("sink below", Pitch.RED)),
            change(+1, CardKey("Glistening Steel...", Pitch.YELLOW)),
            change(+1, LEVIA),
        ),
        note="Bring the lantern.",
        pictured=(pictured_change("Riches of Tropal-Dhani"),),
    )
    pdf = pdf_export(kano, matchup("Chane", 6))
    previous = deck_from_exports(image_db, text=text).decklist if keep_split else None
    deck = deck_from_exports(
        image_db, text=text, pdf=pdf, previous=previous, keep_split=keep_split
    )
    assert [m.name for m in deck.matchups] == ["Kano", "Chane"]
    first, second = deck.matchups
    assert first.changes == (
        change(-1, SINK),
        change(+1, STEELBLADE),
        change(+1, RICHES),
    )
    assert first.pictured == ()
    assert (first.turn_order, first.deck_size, first.note) == (
        PdfTurnOrder.FIRST,
        7,
        "Bring the lantern.",
    )
    assert second == matchup("Chane", 6)
    assert deck_from_exports(image_db, text=text).matchups == ()


# --- A hero name printed as an image --------------------------------------------------


def pictured_hero_pdf(reading: str | None, problem: str = "") -> FabraryPdfExport:
    """Return ``SHEET`` as a PDF whose Hero field is an image read as ``reading``."""
    return pdf_export().model_copy(
        update={
            "hero": "",
            "hero_image_box": (64.4, 159.7, 113.0, 127.7),
            "hero_image_text": reading,
            "hero_image_problem": problem,
        }
    )


@pytest.fixture
def hero_image_db(card_db: CardDatabase) -> CardDatabase:
    """Return the sample cards plus a copy of the hero named with an "Ō"."""
    new = CardKey("Dorinthea Ōronsong")
    return with_cards(card_db, copy_card(card_db, DORINTHEA, new))


def test_hero_image_resolved_by_its_reading(hero_image_db: CardDatabase) -> None:
    deck = deck_from_exports(
        hero_image_db, pdf=pictured_hero_pdf(" dorinthea ORONSONG ")
    )
    assert deck.decklist.hero == CardKey("Dorinthea Ōronsong")


@pytest.mark.parametrize(
    ("reading", "end"),
    [
        ("Dorinthea Oronsun", "which matches no known hero"),
        # The sample hero prints as text: never a candidate.
        ("Dorinthea Ironsong", "which matches no known hero"),
    ],
)
def test_hero_image_without_a_match_fails(
    hero_image_db: CardDatabase, reading: str, end: str
) -> None:
    errors = errors_of(hero_image_db, pdf=pictured_hero_pdf(reading))
    assert len(errors) == 1
    assert errors[0].startswith("page 1: the hero name is printed as an image")
    assert f"that reads {reading!r}, {end}" in errors[0]


def test_unread_hero_image_fails(hero_image_db: CardDatabase) -> None:
    errors = errors_of(
        hero_image_db, pdf=pictured_hero_pdf(None, "no text could be read in it")
    )
    assert len(errors) == 1
    assert "that can't be read (no text could be read in it)" in errors[0]


# --- Matchup change names cut short with "..." ----------------------------------------


@pytest.fixture
def cut_db(card_db: CardDatabase) -> CardDatabase:
    """Return the sample cards plus a yellow Sink Below and two "And Again" cards."""
    return with_cards(
        card_db,
        copy_card(card_db, SINK, CardKey("Sink Below", Pitch.YELLOW)),
        copy_card(card_db, SINK, CardKey("And Again...", Pitch.RED)),
        copy_card(card_db, SINK, CardKey("And Again and Again", Pitch.RED)),
    )


CUT_LINES = [
    *SHEET,
    (1, "Sink Below", SheetColumn.YELLOW),
    (1, "And Again...", SheetColumn.WHITE_OR_RED),
    (1, "And Again and Again", SheetColumn.WHITE_OR_RED),
]
"""``SHEET`` plus the cards of ``cut_db``."""


def cut_pdf(name: str, pitch: Pitch, lines: list = CUT_LINES) -> FabraryPdfExport:
    """Return a PDF whose one matchup adds a card by the (cut) ``name``."""
    return pdf_export(matchup("Kano", 5, change(+1, CardKey(name, pitch))), lines=lines)


@pytest.mark.parametrize(
    ("name", "pitch", "expected"),
    [
        ("Glistening Steel...", Pitch.YELLOW, STEELBLADE),
        ("Glistening Steel…", Pitch.YELLOW, STEELBLADE),
        # The pitch narrows the two Sink Below cards to one.
        ("Sink Be...", Pitch.RED, SINK),
        ("Sink Be...", Pitch.YELLOW, CardKey("Sink Below", Pitch.YELLOW)),
        # A real name ending in dots is matched exactly, never rewritten.
        ("And Again...", Pitch.RED, CardKey("And Again...", Pitch.RED)),
    ],
)
def test_cut_change_name_resolves(
    cut_db: CardDatabase, name: str, pitch: Pitch, expected: CardKey
) -> None:
    deck = deck_from_exports(cut_db, pdf=cut_pdf(name, pitch))
    assert deck.decklist.side_cards[expected] == 1


@pytest.mark.parametrize(
    ("name", "pitch", "message"),
    [
        (
            "Zzz...",
            Pitch.RED,
            "looks cut short, but no card of the deck starts with 'Zzz'",
        ),
        # The pitch must fit: no white Sink Below.
        (
            "Sink Be...",
            Pitch.WHITE,
            "looks cut short, but no card of the deck starts with 'Sink Be'",
        ),
        (
            "And Ag...",
            Pitch.RED,
            "looks cut short and could be any of 'And Again and Again (red)', 'And Again... (red)'",
        ),
    ],
)
def test_cut_change_name_without_one_match_is_dropped(
    cut_db: CardDatabase, name: str, pitch: Pitch, message: str
) -> None:
    (error,) = dropped_of(cut_db, pdf=cut_pdf(name, pitch))
    assert error.startswith(f"matchup 'Kano': '+1x {name}")
    assert message in error


def test_cut_change_name_keeps_the_space_before_the_dots(
    card_db: CardDatabase,
) -> None:
    """The visible prefix is not stripped: "Sink " matches, "Sink B..." too."""
    pdf = pdf_export(matchup("Kano", 5, change(+1, CardKey("Sink ...", Pitch.RED))))
    assert deck_from_exports(card_db, pdf=pdf).decklist.side_cards[SINK] == 1


def test_cut_change_name_of_an_unsideboardable_card_is_dropped(
    card_db: CardDatabase,
) -> None:
    lines = [*SHEET, (1, "Agility", SheetColumn.WHITE_OR_RED)]
    pdf = pdf_export(
        matchup("Kano", 8, change(+1, CardKey("Agil...", Pitch.WHITE))), lines=lines
    )
    assert dropped_of(card_db, pdf=pdf) == (
        (
            "matchup 'Kano': '+1x Agility': the card can't be sideboarded; the line is "
            "left out"
        ),
    )


def test_hero_image_matching_several_heroes_fails(card_db: CardDatabase) -> None:
    database = with_cards(
        card_db,
        copy_card(card_db, DORINTHEA, CardKey("Dorinthea Ōronsong")),
        copy_card(card_db, DORINTHEA, CardKey("Dorinthea Ŏronsong")),
    )
    (error,) = errors_of(database, pdf=pictured_hero_pdf("Dorinthea Oronsong"))
    assert "that reads 'Dorinthea Oronsong', which matches several heroes (" in error
    assert "'Dorinthea Ōronsong'" in error
    assert "'Dorinthea Ŏronsong'" in error


O_HERO = "Dorinthea Ōronsong"


@pytest.mark.parametrize(
    ("hero", "reading", "shown", "matches"),
    [
        (O_HERO, None, O_HERO, True),  # unread: the txt's hero
        (O_HERO, " dorinthea ORONSONG ", O_HERO, True),
        (O_HERO, "Dorinthea Oronsun", "reading 'Dorinthea Oronsun'", False),
        # A hero the PDF font can print is never an image: the reading is shown.
        (
            "Dorinthea Ironsong",
            "Dorinthea Ironsong",
            "reading 'Dorinthea Ironsong'",
            False,
        ),
    ],
)
def test_hero_image_compared_with_the_card_list_txt(
    hero: str, reading: str | None, shown: str, *, matches: bool
) -> None:
    text = parse_text_export(TEXT.replace("Hero: Dorinthea Ironsong", f"Hero: {hero}"))
    comparison = compare_decklists(pictured_hero_pdf(reading), text)
    assert comparison.matches is matches
    assert shown in comparison.pdf_hero


# --- Goldfin Harpoon in the yellow column --------------------------------------------------

GOLDFIN = CardKey("Goldfin Harpoon")


@pytest.fixture
def goldfin_db(card_db: CardDatabase) -> CardDatabase:
    """Return the sample cards plus pitchless deck cards named Goldfin Harpoon and Cure-All Elixir."""
    return with_cards(
        card_db,
        copy_card(card_db, HALA, GOLDFIN),
        copy_card(card_db, HALA, CardKey("Cure-All Elixir")),
    )


def test_goldfin_harpoon_resolves_from_the_yellow_column(
    goldfin_db: CardDatabase,
) -> None:
    yellow = sheet_line("Goldfin Harpoon", SheetColumn.YELLOW_PITCHLESS)
    assert resolve_sheet_line(yellow, goldfin_db) == GOLDFIN
    unchanged = sheet_line("Goldfin Harpoon", SheetColumn.WHITE_OR_RED)
    assert resolve_sheet_line(unchanged, goldfin_db) == GOLDFIN


def test_another_pitchless_card_in_the_yellow_column_still_fails(
    goldfin_db: CardDatabase,
) -> None:
    line = sheet_line("Cure-All Elixir", SheetColumn.YELLOW)
    with pytest.raises(FabraryDeckError) as info:
        resolve_sheet_line(line, goldfin_db)
    assert (
        "is listed in the yellow column, but has no such version"
        in info.value.errors[0]
    )


def test_goldfin_harpoon_in_yellow_agrees_with_the_card_list_txt(
    goldfin_db: CardDatabase,
) -> None:
    text = parse_text_export(TEXT.replace("1x Hala Goldenhelm", "1x Goldfin Harpoon"))
    lines = [
        (1, "Goldfin Harpoon", SheetColumn.YELLOW_PITCHLESS)
        if name == "Hala Goldenhelm"
        else (count, name, column)
        for count, name, column in SHEET
    ]
    pdf = pdf_export(lines=lines)
    assert compare_decklists(pdf, text).matches
    assert deck_from_exports(goldfin_db, text=text, pdf=pdf).decklist.main[GOLDFIN] == 1
    assert deck_from_exports(goldfin_db, pdf=pdf).decklist.main[GOLDFIN] == 1


@pytest.mark.slow
def test_yellow_pitchless_names_are_pitchless_cards(
    pinned_card_db: CardDatabase,
) -> None:
    """Each name of the table has a pitchless version and no pitched one."""
    for name in YELLOW_PITCHLESS_NAMES:
        pitches = {card.key.pitch for card in pinned_card_db.by_name(name)}
        assert pitches == {Pitch.WHITE}, name
