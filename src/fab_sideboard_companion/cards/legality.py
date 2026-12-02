"""Per-format legality from LSS's policy pages, rarities and release dates.

``scripts/fetch_cards.py`` writes ``legality.json`` (``LegalityData``) next to
the card data CSV: the lists of the card legality policy pages
(``cards/policy.py``) and every product's release date (``cards/products.py``).
``decide`` applies the policy (page last checked 2026-11-17; owner decisions
2026-11-15) to every card:

* **Classic Constructed:** every card except young heroes, Living Legend heroes
  and their signature weapons (the page's "Living Legend Heroes" table) and
  special use promos. Cards on the CC ban list are legal and banned.
* **Silver Age:** cards with a printing at a ``SAGE_RARITIES`` rarity (common,
  rare, basic, token; Super Rare is its own rarity and does not count);
  heroes only with the Young subtype; except special use promos. Cards on the
  SAGE ban list and the heroes of the "Benched heroes" table (``_benched_ids``)
  are legal and banned.
* **Living Legend:** every card (Living Legend heroes and their signature
  weapons included) except young heroes and special use promos. Cards on the
  Living Legend ban list are legal and banned; cards on its restricted list are
  marked restricted.
* A ban or restricted entry ``Name`` covers every pitch, ``Name (Red)`` one.
* ``release_date``: the earliest release date of the products the card's
  English printings come from, leaving out pre-release products
  (``Pre-release - ...``) unless the card is in nothing else; ``None`` when
  none of its products has a date (unreleased, date unknown; owner decision
  2026-11-17). Unreleased cards are legal by the rules above; deck validation
  warns about them (``formats/validate.py``).
* Never legal (code, #94): heroes with a ``NOT_LEGAL_HERO_TYPES`` type word and
  the ``NOT_LEGAL_CARDS`` are not legal in CC, SAGE and LL, whatever the pages,
  rarities or youth say (a page ban does not make them "banned").
* Last, the entries of the local override file (``cards/overrides.py``), when
  given, replace a card's CC, SAGE or LL status, its LL restricted mark or its
  Living Legend mark; they win over every rule above, field by field, with no cascade to other cards.

Names on the pages match card names exactly, else loosely
(``cards.names.loose_name``) when exactly one card name matches;
``PAGE_NAME_ALIASES`` fixes page typos. A name that matches no card, or a
product of the card data missing from ``LegalityData.release_dates``, raises
``LegalityError``. Page dates (bench From/Until, Living Legend effective
dates) are not read (owner decision 2026-11-17). See ``docs/card_data.md``.
"""

import datetime as dt
from collections import defaultdict
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Literal, Self

from pydantic import BaseModel, ConfigDict, ValidationError, model_validator

from fab_sideboard_companion.cards.names import loose_name
from fab_sideboard_companion.cards.policy import (
    POLICY_PAGE,
    PROMOS_PAGE,
    BanEntry,
    PolicyLists,
)
from fab_sideboard_companion.domain.enums import Format, Pitch

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence
    from pathlib import Path

    from fab_sideboard_companion.cards.overrides import (
        LegalityOverride,
        LegalityOverrides,
    )
    from fab_sideboard_companion.domain.cards import CardKey

LEGALITY_FILE = "legality.json"
"""The legality lists in ``data/cards/<version>/`` (``LegalityData`` as JSON)."""

_LL_FIELDS = frozenset({("policy", "ll_banned"), ("policy", "ll_restricted")})
_PREDATES_LL = (
    "the legality lists were made before Living Legend support; run "
    "`uv run python scripts/fetch_cards.py` to download the card data again"
)

Status = Literal["legal", "banned", "not legal"]
"""A card's status in one format; ``banned`` cards are legal but banned."""

SAGE_RARITIES = frozenset({"common", "rare", "basic", "token"})
"""Rarities that make a card Silver Age legal ("basic" was "token")."""

KNOWN_RARITIES = SAGE_RARITIES | frozenset(
    {
        "promo",
        "marvel",
        "promo-marvel",
        "gold",
        "gold-marvel",
        "majestic",
        "super-rare",
        "legendary",
        "fabled",
    }
)
"""Every reviewed rarity (2026-11-15); a new one is SAGE legal until reviewed."""

PAGE_NAME_ALIASES: dict[str, str] = {
    "Briar, Warden of Thorn": "Briar, Warden of Thorns",
    "Squizzy and Floof": "Squizzy & Floof",
}
"""Page spellings that match no card -> the card name meant."""

