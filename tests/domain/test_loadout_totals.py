"""Tests for the arcane barrier and spellvoid loadout totals."""

import re
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.cards.keywords import parse_keywords
from fab_sideboard_companion.domain.enums import Pitch
from fab_sideboard_companion.domain.loadout_totals import (
    GRANTED,
    RESOLVED_X,
    Amount,
    loadout_total,
)
from fab_sideboard_companion.domain.tag_stats import TOTAL_KEYWORDS
from tests.factories import make_card

if TYPE_CHECKING:
    from collections.abc import Iterator

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.cards.schema import RawCard, RawFace
    from fab_sideboard_companion.domain.cards import Card

BARRIER = "arcane-barrier"
VOID = "spellvoid"
# A keyword on a line of its own, optionally followed by its reminder text.
_OWN_LINE = re.compile(
    r"\*\*(Arcane Barrier|Spellvoid) (\d+|X)\s*\*\*(?:[\s_]*\(.*\)[\s_]*)?", re.DOTALL
)


def equipment(name: str, *keywords: str, zone: str = "head") -> Card:
    return make_card(
        name,
        Pitch.WHITE,
        types=frozenset({"equipment", zone}),
        keywords=frozenset(keywords),
    )


def test_total_sums_numbered_forms() -> None:
    head = equipment("Head", "arcane-barrier-1", "spellvoid-2")
    chest = equipment("Chest", "arcane-barrier-2", "battleworn", zone="chest")
    bare = equipment("Bare", BARRIER)
    assert loadout_total(BARRIER, [head, chest, bare]) == Amount(3)
    assert loadout_total(BARRIER, [head, head, chest]) == Amount(4)


def test_granted_keyword_adds_nothing() -> None:
    tiara = equipment("Amethyst Tiara", "spellvoid-1")
    other = equipment("Chest", "spellvoid-2", zone="chest")
    assert loadout_total(VOID, [tiara, other]) == Amount(2)


def test_conditional_counts_in_full() -> None:
    skullcap = equipment("Arcanite Skullcap", "arcane-barrier-3")
    chest = equipment("Chest", "arcane-barrier-1", zone="chest")
    assert loadout_total(BARRIER, [skullcap, chest]) == Amount(4)


def test_total_resolves_arcanite_x() -> None:
    items = [
        equipment("Arcanite Fortress", "spellvoid-x", zone="chest"),
        equipment("Arcanite Skullcap"),
        equipment("Arcanite Gloves", zone="arms"),
        equipment("Other Boots", zone="legs"),
        make_card("Arcanite Blade", Pitch.WHITE, types=frozenset({"weapon", "1h"})),
    ]
    assert loadout_total(VOID, items) == Amount(3)


def test_total_unresolved_x() -> None:
    mask = equipment("Mask of the Swarming Claw", "arcane-barrier-1", "spellvoid-x")
    one = equipment("Chest", "spellvoid-1", zone="chest")
    assert loadout_total(BARRIER, [mask]) == Amount(1)
    assert loadout_total(VOID, [mask]).text() == "X"
    assert loadout_total(VOID, [mask, one]).text() == "1+X"
    unknown = equipment("New Card", "spellvoid-x", zone="arms")
    assert loadout_total(VOID, [mask, unknown]).text() == "2X"


def test_total_zero() -> None:
    assert loadout_total(VOID, []).text() == "0"
    assert loadout_total(VOID, [equipment("Head", "arcane-barrier-1")]).text() == "0"


@pytest.mark.parametrize(
    ("amount", "text"),
    [
        (Amount(0), "0"),
        (Amount(3), "3"),
        (Amount(2, 1), "2+X"),
        (Amount(2, 2), "2+2X"),
        (Amount(0, 1), "X"),
        (Amount(0, 2), "2X"),
    ],
)
def test_amount_text(amount: Amount, text: str) -> None:
    assert amount.text() == text


UNRESOLVED_X = frozenset(
    {("Mask of the Swarming Claw", "spellvoid")}  # X: the number of chain links
)
"""Known X cards that a loadout can't resolve: they stay an X."""

CONDITIONAL = {
    ("Arcanite Skullcap", "arcane-barrier"): (
        "If you have less {h} than your opponent, this gets +1{d} and "
        "**Arcane Barrier 3**"
    ),
    ("Skera Strapping", "spellvoid"): (
        "If you've pitched a card with 6 or more {p} this turn, this gets "
        "**spellvoid 3**"
    ),
    ("Volcanic Vice", "spellvoid"): (
        "If you've created a Seismic Surge this turn, this gets **spellvoid 3**"
    ),
}
"""Known cards with the keyword only under a condition: it counts in full."""


@pytest.mark.slow
def test_x_tables_cover_every_loadout_card_with_x(
    pinned_card_db: CardDatabase,
) -> None:
    for card in pinned_card_db:
        if not (card.is_equipment or card.is_weapon):
            continue
        for keyword in TOTAL_KEYWORDS:
            if f"{keyword}-x" not in card.keywords:
                continue
            entry = (card.key.name, keyword)
            assert (entry in RESOLVED_X) != (entry in UNRESOLVED_X), entry


def _loadout_faces(raws: tuple[RawCard, ...]) -> Iterator[RawFace]:
    """Yield every card face with an equipment or weapon type line."""
    for raw in raws:
        for face in (raw.front, raw.back):
            if face and {"Equipment", "Weapon"} & set(face.typebox.split()):
                yield face


@pytest.mark.slow
def test_table_phrases_in_card_text(
    downloaded_raw_cards: tuple[RawCard, ...],
) -> None:
    texts: dict[str, list[str]] = {}
    for face in _loadout_faces(downloaded_raw_cards):
        texts.setdefault(face.name, []).append(face.textbox)
    resolved = {entry: found.phrase for entry, found in RESOLVED_X.items()}
    phrases = resolved | dict(GRANTED) | dict(CONDITIONAL)
    assert len(phrases) == len(RESOLVED_X) + len(GRANTED) + len(CONDITIONAL)
    for (name, keyword), phrase in phrases.items():
        assert any(phrase in text for text in texts.get(name, [])), (name, keyword)


@pytest.mark.slow
def test_every_loadout_total_keyword_is_own_or_listed(
    downloaded_raw_cards: tuple[RawCard, ...],
) -> None:
    listed = {*RESOLVED_X, *UNRESOLVED_X, *GRANTED, *CONDITIONAL}
    checked = 0
    for face in _loadout_faces(downloaded_raw_cards):
        slugs = parse_keywords(face.textbox)
        parts = (part.strip() for part in face.textbox.split("{br}"))
        own = {
            match[1].lower().replace(" ", "-")
            for part in parts
            if (match := _OWN_LINE.fullmatch(part))
        }
        for keyword in TOTAL_KEYWORDS:
            if not any(s == keyword or s.startswith(f"{keyword}-") for s in slugs):
                continue
            checked += 1
            assert keyword in own or (face.name, keyword) in listed, (
                face.name,
                face.textbox,
            )
    assert checked
