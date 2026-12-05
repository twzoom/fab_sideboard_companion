"""Causes of a sync, dual resolution and attribution (spec "Change handling").

Pure functions over ``engine.deck_resolution.DeckInputs``: nothing is read from
or written to the store. ``old`` are the last approved inputs, ``new`` the same
deck with the synced decklist (and its format, loadout choice and left-out
Errors). A sync changes nothing else, and both are read with the same card data.

* ``classify`` splits the decklist and loadout choice changes into ``Cause`` s,
  at most one per kind and card. Their ``deltas`` add up to the whole change.
* ``apply_causes`` / ``undo_causes`` apply some causes to inputs (or take them
  out again). Any set of causes gives a valid decklist.
* ``analyze`` resolves every matchup against both states. A matchup is
  reviewed when its match deck or loadout differs (flags alone never count).
  A cause lists the reviewed matchups it changes when applied alone to the old
  state; a matchup no cause changes alone is listed under each cause whose
  removal from the new state changes it, and if there is none, under every
  cause.

Kinds (``CauseKind``):

* ``MOVED``: copies moved between ``main`` and ``side_cards``.
* ``ADDED``, ``CUT``, ``COUNT_CHANGED``: the ``main`` change a move does not
  explain, by whether the card was in ``main`` before and after.
* ``LOADOUT``: one cause for every ``default_loadout`` (main-deck equipment)
  change, the ``side_equipment`` side of equipment moves and a changed saved
  loadout choice. One bundle, so no partial state needs a new choice.
* ``SIDEBOARD``: the other sideboard changes, and Demi-Heroes.
* ``ILLEGAL`` (Follow only): changes outside ``LOADOUT`` that remove (cut,
  reduce or move out of ``main``) a card not legal or banned in the new format,
  or reduce a restricted card that was over its limit.

Rankings: every state is resolved with the stored tags synced to the OLD
decklist, so cards joining in the sync go to the bottom (also with stale stored
rankings) and a restored cut card keeps its rank. Syncing them to a new or
partial decklist instead would sort joining cards among old ones.
"""

from collections import Counter
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import TYPE_CHECKING

from fab_sideboard_companion.changes.diff import diff
from fab_sideboard_companion.domain.decklist import DeckList, DeckZone
from fab_sideboard_companion.domain.enums import Choice
from fab_sideboard_companion.engine.deck_resolution import resolve_deck, sync_tags
from fab_sideboard_companion.formats.validate import legality_flags, restricted_flags

if TYPE_CHECKING:
    import datetime as dt
    from collections.abc import Iterable, Mapping

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.changes.diff import CardChange
    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.domain.enums import Format
    from fab_sideboard_companion.domain.tags import DeckTags
    from fab_sideboard_companion.engine.deck_resolution import (
        DeckInputs,
        MatchupResult,
    )


class CauseKind(StrEnum):
    """What kind of change a cause is (see the module docstring)."""

    LOADOUT = "loadout"
    MOVED = "moved"
    ADDED = "added"
    CUT = "cut"
    COUNT_CHANGED = "count_changed"
    SIDEBOARD = "sideboard"
    ILLEGAL = "illegal"


DEFAULT_CHOICES: Mapping[CauseKind, Choice] = {
    CauseKind.LOADOUT: Choice.FOLLOW,
    CauseKind.MOVED: Choice.PRESERVE,
    CauseKind.ADDED: Choice.FOLLOW,
    CauseKind.CUT: Choice.FOLLOW,
    CauseKind.COUNT_CHANGED: Choice.FOLLOW,
    CauseKind.SIDEBOARD: Choice.PRESERVE,
    CauseKind.ILLEGAL: Choice.FOLLOW,
}
"""The spec's default choice per kind."""

_KIND_ORDER: dict[CauseKind, int] = {kind: i for i, kind in enumerate(CauseKind)}
_ZONE_ORDER: dict[DeckZone, int] = {zone: i for i, zone in enumerate(DeckZone)}

type FrozenLoadoutChoice = frozenset[tuple[CardKey, int]] | None


def allowed_choices(kind: CauseKind) -> tuple[Choice, ...]:
    """Return the choices a cause of ``kind`` offers."""
    if kind is CauseKind.ILLEGAL:
        return (Choice.FOLLOW,)
    return (Choice.FOLLOW, Choice.PRESERVE)


@dataclass(frozen=True, slots=True)
class ZoneDelta:
    """``delta`` copies of ``key`` added to ``zone`` (negative: removed)."""

    key: CardKey
    zone: DeckZone
    delta: int


