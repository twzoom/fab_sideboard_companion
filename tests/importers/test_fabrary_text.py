"""Tests for the Fabrary card list txt parser."""

import copy
import pickle
import re
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Format, Pitch
from fab_sideboard_companion.importers.fabrary.deck import FORMAT_TITLES
from fab_sideboard_companion.importers.fabrary.text import (
    FabraryTextError,
    check_cards,
    parse_deck_link,
    parse_text_export,
)

if TYPE_CHECKING:
    from fab_sideboard_companion.cards.database import CardDatabase

LINK_ID = "01ARZ3NDEKTSV4RRFFQ69G5FAV"
HEADER = "Name: Test\nHero: Dorinthea Ironsong\nFormat: Classic Constructed\n\n"


def make(cards: str, header: str = HEADER, footer: str = "") -> str:
    """Return an export text from card lines."""
    return f"{header}Deck cards\n{cards}\n{footer}"


def errors_of(text: str) -> tuple[str, ...]:
    """Return the errors of a text that must fail to parse."""
    with pytest.raises(FabraryTextError) as info:
        parse_text_export(text)
    return info.value.errors


def test_parse_deck1_export(deck1_text: str) -> None:
    export = parse_text_export(deck1_text)
    assert export.name == "Current"
    assert export.hero == "Zyggy Starlight"
    assert export.format is Format.CC
    assert export.deck_link == LINK_ID
    assert sum(export.cards.values()) == 80
    assert export.cards[CardKey("Balance of Justice")] == 1
    assert export.cards[CardKey("Spears of Surreality", Pitch.RED)] == 3
    assert export.cards[CardKey("Spears of Surreality", Pitch.BLUE)] == 3
    assert export.cards[CardKey("Astral Etchings", Pitch.RED)] == 2
    assert not export.warnings
    assert export.lines[0].section == "Arena cards"
    assert export.lines[-1].section == "Deck cards"


def test_parse_sage_export(sage_text: str) -> None:
    export = parse_text_export(sage_text)
    assert export.format is Format.SAGE
    assert export.hero == "Fai"
    assert export.name == "Current SAGE"
    assert sum(export.cards.values()) == 55
    assert export.cards[CardKey("Art of the Dragon: Fire", Pitch.RED)] == 2
    assert export.cards[CardKey("Fire Tenet: Strike First", Pitch.RED)] == 2
    assert export.deck_link == LINK_ID
    assert not export.warnings


def test_parse_deck2_export(deck2_text: str) -> None:
    export = parse_text_export(deck2_text)
    assert export.name == "Latvia National Championship 2025 1st \U0001f1f1\U0001f1fb"
    assert export.hero == "Levia, Shadowborn Abomination"
    assert export.format is Format.CC
    assert sum(export.cards.values()) == 80
    assert export.cards[CardKey("Levia, Redeemed")] == 1
    assert export.cards[CardKey("Mandible Claw")] == 2
    assert export.deck_link == LINK_ID


def test_cards_are_read_only(deck1_text: str) -> None:
    export = parse_text_export(deck1_text)
    assert not hasattr(export.cards, "__setitem__")
    field = "name"
    with pytest.raises(ValidationError, match="frozen"):
        setattr(export, field, "other")
    assert isinstance(export.lines, tuple)


def test_export_survives_pickle_and_copy_after_reading_cards(
    deck1_text: str,
) -> None:
    export = parse_text_export(deck1_text)
    assert export.cards
    assert pickle.loads(pickle.dumps(export)) == export
    assert copy.deepcopy(export) == export
    assert export.model_copy(deep=True) == export
    field = "cards"
    with pytest.raises(ValueError, match="cards"):
        setattr(export, field, {})
    emptied = export.model_copy(update={"lines": ()})
    assert not emptied.cards


def test_bad_line_reported() -> None:
    text = make("2x Good Card (red)\nthree Bad Card\n\n0x Zero\n1x Fine")
    errors = errors_of(text)
    assert len(errors) == 2
    assert errors[0].startswith("line 7: cannot parse 'three Bad Card'")
    assert errors[1].startswith("line 9: count must be at least 1")


