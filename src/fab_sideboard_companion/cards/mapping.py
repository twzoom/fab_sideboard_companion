"""Map raw ``card.json`` entries (``cards.schema``) to domain ``Card`` objects.

One raw entry is one name + pitch, so one ``CardKey``; printings are folded
into that one card. Double-faced cards are linked through the front
printing's ``double_sided_card_info`` (see ``docs/card_data.md``): the front
gets the back face's types in ``back_face_types``, and a card whose printings
are all back faces is marked ``is_back_face``. Mutual-front pairs, where each face
points at the other as a front, are resolved by ``MUTUAL_FRONT_BACKS``.

Legality and bans come from the official card vault snapshot
(``cards/legality.py``) when one is given; cards it lacks, or every card when no
snapshot is given, use the community flags (``Card.legality_source`` says which).
"""

from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.cards import Card, CardKey, to_slug
from fab_sideboard_companion.domain.enums import (
    EquipZone,
    Format,
    HandUse,
    LegalitySource,
    Pitch,
)

if TYPE_CHECKING:
    from collections.abc import Iterable

    from fab_sideboard_companion.cards.legality import LegalityIndex, VaultCard
    from fab_sideboard_companion.cards.schema import RawCard, RawPrinting

CLASSES = frozenset(
    {
        "adjudicator",
        "assassin",
        "bard",
        "brute",
        "guardian",
        "illusionist",
        "mechanologist",
        "merchant",
        "necromancer",
        "ninja",
        "pirate",
        "ranger",
        "runeblade",
        "shapeshifter",
        "thief",
        "warrior",
        "wizard",
    }
)
"""Every FaB class, as type slugs (taken from the type words of card.json v8.2.0).

``generic`` is not a class: generic cards have no class. Hero subtypes such as
``pit-fighter`` and ally subtypes such as ``mercenary`` are not classes either.
Extend this list when a card-data update brings a new class.
"""

TALENTS = frozenset(
    {
        "chaos",
        "draconic",
        "earth",
        "elemental",
        "ice",
        "light",
        "lightning",
        "mystic",
        "revered",
        "reviled",
        "royal",
        "shadow",
    }
)
"""Every FaB talent, as type slugs (taken from the type words of card.json v8.2.0).

Extend this list when a card-data update brings a new talent.
"""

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


MUTUAL_FRONT_BACKS = {"Levia, Redeemed": "Blasmophet, Levia Consumed"}
"""Front name -> back name for double-faced cards that card.json marks as mutual.

In card.json each face of ``Levia, Redeemed`` / ``Blasmophet, Levia Consumed``
points at the other as a front, so the printings alone cannot tell the faces
apart. Owner decision: Levia is the front face and Blasmophet the back face.
Both are pitchless. ``map_cards`` applies this when either name is in the card
set and raises ``ValueError`` if only one of them is (a data change). Pinned
v8.2.0 has no other mutual-front pair; check again on card-data updates.
"""


def map_pitch(raw_pitch: str) -> Pitch:
    """Map a raw pitch (``""``, ``"1"`` to ``"4"``); blank is ``Pitch.WHITE``."""
    return Pitch(int(raw_pitch)) if raw_pitch else Pitch.WHITE


def map_stat(raw_value: str) -> int | None:
    """Map a raw cost, power or defense; blank or variable (``X``, ``*``) is None."""
    if raw_value.isascii() and raw_value.isdigit():
        return int(raw_value)
    return None


def card_key(raw: RawCard) -> CardKey:
    """Return the ``CardKey`` (name + pitch) of a raw card."""
    return CardKey(raw.name, map_pitch(raw.pitch))


def _slugs(values: Iterable[str]) -> frozenset[str]:
    return frozenset(to_slug(value) for value in values)


def _single[T](name: str, found: list[T], what: str) -> T | None:
    if len(found) > 1:
        msg = f"{name}: more than one {what}: {found}"
        raise ValueError(msg)
    return found[0] if found else None


