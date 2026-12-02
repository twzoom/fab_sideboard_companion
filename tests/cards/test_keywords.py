"""Tests for keywords read from the bold terms of the card text."""

from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.cards.keywords import (
    COMPOUND_KEYWORDS,
    KEYWORDS,
    NON_KEYWORDS,
    NUMBERED_KEYWORDS,
    bold_terms,
    essence_supertypes,
    is_keyword,
    parse_keywords,
    unknown_terms,
)
from fab_sideboard_companion.cards.review import UnreviewedTerms
from fab_sideboard_companion.domain.cards import to_slug
from tests.factories import warn_unreviewed

if TYPE_CHECKING:
    from fab_sideboard_companion.cards.schema import RawCard


def test_keywords_every_bold_keyword() -> None:
    """Every bold keyword counts, also one granted to other cards (owner)."""
    text = (
        "**Legendary Viserai Specialization**{br}When this attacks, your next attack "
        "gets **go again** and **dominate**.{br}**Once per Turn Action** -- {r}: "
        "**Attack**{br}**Ward 10**{br}If you've **boosted** this turn, **Opt X**."
    )
    assert parse_keywords(text) == {
        "legendary",
        "viserai-specialization",
        "go-again",
        "dominate",
        "ward-10",
        "opt-x",
    }


def test_reminder_text_is_not_read() -> None:
    """Bold terms inside reminder text ``_(...)_`` are not the card's (PM)."""
    text = (
        "**Hala Specialization** _(You may only have this if your hero is "
        "**Hala**.)_{br}Your attack gets **go again**. _(It **dominates**.)_"
    )
    assert bold_terms(text) == ["hala-specialization", "go-again"]
    assert parse_keywords(text) == {"hala-specialization", "go-again"}


def test_bold_terms_are_slugs_with_odd_markup_cleaned() -> None:
    text = '**Action **-- {t}: **Attack**.** Go again**"{br}**Blood Debt **'
    assert bold_terms(text) == ["action", "attack", "go-again", "blood-debt"]
    # An empty bold marker pair is no term.
    assert bold_terms("**Once per Turn Action** --**** {r}{r}: **Attack**") == [
        "once-per-turn-action",
        "attack",
    ]


@pytest.mark.parametrize(
    ("term", "expected"),
    [
        ("Essence of Earth, Ice, and Lightning", {"earth", "ice", "lightning"}),
        ("Essence of Earth and Ice", {"earth", "ice"}),
        ("Essence of Lightning", {"lightning"}),
        ("Essence of Wonder", None),  # not a supertype
        ("Essence of", None),
        ("Go again", None),
    ],
)
def test_essence(term: str, expected: set[str] | None) -> None:
    (slug,) = bold_terms(f"**{term}**")
    assert essence_supertypes(slug) == expected
    assert is_keyword(slug) is (expected is not None or slug in KEYWORDS)


@pytest.mark.parametrize(
    ("slug", "known"),
    [
        ("go-again", True),
        ("dromai-or-fai-specialization", True),
        ("specialization", False),  # "a card with specialization"
        ("arcane-barrier-1", True),
        ("spellvoid-x", True),
        ("go-again-1", False),  # only numbered keywords take a number
        ("action", False),
        ("once-per-turn-instant", False),
        ("boosted", False),
        ("legendary", True),
    ],
)
def test_is_keyword(slug: str, *, known: bool) -> None:
    assert is_keyword(slug) is known


def test_compounds_split() -> None:
    assert parse_keywords("**Legendary Chane Specialization**") == {
        "legendary",
        "chane-specialization",
    }
    assert parse_keywords("**Legend of the Watery Grave**") == {
        "legendary",
        "watery-grave",
    }
    assert parse_keywords("**Legendary Nonsense**") == {"legendary", "nonsense"}


def test_unreviewed_terms_count_as_keywords() -> None:
    assert parse_keywords("**Frobnicate** a card. **Action** **Boosted**") == {
        "frobnicate"
    }


def test_unknown_terms() -> None:
    text = "**Go again**{br}**Action** -- **Frobnicate** a card. **Legendary Zap**"
    assert unknown_terms(text) == {"frobnicate", "zap"}


def test_vocabulary_is_consistent() -> None:
    assert NUMBERED_KEYWORDS <= KEYWORDS
    assert KEYWORDS.isdisjoint(NON_KEYWORDS)
    for slug in KEYWORDS | NON_KEYWORDS:
        assert to_slug(slug) == slug
    assert not any(slug.endswith("-specialization") for slug in KEYWORDS)
    assert not any(slug.startswith("essence-of") for slug in KEYWORDS)
    for parts in COMPOUND_KEYWORDS.values():
        assert set(parts) <= KEYWORDS


@pytest.mark.slow
def test_real_bold_terms_are_all_decided(
    downloaded_raw_cards: tuple[RawCard, ...],
) -> None:
    """A new bold term in the card data warns here until the owner decides it.

    Decide it as a keyword (``KEYWORDS``) or not (``NON_KEYWORDS``).
    """
    unknown: dict[str, str] = {}
    for raw in downloaded_raw_cards:
        for face in (raw.front, raw.back):
            if face is None:
                continue
            for term in unknown_terms(face.textbox):
                unknown.setdefault(term, face.name)
    warn_unreviewed(UnreviewedTerms(keywords={k: (v,) for k, v in unknown.items()}))