def test_all_errors_collected() -> None:
    errors = errors_of("Hero: A\nFormat: Wild\nnonsense\n")
    assert [e.split(":")[0] for e in errors] == [
        "line 2",
        "line 3",
        "missing Name",
    ]
    assert "unknown format 'Wild'" in errors[0]


def test_white_and_ambiguous_lines(card_db: CardDatabase) -> None:
    pitched = next(c for c in card_db if c.key.pitch is Pitch.RED)
    white = next(c for c in card_db if c.key.pitch is Pitch.WHITE and not c.is_hero)
    only_pitched = next(
        c.key.name
        for c in card_db
        if c.key.pitch is not Pitch.WHITE
        and all(o.key.pitch is not Pitch.WHITE for o in card_db.by_name(c.key.name))
    )
    text = make(
        f"1x {white.key.name}\n1x {pitched.key.name} (red)\n"
        f"2x {only_pitched}\n1x Zzzzzz Qqqqq\n1x {pitched.key.name} (purple)"
    )
    export = parse_text_export(text)
    assert export.cards[white.key] == 1
    assert export.cards[pitched.key] == 1
    assert CardKey(pitched.key.name, Pitch.PURPLE) in export.cards
    with pytest.raises(FabraryTextError) as info:
        check_cards(export, card_db)
    ambiguous, unknown, bad_purple = info.value.errors
    assert ambiguous.startswith("line 8:")
    assert "ambiguous" in ambiguous
    assert only_pitched in ambiguous
    assert unknown.startswith("line 9: unknown card: Zzzzzz Qqqqq")
    assert bad_purple.startswith("line 10: unknown card")


def test_check_cards_passes(card_db: CardDatabase) -> None:
    pitched = next(c for c in card_db if c.key.pitch is Pitch.RED)
    export = parse_text_export(make(f"1x {pitched.key.name} (red)"))
    check_cards(export, card_db)


def test_check_cards_suggests(card_db: CardDatabase) -> None:
    export = parse_text_export(make("1x Dorinthea Ironsog"))
    with pytest.raises(FabraryTextError, match="Dorinthea Ironsong"):
        check_cards(export, card_db)


def check_errors(text: str, card_db: CardDatabase) -> tuple[str, ...]:
    """Return the check_cards errors of a text."""
    with pytest.raises(FabraryTextError) as info:
        check_cards(parse_text_export(text), card_db)
    return info.value.errors


def test_loose_names_are_accepted(card_db: CardDatabase) -> None:
    """Case, accents, quotes and hyphens are ignored (owner decision 2026-11-15)."""
    pitched = next(c for c in card_db if c.key.pitch is Pitch.RED)
    name = pitched.key.name.lower()
    assert name != pitched.key.name
    check_cards(parse_text_export(make("1x teklo blaster")), card_db)
    check_cards(parse_text_export(make(f"1x {name} (red)")), card_db)
    header = HEADER.replace("Dorinthea Ironsong", "dorinthea ironsong")
    check_cards(parse_text_export(make("1x Ole (blue)", header)), card_db)


def test_wrong_color_lists_versions(card_db: CardDatabase) -> None:
    (error,) = check_errors(make("1x Teklo Blaster (red)"), card_db)
    assert error.startswith("line 6: unknown card Teklo Blaster (red)")
    assert "known: Teklo Blaster" in error


def test_hero_checked(card_db: CardDatabase) -> None:
    deck = "1x Teklo Blaster"
    header = HEADER.replace("Dorinthea Ironsong", "Dorinthea Ironsog")
    (error,) = check_errors(make(deck, header), card_db)
    assert error.startswith("line 2:")
    assert "Dorinthea Ironsong" in error
    header = HEADER.replace("Dorinthea Ironsong", "Teklo Blaster")
    (error,) = check_errors(make(deck, header), card_db)
    assert error.startswith("line 2:")
    assert "not a hero" in error


def test_back_face_hero_rejected(card_db: CardDatabase) -> None:
    back = next(c for c in card_db if c.is_back_face)
    header = HEADER.replace("Dorinthea Ironsong", back.key.name)
    (error,) = check_errors(make("1x Teklo Blaster", header), card_db)
    assert "not a hero" in error