NOT_LEGAL_HERO_TYPES = frozenset({"pit-fighter", "adjudicator", "merchant"})
"""Type slugs of heroes legal in no format, though no policy page says so.

Issue #94; Merchant heroes by owner decision. Only heroes: other cards with
these words are not touched.
"""

NOT_LEGAL_CARDS: tuple[BanEntry, ...] = (
    BanEntry(name="Frankie, Make Ends Meat"),
    BanEntry(name="Off Cuts", pitch=3),
    BanEntry(name="Morbid Shears"),
    BanEntry(name="Cut to Shreds", pitch=1),
    BanEntry(name="Skull Candy"),
    BanEntry(name="Sugar Casket"),
    BanEntry(name="Death's Door Knocker"),
    BanEntry(name="Hemlock Heels"),
    BanEntry(name="Adaptive Cadaver"),
)
"""Cosplay Pack cards legal in no format (issue #94).

By name, so a reprint stays excluded until this list is edited (or a local
legality override is added; owner decision). A name the card data lacks is
skipped.
"""

PRE_RELEASE_PREFIX = "pre-release - "
"""Pre-release products (``Pre-release - Rosetta``, compared casefolded):
they don't set a card's release date unless the card is in nothing else."""

_SHOWN = 10
_STATUS_RANK: dict[Status, int] = {"legal": 2, "banned": 1, "not legal": 0}


class LegalityError(ValueError):
    """The legality lists are malformed or don't fit the card data."""


class OverrideError(LegalityError):
    """The local override file is malformed or doesn't fit the card data."""


class _NoCardError(LegalityError):
    """A name on the pages matches no card name (not even loosely)."""


class LegalityData(BaseModel):
    """``legality.json``: the policy lists and product release dates.

    ``release_dates`` holds the products the card data's English printings
    name; ``None`` when the vault's products list gives no date for one.
    ``unlisted_products`` are those of them the list doesn't name at all (also
    ``None`` in ``release_dates``; owner decision 2026-11-17: reported, kept
    apart from listed-but-undated ones).
    """

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    policy: PolicyLists
    release_dates: dict[str, dt.date | None]
    unlisted_products: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _unlisted_are_undated(self) -> Self:
        dated = [
            name
            for name in self.unlisted_products
            if self.release_dates.get(name, dt.date.min) is not None
        ]
        if dated:
            msg = f"unlisted products must have a null release date: {dated}"
            raise ValueError(msg)
        return self


def parse_legality_data(content: bytes) -> LegalityData:
    """Validate ``legality.json`` content (parsed as data only).

    Raises:
        LegalityError: if it is not ``LegalityData`` JSON; content that only
            lacks the Living Legend lists says so and names the fetch command.

    """
    try:
        return LegalityData.model_validate_json(content)
    except ValidationError as error:
        if all(
            found["type"] == "missing" and found["loc"] in _LL_FIELDS
            for found in error.errors()
        ):
            raise LegalityError(_PREDATES_LL) from error
        msg = f"the legality lists are not in the expected format: {error}"
        raise LegalityError(msg) from error


def load_legality_data(path: Path) -> LegalityData:
    """Read and validate a ``legality.json`` file.

    Raises:
        LegalityError: see ``parse_legality_data``.

    """
    return parse_legality_data(path.read_bytes())


def dump_legality_data(data: LegalityData) -> bytes:
    """Return ``data`` as ``legality.json`` content (same data, same bytes)."""
    return (data.model_dump_json(indent=1) + "\n").encode()


@dataclass(frozen=True)
class CardFacts:
    """What the rules need to know about one vault card (``card_id``).

    ``rarities`` and ``products`` are those of its English printings.
    ``decide`` pools them over card ids with the same ``key`` (the vault lists
    ``Olé`` blue under two ids): one card, one status. ``back_name`` is the
    name of the card's back face, if it has one. ``types`` are the type slugs
    of the front face.
    """

    card_id: str
    key: CardKey
    hero: bool
    young: bool
    rarities: frozenset[str]
    products: frozenset[str]
    back_name: str | None = None
    types: frozenset[str] = frozenset()


@dataclass(frozen=True)
class CardLegality:
    """A card's status per format, Living Legend mark and release date.

    ``living_legend`` marks a hero of the Living Legend table,
    ``ll_restricted`` a card of the Living Legend restricted list.
    ``release_date`` is ``None`` when unknown: the card counts as unreleased.
    """

    cc: Status
    sage: Status
    ll: Status
    living_legend: bool
    ll_restricted: bool
    release_date: dt.date | None

    def status(self, fmt: Format) -> Status:
        """Return the status in ``fmt``."""
        return {Format.CC: self.cc, Format.SAGE: self.sage, Format.LL: self.ll}[fmt]


