"""Map raw vault cards (``cards.schema``) to domain ``Card`` objects.

One vault card (``card_id``) is one name + pitch, so one ``CardKey``; its
printings are folded into that card. Split cards (``Comet Storm||Shock``) are
named ``Comet Storm // Shock``. A double-faced card (a ``--`` card id with a
second face) gives the front ``Card``, with the back face's types in
``back_face_types``, and a back-face ``Card`` (``is_back_face``), one per
distinct back face (``Inner Chi`` backs 12 cards). A back face that is also a
card of its own (``Fyendal's Spring Tunic``) is that card, not a back face.

Types are the words of the printed type line (``typebox``); keywords are the
known keywords among the bold terms of the text (``cards/keywords.py``).
Legality and bans come from the official card vault snapshot
(``cards/legality.py``), joined by ``card_id``; a back face takes its fronts'
status. See ``docs/card_data.md``.
"""

import re
from typing import TYPE_CHECKING

from fab_sideboard_companion.cards.keywords import (
    essence_supertypes,
    is_specialization,
    parse_keywords,
)
from fab_sideboard_companion.cards.legality import LegalityError, VaultCard
from fab_sideboard_companion.cards.schema import CardDataError
from fab_sideboard_companion.domain.cards import (
    CLASSES,
    SUPERTYPES,
    TALENTS,
    Card,
    CardKey,
    to_slug,
)
from fab_sideboard_companion.domain.enums import (
    EquipZone,
    Format,
    HandUse,
    LegalitySource,
    Pitch,
)

if TYPE_CHECKING:
    from collections.abc import Iterable

    from fab_sideboard_companion.cards.legality import LegalityIndex, VaultStatus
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

SPLIT_MARK = "||"
"""How the vault joins the halves of a split card's name, type line and text."""

SPLIT_NAME_SEPARATOR = " // "
"""How card names write a split card (``Comet Storm // Shock``)."""

MULTI_WORD_TYPES = (
    ("attack", "reaction"),
    ("defense", "reaction"),
    ("omens", "of", "the", "third", "age"),
    ("high", "seas"),
)
"""Type-line phrases that are one type word (``attack-reaction``).

A new phrase shows up as unknown single type words in the slow type-word test
(``tests/engine/test_inferred_tags.py``).
"""

PLACEHOLDER_PREFIX = "Placeholder "
"""Name prefix of the vault's placeholder entries (``Placeholder Weapon``)."""

PLACEHOLDER_TYPE = "placeholder-card"
"""Type word given to placeholder entries: a non-deck type (``Card.is_non_deck``).

The vault prints them with a real type line (``Guardian Weapon - Hammer (1H)``),
so the name marks them (owner decision 2026-11-15: never counted, never offered,
not loadout equipment).
"""

_TYPE_LINE_SEPARATORS = frozenset({"-", "\N{EN DASH}", "/", "//"})
"""Separators in a type line; the vault has an en dash on a few tokens."""

_SPLIT_RE = re.compile(r"\s*\|\|\s*")

_SHOWN_MISSING = 10
"""How many missing card ids an error names."""

_STATUS_RANK: dict[VaultStatus, int] = {
    "legal": 3,
    "restricted": 2,
    "banned": 1,
    "not legal": 0,
}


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


