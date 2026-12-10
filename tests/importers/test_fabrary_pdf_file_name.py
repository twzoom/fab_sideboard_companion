"""Tests for the deck name read from a decklist registration pdf's file name."""

import pytest

from fab_sideboard_companion.importers.fabrary.pdf import deck_name_from_file_name


@pytest.mark.parametrize(
    ("file_name", "expected"),
    [
        ("Test Deck deck list.pdf", "Test Deck"),
        ("Test Deck Deck List.PDF", "Test Deck"),
        ("Test_Deck_deck_list.pdf", "Test_Deck"),
        ("Test Deck - deck list.pdf", "Test Deck"),
        ("Test Deck  deck   list.pdf", "Test Deck"),
        ("Test Deck deck list (1).pdf", "Test Deck"),
        ("Test Deck deck list(12).pdf", "Test Deck"),
        ("Test Deck.pdf", "Test Deck"),
        ("Test Deck (2).pdf", "Test Deck (2)"),
        ("Test Deck (2) deck list.pdf", "Test Deck (2)"),
        ("Test Deck 2.0 deck list", "Test Deck 2.0"),
        ("Test Deck v1.2 deck list.pdf", "Test Deck v1.2"),
        ("Decklist deck list.pdf", "Decklist"),
        ("folder/Test Deck deck list.pdf", "Test Deck"),
        ("C:\\folder\\Test Deck deck list.pdf", "Test Deck"),
        (" deck list.pdf", None),
        ("deck list.pdf", None),
        ("Deck List (1).pdf", None),
        (".pdf", None),
        ("   .pdf", None),
    ],
)
def test_deck_name_from_file_name(file_name: str, expected: str | None) -> None:
    assert deck_name_from_file_name(file_name) == expected


def test_deck_list_inside_the_name_stays() -> None:
    """Only a trailing suffix is Fabrary's; the words elsewhere are the name's."""
    assert deck_name_from_file_name("My deck list deck list.pdf") == "My deck list"
    assert deck_name_from_file_name("Redecklist.pdf") == "Redecklist"