@dataclass(frozen=True, slots=True)
class LoadoutChoiceChange:
    """The saved default loadout choice before and after (``None``: none saved)."""

    before: FrozenLoadoutChoice
    after: FrozenLoadoutChoice


@dataclass(frozen=True, slots=True)
class Cause:
    """One cause: it can be applied on its own.

    ``key`` is the card, ``None`` only for ``LOADOUT`` (which covers several).
    ``deltas`` are sorted by key, then zone; a ``LOADOUT`` cause that only
    changes the saved choice has none.
    """

    kind: CauseKind
    key: CardKey | None
    deltas: tuple[ZoneDelta, ...]
    loadout_choice: LoadoutChoiceChange | None = None

    @property
    def default_choice(self) -> Choice:
        """The spec's default choice."""
        return DEFAULT_CHOICES[self.kind]

    @property
    def choices(self) -> tuple[Choice, ...]:
        """The choices offered."""
        return allowed_choices(self.kind)


@dataclass(frozen=True, slots=True)
class MatchupChange:
    """One matchup resolved before and after a change."""

    before: MatchupResult
    after: MatchupResult


@dataclass(frozen=True, slots=True)
class CauseEffect:
    """A cause and the reviewed matchups it affects.

    Which states ``before`` and ``after`` are depends on how the matchup was
    attributed: old and old plus the cause; else new minus the cause and new;
    else (no cause found) old and new.
    """

    cause: Cause
    matchups: tuple[MatchupChange, ...]


@dataclass(frozen=True, slots=True)
class ReviewAnalysis:
    """What a sync review shows.

    ``causes`` lists every cause, also those that affect no matchup;
    ``reviewed`` the matchups whose match deck or loadout differ, old against
    new, in the inputs' order. ``tags`` are the new state's synced tags: save
    them with the sync, so later resolution matches the reviewed ``after``.
    """

    causes: tuple[CauseEffect, ...]
    reviewed: tuple[MatchupChange, ...]
    tags: DeckTags

    @property
    def needs_review(self) -> bool:
        """Whether any matchup changes (otherwise the sync skips the review)."""
        return bool(self.reviewed)


def _frozen_choice(choice: Mapping[CardKey, int] | None) -> FrozenLoadoutChoice:
    return None if choice is None else frozenset(choice.items())


def _main_kind(change: CardChange) -> CauseKind:
    for count in change.zones:
        if count.zone is DeckZone.MAIN and count.before and count.after:
            return CauseKind.COUNT_CHANGED
        if count.zone is DeckZone.MAIN and count.after:
            return CauseKind.ADDED
    return CauseKind.CUT


def _split(change: CardChange) -> dict[CauseKind, Counter[DeckZone]]:
    """Return the key's zone deltas per kind, before the legality check."""
    parts: dict[CauseKind, Counter[DeckZone]] = {}

    def add(kind: CauseKind, zone: DeckZone, delta: int) -> None:
        parts.setdefault(kind, Counter())[zone] += delta

    for move in change.moves:
        loadout = DeckZone.DEFAULT_LOADOUT in (move.source, move.target)
        kind = CauseKind.LOADOUT if loadout else CauseKind.MOVED
        add(kind, move.source, -move.count)
        add(kind, move.target, move.count)
    for zone, delta in change.residual:
        if zone is DeckZone.MAIN:
            add(_main_kind(change), zone, delta)
        elif zone is DeckZone.DEFAULT_LOADOUT:
            add(CauseKind.LOADOUT, zone, delta)
        else:
            add(CauseKind.SIDEBOARD, zone, delta)
    return parts


def _over_restriction(
    key: CardKey, decklist: DeckList, cards: CardDatabase, fmt: Format
) -> bool:
    """Whether ``key`` is restricted and its name has too many copies."""
    if not cards.get(key).restricted.get(fmt, False):
        return False
    named = [k for k in decklist.card_keys if k.name == key.name]
    counts = {k: decklist.total_copies(k) for k in named}
    return bool(restricted_flags(counts, {k: cards.get(k) for k in named}, fmt))


