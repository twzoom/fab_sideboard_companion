"""Fabrary matchups to heroes: which matchup names name one hero (``docs/fabrary.md``).

Fabrary's matchup names are free text ("Betsy", "Aggro", "Cindra First",
"Mario: Anthony"). A name maps to a plan when it starts with the full name,
nickname or short name of exactly one of the given heroes (the format's legal
heroes), else with one of their classes or talents, and the rest reads as a
plan as written: nothing, a turn-order word or a custom variant's name
(``map_matchup_names``); every other name is asked (owner decisions). Names
are compared with ``cards.names.loose_name``. Questions and answers are keyed
by the matchup's index in the PDF; names are only labels.

``draft_matchup`` turns one resolved matchup (``ImportedDeck.matchups``)
into a hero-agnostic draft: one concrete swap for the deck-card lines and
loadout actions for the equipment and weapon lines. Those lines change the
matchup's equipment pool (the main equipment plus adds minus cuts), not what
is worn: the pool's loadout is derived as the default loadout is, and only
its differences from the default loadout become actions.
"""

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import TYPE_CHECKING

from fab_sideboard_companion.cards.names import loose_name
from fab_sideboard_companion.domain.cards import CardKey, type_targets
from fab_sideboard_companion.domain.enums import EquipZone, Format, PlanKind
from fab_sideboard_companion.domain.loadout import (
    DerivedLoadout,
    LoadoutConflict,
    NeedsChoice,
    choice_conflicts,
    derive_default,
    maximal_selections,
)
from fab_sideboard_companion.domain.matchup import (
    MAX_VARIANT_NAME_LENGTH,
    Matchup,
    PlanKey,
    variant_name_problem,
)
from fab_sideboard_companion.domain.rules import (
    MAX_NAME_LENGTH,
    ConcreteSwap,
    HandsChange,
    HeroScope,
    ModularChange,
    Rule,
    ZoneChange,
)
from fab_sideboard_companion.domain.tags import TURN_ORDER_TAGS
from fab_sideboard_companion.domain.targets import Target, TargetKind
from fab_sideboard_companion.formats.rules import rules_for
from fab_sideboard_companion.importers.fabrary.deck import FabraryDeckError

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Iterable, Iterator, Sequence

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.cards import Card
    from fab_sideboard_companion.domain.decklist import DeckList
    from fab_sideboard_companion.domain.enums import TurnOrder
    from fab_sideboard_companion.domain.hero_names import HeroNicknames
    from fab_sideboard_companion.domain.loadout import Loadout, LoadoutChoice
    from fab_sideboard_companion.domain.rules import Action
    from fab_sideboard_companion.importers.fabrary.pdf import (
        FabraryMatchup,
        MatchupChange,
    )


@dataclass(frozen=True, slots=True)
class HeroMapping:
    """Matchup names split into mapped and asked ones, by input index.

    ``mapped`` holds ``(index, plan)`` pairs (a plan's hero may be a class or
    talent target key), ``unmapped`` the indexes of the names the user has to
    pick heroes for (or skip); both in input order. ``shared`` holds
    ``(index, plan)`` for the unmapped names that reach a plan another name
    reaches too, so a picker can preselect it.
    """

    mapped: tuple[tuple[int, PlanKey], ...] = ()
    unmapped: tuple[int, ...] = ()
    shared: tuple[tuple[int, PlanKey], ...] = ()


def moniker(hero_name: str) -> str:
    """Return a hero's moniker: the name before the first comma, else the whole name.

    The first source of ``cards.mapping.hero_monikers`` ("Scurv, Stowaway" has
    "Scurv"; "Dorinthea Ironsong" is used whole).
    """
    return hero_name.split(",", 1)[0]


def short_names(hero_name: str) -> frozenset[str]:
    """Return the short names a matchup may use for a hero (owner decision).

    The moniker (``moniker``) and its first word: "Zyggy Starlight" gives
    "Zyggy Starlight" and "Zyggy"; "Betsy, Skin in the Game" gives "Betsy".
    """
    short = moniker(hero_name)
    words = short.split()
    return frozenset({short, words[0]} if words else {short})


