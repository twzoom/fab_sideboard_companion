"""Terms of the card data the owner has not reviewed yet (owner decision).

A new bold term, keyword mention, type word or rarity does not stop the data
from loading or a test run: it gets an optimistic default (a bold term is a
keyword, a mention of a keyword in an unreviewed phrase a conditional keyword,
a type word a ``type:`` tag; a rarity stays not SAGE legal) and
``scripts/fetch_cards.py`` lists it with the cards it appears on. The owner
reviews the list and adds each term to the code vocabularies (``cards/keywords.py``, ``engine/tags.py``,
``cards/legality.py``; keyword mention phrases go to ``REFERENCE_PHRASES`` or
``HAVING_PHRASES`` of ``cards/keywords.py``).
"""

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from fab_sideboard_companion.cards.keywords import (
    unknown_keyword_phrases,
    unknown_terms,
)
from fab_sideboard_companion.cards.legality import KNOWN_RARITIES
from fab_sideboard_companion.engine.tags import unreviewed_type_words

if TYPE_CHECKING:
    from collections.abc import Iterable

    from fab_sideboard_companion.cards.schema import RawCard
    from fab_sideboard_companion.domain.cards import Card

TERMINAL_CARD_LIMIT = 5
"""How many cards per term ``format_report`` shows when it is given a limit."""


@dataclass(frozen=True)
class UnreviewedTerms:
    """Unreviewed terms, each with the sorted names of the cards it appears on."""

    keywords: dict[str, tuple[str, ...]] = field(default_factory=dict)
    keyword_phrases: dict[str, tuple[str, ...]] = field(default_factory=dict)
    type_words: dict[str, tuple[str, ...]] = field(default_factory=dict)
    rarities: dict[str, tuple[str, ...]] = field(default_factory=dict)

    def __bool__(self) -> bool:
        """Whether any term is unreviewed."""
        return bool(
            self.keywords or self.keyword_phrases or self.type_words or self.rarities
        )


def _sorted(found: dict[str, set[str]]) -> dict[str, tuple[str, ...]]:
    return {term: tuple(sorted(found[term])) for term in sorted(found)}


def find_unreviewed(raws: Iterable[RawCard], cards: Iterable[Card]) -> UnreviewedTerms:
    """Return the unreviewed terms of raw cards and the cards mapped from them.

    Both must come from the same card data: bold terms and rarities are read
    from ``raws``, type words from ``cards``.
    """
    keywords: dict[str, set[str]] = {}
    phrases: dict[str, set[str]] = {}
    rarities: dict[str, set[str]] = {}
    for raw in raws:
        for face in (raw.front, raw.back):
            if face is not None:
                for term in unknown_terms(face.textbox):
                    keywords.setdefault(term, set()).add(face.name)
                for phrase in unknown_keyword_phrases(face.textbox):
                    phrases.setdefault(phrase, set()).add(face.name)
        for rarity in raw.rarities - KNOWN_RARITIES:
            rarities.setdefault(rarity, set()).add(raw.front.name)
    type_words: dict[str, set[str]] = {}
    for card in cards:
        for word in unreviewed_type_words(card):
            type_words.setdefault(word, set()).add(card.key.name)
    return UnreviewedTerms(
        _sorted(keywords), _sorted(phrases), _sorted(type_words), _sorted(rarities)
    )


def _section(title: str, found: dict[str, tuple[str, ...]], limit: int | None) -> str:
    if not found:
        return ""
    lines = [f"{title}:"]
    for term, names in found.items():
        shown = names if limit is None else names[:limit]
        more = len(names) - len(shown)
        suffix = f" and {more} more" if more else ""
        lines.append(f"  {term}: {', '.join(shown)}{suffix}")
    return "\n".join(lines) + "\n"


def format_report(terms: UnreviewedTerms, limit: int | None = None) -> str:
    """Return the report text, or "" when nothing is unreviewed.

    Each term lists its cards, at most ``limit`` of them when given.
    """
    if not terms:
        return ""
    sections = [
        _section("Unreviewed bold terms (counted as keywords)", terms.keywords, limit),
        _section(
            "Unreviewed keyword mentions (counted as conditional)",
            terms.keyword_phrases,
            limit,
        ),
        _section("Unreviewed type words (given type tags)", terms.type_words, limit),
        _section("Unreviewed rarities (not SAGE legal)", terms.rarities, limit),
    ]
    return "\n".join(section for section in sections if section)