def _community_legality(raw: RawCard) -> tuple[dict[Format, bool], dict[Format, bool]]:
    # Living Legend and suspended cards keep cc_legal, so they are excluded
    # here; bans are kept apart. SAGE has no Living Legend or suspension;
    # season sit-outs appear as SAGE bans.
    legality = {
        Format.CC: raw.cc_legal and not raw.cc_living_legend and not raw.cc_suspended,
        Format.SAGE: raw.silver_age_legal,
    }
    banned = {Format.CC: raw.cc_banned, Format.SAGE: raw.silver_age_banned}
    return legality, banned


def _vault_legality(
    vault: VaultCard, *, living_legend: bool
) -> tuple[dict[Format, bool], dict[Format, bool]]:
    # "banned" keeps legality (as the community bans do); "restricted" counts
    # as legal. The vault shows a Living Legend as banned or not legal in CC;
    # it stays "not legal (Living Legend)" here, as before.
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


SUPERTYPES = CLASSES | TALENTS
"""Every supertype (CR 2.11.6: a supertype is either a class or a talent)."""


def _supertype_words(text: str) -> list[str]:
    return [to_slug(word) for word in text.split()]


def map_hybrid(raw: RawCard) -> tuple[frozenset[str], ...]:
    """Return the two supertype sets of a hybrid card, or ``()`` if not hybrid.

    A hybrid card prints ``[SUPERTYPES-1] / [SUPERTYPES-2]`` in its type line
    (CR 2.14.1b), e.g. ``"Guardian / Warrior Action"``; ``types`` holds both
    sides without the slash, so the sides come from ``type_text``. Split cards
    (``" // "``, e.g. ``Comet Storm // Shock``) are not hybrid: they have the
    supertypes of both halves.

    Raises:
        ValueError: if the type line does not split into two supertype sets
            that together are the card's classes and talents.

    """
    text = raw.type_text
    if " / " not in text:
        return ()
    left, right = text.split(" / ", 1)
    first = _supertype_words(left)
    second: list[str] = []
    for word in _supertype_words(right):
        if word not in SUPERTYPES:
            break
        second.append(word)
    supertypes = _slugs(raw.types) & SUPERTYPES
    sides = (frozenset(first), frozenset(second))
    if (
        " // " in text
        or not set(first) <= SUPERTYPES
        or not all(sides)
        or sides[0] | sides[1] != supertypes
    ):
        msg = f"{raw.name}: cannot read the hybrid type line {text!r}"
        raise ValueError(msg)
    return sides


def map_essence(raw: RawCard) -> frozenset[str]:
    """Return the supertypes a hero's Essence keyword grants (CR 8.3.16).

    ``"Essence of Earth and Lightning"`` grants earth and lightning. card.json
    splits a three-part list at its commas (``Bravo, Star of the Show``:
    ``"Essence of Earth", "Ice", "and Lightning"``), so the keywords right
    after an Essence keyword that are only supertypes (and ``and``) belong to it.
    """
    granted: set[str] = set()
    in_essence = False
    for keyword in raw.card_keywords:
        words = _supertype_words(keyword)
        if words[:2] == ["essence", "of"]:
            in_essence = True
            words = words[2:]
        elif not in_essence:
            continue
        words = [word for word in words if word != "and"]
        if not words or not set(words) <= SUPERTYPES:
            in_essence = False
            continue
        granted.update(words)
    return frozenset(granted)


def hero_monikers(raw_cards: Iterable[RawCard]) -> frozenset[str]:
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
    for raw in raw_cards:
        if "hero" in _slugs(raw.types):
            monikers.add(to_slug(raw.name.split(",", 1)[0]))
        for keyword in _slugs(raw.card_keywords):
            if keyword.endswith(_SPECIALIZATION_SUFFIX):
                named = keyword.removesuffix(_SPECIALIZATION_SUFFIX)
                monikers.update(named.split("-or-"))
    return frozenset(monikers)


