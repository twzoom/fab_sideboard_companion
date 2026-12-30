"""Inferred tags: the tags a card gets from its card data alone.

Every tag is lowercase ``prefix:slug`` (``pitch:1``, ``cost:0``, ``type:attack``,
``kw:go-again``). The prefix constants (``PITCH`` ... ``KEYWORD``, ``PREFIXES``)
live in ``domain/tags.py`` so ``domain`` can check role tag names against them
without importing ``engine``; import them from there. The function is pure:
it reads one ``Card`` and knows nothing about decks, so callers decide which
cards matter (heroes, tokens and equipment are tagged like any other card).
"""

from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.card_roles import card_roles
from fab_sideboard_companion.domain.draconic import FEALTY, wants_draconic
from fab_sideboard_companion.domain.tags import (
    CARD_ROLE,
    CLASS,
    COST,
    DEFENSE,
    KEYWORD,
    KEYWORD_CONDITIONAL,
    KEYWORD_UNCONDITIONAL,
    MAKES,
    PITCH,
    POWER,
    TALENT,
    TYPE,
    USES,
)

if TYPE_CHECKING:
    from fab_sideboard_companion.domain.cards import Card

NO_DEFENSE = "none"
"""Value of the defense tag for a card without a block value.

A card with no defense (``None``: nothing printed, or a variable ``*`` value as on
Arcanite Fortress, see ``docs/card_data.md``) and a card with a defense of 0 all
get ``defense:none``. Merging 0 into it is an owner decision. They
never also get ``defense:0``.
"""

_SPECIALIZATION_SUFFIX = "-specialization"
_ESSENCE_PREFIX = "essence-of"

_CARD_TYPE_KEYWORDS = frozenset(
    {
        "action",
        "attack",
        "attack-reaction",
        "defense-reaction",
        "instant",
        "aura",
        "item",
        "equipment",
        "weapon",
    }
)
"""Card-type words that are never play keywords.

``Attack``, ``Attack Reaction`` and ``Instant`` are not keywords
(``cards/keywords.py``); the type already gives ``type:...`` tags.
"""

_SUPERTYPE_FRAGMENT_WORDS = frozenset({"and", "or", "and/or"})

TYPE_TAG_WORDS = frozenset(
    {
        # card types
        "action",
        "attack",
        "attack-reaction",
        "defense-reaction",
        "instant",
        "aura",
        "item",
        "equipment",
        "weapon",
        "resource",
        "block",
        "mentor",
        "ally",
        "demi-hero",
        "landmark",
        "companion",
        # equipment slots
        "head",
        "chest",
        "arms",
        "legs",
        "off-hand",
        "quiver",
    }
)
"""The type words that give a ``type:`` tag (owner decision).

Card types and equipment slots only. Every other type word is dropped: weapon
kinds (sword, bow), hand use (1h, 2h), other subtypes, ``generic``, ``young``,
``hero``, ``token``, set names and non-deck words (``macro``, ``event``). The one
addition is a hero moniker the type line names (``Card.named_heroes``, e.g.
``type:scurv``). Classes and talents give ``class:`` / ``talent:`` tags instead.
A type word in neither this set nor ``DROPPED_TYPE_WORDS`` is unreviewed: it gives
a tag until the owner decides it (owner decision); ``cards/review.py``
lists it after a fetch.
"""

DROPPED_TYPE_WORDS = frozenset(
    {
        "1h", "2h", "affliction", "angel", "ash", "axe", "base", "book", "bow",
        "brush", "cannon", "chi", "claw", "club", "cog", "construct", "dagger",
        "demon", "dragon", "event", "fiddle", "figment", "flail", "gem",
        "generic", "gun", "hammer", "hero", "high-seas", "invocation", "log",
        "lute", "macro", "mercenary", "omens-of-the-third-age", "orb", "pistol",
        "pit-fighter", "placeholder-card", "polearm", "rock",
        "rosetta", "scepter", "scroll", "scythe", "shuriken", "song", "staff",
        "sword", "token", "trap", "wrench", "young", "arrow", "evo",
        "shears", "zombie", "disease", "outbreak",
    }
)  # fmt: skip
"""Type words of the card data that give no type tag (owner decision)."""


def unreviewed_type_words(card: Card) -> frozenset[str]:
    """Return the card's type words the owner has not decided yet.

    Classes, talents and hero monikers have their own tags.
    """
    plain = card.types - card.classes - card.talents - card.named_heroes
    return plain - TYPE_TAG_WORDS - DROPPED_TYPE_WORDS


def tag(prefix: str, value: str | int) -> str:
    """Return the tag ``prefix:value`` (``tag("pitch", 1)`` is ``"pitch:1"``)."""
    return f"{prefix}:{value}"


