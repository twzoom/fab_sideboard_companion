"""Card roles: what a card is good for, from a reviewed table.

A role gives the inferred tag ``card-role:<slug>`` (``engine/tags.py``). Roles
are computed from the card data, never stored and never the role tags a player
types. ``ROLES`` is the final word (the names are owner decisions): the names end
up in stored rules, so renaming one breaks them; what a role covers may change.

A card has a role when one of these holds:

* a ``TagRule`` fits its other inferred tags;
* one of ``phrases`` is in its text (``Card.text``), in a paragraph without an
  ``unless`` phrase. Phrases match whole words in any letter case; ``...``
  stands for anything within the sentence;
* its key is in ``cards``, for a card neither of these can tell.

A ``never`` phrase anywhere in its text keeps a rule or phrase from giving the
role: a card that takes a keyword away has the keyword's tag too.

Prefer rules, then phrases, then keys. The slow tests of ``tests/domain/test_card_roles.py``
check every entry against the downloaded card data, so new wording there fails
them until the table is reviewed.
"""

import re
from dataclasses import dataclass
from functools import cache
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Pitch

if TYPE_CHECKING:
    from collections.abc import Set as AbstractSet

    from fab_sideboard_companion.domain.cards import Card

_HIGHEST = 20
"""The highest defense a rule asks for; no card has more."""


@dataclass(frozen=True, slots=True)
class TagRule:
    """Fits a card with every tag of ``having``, one of ``one_of``, none of ``without``.

    An empty ``one_of`` asks for nothing.
    """

    having: frozenset[str] = frozenset()
    one_of: frozenset[str] = frozenset()
    without: frozenset[str] = frozenset()

    def fits(self, tags: AbstractSet[str]) -> bool:
        """Return whether a card with the inferred ``tags`` fits."""
        return (
            self.having <= tags
            and (not self.one_of or not self.one_of.isdisjoint(tags))
            and self.without.isdisjoint(tags)
        )


@dataclass(frozen=True, slots=True)
class CardRole:
    """One role and what gives it (see the module docstring)."""

    slug: str
    rules: tuple[TagRule, ...] = ()
    phrases: tuple[str, ...] = ()
    unless: tuple[str, ...] = ()
    never: tuple[str, ...] = ()
    cards: frozenset[CardKey] = frozenset()


def _defense(least: int) -> frozenset[str]:
    return frozenset(f"defense:{value}" for value in range(least, _HIGHEST + 1))


def _any_of(*tags: str) -> tuple[TagRule, ...]:
    return (TagRule(one_of=frozenset(tags)),)


def _pitches(name: str) -> frozenset[CardKey]:
    return frozenset(CardKey(name, p) for p in (Pitch.RED, Pitch.YELLOW, Pitch.BLUE))


_VIOLENT_GUSTO = CardKey("Violent Gusto", Pitch.RED)
_IMPERIAL_WARHORN = CardKey("Imperial Warhorn", Pitch.RED)

