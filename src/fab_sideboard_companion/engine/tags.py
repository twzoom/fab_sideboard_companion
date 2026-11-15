"""Inferred tags: the tags a card gets from its card data alone.

Every tag is lowercase ``prefix:slug`` (``pitch:1``, ``cost:0``, ``type:attack``,
``kw:go-again``). The prefixes are module constants so rankings, rules and the
UI can build and match tags without repeating the strings. The function is pure:
it reads one ``Card`` and knows nothing about decks, so callers decide which
cards matter (heroes, tokens and equipment are tagged like any other card).
"""

from typing import TYPE_CHECKING

from fab_sideboard_companion.cards.mapping import SUPERTYPES

if TYPE_CHECKING:
    from fab_sideboard_companion.domain.cards import Card

PITCH = "pitch"
COST = "cost"
POWER = "power"
DEFENSE = "defense"
TYPE = "type"
CLASS = "class"
TALENT = "talent"
KEYWORD = "kw"

PREFIXES = (PITCH, COST, POWER, DEFENSE, TYPE, CLASS, TALENT, KEYWORD)
"""Every inferred-tag prefix."""

NO_DEFENSE = "none"
"""Value of the defense tag for a card without a block value.

A card with no printed defense, a defense of 0 and a variable (``X``) defense
all get ``defense:none``: the card model keeps all three as no usable value
(``None``, or 0) and cannot tell them apart. They never also get ``defense:0``.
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
"""Card-type words that card.json also lists among a card's keywords.

Pinned v8.2.0 has ``Attack``, ``Attack Reaction`` and ``Instant`` there. The
type already gives ``type:...`` tags, so they are not keywords.
"""

_SUPERTYPE_FRAGMENT_WORDS = frozenset({"and", "or", "and/or"})


def tag(prefix: str, value: str | int) -> str:
    """Return the tag ``prefix:value`` (``tag("pitch", 1)`` is ``"pitch:1"``)."""
    return f"{prefix}:{value}"


def is_play_keyword(slug: str) -> bool:
    """Return whether a keyword slug is something the card does when played.

    Not play keywords, so they give no ``kw:`` tag (owner decision: drop all):

    * ``<Hero> Specialization`` entries (``...-specialization``): they restrict
      who may play the card; the card data already has them as ``named_heroes``.
    * ``Essence of ...`` entries and the leftovers of their split list
      (``Bravo, Star of the Show``: ``"Ice"``, ``"and Lightning"``), which are
      just supertype words and ``and``. ``Card.essence`` holds what they grant.
    * ``Legendary``: a deck-building property (``Card.legendary``).
    * Card-type words that appear among the keywords (``_CARD_TYPE_KEYWORDS``).

    Real keywords that contain a supertype word (``Channel Ice``, ``Ice Bond``,
    ``Earth Fusion``) stay: only a keyword made *entirely* of supertype words
    and ``and`` is a fragment.
    """
    if slug.endswith(_SPECIALIZATION_SUFFIX) or slug.startswith(_ESSENCE_PREFIX):
        return False
    if slug == "legendary" or slug in _CARD_TYPE_KEYWORDS:
        return False
    words = slug.split("-")
    return not all(
        word in _SUPERTYPE_FRAGMENT_WORDS or word in SUPERTYPES for word in words
    )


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
    * ``type:<slug>`` for every type word that is not a class or talent;
      ``class:<slug>`` and ``talent:<slug>`` for those (both sides of a hybrid;
      none for a generic card, though it has ``type:generic``).
    * ``kw:<slug>`` for play keywords (``is_play_keyword``); a numbered keyword
      gives both ``kw:ward`` and ``kw:ward-x`` forms.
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
    supertypes = card.classes | card.talents
    tags.update(tag(TYPE, slug) for slug in card.types - supertypes)
    tags.update(tag(CLASS, slug) for slug in card.classes)
    tags.update(tag(TALENT, slug) for slug in card.talents)
    for keyword in card.keywords:
        if is_play_keyword(keyword):
            tags.update(tag(KEYWORD, form) for form in _keyword_forms(keyword))
    return frozenset(tags)