def _mark_illegal(
    parts: dict[CauseKind, Counter[DeckZone]],
    key: CardKey,
    old: DeckInputs,
    new: DeckInputs,
    cards: CardDatabase,
) -> None:
    """Merge the parts that remove an illegal card into one ``ILLEGAL`` part."""
    illegal = bool(legality_flags(cards.get(key), new.format))
    restricted = _over_restriction(key, old.decklist, cards, new.format)
    merged: Counter[DeckZone] = Counter()
    for kind, deltas in list(parts.items()):
        if kind is CauseKind.LOADOUT:
            continue
        reduces = sum(deltas.values()) < 0
        leaves_main = deltas[DeckZone.MAIN] < 0
        if (illegal and (reduces or leaves_main)) or (restricted and reduces):
            merged.update(parts.pop(kind))  # ``update`` keeps negative deltas
    if merged:
        parts[CauseKind.ILLEGAL] = merged


def _zone_deltas(key: CardKey, deltas: Counter[DeckZone]) -> list[ZoneDelta]:
    ordered = sorted(deltas.items(), key=lambda item: _ZONE_ORDER[item[0]])
    return [ZoneDelta(key, zone, delta) for zone, delta in ordered if delta]


def classify(
    old: DeckInputs, new: DeckInputs, cards: CardDatabase
) -> tuple[Cause, ...]:
    """Return the causes from ``old`` to ``new``.

    The ``LOADOUT`` cause comes first, then the others by card, then kind.
    Legality is judged in ``new.format``.

    Raises:
        UnknownCardError: a changed card is missing from ``cards``.

    """
    causes: list[Cause] = []
    loadout: list[ZoneDelta] = []
    for change in diff(old.decklist, new.decklist).changes:
        parts = _split(change)
        _mark_illegal(parts, change.key, old, new, cards)
        loadout += _zone_deltas(change.key, parts.pop(CauseKind.LOADOUT, Counter()))
        causes.extend(
            Cause(kind, change.key, tuple(_zone_deltas(change.key, parts[kind])))
            for kind in sorted(parts, key=_KIND_ORDER.__getitem__)
        )
    before = _frozen_choice(old.loadout_choice)
    after = _frozen_choice(new.loadout_choice)
    choice = None if before == after else LoadoutChoiceChange(before, after)
    if loadout or choice is not None:
        causes.insert(0, Cause(CauseKind.LOADOUT, None, tuple(loadout), choice))
    return tuple(causes)


def _changed(
    inputs: DeckInputs, causes: Iterable[Cause], cards: CardDatabase, sign: int
) -> DeckInputs:
    decklist = inputs.decklist
    zones: dict[DeckZone, Counter[CardKey]] = {
        DeckZone.MAIN: decklist.main,
        DeckZone.DEFAULT_LOADOUT: decklist.default_loadout,
        DeckZone.SIDE_CARDS: decklist.side_cards,
        DeckZone.SIDE_EQUIPMENT: decklist.side_equipment,
        DeckZone.DEMI_HEROES: decklist.demi_heroes,
    }
    choice = inputs.loadout_choice
    for cause in causes:
        for delta in cause.deltas:
            zones[delta.zone][delta.key] += sign * delta.delta
        if cause.loadout_choice is not None:
            change = cause.loadout_choice
            chosen = change.after if sign > 0 else change.before
            choice = None if chosen is None else Counter(dict(chosen))
    for zone, counts in zones.items():
        negative = sorted(key for key, count in counts.items() if count < 0)
        if negative:
            msg = f"{zone}: the causes leave a negative count of {negative}"
            raise ValueError(msg)
    built = DeckList(
        decklist.hero,
        cards,
        main=+zones[DeckZone.MAIN],
        default_loadout=+zones[DeckZone.DEFAULT_LOADOUT],
        side_cards=+zones[DeckZone.SIDE_CARDS],
        side_equipment=+zones[DeckZone.SIDE_EQUIPMENT],
        demi_heroes=+zones[DeckZone.DEMI_HEROES],
    )
    return replace(inputs, decklist=built, loadout_choice=choice)


def apply_causes(
    inputs: DeckInputs, causes: Iterable[Cause], cards: CardDatabase
) -> DeckInputs:
    """Return ``inputs`` (the old state, or part of the way) with ``causes`` applied.

    Only the decklist and the loadout choice change.

    Raises:
        ValueError: a count would turn negative (the causes don't fit ``inputs``).

    """
    return _changed(inputs, causes, cards, 1)


def undo_causes(
    inputs: DeckInputs, causes: Iterable[Cause], cards: CardDatabase
) -> DeckInputs:
    """Return ``inputs`` (the new state) with ``causes`` taken out again.

    Raises like ``apply_causes``.
    """
    return _changed(inputs, causes, cards, -1)


