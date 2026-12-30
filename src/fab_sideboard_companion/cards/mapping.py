"""Map raw vault cards (``cards.schema``) to domain ``Card`` objects.

One vault card (``card_id``) is one name + pitch, so one ``CardKey``; its
printings are folded into that card. Split cards (``Comet Storm||Shock``) are
named ``Comet Storm // Shock``. A double-faced card (a ``--`` card id with a
second face) gives the front ``Card`` and a back-face ``Card``
(``is_back_face``), one per distinct back face (``Inner Chi`` backs 12 cards). A back face that is also a
card of its own (``Fyendal's Spring Tunic``) is that card, not a back face.

Types are the words of the printed type line (``typebox``); keywords are the
known keywords among the bold terms of the text (``cards/keywords.py``).
Legality, bans, Living Legend marks and release dates come from the policy
rules (``cards/legality.py``), per ``card_id``; a back face takes its fronts'
(``legality.combine``). The local override file (``cards/overrides.py``) is
applied by ``decide`` when passed in. See ``docs/card_data.md``.
"""

import re
from typing import TYPE_CHECKING

from fab_sideboard_companion.cards.keywords import (
    SPLIT_MARK,
    KeywordWay,
    essence_supertypes,
    is_specialization,
    keyword_ways,
    parse_keywords,
)
from fab_sideboard_companion.cards.legality import CardFacts, combine, decide
from fab_sideboard_companion.cards.schema import CardDataError
from fab_sideboard_companion.cards.text import plain_text
from fab_sideboard_companion.cards.tokens import TokenNames, token_slug, token_ways
from fab_sideboard_companion.domain.cards import (
    CLASSES,
    SUPERTYPES,
    TALENTS,
    Card,
    CardKey,
    to_slug,
)
from fab_sideboard_companion.domain.enums import EquipZone, Format, HandUse, Pitch

if TYPE_CHECKING:
    from collections.abc import Iterable

    from fab_sideboard_companion.cards.legality import CardLegality, LegalityData
    from fab_sideboard_companion.cards.overrides import LegalityOverrides
    from fab_sideboard_companion.cards.schema import RawCard, RawFace

_EQUIP_ZONES = {
    "head": EquipZone.HEAD,
    "chest": EquipZone.CHEST,
    "arms": EquipZone.ARMS,
    "legs": EquipZone.LEGS,
}

_HAND_USES = {
    "1h": HandUse.ONE_HANDED,
    "2h": HandUse.TWO_HANDED,
    "off-hand": HandUse.OFF_HAND,
    "quiver": HandUse.QUIVER,
}

SPLIT_NAME_SEPARATOR = " // "
"""How card names write a split card (``Comet Storm // Shock``)."""

MULTI_WORD_TYPES = (
    ("attack", "reaction"),
    ("defense", "reaction"),
    ("omens", "of", "the", "third", "age"),
    ("high", "seas"),
)
"""Type-line phrases that are one type word (``attack-reaction``).

A new phrase shows up as unreviewed single type words in the fetch report
(``cards/review.py``).
"""

PLACEHOLDER_PREFIX = "Placeholder "
"""Name prefix of the vault's placeholder entries (``Placeholder Weapon``)."""

PLACEHOLDER_TYPE = "placeholder-card"
"""Type word given to placeholder entries: a non-deck type (``Card.is_non_deck``).

The vault prints them with a real type line (``Guardian Weapon - Hammer (1H)``),
so the name marks them (owner decision: never counted, never offered,
not loadout equipment).
"""

_TYPE_LINE_SEPARATORS = frozenset({"-", "\N{EN DASH}", "/", "//"})
"""Separators in a type line; the vault has an en dash on a few tokens."""

_SPLIT_RE = re.compile(r"\s*\|\|\s*")


def map_pitch(raw_pitch: str) -> Pitch:
    """Map a raw pitch (``""``, ``"1"`` to ``"4"``); blank is ``Pitch.WHITE``."""
    return Pitch(int(raw_pitch)) if raw_pitch else Pitch.WHITE