def combine(fronts: Sequence[CardLegality]) -> CardLegality:
    """Return the legality of a back face shared by several fronts.

    Per format the most permissive status of its fronts (legal, banned, not
    legal); a Living Legend, or restricted, only when every front is; the
    earliest known release date. Back faces never count or get sideboarded, so this only
    keeps their shown status sensible (``Viserai, Usurper`` backs an adult and
    a young hero).
    """
    if len(fronts) == 1:
        return fronts[0]
    return CardLegality(
        cc=max((front.cc for front in fronts), key=_STATUS_RANK.__getitem__),
        sage=max((front.sage for front in fronts), key=_STATUS_RANK.__getitem__),
        ll=max((front.ll for front in fronts), key=_STATUS_RANK.__getitem__),
        living_legend=all(front.living_legend for front in fronts),
        ll_restricted=all(front.ll_restricted for front in fronts),
        release_date=min(
            (front.release_date for front in fronts if front.release_date is not None),
            default=None,
        ),
    )


def _shown(items: Sequence[str]) -> str:
    text = ", ".join(items[:_SHOWN])
    return text + (", ..." if len(items) > _SHOWN else "")


class _Names:
    """Card facts by name, for matching the names on the pages."""

    def __init__(self, facts: Iterable[CardFacts]) -> None:
        self._exact: dict[str, list[CardFacts]] = defaultdict(list)
        self._loose: dict[str, set[str]] = defaultdict(set)
        for fact in facts:
            self._exact[fact.key.name].append(fact)
            self._loose[loose_name(fact.key.name)].add(fact.key.name)

    def cards(self, name: str, where: str) -> list[CardFacts]:
        """Return the cards (every pitch) of the one card name ``name`` means.

        Raises:
            LegalityError: if no card name or several match.

        """
        name = PAGE_NAME_ALIASES.get(name, name)
        if name in self._exact:
            return self._exact[name]
        names = sorted(self._loose.get(loose_name(name), ()))
        if len(names) == 1:
            return self._exact[names[0]]
        if names:
            msg = f"{where}: {name!r} matches several cards: {', '.join(names)}"
            raise LegalityError(msg)
        msg = (
            f"{where}: {name!r} matches no card (a typo on the page goes in "
            "cards.legality.PAGE_NAME_ALIASES)"
        )
        raise _NoCardError(msg)

    def pitched(self, name: str, pitch: int | None, where: str) -> list[CardFacts]:
        """Return ``cards(name)``, only those of ``pitch`` when one is given.

        Raises:
            LegalityError: see ``cards``; also if no card has that pitch.

        """
        cards = self.cards(name, where)
        if pitch is None:
            return cards
        cards = [fact for fact in cards if fact.key.pitch == pitch]
        if not cards:
            color = Pitch(pitch).name.lower()
            msg = f"{where}: {name!r} has no {color} card"
            raise LegalityError(msg)
        return cards

    def ids(self, names: Iterable[str], where: str) -> set[str]:
        """Return the card ids of every name in ``names``."""
        return {fact.card_id for name in names for fact in self.cards(name, where)}

    def banned(self, entries: Iterable[BanEntry], where: str) -> set[str]:
        """Return the card ids a ban or restricted list covers.

        Raises:
            LegalityError: if a name matches no card, or no card of its pitch.

        """
        return {
            fact.card_id
            for entry in entries
            for fact in self.pitched(entry.name, entry.pitch, where)
        }


def _legend_ids(names: _Names, policy: PolicyLists) -> tuple[set[str], set[str]]:
    """Return the card ids of the Living Legend heroes and of their weapons."""
    where = f"{POLICY_PAGE}, Classic Constructed, Living Legend Heroes"
    heroes: set[str] = set()
    for legend in policy.living_legends:
        cards = names.cards(legend.hero, where)
        if not all(fact.hero for fact in cards):
            msg = f"{where}: {legend.hero!r} is not a hero"
            raise LegalityError(msg)
        heroes.update(fact.card_id for fact in cards)
    weapons = names.ids(
        (weapon for legend in policy.living_legends for weapon in legend.weapons),
        where,
    )
    return heroes, weapons