def test_parse_deck_link() -> None:
    url = f"https://fabrary.net/decks/{LINK_ID}"
    assert parse_deck_link(url) == LINK_ID
    assert parse_deck_link(f"see {url}?x=1 ok") == LINK_ID
    assert parse_deck_link(url.lower()) == LINK_ID
    assert parse_deck_link(f"fabrary.net/decks/{LINK_ID}/") == LINK_ID


@pytest.mark.parametrize(
    "text",
    [
        f"https://fabrary.net/decks/{LINK_ID}.",
        f"(https://fabrary.net/decks/{LINK_ID})",
        f"[deck](https://fabrary.net/decks/{LINK_ID}), thanks",
        f"https://fabrary.net/decks/{LINK_ID}#top",
    ],
)
def test_parse_deck_link_punctuation(text: str) -> None:
    assert parse_deck_link(text) == LINK_ID


def test_parse_deck_link_in_export(deck1_text: str) -> None:
    assert parse_deck_link(deck1_text) == LINK_ID


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("", "no Fabrary deck link"),
        ("https://example.com/decks/" + LINK_ID, "no Fabrary deck link"),
        ("https://fabrary.net/decks/", "malformed deck id ''"),
        ("https://fabrary.net/decks/short", "malformed deck id 'short'"),
        (f"notfabrary.net/decks/{LINK_ID}", "no Fabrary deck link"),
        (f"https://fabrary.net/decks/{LINK_ID}X", "malformed"),
        ("https://fabrary.net/decks/" + "U" * 26, "malformed"),
    ],
)
def test_parse_deck_link_errors(text: str, message: str) -> None:
    with pytest.raises(FabraryTextError, match=message):
        parse_deck_link(text)


def test_bad_footer_link_reported() -> None:
    errors = errors_of(make("1x A", footer="See the full deck @ fabrary.net/decks/x"))
    assert errors[0].startswith("line 7: malformed deck id")


def test_second_different_link_reported() -> None:
    other = "01ARZ3NDEKTSV4RRFFQ69G5FAW"
    footer = f"fabrary.net/decks/{LINK_ID}\nfabrary.net/decks/{other}"
    errors = errors_of(make("1x A", footer=footer))
    assert errors == ("line 8: a second, different deck link",)


def test_name_header_with_link_is_not_the_footer() -> None:
    header = HEADER.replace("Name: Test", f"Name: fabrary.net/decks/{LINK_ID}")
    export = parse_text_export(make("1x A", header))
    assert export.deck_link is None
    assert LINK_ID in export.name


def test_bom_tolerated(deck1_text: str) -> None:
    export = parse_text_export("\ufeff" + deck1_text)
    assert export.name == "Current"


def test_arabic_indic_digits_rejected() -> None:
    errors = errors_of(make("\u0661x Foo"))
    assert any(error.startswith("line 6: cannot parse") for error in errors)


def test_mistyped_card_is_not_a_heading() -> None:
    text = f"{HEADER}Deck cards\n1x A\n\nl1x Foo (red)\n1x Bar"
    assert errors_of(text) == ("line 8: cannot parse 'l1x Foo (red)'",)
    text = f"{HEADER}Deck cards\n1x A\n\nSink Below (red)\n1x Bar"
    assert errors_of(text) == ("line 8: cannot parse 'Sink Below (red)'",)


def test_duplicate_cards_merge_and_warn() -> None:
    export = parse_text_export(make("1x Foo (red)\n2x Foo (red)\n1x Foo (blue)"))
    assert export.cards[CardKey("Foo", Pitch.RED)] == 3
    assert export.cards[CardKey("Foo", Pitch.BLUE)] == 1
    assert len(export.warnings) == 1
    assert "line 7" in export.warnings[0]
    assert "first on line 6" in export.warnings[0]
    assert export.lines[0].line == 6


def test_unknown_format() -> None:
    header = HEADER.replace("Classic Constructed", "Blitz")
    error = errors_of(make("1x A", header))[0]
    assert "line 3: unknown format 'Blitz'" in error
    assert "(expected Classic Constructed, Silver Age or Living Legend)" in error


def test_silver_age_format() -> None:
    header = HEADER.replace("Classic Constructed", "Silver Age")
    assert parse_text_export(make("1x A", header)).format is Format.SAGE