def map_stat(raw_value: str) -> int | None:
    """Map a raw cost, power or defense; blank or variable (``X``, ``*``) is None."""
    if raw_value.isascii() and raw_value.isdigit():
        return int(raw_value)
    return None


def map_name(raw_name: str) -> str:
    """Return the card name: split halves joined by `` // `` instead of ``||``."""
    return _SPLIT_RE.sub(SPLIT_NAME_SEPARATOR, raw_name.strip())


def face_key(face: RawFace) -> CardKey:
    """Return the ``CardKey`` (name + pitch) of a raw face."""
    return CardKey(map_name(face.name), map_pitch(face.pitch))


def _type_line_segments(typebox: str) -> list[list[str]]:
    """Split a type line into runs of words between separators and halves."""
    segments: list[list[str]] = [[]]
    for word in typebox.replace(SPLIT_MARK, " // ").split():
        if word in _TYPE_LINE_SEPARATORS:
            segments.append([])
        else:
            segments[-1].append(word)
    return [segment for segment in segments if segment]


def type_words(typebox: str) -> frozenset[str]:
    """Return the slugs of every word of a type line.

    Hand use loses its parentheses (``(2H)`` is ``2h``) and the phrases in
    ``MULTI_WORD_TYPES`` stay one word (``attack-reaction``).
    """
    words: set[str] = set()
    for segment in _type_line_segments(typebox):
        slugs = [to_slug(word.strip("()")) for word in segment]
        index = 0
        while index < len(slugs):
            for phrase in MULTI_WORD_TYPES:
                if tuple(slugs[index : index + len(phrase)]) == phrase:
                    words.add("-".join(phrase))
                    index += len(phrase)
                    break
            else:
                words.add(slugs[index])
                index += 1
    words.discard("")
    return frozenset(words)


def _single[T](name: str, found: list[T], what: str) -> T | None:
    if len(found) > 1:
        msg = f"{name}: more than one {what}: {found}"
        raise CardDataError(msg)
    return found[0] if found else None


def _supertype_words(text: str) -> list[str]:
    return [to_slug(word) for word in text.split()]


def map_hybrid(name: str, typebox: str) -> tuple[frozenset[str], ...]:
    """Return the two supertype sets of a hybrid card, or ``()`` if not hybrid.

    A hybrid card prints ``[SUPERTYPES-1] / [SUPERTYPES-2]`` in its type line
    (CR 2.14.1b), e.g. ``"Guardian / Warrior Action"``. Split cards
    (``||``) are not hybrid: they have the supertypes of both halves.

    Raises:
        CardDataError: if the type line does not split into two supertype sets
            that together are the card's classes and talents.

    """
    if " / " not in typebox:
        return ()
    left, right = typebox.split(" / ", 1)
    first = _supertype_words(left)
    second: list[str] = []
    for word in _supertype_words(right):
        if word not in SUPERTYPES:
            break
        second.append(word)
    supertypes = type_words(typebox) & SUPERTYPES
    sides = (frozenset(first), frozenset(second))
    if (
        SPLIT_MARK in typebox
        or not set(first) <= SUPERTYPES
        or not all(sides)
        or sides[0] | sides[1] != supertypes
    ):
        msg = f"{name}: cannot read the hybrid type line {typebox!r}"
        raise CardDataError(msg)
    return sides


def _with_way(
    ways: dict[str, frozenset[KeywordWay]], way: KeywordWay
) -> frozenset[str]:
    return frozenset(keyword for keyword, found in ways.items() if way in found)


def map_essence(keywords: Iterable[str]) -> frozenset[str]:
    """Return the supertypes a hero's Essence keyword(s) grant (CR 8.3.16)."""
    granted: set[str] = set()
    for keyword in keywords:
        granted |= essence_supertypes(keyword) or frozenset()
    return frozenset(granted)


_SPECIALIZATION_SUFFIX = "-specialization"