def _only(keys: set[CardKey] | None) -> CardKey | None:
    """Return the one key of ``keys``; ``None`` for none or several."""
    if keys is None or len(keys) != 1:
        return None
    (key,) = keys
    return key


def map_matchup_names(
    names: Sequence[str],
    heroes: Sequence[Card],
    *,
    nicknames: HeroNicknames,
) -> HeroMapping:
    """Map matchup names to plans (``read_plan``), each plan by one name only.

    Names reaching the same plan (two matchups for one plan, or the same name
    twice) are all unmapped, so the user decides between them; names reaching
    different plans of one hero ("Cindra First", "Cindra 2nd") all map.
    """
    found = [read_plan(name, heroes, nicknames=nicknames) for name in names]
    reached = Counter(plan.slot for plan in found if plan is not None)
    mapped = tuple(
        (index, plan)
        for index, plan in enumerate(found)
        if plan is not None and reached[plan.slot] == 1
    )
    taken = {index for index, _ in mapped}
    unmapped = tuple(index for index in range(len(names)) if index not in taken)
    shared = tuple(
        (index, plan)
        for index, plan in enumerate(found)
        if plan is not None and reached[plan.slot] > 1
    )
    return HeroMapping(mapped=mapped, unmapped=unmapped, shared=shared)


class ListProblem(StrEnum):
    """Why a hero a name lists can't be preselected."""

    SHARED = "shared"
    """A short name several heroes legal in the format have."""
    ILLEGAL = "illegal"
    """Only heroes not legal in the format have the name."""


@dataclass(frozen=True, slots=True)
class ListedHero:
    """One hero a matchup name lists: its ``hero``, else why there is none.

    ``text`` is the hero's full name when one card is meant, else the short
    name as written.
    """

    text: str
    hero: CardKey | None = None
    problem: ListProblem | None = None
    candidates: tuple[CardKey, ...] = ()
    """The legal heroes sharing the short name (``SHARED`` only), sorted."""


@dataclass(frozen=True, slots=True)
class PlanGuess:
    """What a matchup name suggests: its heroes (none: ``()``) and which plan."""

    heroes: tuple[CardKey, ...] = ()
    kind: PlanKind = PlanKind.PLAIN
    name: str = ""
    """A custom variant's name."""
    listed: tuple[ListedHero, ...] = ()
    """The heroes of a name that lists several, in its order, each once; for a
    name starting with a short name several legal heroes share, that one
    (``SHARED``); ``()`` for any other name."""
    exact: bool = True
    """Whether the plan reads the rest of the name as written: nothing, a
    plan word or a whole custom name (never cut, never dropped)."""
    name_guess: str = ""
    """What a custom variant's name field starts with (owner decision): the
    words after the heroes, else the whole name, cut to the longest allowed
    length; "" when neither can name a variant."""


_PLAN_WORDS = {
    "": PlanKind.PLAIN,
    "matchup": PlanKind.PLAIN,
    "first": PlanKind.FIRST,
    "1st": PlanKind.FIRST,
    "going first": PlanKind.FIRST,
    "go first": PlanKind.FIRST,
    "going 1st": PlanKind.FIRST,
    "go 1st": PlanKind.FIRST,
    "second": PlanKind.SECOND,
    "2nd": PlanKind.SECOND,
    "going second": PlanKind.SECOND,
    "go second": PlanKind.SECOND,
    "going 2nd": PlanKind.SECOND,
    "go 2nd": PlanKind.SECOND,
}
_SEPARATORS = " -\N{EN DASH}\N{EM DASH}:,;/|."
_JOINER = r"(?:\s*(?:,|&|/|\+|\band\b))+\s*"
_JOINERS = re.compile(_JOINER, re.IGNORECASE)
"""What joins the heroes of a list, repeated as in "Fai, Cindra, and Dash"."""
_TRAILING_JOINERS = re.compile(_JOINER + "$", re.IGNORECASE)