_SPECIALIZATION_SUFFIX = "-specialization"


_TYPE_LINE_SEPARATORS = frozenset({"-", "/", "//"})


def map_named_heroes(raw: RawCard, monikers: frozenset[str]) -> frozenset[str]:
    """Return the hero monikers that the card's type line names, as slugs.

    ``Sticky Fingers`` (``"Scurv Companion - Off-Hand Ally"``) names ``scurv``,
    ``The Hand that Pulls the Strings`` (``"Arakni Mentor"``) names ``arakni``.
    Every run of whole type words (not crossing a ``-``, ``/`` or ``//``) is
    compared with ``monikers`` (``hero_monikers``), so multi-word monikers
    match too. Heroes themselves name no hero.
    """
    if "hero" in _slugs(raw.types):
        return frozenset()
    segments: list[list[str]] = [[]]
    for word in raw.type_text.split():
        if word in _TYPE_LINE_SEPARATORS:
            segments.append([])
        else:
            segments[-1].append(word)
    return frozenset(
        run
        for words in segments
        for start in range(len(words))
        for end in range(start + 1, len(words) + 1)
        if (run := to_slug(" ".join(words[start:end]))) in monikers
    )


def map_card(
    raw: RawCard,
    *,
    back_face_types: frozenset[str] = frozenset(),
    is_back_face: bool = False,
    monikers: frozenset[str] = frozenset(),
    vault: VaultCard | None = None,
) -> Card:
    """Map one raw card to a ``Card``.

    The double-faced card fields and the hero ``monikers`` (for
    ``Card.named_heroes``) need the whole card set, so they are passed in
    (``map_cards`` works them out). ``vault`` is the card's entry in the
    legality snapshot; without one, legality and bans come from the community
    flags. A card is a Living Legend when the community data or the vault
    (``VaultCard.living_legend``) says so and it is not legal in CC;
    ``Card.living_legend`` is set for heroes only.

    Raises:
        ValueError: if the card names more than one equipment zone or hand use.

    """
    types = _slugs(raw.types)
    keywords = _slugs(raw.card_keywords)
    if vault is None:
        legality, banned = _community_legality(raw)
        source = LegalitySource.COMMUNITY
    else:
        legality, banned = _vault_legality(
            vault, living_legend=raw.cc_living_legend or vault.living_legend
        )
        source = LegalitySource.VAULT
    zones = [zone for slug, zone in _EQUIP_ZONES.items() if slug in types]
    hands = [hand for slug, hand in _HAND_USES.items() if slug in types]
    return Card(
        key=card_key(raw),
        cost=map_stat(raw.cost),
        power=map_stat(raw.power),
        defense=map_stat(raw.defense),
        types=types,
        keywords=keywords,
        classes=types & CLASSES,
        talents=types & TALENTS,
        hybrid_supertypes=map_hybrid(raw),
        essence=map_essence(raw),
        named_heroes=map_named_heroes(raw, monikers),
        legendary="legendary" in keywords,
        equip_zone=_single(raw.name, zones, "equipment zone"),
        hand_use=_single(raw.name, hands, "hand use"),
        back_face_types=back_face_types,
        is_back_face=is_back_face,
        living_legend=(
            raw.cc_living_legend or (vault is not None and vault.living_legend)
        )
        and "hero" in types
        and not legality[Format.CC],
        legality=legality,
        banned=banned,
        legality_source=source,
    )