def _benched_ids(
    names: _Names, facts: Sequence[CardFacts], benched: Iterable[str]
) -> set[str]:
    """Return the card ids of the benched heroes.

    An entry is a hero's card name (the table lists ``Chane``, the young
    hero), matched like every name on the pages; only when it matches no
    card name, the one young hero whose moniker it is (the words of its name
    before the first comma: ``Arakni`` would mean ``Arakni, Web of Deceit``).
    A matched name benches that card only: ``Oscilio`` does not bench
    ``Oscilio, Scion of the Third Age`` (owner decision 2026-11-17). Adult
    heroes are not Silver Age legal anyway.

    Raises:
        LegalityError: if an entry matches several card names loosely, names
            no hero, or names no card and the moniker of several young heroes.

    """
    where = f"{POLICY_PAGE}, Silver Age, Benched heroes"
    ids: set[str] = set()
    for entry in benched:
        try:
            cards = names.cards(entry, where)
        except _NoCardError:
            wanted = f" {loose_name(entry)} "
            cards = [
                fact
                for fact in facts
                if fact.hero
                and fact.young
                and wanted in f" {loose_name(fact.key.name.split(',', 1)[0])} "
            ]
            if len({fact.key.name for fact in cards}) != 1:
                found = sorted({fact.key.name for fact in cards})
                msg = f"{where}: {entry!r} names no hero card and {len(found)} "
                msg += f"young heroes by moniker ({', '.join(found)})"
                raise LegalityError(msg) from None
        if not all(fact.hero for fact in cards):
            msg = f"{where}: {entry!r} is not a hero"
            raise LegalityError(msg)
        ids.update(fact.card_id for fact in cards)
    return ids


def _never_legal_ids(names: _Names, facts: Sequence[CardFacts]) -> set[str]:
    """Return the card ids legal in no format by the code's own exceptions.

    Raises:
        LegalityError: if a ``NOT_LEGAL_CARDS`` name matches several cards
            loosely, or no card of its pitch.

    """
    ids = {
        fact.card_id
        for fact in facts
        if fact.hero and fact.types & NOT_LEGAL_HERO_TYPES
    }
    for entry in NOT_LEGAL_CARDS:
        try:
            cards = names.pitched(entry.name, entry.pitch, "NOT_LEGAL_CARDS")
        except _NoCardError:
            continue
        ids.update(fact.card_id for fact in cards)
    return ids


def is_pre_release(product: str) -> bool:
    """Whether ``product`` is a pre-release product (``PRE_RELEASE_PREFIX``)."""
    return product.casefold().startswith(PRE_RELEASE_PREFIX)


def release_date(
    products: Iterable[str], dates: Mapping[str, dt.date | None]
) -> dt.date | None:
    """Return a card's release date from the products it is printed in.

    The earliest dated product that is not a pre-release; failing that, the
    earliest dated pre-release product (a card only in pre-release products);
    ``None`` when no product has a date (owner decision 2026-11-17).
    """
    known = [
        (is_pre_release(product), date)
        for product in products
        if (date := dates[product]) is not None
    ]
    return min(known)[1] if known else None


def _release_dates(
    facts: Sequence[CardFacts], dates: Mapping[str, dt.date | None]
) -> dict[str, dt.date | None]:
    """Return card id -> release date (``release_date``).

    Raises:
        LegalityError: if a product of a card is not in ``dates`` at all
            (the lists were built for other card data).

    """
    missing: dict[str, list[str]] = defaultdict(list)
    for fact in facts:
        for product in sorted(fact.products - dates.keys()):
            missing[product].append(fact.card_id)
    if missing:
        products = [
            f"{product!r} ({_shown(ids)})" for product, ids in sorted(missing.items())
        ]
        msg = (
            f"the legality lists don't know {len(products)} products of the card "
            f"data (fetch again): {_shown(products)}"
        )
        raise LegalityError(msg)
    return {fact.card_id: release_date(fact.products, dates) for fact in facts}


def _pooled(facts: Iterable[CardFacts]) -> list[CardFacts]:
    """Return the facts with the printings of each key pooled."""
    cards = list(facts)
    rarities: dict[CardKey, frozenset[str]] = defaultdict(frozenset)
    products: dict[CardKey, frozenset[str]] = defaultdict(frozenset)
    for fact in cards:
        rarities[fact.key] |= fact.rarities
        products[fact.key] |= fact.products
    return [
        replace(fact, rarities=rarities[fact.key], products=products[fact.key])
        for fact in cards
    ]