def hero_monikers(faces: Iterable[RawFace]) -> frozenset[str]:
    """Return the hero monikers known from the card data, as slugs.

    Two sources (CR 2.7.3 has no moniker field in the data):

    * each hero's name before the first comma (``Scurv, Stowaway`` has
      ``scurv``, ``Ser Boltyn, Breaker of Dawn`` has ``ser-boltyn``); a name
      without a comma is used whole (``arakni``, ``dorinthea-ironsong``);
    * every moniker a ``"[X] Specialization"`` keyword names (``boltyn``,
      ``victor``, ``data-doll``; ``"Dromai or Fai"`` names two), which covers
      monikers that are only part of a hero's name.

    Demi-Heroes are not heroes.
    """
    monikers: set[str] = set()
    for face in faces:
        if "hero" in type_words(face.typebox):
            monikers.add(to_slug(face.name.split(",", 1)[0]))
        for keyword in parse_keywords(face.textbox):
            if is_specialization(keyword):
                named = keyword.removesuffix(_SPECIALIZATION_SUFFIX)
                monikers.update(named.split("-or-"))
    return frozenset(monikers)


def token_names(faces: Iterable[RawFace]) -> TokenNames:
    """Return the tokens of the card data: every face whose type line has ``Token``.

    A token whose name is one of its own type words (Ash: ``... Token - Ash``)
    also matches in lowercase.
    """
    slugs: dict[str, str] = {}
    lowercase: set[str] = set()
    for face in faces:
        words = type_words(face.typebox)
        if "token" in words:
            slugs[face.name] = token_slug(face.name)
            if to_slug(face.name) in words:
                lowercase.add(face.name)
    return TokenNames(slugs, frozenset(lowercase))


def map_named_heroes(face: RawFace, monikers: frozenset[str]) -> frozenset[str]:
    """Return the hero monikers that the card's type line names, as slugs.

    ``Sticky Fingers`` (``"Scurv Companion - Off-Hand Ally"``) names ``scurv``,
    ``The Hand that Pulls the Strings`` (``"Arakni Mentor"``) names ``arakni``.
    Every run of whole type words (not crossing a ``-``, ``/``, ``//`` or
    ``||``) is compared with ``monikers`` (``hero_monikers``), so multi-word
    monikers match too. Heroes themselves name no hero.
    """
    if "hero" in type_words(face.typebox):
        return frozenset()
    return frozenset(
        run
        for words in _type_line_segments(face.typebox)
        for start in range(len(words))
        for end in range(start + 1, len(words) + 1)
        if (run := to_slug(" ".join(words[start:end]))) in monikers
    )


def map_face(
    face: RawFace,
    *,
    legality: CardLegality,
    is_back_face: bool = False,
    monikers: frozenset[str] = frozenset(),
    tokens: TokenNames | None = None,
) -> Card:
    """Map one raw face to a ``Card``.

    ``legality`` is the card's status (a back face: its fronts' combined
    status). It, the double-faced card fields and the hero ``monikers`` (for
    ``Card.named_heroes``) need the whole card set, so they are passed in
    (``map_cards`` works them out), like the ``tokens`` for
    ``Card.tokens_made`` and ``tokens_used`` (none for token cards). A
    ``banned`` status is legal and banned; ``Card.living_legend`` is set for
    Living Legend heroes only, ``Card.restricted`` for the Living Legend
    format.

    Raises:
        CardDataError: if the card names more than one equipment zone or hand
            use, or has an unreadable hybrid type line.

    """
    key = face_key(face)
    types = type_words(face.typebox)
    if key.name.startswith(PLACEHOLDER_PREFIX):
        types |= {PLACEHOLDER_TYPE}
    keywords = parse_keywords(face.textbox)
    # A bold run across a paragraph break could differ: keep only keywords.
    ways = {k: w for k, w in keyword_ways(face.textbox).items() if k in keywords}
    zones = [zone for slug, zone in _EQUIP_ZONES.items() if slug in types]
    hands = [hand for slug, hand in _HAND_USES.items() if slug in types]
    made, used = frozenset[str](), frozenset[str]()
    if tokens is not None and "token" not in types:
        made, used = token_ways(face.textbox, tokens)
    return Card(
        key=key,
        cost=map_stat(face.cost),
        power=map_stat(face.power),
        defense=map_stat(face.defense),
        types=types,
        keywords=keywords,
        unconditional_keywords=_with_way(ways, KeywordWay.UNCONDITIONAL),
        conditional_keywords=_with_way(ways, KeywordWay.CONDITIONAL),
        reference_keywords=frozenset(
            k for k, found in ways.items() if found == {KeywordWay.REFERENCE}
        ),
        classes=types & CLASSES,
        talents=types & TALENTS,
        hybrid_supertypes=map_hybrid(key.name, face.typebox),
        essence=map_essence(keywords),
        named_heroes=map_named_heroes(face, monikers),
        text=plain_text(face.textbox),
        tokens_made=made,
        tokens_used=used,
        legendary="legendary" in keywords,
        equip_zone=_single(key.name, zones, "equipment zone"),
        hand_use=_single(key.name, hands, "hand use"),
        is_back_face=is_back_face,
        living_legend=legality.living_legend and "hero" in types,
        legality={fmt: legality.status(fmt) != "not legal" for fmt in Format},
        banned={fmt: legality.status(fmt) == "banned" for fmt in Format},
        restricted={Format.LL: legality.ll_restricted},
        release_date=legality.release_date,
    )