def _unbracketed(text: str) -> str:
    """Return ``text`` without the separators and brackets around it."""
    text = text.strip(_SEPARATORS)
    for opening, closing in ("()", "[]"):
        inner = text[1:-1]
        pair = text.startswith(opening) and text.endswith(closing)
        if pair and opening not in inner and closing not in inner:
            return inner.strip(_SEPARATORS)
    return text


_ARCHETYPES = ("Aggro", "Fatigue", "Midrange")
"""Fabrary's archetype names, offered as new opponent tags."""


@dataclass(frozen=True, slots=True)
class TargetGuess:
    """The target a matchup name stands for, and which plan against it.

    ``name_guess`` is as ``PlanGuess.name_guess``, with the words after the
    target.
    """

    target: Target
    kind: PlanKind = PlanKind.PLAIN
    name_guess: str = ""


def _plan_starts(name: str) -> list[tuple[str, PlanKind]]:
    """Return the ways to read ``name`` as a name and a plan word, longest first."""
    found = [(name, PlanKind.PLAIN)]
    for end in range(len(name) - 1, 0, -1):
        if name[end].isalnum():
            continue
        rest = " ".join(_unbracketed(name[end:]).split()).casefold()
        kind = _PLAN_WORDS.get(rest)
        if kind is not None:
            found.append((name[:end].strip(_SEPARATORS), kind))
    return found


def _named_target(
    name: str, types: Sequence[Target], tags: Collection[str]
) -> Target | None:
    typed = [t for t in types if loose_name(t.title) == loose_name(name)]
    if typed:
        return typed[0]
    if name in tags:
        return Target(TargetKind.TAG, name)
    alike = [tag for tag in tags if tag.casefold() == name.casefold()]
    if alike:
        return Target(TargetKind.TAG, alike[0]) if len(alike) == 1 else None
    archetypes = [a for a in _ARCHETYPES if a.casefold() == name.casefold()]
    return Target(TargetKind.TAG, archetypes[0]) if archetypes else None


def suggest_target(
    name: str, heroes: Sequence[Card], tags: Collection[str]
) -> TargetGuess | None:
    """Guess the class, talent or tag target of a name such as "Aggro??? first".

    Question marks are ignored (Fabrary's archetype names carry them). The name
    must be a class or talent of ``heroes`` (Essence included), else one of the
    deck's opponent ``tags`` (as spelled, else the only one differing in case),
    else Fabrary's "Aggro", "Fatigue" or "Midrange" (a new tag), alone or
    followed by a plan word ("first", "2nd", ...). The built-in turn-order tags
    are never guessed. It never raises.
    """
    text = " ".join(name.replace("?", "").split())
    if not text:
        return None
    types = type_targets(heroes)
    own = [tag for tag in tags if tag not in TURN_ORDER_TAGS]
    for start, kind in _plan_starts(text):
        target = _named_target(start, types, own)
        if target is not None:
            rest = _unbracketed(text[len(start) :]) if text.startswith(start) else ""
            return TargetGuess(target, kind, _name_guess(text, rest))
    return None


_JUNK = "'\N{RIGHT SINGLE QUOTATION MARK}?!"


def _variant_name(text: str) -> str:
    """Return ``text`` cut to a variant name's length; "" when it can't name one."""
    custom = text[:MAX_VARIANT_NAME_LENGTH].strip(_SEPARATORS)
    return "" if variant_name_problem(custom) is not None else custom


@dataclass(frozen=True, slots=True)
class _Reading:
    """The plan the words after the heroes stand for (``PlanGuess`` fields)."""

    kind: PlanKind
    name: str = ""
    exact: bool = True


def _plan_of(rest: str) -> _Reading:
    """Return the plan the words ``rest`` stand for, and a custom variant's name.

    A name too long is cut; one that can't name a variant gives the plain
    plan. Either way the reading is not ``exact``.
    """
    kind = _PLAN_WORDS.get(" ".join(rest.split()).casefold())
    if kind is not None:
        return _Reading(kind)
    custom = _variant_name(rest)
    if not custom:
        return _Reading(PlanKind.PLAIN, exact=False)
    junk = custom[0] in _JUNK or custom[-1] in _JUNK  # "'s deck", "first?"
    return _Reading(PlanKind.CUSTOM, custom, exact=custom == rest and not junk)


