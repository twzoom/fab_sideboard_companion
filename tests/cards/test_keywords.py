"""Tests for keywords read from the bold terms of the card text."""

from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.cards.keywords import (
    COMPOUND_KEYWORDS,
    KEYWORDS,
    NON_KEYWORDS,
    NUMBERED_KEYWORDS,
    KeywordWay,
    bold_terms,
    essence_supertypes,
    is_keyword,
    keyword_ways,
    parse_keywords,
    unknown_keyword_phrases,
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


UNCONDITIONAL = frozenset({KeywordWay.UNCONDITIONAL})
CONDITIONAL = frozenset({KeywordWay.CONDITIONAL})
REFERENCE = frozenset({KeywordWay.REFERENCE})
BOTH = UNCONDITIONAL | CONDITIONAL


@pytest.mark.parametrize(
    "text",
    [
        "**Go again**",
        "**Legendary** **Go again**",
        "When this hits, draw a card.{br}**Go again**",
        # Abyssal Bite: its own sentence after an effect
        "This gets +1{p}. **Go again**",
        "**Surge** - If this deals more than 4 damage, draw a card.",
        "**Go again** _(When this resolves, gain an action point.)_",
    ],
)
def test_keyword_ways_unconditional(text: str) -> None:
    ways = keyword_ways(text)
    keyword = next(iter(ways))
    assert ways[keyword] == UNCONDITIONAL


@pytest.mark.parametrize(
    "text",
    [
        "If this was played from arsenal, it gets **go again**.",
        "When this attacks, it gets **go again**.",
        "Your next attack this turn gets **go again**.",
        "When this hits, **go again**.",
        # Aether Ironweave: an activated ability's own sentence
        "**Action** -- Destroy this: Draw a card. **Go again**",
        "**Instant** -- {r}, destroy this: **Go again**",
    ],
)
def test_keyword_ways_conditional(text: str) -> None:
    assert keyword_ways(text) == {"go-again": CONDITIONAL}


def test_keyword_ways_both() -> None:
    # Channel Thunder Steppe
    text = (
        "**Go again**{br}Whenever you play an action card, you may pay {r}. "
        "If you do, it gets **go again**."
    )
    assert keyword_ways(text) == {"go-again": BOTH}


def test_keyword_ways_joined_keywords_share_a_way() -> None:
    text = "Your next attack this turn has **go again** and **piercing 1**."
    assert keyword_ways(text) == {"go-again": CONDITIONAL, "piercing-1": CONDITIONAL}
    references = "Your attacks with **go again** or **combo** get +1{p}."
    assert keyword_ways(references) == {"go-again": REFERENCE, "combo": REFERENCE}


@pytest.mark.parametrize(
    ("text", "keyword", "ways"),
    [
        ("If it has **stealth**, it gets **go again**.", "stealth", REFERENCE),
        ("If it has **stealth**, it gets **go again**.", "go-again", CONDITIONAL),
        ("Your attacks with **combo** get +1{p}.", "combo", REFERENCE),
        ("Whenever you **boost**, draw a card.", "boost", REFERENCE),
        ("When you win a **clash**, draw a card.", "clash", REFERENCE),
        ("The next attack you **charge** this turn gets +1{p}.", "charge", REFERENCE),
        ("It was banished by **intimidate** this turn.", "intimidate", REFERENCE),
        ("Draw a card, then you **wager** a Gold token.", "wager", CONDITIONAL),
        # Rage Specter: the card has it, under a condition
        ("During your turn, this has **ward 6**.", "ward-6", CONDITIONAL),
        # the longest reviewed ending decides: "if this has", not "this has"
        ("If this has **go again**, it gets +1{p}.", "go-again", REFERENCE),
    ],
)
def test_keyword_ways_references(
    text: str, keyword: str, ways: frozenset[KeywordWay]
) -> None:
    assert keyword_ways(text)[keyword] == ways
    assert not unknown_keyword_phrases(text)


@pytest.mark.parametrize(
    ("text", "phrase"),
    [
        ("Banish a spell with **go again**.", "banish a spell with **go-again**"),
        ("While **dominate** applies, draw a card.", "while **dominate**"),
    ],
)
def test_unknown_keyword_phrases(text: str, phrase: str) -> None:
    """An unreviewed mention counts as conditional and is listed."""
    assert set(keyword_ways(text).values()) == {CONDITIONAL}
    assert unknown_keyword_phrases(text) == {phrase}


def test_keyword_ways_has_the_keywords_of_parse_keywords() -> None:
    text = "**Legendary**{br}If it has **stealth**, it gets **go again**. **Attack**"
    assert set(keyword_ways(text)) == parse_keywords(text)


@pytest.mark.slow
def test_real_keyword_phrases_are_all_decided(
    downloaded_raw_cards: tuple[RawCard, ...],
) -> None:
    """A new mention of a keyword warns here until the owner decides it.

    Decide the clause ending in ``REFERENCE_PHRASES`` or ``HAVING_PHRASES``.
    """
    found: dict[str, str] = {}
    for raw in downloaded_raw_cards:
        for face in (raw.front, raw.back):
            if face is None:
                continue
            for phrase in unknown_keyword_phrases(face.textbox):
                found.setdefault(phrase, face.name)
    warn_unreviewed(
        UnreviewedTerms(keyword_phrases={k: (v,) for k, v in found.items()})
    )


def test_keyword_ways_split_card_halves_are_paragraphs() -> None:
    text = (
        "**Meld**{br}Create a Runechant token.{br}**Go again**||**Meld**{br}Gain 1{h}"
    )
    assert keyword_ways(text) == {"meld": UNCONDITIONAL, "go-again": UNCONDITIONAL}
