"""Fabrary matchups to heroes: which matchup names name one hero (``docs/fabrary.md``).

Fabrary's matchup names are free text ("Betsy", "Aggro", "Cindra First").
A name maps to a hero when it is the hero's full name, else the moniker of
exactly one of the given heroes (the format's legal heroes); every other
name is asked (owner decision). Names are compared with
``cards.names.loose_name``. Questions and answers are keyed by the
matchup's index in the PDF; names are only labels.

``draft_matchup`` turns one resolved matchup (``ImportedDeck.matchups``)
into a hero-agnostic draft: one concrete swap for the deck-card lines and
loadout actions for the equipment and weapon lines. Those lines change the
matchup's equipment pool (the main equipment plus adds minus cuts), not what
is worn: the pool's loadout is derived as the default loadout is, and only
its differences from the default loadout become actions.
"""

from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import TYPE_CHECKING

from fab_sideboard_companion.cards.names import loose_name
from fab_sideboard_companion.domain.enums import EquipZone, Format
from fab_sideboard_companion.domain.loadout import (
    HANDS_SUBJECT,
    DerivedLoadout,
    LoadoutConflict,
    NeedsChoice,
    choice_conflicts,
    derive_default,
    maximal_selections,
)
from fab_sideboard_companion.domain.matchup import Matchup
from fab_sideboard_companion.domain.rules import (
    MAX_NAME_LENGTH,
    ConcreteSwap,
    HandsChange,
    HeroScope,
    ModularChange,
    Rule,
    ZoneChange,
)
from fab_sideboard_companion.formats.rules import rules_for
from fab_sideboard_companion.importers.fabrary.deck import FabraryDeckError

if TYPE_CHECKING:
    from collections.abc import Sequence

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.cards import Card, CardKey
    from fab_sideboard_companion.domain.decklist import DeckList
    from fab_sideboard_companion.domain.enums import TurnOrder
    from fab_sideboard_companion.domain.loadout import Loadout, LoadoutChoice
    from fab_sideboard_companion.domain.rules import Action
    from fab_sideboard_companion.importers.fabrary.pdf import (
        FabraryMatchup,
        MatchupChange,
    )


@dataclass(frozen=True, slots=True)
class HeroMapping:
    """Matchup names split into mapped and asked ones, by input index.

    ``mapped`` holds ``(index, hero key)`` pairs, ``unmapped`` the indexes of
    the names the user has to pick heroes for (or skip); both in input order.
    """

    mapped: tuple[tuple[int, CardKey], ...] = ()
    unmapped: tuple[int, ...] = ()


def moniker(hero_name: str) -> str:
    """Return a hero's moniker: the name before the first comma, else the whole name.

    The first source of ``cards.mapping.hero_monikers`` ("Scurv, Stowaway" has
    "Scurv"; "Dorinthea Ironsong" is used whole).
    """
    return hero_name.split(",", 1)[0]


def _only(keys: set[CardKey] | None) -> CardKey | None:
    """Return the one key of ``keys``; ``None`` for none or several."""
    if keys is None or len(keys) != 1:
        return None
    (key,) = keys
    return key


def map_matchup_names(names: Sequence[str], heroes: Sequence[Card]) -> HeroMapping:
    """Map matchup names to heroes: full name first, else a unique moniker.

    A full name or moniker that two of ``heroes`` share (loosely) maps nothing. Names that reach the
    same hero (two matchups on one hero, or the same name twice) are all
    unmapped, so the user decides between them.
    """
    by_name: defaultdict[str, set[CardKey]] = defaultdict(set)
    by_moniker: defaultdict[str, set[CardKey]] = defaultdict(set)
    for hero in heroes:
        by_name[loose_name(hero.key.name)].add(hero.key)
        by_moniker[loose_name(moniker(hero.key.name))].add(hero.key)
    found: list[CardKey | None] = []
    for name in names:
        loose = loose_name(name)
        found.append(_only(by_name.get(loose)) or _only(by_moniker.get(loose)))
    reached = Counter(key for key in found if key is not None)
    mapped = tuple(
        (index, key)
        for index, key in enumerate(found)
        if key is not None and reached[key] == 1
    )
    taken = {index for index, _ in mapped}
    unmapped = tuple(index for index in range(len(names)) if index not in taken)
    return HeroMapping(mapped=mapped, unmapped=unmapped)


# --- One matchup to a rule draft -----------------------------------------------


def rule_name(name: str) -> str | None:
    """Return a matchup name as a rule name: trimmed, cut with "…" when too long.

    Inner whitespace runs become one space; a blank name gives ``None``.
    """
    name = " ".join(name.split())
    if len(name) > MAX_NAME_LENGTH:
        name = name[: MAX_NAME_LENGTH - 1].rstrip() + "…"
    return name or None