def _name_guess(name: str, rest: str) -> str:
    """Return the custom name a question starts with (``PlanGuess.name_guess``)."""
    return _variant_name(rest) or _variant_name(name.strip(_SEPARATORS))


def _name_ends(name: str, start: int) -> Iterator[int]:
    """Yield the word boundaries of ``name`` after ``start``, the last first."""
    for end in range(len(name), start, -1):
        if end == len(name) or not name[end].isalnum():
            yield end


@dataclass(frozen=True, slots=True)
class _HeroNames:
    """Heroes by loosely compared full name, nickname and short name."""

    full: dict[str, set[CardKey]]
    nick: dict[str, set[CardKey]]
    short: dict[str, set[CardKey]]

    @classmethod
    def of(cls, heroes: Iterable[Card], nicknames: HeroNicknames) -> _HeroNames:
        full: defaultdict[str, set[CardKey]] = defaultdict(set)
        nick: defaultdict[str, set[CardKey]] = defaultdict(set)
        short: defaultdict[str, set[CardKey]] = defaultdict(set)
        for hero in heroes:
            full[loose_name(hero.key.name)].add(hero.key)
            if (nickname := nicknames.nickname(hero.key.name)) is not None:
                nick[loose_name(nickname)].add(hero.key)
            for known in short_names(hero.key.name):
                short[loose_name(known)].add(hero.key)
        return cls(dict(full), dict(nick), dict(short))

    def get(self, loose: str) -> set[CardKey]:
        """Return the heroes with this full name, else nickname, else short name."""
        return (
            self.full.get(loose)
            or self.nick.get(loose)
            or self.short.get(loose)
            or set()
        )


def _listed_at(
    name: str, start: int, legal: _HeroNames, every: _HeroNames
) -> tuple[int, ListedHero] | None:
    """Return the longest hero name at ``start`` of a list, and where it ends.

    The article "The" alone is no hero here, though it is the first word of
    "The Librarian": "Dorinthea, the wide version" lists one hero.
    """
    for end in _name_ends(name, start):
        written = name[start:end]
        loose = loose_name(written)
        if loose == "the":
            continue
        text = written.strip(_SEPARATORS + "'\"")
        if keys := legal.get(loose):
            if key := _only(keys):
                return end, ListedHero(key.name, key)
            return end, ListedHero(
                text, problem=ListProblem.SHARED, candidates=tuple(sorted(keys))
            )
        if keys := every.get(loose):
            key = _only(keys)
            return end, ListedHero(
                key.name if key else text, problem=ListProblem.ILLEGAL
            )
    return None


def _without_joiners(text: str) -> str:
    """Return ``text`` without separators and joiners around it, then unbracketed."""
    while True:
        trimmed = text.strip(_SEPARATORS)
        if leading := _JOINERS.match(trimmed):
            trimmed = trimmed[leading.end() :]
        trimmed = _TRAILING_JOINERS.sub("", trimmed)
        if trimmed == text:
            return _unbracketed(text)
        text = trimmed


_SMALLEST_LIST = 2


def _suggest_list(name: str, legal: _HeroNames, known: _HeroNames) -> PlanGuess | None:
    """Guess from a name starting with a list of heroes; ``None`` without one."""
    mentions: list[ListedHero] = []
    start = end = 0
    while found := _listed_at(name, start, legal, known):
        end, mention = found
        mentions.append(mention)
        joiners = _JOINERS.match(name, end)
        if joiners is None:
            break
        start = joiners.end()
    if len(mentions) < _SMALLEST_LIST:
        return None
    once: dict[tuple[CardKey | None, ListProblem | None, str], ListedHero] = {}
    for item in mentions:  # "arakni and Arakni" is one hero
        once.setdefault((item.hero, item.problem, loose_name(item.text)), item)
    listed = tuple(once.values())
    rest = _without_joiners(name[end:])
    reading = _plan_of(rest)
    picked = tuple(item.hero for item in listed if item.hero is not None)
    return PlanGuess(
        picked,
        reading.kind,
        reading.name,
        listed,
        exact=reading.exact,
        name_guess=_name_guess(name, rest),
    )