def _override_cards(
    names: _Names, cards: Sequence[CardFacts], entry: LegalityOverride, where: str
) -> list[CardFacts]:
    """Return the cards an override entry covers.

    Raises:
        OverrideError: if the name matches no card or several, no card has the
            entry's pitch, or a Living Legend entry names a card that is no hero.

    """
    pitch = None if entry.pitch is None else Pitch[entry.pitch.upper()]
    try:
        found = names.pitched(entry.name, pitch, where)
    except _NoCardError:
        msg = f"{where}: {entry.name!r} matches no card"
        backs = {loose_name(fact.back_name) for fact in cards if fact.back_name}
        if loose_name(entry.name) in backs:
            msg += " (back faces follow their front cards)"
        raise OverrideError(msg) from None
    except LegalityError as error:
        raise OverrideError(str(error)) from error
    if entry.living_legend and not all(fact.hero for fact in found):
        msg = f"{where}: {entry.name!r} is not a hero"
        raise OverrideError(msg)
    return found


def _apply_overrides(
    names: _Names,
    cards: Sequence[CardFacts],
    overrides: LegalityOverrides,
    result: dict[str, CardLegality],
) -> None:
    """Replace the fields of ``result`` that the override entries set.

    Raises:
        OverrideError: see ``_override_cards``; also if two entries set one
            field of one card to different values.

    """
    seen: dict[tuple[CardKey, str], tuple[int, Status | bool]] = {}
    for number, entry in enumerate(overrides.entries, start=1):
        where = f"{overrides.source}, entry {number}"
        for fact in _override_cards(names, cards, entry, where):
            for field, value in entry.changes().items():
                first, other = seen.setdefault((fact.key, field), (number, value))
                if other != value:
                    msg = (
                        f"{overrides.source}, entries {first} and {number}: "
                        f"different {field} values for {fact.key}"
                    )
                    raise OverrideError(msg)
            built = result[fact.card_id]
            legend = entry.living_legend
            result[fact.card_id] = replace(
                built,
                cc=entry.cc or built.cc,
                sage=entry.sage or built.sage,
                ll=entry.ll or built.ll,
                living_legend=built.living_legend if legend is None else legend,
                ll_restricted=built.ll_restricted
                if entry.ll_restricted is None
                else entry.ll_restricted,
            )


def decide(
    facts: Iterable[CardFacts],
    data: LegalityData,
    overrides: LegalityOverrides | None = None,
) -> dict[str, CardLegality]:
    """Return every card's legality (by card id) under the policy rules.

    ``overrides`` (the local override file) are applied last. See the module
    docstring for the rules.

    Raises:
        LegalityError: if a listed name matches no card (or no hero, or no
            card of its pitch), a product of the card data is not in
            ``data.release_dates``, or see ``_never_legal_ids``.
        OverrideError: if the overrides don't fit the cards
            (``_apply_overrides``).

    """
    cards = _pooled(facts)
    policy = data.policy
    names = _Names(cards)
    promos = names.ids(policy.special_use_promos, PROMOS_PAGE)
    legends, legend_weapons = _legend_ids(names, policy)
    cc_banned = names.banned(
        policy.cc_banned, f"{POLICY_PAGE}, Classic Constructed, Banned"
    )
    sage_banned = names.banned(
        policy.sage_banned, f"{POLICY_PAGE}, Silver Age, Banned"
    ) | _benched_ids(names, cards, policy.benched)
    ll_banned = names.banned(policy.ll_banned, f"{POLICY_PAGE}, Living Legend, Banned")
    restricted = names.banned(
        policy.ll_restricted, f"{POLICY_PAGE}, Living Legend, Restricted"
    )
    released = _release_dates(cards, data.release_dates)
    excluded = promos | _never_legal_ids(names, cards)  # in every format
    result: dict[str, CardLegality] = {}
    for fact in cards:
        card_id = fact.card_id
        cc_legal = not (
            (fact.hero and fact.young)
            or card_id in legends
            or card_id in legend_weapons
            or card_id in excluded
        )
        sage_legal = (
            (
                not fact.rarities.isdisjoint(SAGE_RARITIES)
                or not fact.rarities <= KNOWN_RARITIES
            )
            and (fact.young or not fact.hero)
            and card_id not in excluded
        )
        ll_legal = not ((fact.hero and fact.young) or card_id in excluded)
        result[card_id] = CardLegality(
            cc=_status(legal=cc_legal, banned=card_id in cc_banned),
            sage=_status(legal=sage_legal, banned=card_id in sage_banned),
            ll=_status(legal=ll_legal, banned=card_id in ll_banned),
            living_legend=card_id in legends,
            ll_restricted=card_id in restricted,
            release_date=released[card_id],
        )
    if overrides is not None:
        _apply_overrides(names, cards, overrides, result)
    return result


def _status(*, legal: bool, banned: bool) -> Status:
    if not legal:
        return "not legal"
    return "banned" if banned else "legal"