def is_play_keyword(slug: str, essence: frozenset[str] = frozenset()) -> bool:
    """Return whether a keyword slug is something the card does when played.

    Not play keywords, so they give no ``kw:`` tag (owner decision: drop all):

    * ``<Hero> Specialization`` entries (``...-specialization``): they restrict
      who may play the card. ``formats.validate.specializations(card)`` reads
      them, not ``Card.named_heroes``, so Specialization cards get no
      ``type:<moniker>`` tag (only hero-naming type lines do).
    * ``Essence of ...`` entries and the leftovers of their split list
      (``Bravo, Star of the Show``: ``"Ice"``, ``"and Lightning"``), which are
      just supertype words and ``and``. ``Card.essence`` holds what they grant.
    * ``Legendary``: a deck-building property (``Card.legendary``).
    * Card-type words that appear among the keywords (``_CARD_TYPE_KEYWORDS``).

    A fragment is dropped only on a card whose ``essence`` (``Card.essence``)
    covers its supertype words, so a keyword that merely looks like a supertype
    on another card stays. Real keywords that contain a supertype word
    (``Channel Ice``, ``Ice Bond``, ``Earth Fusion``) are never fragments.
    """
    if slug.endswith(_SPECIALIZATION_SUFFIX) or slug.startswith(_ESSENCE_PREFIX):
        return False
    if slug == "legendary" or slug in _CARD_TYPE_KEYWORDS:
        return False
    words = slug.split("-")
    fragment = {word for word in words if word not in _SUPERTYPE_FRAGMENT_WORDS}
    return not (essence and fragment <= essence)


def _keyword_forms(slug: str) -> tuple[str, ...]:
    """Return ``(slug,)``, or the bare name too for a numbered keyword.

    A keyword is numbered when its last slug segment is a number or ``x``:
    ``arcane-barrier-1`` gives ``arcane-barrier`` and ``arcane-barrier-1``.
    """
    name, _, last = slug.rpartition("-")
    if name and (last == "x" or (last.isascii() and last.isdigit())):
        return (name, slug)
    return (slug,)


def inferred_tags(card: Card) -> frozenset[str]:
    """Return the tags inferred from the card data.

    * ``pitch:N``: ``pitch:0`` for pitchless (white) cards, up to ``pitch:4``.
    * ``cost:N`` and ``power:N``: only when the card has a number.
    * ``defense:N``, or ``defense:none`` for no, zero or variable defense.
    * ``type:<slug>`` for the words in ``TYPE_TAG_WORDS``, unreviewed words
      (``unreviewed_type_words``) and for hero monikers
      the type line names; ``class:<slug>`` and ``talent:<slug>`` from the
      card's classes and talents (both sides of a hybrid; none for generic).
    * ``kw:<slug>`` for play keywords (``is_play_keyword``) the card has or
      gives, not those it only mentions (``Card.reference_keywords``); a
      numbered keyword gives both ``kw:ward`` and ``kw:ward-x`` forms.
    * ``kw-unconditional:<slug>`` and ``kw-conditional:<slug>`` for how it has
      them (``Card.unconditional_keywords``, ``conditional_keywords``), in the
      bare form only (``kw-conditional:ward``, never ``...:ward-1``).
    * ``token-makes:<slug>`` and ``token-uses:<slug>`` for the tokens the text
      makes and those it otherwise mentions (``Card.tokens_made``,
      ``tokens_used``), plus ``token-uses:fealty`` for a card that wants to be
      Draconic (``domain.draconic``).
    * ``card-role:<slug>`` for what the card is good for
      (``domain.card_roles``), read from the tags above and the card's text.
    """
    tags: set[str] = {tag(PITCH, card.key.pitch.value)}
    if card.cost is not None:
        tags.add(tag(COST, card.cost))
    if card.power is not None:
        tags.add(tag(POWER, card.power))
    if card.defense is None or card.defense == 0:
        tags.add(tag(DEFENSE, NO_DEFENSE))
    else:
        tags.add(tag(DEFENSE, card.defense))
    tags.update(
        tag(TYPE, slug)
        for slug in (card.types & TYPE_TAG_WORDS) | unreviewed_type_words(card)
    )
    tags.update(tag(TYPE, slug) for slug in card.named_heroes)
    tags.update(tag(CLASS, slug) for slug in card.classes)
    tags.update(tag(TALENT, slug) for slug in card.talents)
    for keyword in card.keywords - card.reference_keywords:
        if is_play_keyword(keyword, card.essence):
            tags.update(tag(KEYWORD, form) for form in _keyword_forms(keyword))
    for prefix, keywords in (
        (KEYWORD_UNCONDITIONAL, card.unconditional_keywords),
        (KEYWORD_CONDITIONAL, card.conditional_keywords),
    ):
        tags.update(
            tag(prefix, _keyword_forms(keyword)[0])
            for keyword in keywords
            if is_play_keyword(keyword, card.essence)
        )
    tags.update(tag(MAKES, slug) for slug in card.tokens_made)
    tags.update(tag(USES, slug) for slug in card.tokens_used)
    if wants_draconic(card):
        tags.add(tag(USES, FEALTY))
    tags.update(tag(CARD_ROLE, slug) for slug in card_roles(card, tags))
    return frozenset(tags)