def suggest_plan(
    name: str,
    heroes: Sequence[Card],
    every: Sequence[Card] = (),
    *,
    nicknames: HeroNicknames,
) -> PlanGuess:
    """Guess the heroes and plan of a matchup name such as "Cindra First".

    ``heroes`` are the ones legal in the deck's format. The name must start
    with a full name, nickname or short name (``short_names``) of them, ending
    at a word boundary; the longest such start counts, a full name before a
    nickname before a short name. A start several of them have gives no hero
    and lists that name (``ListProblem.SHARED``, with the candidates). The
    rest picks the plan: nothing (or "matchup") the plain matchup,
    "first"/"second" (also "1st", "going first", ...) a built-in variant, else
    a custom variant named by it, cut to its longest allowed length.

    A name starting with several heroes joined by "and", "&", ",", "/" or "+"
    gives all of them (``PlanGuess.listed``), and the words after the list pick
    the plan. Each is the longest hero name there; a short name several of
    ``heroes`` share, or a name only heroes of ``every`` (all hero cards)
    have, is listed without a hero.
    """
    legal = _HeroNames.of(heroes, nicknames)
    if (
        guess := _suggest_list(name, legal, _HeroNames.of(every, nicknames))
    ) is not None:
        return guess
    for end in _name_ends(name, 0):
        written = name[:end]
        loose = loose_name(written)
        keys = legal.get(loose) if loose != "the" else None  # as in ``_listed_at``
        if not keys:
            continue
        rest = _unbracketed(name[end:])
        reading = _plan_of(rest)
        if key := _only(keys):
            found: tuple[CardKey, ...] = (key,)
            listed: tuple[ListedHero, ...] = ()
        else:
            text = written.strip(_SEPARATORS + "'\"")
            found = ()
            shared = ListedHero(
                text, problem=ListProblem.SHARED, candidates=tuple(sorted(keys))
            )
            listed = (shared,)
        return PlanGuess(
            found,
            reading.kind,
            reading.name,
            listed,
            exact=reading.exact,
            name_guess=_name_guess(name, rest),
        )
    return PlanGuess(name_guess=_name_guess(name, ""))


def _target_plan(name: str, heroes: Sequence[Card]) -> PlanKey | None:
    """Return the class or talent plan a name stands for as written, else ``None``.

    The name starts with a class or talent title of ``heroes`` (the longest),
    and the rest reads as a plan exactly (``_plan_of``).
    """
    titles = {loose_name(target.title): target for target in type_targets(heroes)}
    for end in _name_ends(name, 0):
        target = titles.get(loose_name(name[:end]))
        if target is None:
            continue
        reading = _plan_of(_unbracketed(name[end:]))
        if not reading.exact:
            return None
        return PlanKey(CardKey(target.name), reading.kind, reading.name)
    return None


