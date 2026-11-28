"""The decklist of one deck version, split by zone."""

from collections import Counter
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, TypedDict, Unpack

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.cards import Card, CardKey

type _Zone = frozenset[tuple[CardKey, int]]


class DeckZone(StrEnum):
    """A zone of a ``DeckList``; the values are its zone property names.

    The store keeps these values in ``DeckVersionCard.zone``, so they are stable.
    """

    MAIN = "main"
    DEFAULT_LOADOUT = "default_loadout"
    SIDE_CARDS = "side_cards"
    SIDE_EQUIPMENT = "side_equipment"
    DEMI_HEROES = "demi_heroes"


class ZoneCounts(TypedDict, total=False):
    """Keyword arguments of ``DeckList``: the counts of each zone."""

    main: Mapping[CardKey, int]
    default_loadout: Mapping[CardKey, int]
    side_cards: Mapping[CardKey, int]
    side_equipment: Mapping[CardKey, int]
    demi_heroes: Mapping[CardKey, int]


class DeckListError(ValueError):
    """A decklist holds a card that does not belong where it was put."""


def _is_deck_card(card: Card) -> bool:
    return card.counts_in_match_deck


def _is_loadout_card(card: Card) -> bool:
    return card.counts_toward_decklist and (card.is_equipment or card.is_weapon)


def _is_demi_hero(card: Card) -> bool:
    return card.counts_toward_decklist and card.is_demi_hero


_WHAT_BELONGS: dict[str, tuple[Callable[[Card], bool], str]] = {
    "main": (_is_deck_card, "deck cards (incl. Evo action/instant equipment)"),
    "default_loadout": (_is_loadout_card, "loadout equipment and weapons"),
    "side_cards": (_is_deck_card, "deck cards (incl. Evo action/instant equipment)"),
    "side_equipment": (_is_loadout_card, "loadout equipment and weapons"),
    "demi_heroes": (_is_demi_hero, "Demi-Heroes"),
}


_NEVER_IN_A_ZONE: tuple[tuple[Callable[[Card], bool], str, str], ...] = (
    (lambda card: card.is_token, "is a token", "drop tokens before building"),
    (lambda card: card.is_back_face, "is a back face", "list its front face instead"),
    (lambda card: card.is_hero, "is a hero", "the hero is not in any zone"),
    (lambda card: card.is_non_deck, "is not a playable card", "macro, event, marker"),
)
"""Cards no zone takes: the check, the reason and a hint for the error."""


def _problem(zone: DeckZone, card: Card) -> tuple[str, str] | None:
    for check, reason, hint in _NEVER_IN_A_ZONE:
        if check(card):
            return reason, hint
    belongs, what = _WHAT_BELONGS[zone.value]
    if not belongs(card):
        return "does not belong there", f"expected {what}"
    return None


def zone_problem(zone: DeckZone, card: Card) -> str | None:
    """Return why ``DeckList`` refuses ``card`` in ``zone``, or ``None``.

    A short phrase that follows the card, e.g. ``"is a token"``.
    """
    found = _problem(zone, card)
    return None if found is None else found[0]


