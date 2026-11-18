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
* A ban entry ``Name`` covers every pitch, ``Name (Red)`` one.
* ``release_date``: the earliest release date of the products the card is
  printed in. Unreleased cards are legal by the rules above; deck validation
  warns about them (``formats/validate.py``).

Names on the pages match card names exactly, else loosely
(``cards.names.loose_name``) when exactly one card name matches;
``PAGE_NAME_ALIASES`` fixes page typos. A name that matches no card, or a
product without a release date, raises ``LegalityError``. See
``docs/card_data.md``.
"""

import datetime as dt
from collections import defaultdict
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from fab_sideboard_companion.cards.names import loose_name
from fab_sideboard_companion.cards.policy import (
    POLICY_PAGE,
    PROMOS_PAGE,
    BanEntry,
    PolicyLists,
)
from fab_sideboard_companion.domain.enums import Format, Pitch

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence
    from pathlib import Path

    from fab_sideboard_companion.domain.cards import CardKey

LEGALITY_FILE = "legality.json"
"""The legality lists in ``data/cards/<version>/`` (``LegalityData`` as JSON)."""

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
"""Every rarity of the card data (2026-11-15); a slow test checks for new ones."""

PAGE_NAME_ALIASES: dict[str, str] = {
    "Briar, Warden of Thorn": "Briar, Warden of Thorns",
    "Squizzy and Floof": "Squizzy & Floof",
}
"""Page spellings that match no card -> the card name meant."""

_SHOWN = 10
_STATUS_RANK: dict[Status, int] = {"legal": 2, "banned": 1, "not legal": 0}


class LegalityError(ValueError):
    """The legality lists are malformed or don't fit the card data."""


class LegalityData(BaseModel):
    """``legality.json``: the policy lists and product release dates."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    policy: PolicyLists
    release_dates: dict[str, dt.date]


def parse_legality_data(content: bytes) -> LegalityData:
    """Validate ``legality.json`` content (parsed as data only).

    Raises:
        LegalityError: if it is not ``LegalityData`` JSON.

    """
    try:
        return LegalityData.model_validate_json(content)
    except ValidationError as error:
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
    ``Olé`` blue under two ids): one card, one status.
    """

    card_id: str
    key: CardKey
    hero: bool
    young: bool
    rarities: frozenset[str]
    products: frozenset[str]


@dataclass(frozen=True)
class CardLegality:
    """A card's status per format, Living Legend mark and release date.

    ``living_legend`` marks a hero of the Living Legend table.
    """

    cc: Status
    sage: Status
    living_legend: bool
    release_date: dt.date

    def status(self, fmt: Format) -> Status:
        """Return the status in ``fmt``."""
        return self.cc if fmt is Format.CC else self.sage


def combine(fronts: Sequence[CardLegality]) -> CardLegality:
    """Return the legality of a back face shared by several fronts.

    Per format the most permissive status of its fronts (legal, banned, not
    legal); a Living Legend only when every front is one; the earliest
    release date. Back faces never count or get sideboarded, so this only
    keeps their shown status sensible (``Viserai, Usurper`` backs an adult and
    a young hero).
    """
    if len(fronts) == 1:
        return fronts[0]
    return CardLegality(
        cc=max((front.cc for front in fronts), key=_STATUS_RANK.__getitem__),
        sage=max((front.sage for front in fronts), key=_STATUS_RANK.__getitem__),
        living_legend=all(front.living_legend for front in fronts),
        release_date=min(front.release_date for front in fronts),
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
        else:
            msg = (
                f"{where}: {name!r} matches no card (a typo on the page goes in "
                "cards.legality.PAGE_NAME_ALIASES)"
            )
        raise LegalityError(msg)

    def ids(self, names: Iterable[str], where: str) -> set[str]:
        """Return the card ids of every name in ``names``."""
        return {fact.card_id for name in names for fact in self.cards(name, where)}

    def banned(self, entries: Iterable[BanEntry], where: str) -> set[str]:
        """Return the card ids a ban list covers.

        Raises:
            LegalityError: if a name matches no card, or no card of its pitch.

        """
        ids: set[str] = set()
        for entry in entries:
            cards = self.cards(entry.name, where)
            if entry.pitch is not None:
                cards = [fact for fact in cards if fact.key.pitch == entry.pitch]
                if not cards:
                    colour = Pitch(entry.pitch).name.lower()
                    msg = f"{where}: {entry.name!r} has no {colour} card"
                    raise LegalityError(msg)
            ids.update(fact.card_id for fact in cards)
        return ids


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
    hero), matched like every name on the pages; failing that, the one young
    hero whose moniker it is (the words of its name before the first comma:
    ``Arakni`` would mean ``Arakni, Web of Deceit``). Adult heroes are not
    Silver Age legal anyway.

    Raises:
        LegalityError: if an entry names no hero, or several young heroes.

    """
    where = f"{POLICY_PAGE}, Silver Age, Benched heroes"
    ids: set[str] = set()
    for entry in benched:
        try:
            cards = names.cards(entry, where)
        except LegalityError:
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


def _release_dates(
    facts: Sequence[CardFacts], dates: dict[str, dt.date]
) -> dict[str, dt.date]:
    """Return card id -> earliest release date of its products.

    Raises:
        LegalityError: if a product has no release date.

    """
    missing: dict[str, list[str]] = defaultdict(list)
    released: dict[str, dt.date] = {}
    for fact in facts:
        for product in sorted(fact.products - dates.keys()):
            missing[product].append(fact.card_id)
        known = [dates[product] for product in fact.products if product in dates]
        if known:
            released[fact.card_id] = min(known)
    if missing:
        products = [
            f"{product!r} ({_shown(ids)})" for product, ids in sorted(missing.items())
        ]
        msg = (
            "the vault's products list has no release date for "
            f"{len(products)} products of the card data: {_shown(products)}"
        )
        raise LegalityError(msg)
    return released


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


def decide(facts: Iterable[CardFacts], data: LegalityData) -> dict[str, CardLegality]:
    """Return every card's legality (by card id) under the policy rules.

    See the module docstring for the rules.

    Raises:
        LegalityError: if a listed name matches no card (or no hero, or no
            card of its pitch), or a product has no release date.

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
    released = _release_dates(cards, data.release_dates)
    result: dict[str, CardLegality] = {}
    for fact in cards:
        card_id = fact.card_id
        cc_legal = not (
            (fact.hero and fact.young)
            or card_id in legends
            or card_id in legend_weapons
            or card_id in promos
        )
        sage_legal = (
            not fact.rarities.isdisjoint(SAGE_RARITIES)
            and (fact.young or not fact.hero)
            and card_id not in promos
        )
        result[card_id] = CardLegality(
            cc=_status(legal=cc_legal, banned=card_id in cc_banned),
            sage=_status(legal=sage_legal, banned=card_id in sage_banned),
            living_legend=card_id in legends,
            release_date=released[card_id],
        )
    return result


def _status(*, legal: bool, banned: bool) -> Status:
    if not legal:
        return "not legal"
    return "banned" if banned else "legal"