def _differs(first: MatchupResult, second: MatchupResult) -> bool:
    a, b = first.resolved.config, second.resolved.config
    return a.match_deck != b.match_deck or a.loadout != b.loadout


def _check_same_deck(old: DeckInputs, new: DeckInputs) -> None:
    same = {
        "deck": old.deck_id == new.deck_id,
        "hero": old.decklist.hero == new.decklist.hero,
        "tags": old.tags == new.tags,
        "rules": old.rules == new.rules,
        "matchups": old.matchups == new.matchups,
    }
    differing = [name for name, equal in same.items() if not equal]
    if differing:
        msg = f"A sync changes only the decklist; these differ: {', '.join(differing)}"
        raise ValueError(msg)


@dataclass(frozen=True, slots=True)
class _Review:
    """The reviewed matchups, with what resolving a partial state needs."""

    reviewed: tuple[MatchupChange, ...]
    new: DeckInputs
    cards: CardDatabase
    today: dt.date

    def resolve(self, state: DeckInputs, indexes: list[int]) -> list[MatchupResult]:
        """Resolve the reviewed matchups ``indexes`` in the partial ``state``.

        Partial states take the new format.
        """
        matchups = tuple(self.reviewed[i].before.matchup for i in indexes)
        state = replace(state, matchups=matchups, format=self.new.format)
        return resolve_deck(state, self.cards, today=self.today)


type _Found = dict[int, MatchupChange]
"""One cause's affected matchups by their index in ``reviewed``."""


def _by_applying(review: _Review, old: DeckInputs, cause: Cause) -> _Found:
    """Return the matchups ``cause`` alone changes in the old state."""
    everyone = list(range(len(review.reviewed)))
    if not everyone:
        return {}
    state = apply_causes(old, [cause], review.cards)
    return {
        i: MatchupChange(review.reviewed[i].before, after)
        for i, after in zip(everyone, review.resolve(state, everyone), strict=True)
        if _differs(review.reviewed[i].before, after)
    }


def _by_removing(review: _Review, cause: Cause, indexes: list[int]) -> _Found:
    """Return the matchups of ``indexes`` that change without ``cause``."""
    if not indexes:
        return {}
    state = undo_causes(review.new, [cause], review.cards)
    return {
        i: MatchupChange(before, review.reviewed[i].after)
        for i, before in zip(indexes, review.resolve(state, indexes), strict=True)
        if _differs(before, review.reviewed[i].after)
    }


def _unmapped(review: _Review, found: list[_Found]) -> list[int]:
    return [
        i
        for i in range(len(review.reviewed))
        if not any(i in effects for effects in found)
    ]


def _attribute(
    review: _Review, old: DeckInputs, causes: tuple[Cause, ...]
) -> tuple[CauseEffect, ...]:
    """Map the causes to the reviewed matchups (see the module docstring)."""
    found = [_by_applying(review, old, cause) for cause in causes]
    unmapped = _unmapped(review, found)
    for effects, cause in zip(found, causes, strict=True):
        effects.update(_by_removing(review, cause, unmapped))
    for i in _unmapped(review, found):
        for effects in found:
            effects[i] = review.reviewed[i]
    return tuple(
        CauseEffect(cause, tuple(effects[i] for i in sorted(effects)))
        for cause, effects in zip(causes, found, strict=True)
    )


def analyze(
    old: DeckInputs, new: DeckInputs, cards: CardDatabase, *, today: dt.date
) -> ReviewAnalysis:
    """Resolve both states and map the causes to the matchups that change.

    Raises:
        ValueError: the deck, hero, tags, rules or matchups of ``old`` and
            ``new`` differ.
        LoadoutChoiceNeededError: the old or new default loadout needs a choice.
        UnknownCardError: a decklist card is missing from ``cards``.

    """
    _check_same_deck(old, new)
    base = sync_tags(old.tags, old.decklist, cards)
    old, new = replace(old, tags=base), replace(new, tags=base)
    reviewed = tuple(
        MatchupChange(before, after)
        for before, after in zip(
            resolve_deck(old, cards, today=today),
            resolve_deck(new, cards, today=today),
            strict=True,
        )
        if _differs(before, after)
    )
    causes = classify(old, new, cards)
    return ReviewAnalysis(
        causes=_attribute(_Review(reviewed, new, cards, today), old, causes),
        reviewed=reviewed,
        tags=sync_tags(base, new.decklist, cards),
    )