@dataclass(frozen=True, slots=True)
class MatchupDraft:
    """One Fabrary matchup as a hero-agnostic rule and matchup settings.

    ``actions`` are ``[swap?, zone changes in zone order, hands change?,
    modular changes by key]``; empty when the matchup changes nothing.
    ``turn_order`` is ``None`` for "No preference". ``full_note`` is the
    matchup's note; the short note stays empty (owner decision).
    """

    name: str
    actions: tuple[Action, ...]
    turn_order: TurnOrder | None
    full_note: str
    fat_deck: bool

    def rule(self, hero: CardKey, rule_id: str) -> Rule | None:
        """Return the hero-specific rule (priority 0), ``None`` without actions."""
        if not self.actions:
            return None
        return Rule(
            id=rule_id,
            name=rule_name(self.name),
            scope=HeroScope(hero=hero),
            actions=self.actions,
            priority=0,
        )

    def matchup(self, hero: CardKey) -> Matchup:
        """Return the matchup for ``hero`` (short note empty)."""
        return Matchup(
            hero=hero,
            turn_order=self.turn_order,
            full_note=self.full_note,
            fat_deck=self.fat_deck,
        )


@dataclass(frozen=True, slots=True)
class LoadoutQuestion:
    """The matchup's equipment pool has slot groups the import can't settle.

    ``conflicts`` and ``fixed`` are as in ``NeedsChoice`` for the pool.
    Answer by calling ``draft_matchup`` again with ``choice``: the whole
    chosen pool loadout (a sub-multiset of the pool that fits the slots).
    """

    name: str
    conflicts: tuple[LoadoutConflict, ...]
    fixed: tuple[CardKey, ...]


@dataclass(frozen=True, slots=True)
class DraftDeck:
    """The deck facts every matchup draft of one import needs.

    ``default`` is the deck's derived default loadout (saved choice applied);
    ``fmt`` is the deck's format.
    """

    decklist: DeckList
    default: Loadout
    cards: CardDatabase
    fmt: Format


def _change_text(change: MatchupChange) -> str:
    return f"'{change.action}{change.count}x {change.key}'"


def _split_lines(
    matchup: FabraryMatchup, cards: CardDatabase, errors: list[str]
) -> tuple[Counter[CardKey], Counter[CardKey]]:
    """Return the net deck-card and equipment deltas of the change lines."""
    deck: Counter[CardKey] = Counter()
    pool: Counter[CardKey] = Counter()
    for change in matchup.changes:
        card = cards.get(change.key)
        if card.counts_in_match_deck:
            deck[change.key] += change.delta
        elif card.is_equipment or card.is_weapon:
            pool[change.key] += change.delta
        else:
            errors.append(
                f"matchup {matchup.name!r}: {_change_text(change)}: neither a deck "
                "card nor loadout equipment"
            )
    return deck, Counter({key: delta for key, delta in pool.items() if delta})


def _swap(deltas: Counter[CardKey]) -> ConcreteSwap | None:
    outs = {key: -delta for key, delta in sorted(deltas.items()) if delta < 0}
    ins = {key: delta for key, delta in sorted(deltas.items()) if delta > 0}
    return ConcreteSwap.of(outs, ins) if outs or ins else None


def _pool(
    name: str, deltas: Counter[CardKey], decklist: DeckList, errors: list[str]
) -> Counter[CardKey]:
    """Return the main equipment changed by the matchup's equipment lines."""
    main = decklist.default_loadout
    side = decklist.side_equipment
    pool = Counter(main)
    for key, delta in sorted(deltas.items()):
        if main[key] + delta < 0:
            errors.append(
                f"matchup {name!r}: cuts {-delta}x {key}, but the main equipment "
                f"has {main[key]}"
            )
        elif delta > side[key]:
            errors.append(
                f"matchup {name!r}: adds {delta}x {key}, but the sideboard has "
                f"{side[key]}"
            )
        pool[key] = max(main[key] + delta, 0)
    return +pool


def _in_hands(card: Card) -> bool:
    return card.hand_use is not None


def _pick(
    options: Sequence[Counter[CardKey]],
    added: Counter[CardKey],
    kept: Counter[CardKey],
) -> Counter[CardKey] | None:
    """Return the one option wearing most added, then most default items.

    ``None`` when two options tie (never a guess between equal candidates).
    """

    def score(option: Counter[CardKey]) -> tuple[int, int]:
        return ((option & added).total(), (option & kept).total())

    best = max(map(score, options))
    top = [option for option in options if score(option) == best]
    return top[0] if len(top) == 1 else None