ROLES: tuple[CardRole, ...] = (
    # Blocks better than most cards, or prevents damage. More than half of all deck
    # cards block for 3, so that alone says nothing. A block card can do nothing
    # else, so its defense doesn't matter (owner decision).
    CardRole(
        "defensive",
        rules=(
            TagRule(frozenset({"type:defense-reaction"}), one_of=_defense(3)),
            TagRule(frozenset({"type:block"})),
            TagRule(one_of=_defense(4), without=frozenset({"type:equipment"})),
        ),
        phrases=(
            "attacks that target you",
            "damage that would be dealt to you",
            "you would be dealt damage",
            "you would be dealt {p} damage",
            "been attacked 2 or more times",
        ),
        unless=("arcane damage",),
        cards=_pitches("Brush Off") | _pitches("Oasis Respite") | _pitches("Interlude"),
    ),
    # Damage the opponent can't block as they like.
    CardRole(
        "evasive-damage",
        rules=_any_of("kw:dominate", "kw:overpower", "kw:intimidate"),
        phrases=(
            "can't be defended",
            "can only be defended",
            "defense reactions can't be played",
            "defense reaction cards can't be played",
            "can't play defense reaction cards",
            "can't play or activate instants and defense reactions",
            "defending hero can't defend",
            "must defend",
            "it can't defend this turn",
        ),
        never=("can't gain dominate",),
    ),
    CardRole(
        "anti-arcane",
        rules=_any_of(
            "kw:arcane-barrier",
            "kw:spellvoid",
            "kw:arcane-shelter",
            "kw:quell",
            "token-makes:spellbane-aegis",
        ),
        phrases=(
            "you would be dealt arcane damage",
            "arcane damage that would be dealt to you",
            "arcane damage that would be dealt to target hero",
            "arcane damage target source would deal",
        ),
    ),
    # Draws that cost no card; a card swapped for another is no advantage.
    CardRole(
        "card-advantage",
        phrases=("draw a card", "draw 2 cards", "draw 3 cards"),
        unless=(
            "then put",
            "they draw",
            "they put",
            "each hero",
            "other hero",
            "whenever you draw",
            "would draw",
            "discard",
            "a card from your hand",
            "your arsenal on the bottom",
            "from your hand on",
        ),
    ),
    CardRole(
        "disrupt-hand",
        phrases=(
            "they discard",
            "hero discards",
            "they banish ... from their hand",
            "hero banishes a card from their hand",
            "look at their hand and banish",
            "choose a card in their hand",
            "a random card from the defending hero's hand",
            "they put ... from their hand",
            "puts a card from their hand on the bottom",
            "from their hand on top of their deck",
        ),
    ),
    CardRole(
        "disrupt-arsenal",
        phrases=(
            "destroy ... in their arsenal",
            "destroy ... all cards in all arsenals",
            "put all cards in all arsenals",
            "destroy ... defending hero's arsenal",
            "banish ... in their arsenal",
            "banish ... from their arsenal",
            "choose a card in their arsenal",
            "put ... from their arsenal on the bottom",
            "puts ... from their arsenal on the bottom",
            "cards in their arsenal on the bottom",
            "freeze ... in their arsenal",
            "cards in opponents' arsenals are frozen",
        ),
    ),
    CardRole(
        "disrupt-resources",
        rules=_any_of("token-makes:frostbite"),
        phrases=(
            "cost opponents an additional",
            "costs an additional {r} to play or activate",
            "defending hero plays this turn costs an additional",
            "cards cost {r} more",
            "unless they pay",
            "unless the attacking hero pays",
        ),
    ),
    CardRole(
        "disrupt-equipment",
        phrases=(
            "destroy ... equipment they control",
            "destroy ... equipment ... controlled by target hero",
            "destroy target frozen equipment",
            "destroy target defending equipment",
            "each hero destroys an equipment",
            "counter on an equipment the attacking hero controls",
            "counter on target equipment",
            "destroy a 1H weapon they control",
            "equipment they control lose",
        ),
    ),
    CardRole(
        "disrupt-auras",
        phrases=(
            "destroy ... aura they control",
            "destroy ... auras they control",
            "destroy ... aura token they control",
            "destroy ... aura tokens",
            "destroy target aura",
            "destroy target red aura",
            "destroy target frozen aura",
            "destroy an aura permanent",
            "destroys an aura",
            "destroys ... auras they control",
            "destroy X target auras",
            "banish target aura",
            "steal an aura token",
            "gain control of an aura",
            "puts an aura they control",
        ),
        cards=frozenset({_VIOLENT_GUSTO, _IMPERIAL_WARHORN}),
    ),
    CardRole(
        "disrupt-items",
        phrases=(
            "destroy an item they control",
            "destroy target frozen item",
            "steal an item",
            "steal that many items",
            "gain control of an item",
            "gain control of target item",
            "chooses an item",
            "counters from an equipment, item",
            "counters from up to X equipment, items",
        ),
        cards=frozenset({_IMPERIAL_WARHORN}),
    ),
    CardRole(
        "disrupt-allies",
        phrases=(
            "destroy an ally they control",
            "destroy target ally",
            "destroy target frozen ally",
            "destroys an ally",
            "freeze target ally",
        ),
        cards=frozenset({_IMPERIAL_WARHORN}),
    ),
    CardRole(
        "disrupt-go-again",
        phrases=("loses and can't gain go again", "lose and can't gain go again"),
    ),
    CardRole(
        "disrupt-plays",
        phrases=(
            "they can't play",
            "hero can't play",
            "opponents can't play",
            "each hero can't play",
            "named card can't be played",
            "opponents can't attack",
            "negate target non-attack",
            "negate target instant",
        ),
    ),
    # Cards that need the opponent to do something. A role per
    # ``opponent_profiles.Behavior``, named after it, and those of the trap cards.
    CardRole("punishes-draws-two", phrases=("drawn 2 or more cards",)),
    CardRole("punishes-attacks-three", phrases=("been attacked 2 or more times",)),
    CardRole(
        "punishes-go-again",
        phrases=(
            "defends an attack with go again",
            "an attack with go again hits you",
        ),
    ),
    CardRole(
        "punishes-pumped-attacks",
        phrases=(
            "defends an attack with {p} greater than its base",
            "an attack with {p} greater than its base hits you",
            "attacks with {p} greater than their base",
        ),
    ),
    CardRole(
        "punishes-reactions",
        phrases=("the attacking hero has played or activated",),
    ),
)
"""Every role, in the order the spec lists them."""


@cache
def _pattern(phrases: tuple[str, ...]) -> re.Pattern[str]:
    """Return the pattern that finds any of ``phrases``; none finds nothing."""
    if not phrases:
        return re.compile(r"(?!)")
    found = "|".join(
        r"[^.\n]*?".join(re.escape(part) for part in phrase.split("..."))
        for phrase in phrases
    )
    return re.compile(rf"(?<!\w)(?:{found})(?!\w)", re.IGNORECASE)


def has_phrase(
    text: str, phrases: tuple[str, ...], unless: tuple[str, ...] = ()
) -> bool:
    """Return whether a paragraph of ``text`` has a phrase and no ``unless`` phrase."""
    wanted, refused = _pattern(phrases), _pattern(unless)
    return any(
        wanted.search(line) and not refused.search(line) for line in text.splitlines()
    )


@cache
def _text_roles(text: str) -> tuple[frozenset[str], frozenset[str]]:
    """Return the roles the phrases give and those they rule out (``never``).

    Cached: every resolve asks for them.
    """
    given = (r.slug for r in ROLES if has_phrase(text, r.phrases, r.unless))
    refused = (r.slug for r in ROLES if has_phrase(text, r.never))
    return frozenset(given), frozenset(refused)


def card_roles(card: Card, tags: AbstractSet[str]) -> frozenset[str]:
    """Return the slugs of the card's roles.

    ``tags`` are its other inferred tags (``domain`` never imports ``engine``).
    Only sideboardable cards have roles: no hero, token, back face or Demi-Hero.
    """
    if not card.sideboardable:
        return frozenset()
    by_text, refused = _text_roles(card.text)
    by_rule = {r.slug for r in ROLES if any(rule.fits(tags) for rule in r.rules)}
    by_key = {r.slug for r in ROLES if card.key in r.cards}
    return ((by_text | by_rule) - refused) | by_key