def read_plan(
    name: str, heroes: Sequence[Card], *, nicknames: HeroNicknames
) -> PlanKey | None:
    """Return the plan a matchup name clearly stands for, else ``None``.

    One hero (``suggest_plan``, no list) whose rest reads exactly, else a
    class or talent of ``heroes`` whose rest reads exactly (owner decision).
    """
    guess = suggest_plan(name, heroes, nicknames=nicknames)
    if guess.listed or len(guess.heroes) > 1:
        return None
    if guess.heroes:
        if not guess.exact:
            return None
        return PlanKey(guess.heroes[0], guess.kind, guess.name)
    return _target_plan(name, heroes)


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
    ``turn_order`` is ``None`` for "No preference". ``note`` is the
    matchup's note.
    ``warnings`` are the lines imported with changes (owner decision), stored
    on the matchup as ``import_warnings``; ``name`` is stored as its
    ``fabrary_name`` (owner decision).
    """

    name: str
    actions: tuple[Action, ...]
    turn_order: TurnOrder | None
    note: str
    fat_deck: bool
    warnings: tuple[str, ...] = ()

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
        """Return the matchup for ``hero`` (source name kept)."""
        return Matchup(
            hero=hero,
            turn_order=self.turn_order,
            note=self.note,
            fat_deck=self.fat_deck,
            fabrary_name=self.name,
            import_warnings=self.warnings,
        )


@dataclass(frozen=True, slots=True)
class LoadoutQuestion:
    """The matchup's equipment pool has slot groups the import can't settle.

    ``conflicts`` are the pool's (as in ``NeedsChoice``); ``fixed`` holds what
    the import would wear outside them (the default's choice kept). Answer by
    calling ``draft_matchup`` again with ``choice``: the whole chosen pool
    loadout (a sub-multiset of the pool that fits the slots and picks at least
    one candidate of every conflict).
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
    return (
        Counter({key: delta for key, delta in deck.items() if delta}),
        Counter({key: delta for key, delta in pool.items() if delta}),
    )


def _line(key: CardKey, delta: int) -> str:
    return f"{'+' if delta > 0 else '-'}{abs(delta)}x {key}"


def _fit(
    deltas: Counter[CardKey],
    main: Counter[CardKey],
    side: Counter[CardKey],
    keys: frozenset[CardKey],
    warnings: list[str],
) -> Counter[CardKey]:
    """Return the net deltas cut down to what the decklist can do (owner decision).

    A card no longer in the decklist is left out; a cut of more copies than
    main has, or an add of more than the sideboard has, is reduced to that
    (left out at 0). Each change adds one message to ``warnings``.
    """
    fitted: Counter[CardKey] = Counter()
    for key, delta in deltas.items():
        line = _line(key, delta)
        if key not in keys:
            warnings.append(f"{line}: {key} is no longer in the decklist; left out")
            continue
        have, where = (main[key], "main") if delta < 0 else (side[key], "the sideboard")
        if abs(delta) <= have:
            fitted[key] = delta
        elif have == 0:
            warnings.append(f"{line}: {where} has no {key}; left out")
        else:
            fitted[key] = have if delta > 0 else -have
            verb = "adds" if delta > 0 else "cuts"
            warnings.append(f"{line}: {where} has only {have}; {verb} {have} instead")
    return fitted


def _swap(deltas: Counter[CardKey]) -> ConcreteSwap | None:
    outs = {key: -delta for key, delta in sorted(deltas.items()) if delta < 0}
    ins = {key: delta for key, delta in sorted(deltas.items()) if delta > 0}
    return ConcreteSwap.of(outs, ins) if outs or ins else None


def _pool(deltas: Counter[CardKey], decklist: DeckList) -> Counter[CardKey]:
    """Return the main equipment changed by the (fitted) equipment lines."""
    pool = Counter(decklist.default_loadout)
    for key, delta in deltas.items():
        pool[key] += delta
    return +pool


def _in_hands(card: Card) -> bool:
    return card.hand_use is not None


def _is_zoned(card: Card) -> bool:
    return card.hand_use is None and card.equip_zone is not None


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


@dataclass(slots=True)
class _Settler:
    """Settles the pool's loadout slot by slot.

    A slot keeps the default's item while it is in the pool; the matchup's
    added items come first; a slot is refilled from the pool only when the
    default's item was cut; a slot the default left empty stays empty unless
    an item was added for it. ``chosen`` collects what is worn; ``settled``
    turns false when a slot has two equal candidates (asked).
    """

    pool: Counter[CardKey]
    added: Counter[CardKey]
    default: Loadout
    cards: CardDatabase
    hero: CardKey
    chosen: Counter[CardKey] = field(default_factory=Counter)
    settled: bool = True

    def _keys(self, test: Callable[[Card], bool]) -> list[CardKey]:
        return sorted(key for key in self.pool if test(self.cards.get(key)))

    def zones(self) -> int:
        """Settle the zone slots; return how many stay free for modular items."""
        free = 0
        for zone in EquipZone:
            fits = self._keys(
                lambda card, z=zone: _is_zoned(card) and card.equip_zone is z
            )
            worn = self.default.zone(zone)
            if new := [key for key in fits if self.added[key]]:
                candidates = new
            elif worn is not None and self.pool[worn]:
                candidates = [worn]
            elif worn is not None:
                candidates = fits  # the default's item was cut: refill
            else:
                candidates = []
            if len(candidates) == 1:
                self.chosen[candidates[0]] += 1
            elif candidates:
                self.settled = False
            else:
                free += 1
        return free

    def modular(self, free: int) -> None:
        """Wear the added modular items, then the default's, in the free zones."""
        keys = self._keys(lambda card: not _is_zoned(card) and not _in_hands(card))
        new = Counter({key: self.pool[key] for key in keys if self.added[key]})
        kept = (
            Counter(
                {k: n for k, n in Counter(self.default.modular).items() if k not in new}
            )
            & self.pool
        )
        if new.total() > free:
            self.settled = False
            return
        self.chosen += new
        room = free - new.total()
        if kept.total() <= room:
            self.chosen += kept
        elif len(kept) == 1:
            (key,) = kept
            self.chosen[key] += room
        else:
            self.settled = False

    def hands(self) -> None:
        """Settle the hands as one set: keep, else added first, then the default's."""
        items = Counter({key: self.pool[key] for key in self._keys(_in_hands)})
        before = Counter(self.default.hands)
        kept = before & items
        new = Counter({key: items[key] for key in items if self.added[key]})
        if kept == before and not new:
            self.chosen += before
            return
        # Only a cut opens the hands to the pool's other items.
        base = items if kept != before else kept | new
        pick = _pick(maximal_selections(base, self.cards, self.hero), new, before)
        if pick is None:
            self.settled = False
        else:
            self.chosen += pick


def _pool_loadout(
    pool: Counter[CardKey],
    added: Counter[CardKey],
    default: Loadout,
    cards: CardDatabase,
    hero: CardKey,
) -> Loadout | LoadoutQuestion:
    """Settle the pool's loadout from the default (``_Settler``), else ask.

    The question's ``fixed`` holds what the import would wear outside the
    conflicts (the default's choice kept), so a picker can start from it.
    """
    settler = _Settler(pool, added, default, cards, hero)
    settler.modular(settler.zones())
    settler.hands()
    if settler.settled:
        derived = derive_default(pool, cards, hero, settler.chosen)
        if isinstance(derived, DerivedLoadout) and not derived.dropped:
            return derived.loadout
    match derive_default(pool, cards, hero):
        case NeedsChoice() as result:
            pass
        case _:  # a tie in a slot always means a conflict in the pool
            msg = "a slot tie without a conflict in the pool"
            raise AssertionError(msg)
    contested = {key for conflict in result.options for key in conflict.candidates}
    fixed = tuple(k for k in sorted(settler.chosen.elements()) if k not in contested)
    return LoadoutQuestion("", result.options, fixed)


def _answered(
    name: str,
    pool: Counter[CardKey],
    choice: LoadoutChoice,
    cards: CardDatabase,
    hero: CardKey,
) -> Loadout:
    """Return the loadout of an answer to a ``LoadoutQuestion``.

    The answer is the whole loadout: a sub-multiset of the pool that fits the
    slots and picks at least one candidate of every conflict of the pool
    (so an empty answer never settles a question).
    """
    chosen = Counter(choice)
    extra = chosen - pool
    if extra:
        listed = ", ".join(map(str, sorted(extra.elements())))
        msg = f"matchup {name!r}: the choice holds items not in its pool: {listed}"
        raise ValueError(msg)
    if choice_conflicts(chosen, cards, hero):
        msg = f"matchup {name!r}: the chosen loadout does not fit the slots"
        raise ValueError(msg)
    result = derive_default(pool, cards, hero)
    if isinstance(result, NeedsChoice):
        for conflict in result.options:
            if not any(chosen[key] for key in conflict.candidates):
                msg = (
                    f"matchup {name!r}: the choice picks nothing for {conflict.subject}"
                )
                raise ValueError(msg)
    derived = derive_default(pool, cards, hero, chosen)
    if isinstance(derived, DerivedLoadout):
        return derived.loadout
    msg = f"matchup {name!r}: the chosen loadout does not settle the pool"
    raise ValueError(msg)


def _loadout_actions(new: Loadout, default: Loadout) -> list[Action]:
    """Return the actions turning ``default`` into ``new``.

    Order: modular removals, zone changes in zone order, the
    hands, modular wears. Removing first keeps a zone change from pushing out
    a modular item that a later removal would then not find.
    """
    worn, before = Counter(new.modular), Counter(default.modular)
    actions: list[Action] = [
        ModularChange(item=key, wear=False, count=before[key] - worn[key])
        for key in sorted(before)
        if worn[key] < before[key]
    ]
    actions.extend(
        ZoneChange(zone=zone, item=new.zone(zone))
        for zone in EquipZone
        if new.zone(zone) != default.zone(zone)
    )
    if new.hands != default.hands:
        actions.append(HandsChange(items=new.hands))
    actions.extend(
        ModularChange(item=key, wear=True, count=worn[key])
        for key in sorted(worn)
        if worn[key] > before[key]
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
    plus adds minus cuts), and its loadout starts from ``deck.default`` (the
    deck's derived default, saved choice applied): a slot keeps the default's
    item while it is in the pool, added items come first, a slot whose item
    was cut is refilled from the pool, and a slot the default left empty
    stays empty unless an item was added for it; the hands follow the same
    rule as one set (owner decision). Two equal
    candidates give a ``LoadoutQuestion``. Only differences from the default
    become loadout actions; a zone left empty gets ``ZoneChange(item=None)``.
    A matchup without equipment lines has no loadout actions.
    Over 60 cards in CC marks a fat deck; nothing is fat in SAGE.

    A matchup that no longer fits the deck imports as far as it can (owner
    decision): on net deltas per card, a line naming a card not in the
    decklist is left out, and a cut beyond main or an add beyond the
    sideboard is reduced; each change is one message in ``warnings``.

    Raises:
        FabraryDeckError: a line naming neither a deck card nor loadout
            equipment.
        ValueError: a ``choice`` that is not a fitting sub-multiset of the
            pool.

    """
    cards, default = deck.cards, deck.default
    errors: list[str] = []
    deck_deltas, pool_deltas = _split_lines(matchup, cards, errors)
    if errors:
        raise FabraryDeckError(errors)
    decklist = deck.decklist
    keys = decklist.card_keys
    warnings: list[str] = []
    deck_deltas = _fit(deck_deltas, decklist.main, decklist.side_cards, keys, warnings)
    pool_deltas = _fit(
        pool_deltas, decklist.default_loadout, decklist.side_equipment, keys, warnings
    )
    pool = _pool(pool_deltas, decklist)
    actions: list[Action] = []
    if (swap := _swap(deck_deltas)) is not None:
        actions.append(swap)
    if pool_deltas:
        hero = deck.decklist.hero
        if choice is not None:
            loadout = _answered(matchup.name, pool, choice, cards, hero)
        else:
            found = _pool_loadout(pool, +pool_deltas, default, cards, hero)
            if isinstance(found, LoadoutQuestion):
                return replace(found, name=matchup.name)
            loadout = found
        actions.extend(_loadout_actions(loadout, default))
    rules = rules_for(deck.fmt)
    fat = rules.allows_fat_deck and matchup.deck_size > rules.min_match_deck
    return MatchupDraft(
        name=matchup.name,
        actions=tuple(actions),
        turn_order=matchup.turn_order.preference,
        note=matchup.note,
        fat_deck=fat,
        warnings=tuple(warnings),
    )