def _pool_loadout(
    pool: Counter[CardKey],
    added: Counter[CardKey],
    default: Loadout,
    cards: CardDatabase,
    hero: CardKey,
) -> Loadout | NeedsChoice:
    """Derive the pool's loadout; settle each overflowing part, else ``NeedsChoice``.

    The hands and the body (zones plus modular items) never conflict with
    each other, so each part that overflows is settled on its own: of its
    maximal legal selections, the one wearing the most added items, then the
    most items the default loadout wears; a tie is asked.
    """
    result = derive_default(pool, cards, hero)
    if isinstance(result, DerivedLoadout):
        return result.loadout
    parts = {conflict.subject == HANDS_SUBJECT for conflict in result.options}
    chosen = Counter(
        key for key in result.fixed if _in_hands(cards.get(key)) not in parts
    )
    for hands in sorted(parts):
        items = Counter(
            {k: n for k, n in pool.items() if _in_hands(cards.get(k)) is hands}
        )
        pick = _pick(
            maximal_selections(items, cards, hero), added, Counter(default.items)
        )
        if pick is None:
            return result
        chosen += pick
    derived = derive_default(pool, cards, hero, chosen)
    if isinstance(derived, DerivedLoadout) and not derived.dropped:
        return derived.loadout
    return result


def _answered(
    name: str,
    pool: Counter[CardKey],
    choice: LoadoutChoice,
    cards: CardDatabase,
    hero: CardKey,
) -> Loadout:
    """Return the loadout of an answer to a ``LoadoutQuestion``."""
    chosen = Counter(choice)
    extra = chosen - pool
    if extra:
        listed = ", ".join(map(str, sorted(extra.elements())))
        msg = f"matchup {name!r}: the choice holds items not in its pool: {listed}"
        raise ValueError(msg)
    if not choice_conflicts(chosen, cards, hero):
        derived = derive_default(pool, cards, hero, chosen)
        if isinstance(derived, DerivedLoadout):
            return derived.loadout
    msg = f"matchup {name!r}: the chosen loadout does not fit the slots"
    raise ValueError(msg)


def _loadout_actions(new: Loadout, default: Loadout) -> list[Action]:
    """Return the actions turning ``default`` into ``new`` (zones, hands, modular)."""
    actions: list[Action] = [
        ZoneChange(zone=zone, item=new.zone(zone))
        for zone in EquipZone
        if new.zone(zone) != default.zone(zone)
    ]
    if new.hands != default.hands:
        actions.append(HandsChange(items=new.hands))
    worn, before = Counter(new.modular), Counter(default.modular)
    for key in sorted(worn | before):
        if worn[key] > before[key]:
            actions.append(ModularChange(item=key, wear=True, count=worn[key]))
        elif worn[key] < before[key]:
            actions.append(
                ModularChange(item=key, wear=False, count=before[key] - worn[key])
            )
    return actions


def draft_matchup(
    matchup: FabraryMatchup,
    deck: DraftDeck,
    choice: LoadoutChoice | None = None,
) -> MatchupDraft | LoadoutQuestion:
    """Turn one resolved Fabrary matchup into a rule draft, or ask for its loadout.

    Deck-card lines form one ``ConcreteSwap`` (cuts out, adds in; the counts
    may differ). Equipment and weapon lines change the pool (main equipment
    plus adds minus cuts); its loadout is derived like the default loadout
    (``deck.default``: the deck's derived default, saved choice applied). Where a
    slot group holds several candidates, the pick order is (owner decision
    2026-11-14): the items the matchup added, then the default loadout's
    items, else a ``LoadoutQuestion``. Only differences from the default
    become loadout actions; a zone left empty gets ``ZoneChange(item=None)``,
    which happens only when no pool item can fill it (or a picked modular
    item takes it). A matchup without equipment lines has no loadout actions.
    Over 60 cards in CC marks a fat deck; nothing is fat in SAGE.

    Raises:
        FabraryDeckError: a line naming neither a deck card nor loadout
            equipment, a cut below the main equipment's copies, or an add
            beyond the sideboard's.
        ValueError: a ``choice`` that is not a fitting sub-multiset of the
            pool.

    """
    cards, default = deck.cards, deck.default
    errors: list[str] = []
    deck_deltas, pool_deltas = _split_lines(matchup, cards, errors)
    pool = _pool(matchup.name, pool_deltas, deck.decklist, errors)
    if errors:
        raise FabraryDeckError(errors)
    actions: list[Action] = []
    if (swap := _swap(deck_deltas)) is not None:
        actions.append(swap)
    if pool_deltas:
        hero = deck.decklist.hero
        if choice is not None:
            loadout = _answered(matchup.name, pool, choice, cards, hero)
        else:
            found = _pool_loadout(pool, +pool_deltas, default, cards, hero)
            if isinstance(found, NeedsChoice):
                return LoadoutQuestion(matchup.name, found.options, found.fixed)
            loadout = found
        actions.extend(_loadout_actions(loadout, default))
    cc = deck.fmt is Format.CC
    fat = cc and matchup.deck_size > rules_for(Format.CC).min_match_deck
    return MatchupDraft(
        name=matchup.name,
        actions=tuple(actions),
        turn_order=matchup.turn_order.preference,
        full_note=matchup.note,
        fat_deck=fat,
    )