def card_facts(raw: RawCard) -> CardFacts:
    """Return what the legality rules need to know about a raw card."""
    words = type_words(raw.front.typebox)
    return CardFacts(
        card_id=raw.card_id,
        key=face_key(raw.front),
        hero="hero" in words,
        young="young" in words,
        rarities=raw.rarities,
        products=raw.product_names,
        back_name=None if raw.back is None else face_key(raw.back).name,
        types=words,
    )


def _put(cards: dict[CardKey, Card], card: Card, what: str) -> None:
    """Add ``card``; an entry with its key must be the same card.

    Entries that differ only in ``text`` keep the first: a wording fixed on one
    of two card ids must not stop the card data from loading.
    """
    kept = cards.setdefault(card.key, card)
    if kept != card and kept != card.model_copy(update={"text": kept.text}):
        msg = f"{card.key}: conflicting {what} in the card data"
        raise CardDataError(msg)


def map_cards(
    raw_cards: Iterable[RawCard],
    legality: LegalityData,
    *,
    overrides: LegalityOverrides | None = None,
) -> dict[CardKey, Card]:
    """Map raw vault cards to ``Card``s keyed (and deduplicated) by ``CardKey``.

    Two card ids with the same name + pitch (the vault lists ``Olé`` blue
    twice) merge when they map to the same card, wording aside. Back faces: see the module
    docstring; the back faces with one key must be the same face.

    Raises:
        LegalityError: if the legality lists don't fit the cards
            (``legality.decide``).
        OverrideError: if ``overrides`` don't fit the cards.
        CardDataError: if two entries share a key but map to different cards,
            or a card is malformed (see ``map_face``).

    """
    raws = list(raw_cards)
    status = decide((card_facts(raw) for raw in raws), legality, overrides)
    backs: dict[CardKey, list[RawCard]] = {}
    for raw in raws:
        if raw.back is not None:
            backs.setdefault(face_key(raw.back), []).append(raw)
    faces = [raw.front for raw in raws] + [raw.back for raw in raws if raw.back]
    monikers = hero_monikers(faces)
    tokens = token_names(faces)
    cards: dict[CardKey, Card] = {}
    for raw in raws:
        card = map_face(
            raw.front,
            legality=status[raw.card_id],
            monikers=monikers,
            tokens=tokens,
        )
        _put(cards, card, "cards")
    for key, fronts in sorted(backs.items()):
        if key in cards:  # also printed as a card of its own
            continue
        back = fronts[0].back
        if back is None or any(front.back != back for front in fronts):
            ids = ", ".join(front.card_id for front in fronts)
            msg = f"{key}: the back faces of {ids} differ"
            raise CardDataError(msg)
        card = map_face(
            back,
            legality=combine([status[front.card_id] for front in fronts]),
            is_back_face=True,
            monikers=monikers,
            tokens=tokens,
        )
        _put(cards, card, "back faces")
    return cards