class _FaceLinks:
    """Double-faced card links worked out over the whole card set."""

    def __init__(self, raws: list[RawCard]) -> None:
        owner: dict[str, CardKey] = {}
        for raw in raws:
            for printing in raw.printings:
                owner[printing.unique_id] = card_key(raw)
        self.back_printings: set[str] = set()
        self.back_of: dict[CardKey, CardKey] = {}
        self.forced_back_faces: set[CardKey] = set()
        for raw in raws:
            for printing in raw.printings:
                self._add_printing(card_key(raw), printing, owner)
        self.printings_by_key: dict[CardKey, set[str]] = {}
        for printing_id, key in owner.items():
            self.printings_by_key.setdefault(key, set()).add(printing_id)

    def _add_printing(
        self, key: CardKey, printing: RawPrinting, owner: dict[str, CardKey]
    ) -> None:
        for info in printing.double_sided_card_info:
            if not info.is_dfc:
                continue
            if not info.is_front:
                self.back_printings.add(printing.unique_id)
                continue
            back_key = owner.get(info.other_face_unique_id)
            if back_key is None or back_key == key:
                continue
            if self.back_of.setdefault(key, back_key) != back_key:
                msg = (
                    f"{key}: more than one back face ({self.back_of[key]}, {back_key})"
                )
                raise ValueError(msg)
            self.back_printings.add(info.other_face_unique_id)

    def apply_mutual_fronts(self, present: set[CardKey]) -> None:
        """Apply ``MUTUAL_FRONT_BACKS`` for the pairs present in the card set."""
        for front_name, back_name in MUTUAL_FRONT_BACKS.items():
            front, back = CardKey(front_name), CardKey(back_name)
            if (front in present) != (back in present):
                msg = (
                    f"mutual-front pair {front_name!r} / {back_name!r}: "
                    "only one of the two is in the card data"
                )
                raise ValueError(msg)
            if front in present:
                self.back_of[front] = back
                self.back_of.pop(back, None)
                self.forced_back_faces.add(back)

    def is_back_face(self, key: CardKey) -> bool:
        if key in self.forced_back_faces:
            return True
        printings = self.printings_by_key.get(key, set())
        return bool(printings) and printings <= self.back_printings


def map_cards(
    raw_cards: Iterable[RawCard], legality: LegalityIndex | None = None
) -> dict[CardKey, Card]:
    """Map raw cards to ``Card``s keyed (and deduplicated) by ``CardKey``.

    Double-faced cards: a front printing's ``is_DFC`` pointer links the front
    to its back face (a back printing may point at itself, so only the front's
    pointer is used to find the pair; ``is_front: false`` on a printing still
    marks it a back printing). The front gets the back's types as
    ``back_face_types``. A card is a back face when every printing of it is a
    back printing; cards also printed on their own (e.g. ``Fyendal's Spring
    Tunic``, ``Inner Chi``) are not. Pointers to printings that are not in the
    data are ignored. ``MUTUAL_FRONT_BACKS`` settles pairs that point at each
    other as fronts.

    ``legality`` is the vault snapshot index; each card found in it (by
    normalized name + pitch) takes its legality from there, the others from
    the community flags.

    Raises:
        ValueError: if two entries share a key but map to different cards, or a
            card has more than one back face, or only one card of a
            ``MUTUAL_FRONT_BACKS`` pair is in the data.

    """
    raws = list(raw_cards)
    raw_by_key: dict[CardKey, RawCard] = {}
    for raw in raws:
        raw_by_key.setdefault(card_key(raw), raw)
    links = _FaceLinks(raws)
    links.apply_mutual_fronts(set(raw_by_key))
    monikers = hero_monikers(raws)
    cards: dict[CardKey, Card] = {}
    for raw in raws:
        key = card_key(raw)
        back_key = links.back_of.get(key)
        back_types = (
            frozenset() if back_key is None else _slugs(raw_by_key[back_key].types)
        )
        card = map_card(
            raw,
            back_face_types=back_types,
            is_back_face=links.is_back_face(key),
            monikers=monikers,
            vault=None if legality is None else legality.get(key),
        )
        if cards.setdefault(key, card) != card:
            msg = f"{key}: conflicting entries in the card data"
            raise ValueError(msg)
    return cards