def _vault_legality(
    vault: VaultCard, *, living_legend: bool
) -> tuple[dict[Format, bool], dict[Format, bool]]:
    # "banned" keeps legality (bans are flagged, not hidden); "restricted"
    # counts as legal. The vault shows a Living Legend as banned or not legal
    # in CC; it stays "not legal (Living Legend)" here.
    legality: dict[Format, bool] = {}
    banned: dict[Format, bool] = {}
    for fmt in Format:
        status = vault.status(fmt)
        retired = fmt is Format.CC and living_legend
        legality[fmt] = status in {"legal", "restricted"} or (
            status == "banned" and not retired
        )
        banned[fmt] = status == "banned" and not retired
    return legality, banned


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
    vault: VaultCard,
    back_face_types: frozenset[str] = frozenset(),
    is_back_face: bool = False,
    monikers: frozenset[str] = frozenset(),
) -> Card:
    """Map one raw face to a ``Card``.

    ``vault`` is the card's entry in the legality snapshot (a back face: its
    fronts' combined entry). The double-faced card fields and the hero
    ``monikers`` (for ``Card.named_heroes``) need the whole card set, so they
    are passed in (``map_cards`` works them out). ``Card.living_legend`` is
    set for heroes the vault marks as Living Legends that are not legal in CC.

    Raises:
        CardDataError: if the card names more than one equipment zone or hand
            use, or has an unreadable hybrid type line.

    """
    key = face_key(face)
    types = type_words(face.typebox)
    if key.name.startswith(PLACEHOLDER_PREFIX):
        types |= {PLACEHOLDER_TYPE}
    keywords = parse_keywords(face.textbox)
    living_legend = vault.living_legend and "hero" in types
    legality, banned = _vault_legality(vault, living_legend=living_legend)
    zones = [zone for slug, zone in _EQUIP_ZONES.items() if slug in types]
    hands = [hand for slug, hand in _HAND_USES.items() if slug in types]
    return Card(
        key=key,
        cost=map_stat(face.cost),
        power=map_stat(face.power),
        defense=map_stat(face.defense),
        types=types,
        keywords=keywords,
        classes=types & CLASSES,
        talents=types & TALENTS,
        hybrid_supertypes=map_hybrid(key.name, face.typebox),
        essence=map_essence(keywords),
        named_heroes=map_named_heroes(face, monikers),
        legendary="legendary" in keywords,
        equip_zone=_single(key.name, zones, "equipment zone"),
        hand_use=_single(key.name, hands, "hand use"),
        back_face_types=back_face_types,
        is_back_face=is_back_face,
        living_legend=living_legend and not legality[Format.CC],
        legality=legality,
        banned=banned,
        legality_source=LegalitySource.VAULT,
    )


def combined_vault(fronts: list[VaultCard]) -> VaultCard:
    """Return the legality entry of a back face shared by several fronts.

    Per format the most permissive status of its fronts (legal, restricted,
    banned, not legal, in that order); a Living Legend only when every front
    is one. Back faces never count or get sideboarded, so this only keeps
    their shown status sensible (``Viserai, Usurper`` backs an adult and a
    young hero).
    """
    first = fronts[0]
    if len(fronts) == 1:
        return first
    return first.model_copy(
        update={
            "cc": max((front.cc for front in fronts), key=_STATUS_RANK.__getitem__),
            "sage": max((front.sage for front in fronts), key=_STATUS_RANK.__getitem__),
            "living_legend": all(front.living_legend for front in fronts),
        }
    )


def _vault_entries(
    raws: list[RawCard], legality: LegalityIndex
) -> dict[str, VaultCard]:
    entries: dict[str, VaultCard] = {}
    missing: list[str] = []
    for raw in raws:
        entry = legality.get(raw.card_id)
        if entry is None:
            missing.append(raw.card_id)
        else:
            entries[raw.card_id] = entry
    if missing:
        shown = ", ".join(missing[:_SHOWN_MISSING])
        if len(missing) > _SHOWN_MISSING:
            shown += ", ..."
        msg = (
            f"{len(missing)} cards are not in the legality snapshot: {shown}; "
            "the snapshot is older than the card data"
        )
        raise LegalityError(msg)
    return entries


def _put(cards: dict[CardKey, Card], card: Card, what: str) -> None:
    if cards.setdefault(card.key, card) != card:
        msg = f"{card.key}: conflicting {what} in the card data"
        raise CardDataError(msg)


def map_cards(
    raw_cards: Iterable[RawCard], legality: LegalityIndex
) -> dict[CardKey, Card]:
    """Map raw vault cards to ``Card``s keyed (and deduplicated) by ``CardKey``.

    Two card ids with the same name + pitch (the vault lists ``Olé`` blue
    twice) merge when they map to the same card. Back faces: see the module
    docstring; the back faces with one key must be the same face.

    Raises:
        LegalityError: if a card is not in the legality snapshot.
        CardDataError: if two entries share a key but map to different cards,
            or a card is malformed (see ``map_face``).

    """
    raws = list(raw_cards)
    vault = _vault_entries(raws, legality)
    backs: dict[CardKey, list[RawCard]] = {}
    for raw in raws:
        if raw.back is not None:
            backs.setdefault(face_key(raw.back), []).append(raw)
    faces = [raw.front for raw in raws] + [raw.back for raw in raws if raw.back]
    monikers = hero_monikers(faces)
    cards: dict[CardKey, Card] = {}
    for raw in raws:
        back_types = frozenset() if raw.back is None else type_words(raw.back.typebox)
        card = map_face(
            raw.front,
            vault=vault[raw.card_id],
            back_face_types=back_types,
            monikers=monikers,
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
            vault=combined_vault([vault[front.card_id] for front in fronts]),
            is_back_face=True,
            monikers=monikers,
        )
        _put(cards, card, "back faces")
    return cards