@pytest.mark.parametrize("value", ["Living Legend", "living legend", "LL"])
def test_living_legend_format(value: str) -> None:
    header = HEADER.replace("Classic Constructed", value)
    assert parse_text_export(make("1x A", header)).format is Format.LL
    assert FORMAT_TITLES[Format.LL] == "Living Legend"


def test_living_legend_export_states_the_format() -> None:
    path = Path(__file__).parents[1] / "fixtures" / "fabrary" / "cases" / "dromai.txt"
    text = path.read_text(encoding="utf-8")
    assert "Format: Living Legend" in text.splitlines()
    assert parse_text_export(text).format is Format.LL


def test_missing_hero_and_format() -> None:
    errors = errors_of("Name: X\n\nDeck cards\n1x A\n")
    assert errors == ("missing Hero: line", "missing Format: line")


def test_empty_and_duplicate_headers() -> None:
    errors = errors_of("Name: X\nHero:\nHero: Y\nFormat: CC\n1x A\n")
    assert errors == ("line 2: empty Hero", "line 3: duplicate Hero: line")


def test_no_cards() -> None:
    assert errors_of(HEADER) == ("no card lines found",)


def test_crlf_and_whitespace(deck1_text: str) -> None:
    crlf = deck1_text.replace("\n", "\r\n")
    messy = "\r\n\r\n  " + crlf + "\r\n\r\n   "
    export = parse_text_export(messy)
    assert export.cards == parse_text_export(deck1_text).cards
    assert export.deck_link == LINK_ID
    assert export.hero == "Zyggy Starlight"


def test_no_footer() -> None:
    export = parse_text_export(make("1x A"))
    assert export.deck_link is None


def test_unknown_section_headings_tolerated() -> None:
    text = f"{HEADER}Tokens\n2x Runechant\n\nMaybe cards\n1x Foo (red)\n"
    export = parse_text_export(text)
    assert [(line.section, line.count) for line in export.lines] == [
        ("Tokens", 2),
        ("Maybe cards", 1),
    ]
    assert len(export.warnings) == 2
    assert "line 5: unknown section heading 'Tokens'" in export.warnings[0]


def test_name_with_parentheses_and_unknown_color() -> None:
    export = parse_text_export(make("1x Foo (Bar)\n1x Baz (red)"))
    assert CardKey("Foo (Bar)") in export.cards
    assert CardKey("Baz", Pitch.RED) in export.cards


_COLORS = {Pitch.RED: "red", Pitch.YELLOW: "yellow", Pitch.BLUE: "blue"}


_NAME_ALPHABET = "abcXxrdeylowbu0129 ,:'()-\u00e9\u00df\u65e5"
_COLOR_END = re.compile(r"\((?:red|yellow|blue)\)$", re.IGNORECASE)


@pytest.mark.slow
@given(
    st.dictionaries(
        st.tuples(
            st.text(_NAME_ALPHABET, min_size=1, max_size=12)
            .map(str.strip)
            .filter(bool),
            st.sampled_from([Pitch.WHITE, Pitch.RED, Pitch.YELLOW, Pitch.BLUE]),
        ).filter(
            lambda item: item[1] is not Pitch.WHITE or not _COLOR_END.search(item[0])
        ),
        st.integers(1, 3),
        min_size=1,
        max_size=20,
    ),
    st.sampled_from(["\n", "\r\n"]),
)
def test_round_trip(cards: dict[tuple[str, Pitch], int], newline: str) -> None:
    lines = [
        f"{count}x {name}" + (f" ({_COLORS[pitch]})" if pitch in _COLORS else "")
        for (name, pitch), count in cards.items()
    ]
    export = parse_text_export(make("\n".join(lines)).replace("\n", newline))
    assert dict(export.cards) == {
        CardKey(name, pitch): count for (name, pitch), count in cards.items()
    }


def test_purple_color_word(soul_text: str) -> None:
    """Fabrary's card list txt writes the pitch-4 card as "(purple)"."""
    export = parse_text_export(soul_text)
    assert export.cards[CardKey("Soul of Existence", Pitch.PURPLE)] == 1
    assert sum(export.cards.values()) == 80
    capitalized = parse_text_export(make("1x Soul of Existence (Purple)"))
    assert capitalized.cards == {CardKey("Soul of Existence", Pitch.PURPLE): 1}
