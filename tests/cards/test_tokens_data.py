"""Token facts on the downloaded card data (slow): real cards and invariants."""

import re
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.cards.mapping import token_names, type_words
from fab_sideboard_companion.cards.tokens import token_ways

if TYPE_CHECKING:
    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.cards.schema import RawCard, RawFace

pytestmark = pytest.mark.slow

_CREATE = re.compile(r"\bcreates?\b", re.IGNORECASE)
_TRIGGER = re.compile(
    r"\b(?:would|whenever)\b[^,]*\bcreate|\byou create no\b|\btime\b[^,]*\byou create",
    re.IGNORECASE,
)
"""A sentence whose create is a trigger or condition (checked loosely here)."""

EXPECTED_NOT_MADE = frozenset(
    {
        # "once per turn when you create a Spectral Shield token": a trigger
        ("The Librarian", "spectral-shield"),
    }
)
"""Token names after a create that the card reviewed not to make."""


def _faces(raws: tuple[RawCard, ...]) -> list[RawFace]:
    return [raw.front for raw in raws] + [raw.back for raw in raws if raw.back]


def _facts(db: CardDatabase, name: str) -> tuple[set[str], set[str]]:
    """Return the tokens every printing (pitch) of ``name`` makes and uses."""
    cards = db.by_name(name)
    assert cards, name
    return (
        {slug for card in cards for slug in card.tokens_made},
        {slug for card in cards for slug in card.tokens_used},
    )


@pytest.mark.parametrize(
    ("name", "made", "used"),
    [
        ("Affirm Loyalty", {"fealty"}, set()),
        ("Cindra, Dracai of Retribution", {"fealty"}, set()),
        ("Dynastic Diadem", set(), {"fealty"}),
        ("Hunt's End", set(), {"fealty"}),
        ("Starting Stake", {"gold"}, {"gold"}),
        ("Bluff Catcher", set(), {"gold"}),
        ("Cash In", set(), {"gold"}),
        ("Golden Skull", {"gold"}, set()),
        ("Viserai, the Forsaken", set(), {"runechant"}),
        ("Plague Hive", {"frailty", "inertia", "bloodrot-pox"}, set()),
        ("Virulent Cascade", {"inertia", "bloodrot-pox"}, set()),
        ("Triple Blind", {"frailty", "inertia", "bloodrot-pox"}, set()),
        ("Infectious Host", {"frailty", "inertia", "bloodrot-pox"}, set()),
        ("Beat the Same Drum", {"might"}, set()),
        ("Escalate Violence", {"might"}, set()),
    ],
)
def test_real_cards(
    pinned_card_db: CardDatabase, name: str, made: set[str], used: set[str]
) -> None:
    """The named tokens are among what the card makes and uses (not exact sets)."""
    found_made, found_used = _facts(pinned_card_db, name)
    assert made <= found_made
    assert used <= found_used


def test_create_triggers_make_nothing(pinned_card_db: CardDatabase) -> None:
    """A create trigger (whenever / would create) only uses the token."""
    assert "runechant" not in _facts(pinned_card_db, "Viserai, the Forsaken")[0]
    assert "seismic-surge" not in _facts(pinned_card_db, "Promising Terrain")[0]


def test_known_tokens(downloaded_raw_cards: tuple[RawCard, ...]) -> None:
    slugs = set(token_names(_faces(downloaded_raw_cards)).slugs.values())
    assert {"gold", "fealty", "runechant", "ash"} <= slugs


def test_token_cards_have_no_token_facts(pinned_card_db: CardDatabase) -> None:
    for card in pinned_card_db:
        if "token" in card.types:
            assert not card.tokens_made, card.key
            assert not card.tokens_used, card.key


def test_every_create_makes_its_tokens(
    downloaded_raw_cards: tuple[RawCard, ...],
) -> None:
    """Every token named after a create is made, unless reviewed otherwise.

    The check reads sentences more loosely than ``cards/tokens.py``, so a new
    phrasing in the card data fails here until it is handled or listed in
    ``EXPECTED_NOT_MADE``.
    """
    faces = _faces(downloaded_raw_cards)
    tokens = token_names(faces)
    missed: set[tuple[str, str]] = set()
    for face in faces:
        if "token" in type_words(face.typebox):
            continue
        made, _ = token_ways(face.textbox, tokens)
        text = re.sub(r"_\(.*?\)_", " ", face.textbox, flags=re.DOTALL)
        text = re.sub(r"\*\*.*?\*\*", " ", text.replace("{br}", "\n"), flags=re.DOTALL)
        for sentence in re.split(r"[.!?\n]", text):
            verb = _CREATE.search(sentence)
            if verb is None or _TRIGGER.search(sentence):
                continue
            missed |= {
                (face.name, slug)
                for _, slug in tokens.mentions(sentence[verb.end() :])
                if slug not in made
            }
    assert missed <= EXPECTED_NOT_MADE