@dataclass(frozen=True, slots=True, init=False, repr=False)
class DeckList:
    """The decklist of one deck version, by zone. Treat it as an immutable value.

    Zones (all ``Counter[CardKey]``, each count at least 1):

    * ``main``: Fabrary main-deck deck cards, including Evo equipment that is an
      Action or Instant and cards that flip into a Demi-Hero.
    * ``default_loadout``: Fabrary main-deck loadout equipment and weapons
      (Fabrary's main-deck equipment, possibly more than the slots allow).
    * ``side_cards``: deck cards in Fabrary's sideboard.
    * ``side_equipment``: loadout equipment and weapons in Fabrary's sideboard.
    * ``demi_heroes``: Demi-Hero cards (never in the match deck or sideboard).

    The hero is not in any zone. Cards are classified once, on construction,
    against the card database; a card in the wrong zone, a token, a back face, a
    hero, a non-deck entry (macro, event) or an unknown card raises
    ``DeckListError`` (or ``UnknownCardError``), so counts afterwards need no card data. The zone properties return copies;
    equality and hashing use the hero and the zone contents.
    """

    _hero: CardKey
    _main: _Zone
    _default_loadout: _Zone
    _side_cards: _Zone
    _side_equipment: _Zone
    _demi_heroes: _Zone

    def __init__(
        self, hero: CardKey, db: CardDatabase, **zones: Unpack[ZoneCounts]
    ) -> None:
        """Validate every zone against ``db`` and store the counts.

        Raises:
            DeckListError: for a non-hero hero, a bad count, a token, a back
                face, or a card in a zone it does not belong to.
            UnknownCardError: for a card that is not in ``db``.

        """
        if not db.get(hero).is_hero:
            msg = f"{hero} is not a hero"
            raise DeckListError(msg)
        frozen = {
            "main": self._check_zone("main", zones.get("main", {}), db),
            "default_loadout": self._check_zone(
                "default_loadout", zones.get("default_loadout", {}), db
            ),
            "side_cards": self._check_zone(
                "side_cards", zones.get("side_cards", {}), db
            ),
            "side_equipment": self._check_zone(
                "side_equipment", zones.get("side_equipment", {}), db
            ),
            "demi_heroes": self._check_zone(
                "demi_heroes", zones.get("demi_heroes", {}), db
            ),
        }
        object.__setattr__(self, "_hero", hero)
        object.__setattr__(self, "_main", frozen["main"])
        object.__setattr__(self, "_default_loadout", frozen["default_loadout"])
        object.__setattr__(self, "_side_cards", frozen["side_cards"])
        object.__setattr__(self, "_side_equipment", frozen["side_equipment"])
        object.__setattr__(self, "_demi_heroes", frozen["demi_heroes"])

    @staticmethod
    def _check_zone(
        name: str, counts: Mapping[CardKey, int], db: CardDatabase
    ) -> _Zone:
        zone = DeckZone(name)
        for key, count in counts.items():
            if count < 1:
                msg = f"{name}: {key} has count {count}, expected at least 1"
                raise DeckListError(msg)
            found = _problem(zone, db.get(key))
            if found is not None:
                reason, hint = found
                msg = f"{name}: {key} {reason} ({hint})"
                raise DeckListError(msg)
        return frozenset(counts.items())

    @property
    def hero(self) -> CardKey:
        """The hero this decklist is built for."""
        return self._hero

    @property
    def main(self) -> Counter[CardKey]:
        """Main-deck deck cards (copy)."""
        return Counter(dict(self._main))

    @property
    def default_loadout(self) -> Counter[CardKey]:
        """Main-deck equipment and weapons (copy)."""
        return Counter(dict(self._default_loadout))

    @property
    def side_cards(self) -> Counter[CardKey]:
        """Sideboard deck cards (copy)."""
        return Counter(dict(self._side_cards))

    @property
    def side_equipment(self) -> Counter[CardKey]:
        """Sideboard equipment and weapons (copy)."""
        return Counter(dict(self._side_equipment))

    @property
    def demi_heroes(self) -> Counter[CardKey]:
        """Demi-Hero cards (copy)."""
        return Counter(dict(self._demi_heroes))

    @property
    def sideboard(self) -> Counter[CardKey]:
        """Sideboard cards plus sideboard equipment (never Demi-Heroes; copy)."""
        return self.side_cards + self.side_equipment

    def _zones(self) -> Iterable[_Zone]:
        return (
            self._main,
            self._default_loadout,
            self._side_cards,
            self._side_equipment,
            self._demi_heroes,
        )

    @property
    def decklist_total(self) -> int:
        """Cards in the decklist: every zone (hero and tokens never count)."""
        return sum(count for zone in self._zones() for _, count in zone)

    @property
    def match_deck_count(self) -> int:
        """Cards in the default match deck: the main deck only.

        Loadout equipment and weapons, Demi-Heroes and the sideboard are not in
        it; Evo action/instant equipment and Demi-Hero flip cards are, since
        they are ``main`` cards.
        """
        return sum(count for _, count in self._main)

    @property
    def card_keys(self) -> frozenset[CardKey]:
        """Every card in any zone (main, loadout, sideboard, Demi-Heroes).

        The hero is not a zone card, so it is never included. This is the
        membership input of ``DeckTags.sync_rankings``.
        """
        return frozenset(key for zone in self._zones() for key, _ in zone)

    def total_copies(self, key: CardKey) -> int:
        """Return the copies of ``key`` across all zones (for copy limits)."""
        return sum(count for zone in self._zones() for k, count in zone if k == key)

    def __repr__(self) -> str:
        """Show the hero and the zone sizes."""
        return (
            f"DeckList({self._hero}, main={sum(c for _, c in self._main)}, "
            f"loadout={sum(c for _, c in self._default_loadout)}, "
            f"sideboard={sum(self.sideboard.values())}, "
            f"demi_heroes={sum(c for _, c in self._demi_heroes)})"
        )
