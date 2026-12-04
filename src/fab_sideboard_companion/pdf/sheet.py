"""What one matchup block of the PDF prints (``MatchupSheet``), no rendering.

``build_sheets`` turns resolved matchups into sheets sorted by the printed hero
name (a ``HeroNamer``'s label, else the full name). Matchups
against a hero that is not legal (or banned) in the deck's format, or is gone
from the card data, are left out; ``left_out`` lists them with the reason.
Changes are the difference to the start configuration: card lines from the match
deck (deck equipment is a deck card), equipment lines from the loadout. Lines keep card keys, so the template formats pitch and draws icons.

Statistics (``TagStat``) follow the deck's statistic list: copies of the match
deck that have a tag, or the loadout's total of arcane barrier or spellvoid.
"""

from collections import Counter
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, TypedDict, Unpack

from fab_sideboard_companion.cards.database import UnknownCardError
from fab_sideboard_companion.domain.enums import MatchupStatus
from fab_sideboard_companion.domain.icons import icon_for
from fab_sideboard_companion.domain.loadout_totals import loadout_total
from fab_sideboard_companion.domain.tag_stats import is_total_stat, stat_label
from fab_sideboard_companion.domain.tags import KEYWORD
from fab_sideboard_companion.domain.targets import parse_target
from fab_sideboard_companion.engine.tags import inferred_tags
from fab_sideboard_companion.engine.validate import hero_legality_reason
from fab_sideboard_companion.formats.rules import rules_for

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.domain.enums import Format, TurnOrder
    from fab_sideboard_companion.domain.hero_names import HeroNamer
    from fab_sideboard_companion.engine.deck_resolution import MatchupResult


@dataclass(frozen=True, slots=True)
class SheetLine:
    """One changed card: how many copies, which card and its icon.

    ``icon`` is an icon name (``domain/icons.py``) for equipment, weapons and
    deck equipment, else ``""``.
    """

    count: int
    key: CardKey
    icon: str


@dataclass(frozen=True, slots=True)
class TagStat:
    """One statistic of a matchup.

    ``count`` copies of the match deck have ``tag``, ``percent`` of its size.
    ``percent`` None marks a loadout total: ``count`` is its number and
    ``unresolved_x`` how many unknown X come on top.
    """

    tag: str
    label: str
    count: int
    percent: int | None
    unresolved_x: int = 0


@dataclass(frozen=True, slots=True)
class MatchupSheet:
    """What one matchup block prints; the line tuples are sorted by card key.

    ``hero`` is the block's heading: the opponent hero's printed name, followed
    by the variant's name (see ``build_sheets``); ``marker`` is "class",
    "talent" or "tag" for a matchup target, else ``""``. ``preference`` marks a
    built-in variant: its ``turn_order`` is the one to prefer, not the one it
    is played in.

    ``deck_size`` is the match deck's size when it is printed, else ``None``:
    in CC for fat-deck matchups (marked so, or over 60 cards), in SAGE only
    when it isn't 40 (the fat-deck marker has no effect).
    """

    hero: str
    turn_order: TurnOrder
    cards_in: tuple[SheetLine, ...]
    cards_out: tuple[SheetLine, ...]
    equipment_in: tuple[SheetLine, ...]
    equipment_out: tuple[SheetLine, ...]
    note: str
    deck_size: int | None
    needs_attention: bool
    stats: tuple[TagStat, ...] = ()
    preference: bool = False
    marker: str = ""

    @property
    def has_changes(self) -> bool:
        """Whether any card or equipment comes in or goes out."""
        return bool(
            self.cards_in or self.cards_out or self.equipment_in or self.equipment_out
        )


def _lines(counts: Counter[CardKey], cards: CardDatabase) -> tuple[SheetLine, ...]:
    lines: list[SheetLine] = []
    for key, count in sorted(counts.items()):
        card = cards.get(key)
        has_icon = card.is_equipment or card.is_weapon or card.is_deck_equipment
        lines.append(SheetLine(count, key, icon_for(card) if has_icon else ""))
    return tuple(lines)


def percent(count: int, size: int) -> int:
    """Return ``count`` of ``size`` in whole percent, halves up; 0 for size 0."""
    return (200 * count + size) // (2 * size) if size else 0


def _stats(
    result: MatchupResult, stat_tags: Sequence[str], cards: CardDatabase
) -> tuple[TagStat, ...]:
    """Return the statistics of ``stat_tags`` for the resolved configuration."""
    if not stat_tags:
        return ()
    config = result.resolved.config
    tagged = [
        (result.tags.tags_for(key, inferred_tags(cards.get(key))), copies)
        for key, copies in config.match_deck.items()
    ]
    equipped = [cards.get(key) for key in config.loadout.items]
    size = config.match_deck_count
    stats: list[TagStat] = []
    for tag in stat_tags:
        label = stat_label(tag)
        if is_total_stat(tag):
            total = loadout_total(tag.removeprefix(f"{KEYWORD}:"), equipped)
            stats.append(TagStat(tag, label, total.number, None, total.unresolved_x))
        else:
            count = sum(copies for tags, copies in tagged if tag in tags)
            stats.append(TagStat(tag, label, count, percent(count, size)))
    return tuple(stats)


def _shown_size(size: int, fmt: Format, *, fat_deck: bool) -> int | None:
    """Return ``size`` if a matchup with that match-deck size prints it."""
    rules = rules_for(fmt)
    if rules.exact_match_deck is not None:
        return size if size != rules.exact_match_deck else None
    return size if fat_deck or size > rules.min_match_deck else None


def _sheet(
    result: MatchupResult,
    fmt: Format,
    deck_default: TurnOrder,
    cards: CardDatabase,
    stat_tags: Sequence[str],
) -> MatchupSheet:
    matchup = result.matchup
    start = result.start
    config = result.resolved.config
    deck_before, deck_now = start.match_deck, config.match_deck
    items_before = Counter(start.loadout.items)
    items_now = Counter(config.loadout.items)
    return MatchupSheet(
        hero=matchup.hero.name,
        turn_order=matchup.effective_turn_order(
            deck_default,
            result.tags.turn_order(matchup.hero),
            result.plain_turn_order,
        ),
        preference=matchup.key.built_in,
        cards_in=_lines(deck_now - deck_before, cards),
        cards_out=_lines(deck_before - deck_now, cards),
        equipment_in=_lines(items_now - items_before, cards),
        equipment_out=_lines(items_before - items_now, cards),
        note=matchup.note,
        deck_size=_shown_size(config.match_deck_count, fmt, fat_deck=matchup.fat_deck),
        needs_attention=result.status is MatchupStatus.NEEDS_ATTENTION,
        stats=_stats(result, stat_tags, cards),
    )


def _plain_title(name: str) -> str:
    """Return the heading of an opponent without a namer."""
    target = parse_target(name)
    return name if target is None else target.title


def _marker(name: str) -> str:
    """Return a matchup target's marker, ``""`` for a hero."""
    target = parse_target(name)
    return "" if target is None else target.marker


def _hero_order(name: str) -> tuple[str, str, str]:
    """Sort key of opponent names: by heading, ignoring case."""
    title = _plain_title(name)
    return title.casefold(), title, name


NOT_IN_CARD_DATA = "not in the card data"
"""The ``LeftOut.reason`` of a hero that is gone from the card data."""


@dataclass(frozen=True, slots=True)
class LeftOut:
    """A matchup the PDF leaves out: the hero's name and the reason.

    ``reason`` is ``engine.validate.hero_legality_reason``'s text, or
    ``NOT_IN_CARD_DATA``.
    """

    hero: str
    reason: str


def _skip_reason(hero: CardKey, fmt: Format, cards: CardDatabase) -> str | None:
    """Return why a matchup against ``hero`` doesn't print, or ``None``."""
    if parse_target(hero.name) is not None:
        return None
    try:
        card = cards.get(hero)
    except UnknownCardError:
        return NOT_IN_CARD_DATA
    return hero_legality_reason(card, fmt)


def left_out(
    results: Iterable[MatchupResult], *, fmt: Format, cards: CardDatabase
) -> tuple[LeftOut, ...]:
    """Return what ``build_sheets`` leaves out, once per hero.

    A matchup is left out for its hero, so a hero's plans share one entry.
    They are sorted by full hero name (ignoring case).
    """
    found: set[LeftOut] = set()
    for result in results:
        if result.matchup.archived:
            continue
        hero = result.matchup.hero
        reason = _skip_reason(hero, fmt, cards)
        if reason is not None:
            found.add(LeftOut(hero.name, reason))
    return tuple(sorted(found, key=lambda entry: _hero_order(entry.hero)))


class SheetOptions(TypedDict, total=False):
    """The optional keywords of ``build_sheets``.

    ``stat_tags`` is the deck's statistic list (default none); ``names`` labels
    the opponent heroes (default None: full names).
    """

    stat_tags: Sequence[str]
    names: HeroNamer | None


def build_sheets(
    results: Iterable[MatchupResult],
    *,
    fmt: Format,
    deck_default: TurnOrder,
    cards: CardDatabase,
    **options: Unpack[SheetOptions],
) -> tuple[MatchupSheet, ...]:
    """Return the sheets of ``results``, sorted by printed hero name, then plan.

    A sheet's ``hero`` is the label ``names`` gives the opponent hero, without
    ``names`` its full name, followed by a variant's name; the order ignores
    case and lists a hero's plans plain, going first, going second, custom.
    An archived matchup is never printed and not listed in ``left_out``.
    A matchup whose hero is not legal in ``fmt`` (or is banned, or is not in
    ``cards``) is left out (see ``left_out``).
    ``stat_tags`` is the deck's statistic list; each sheet gets one ``TagStat``
    per entry, in that order.

    Raises:
        UnknownCardError: a changed card, or with ``stat_tags`` a
            match-deck or equipped card, is missing from ``cards``.

    """
    stat_tags = options.get("stat_tags", ())
    names = options.get("names")
    order = _hero_order if names is None else names.sort_key
    title = _plain_title if names is None else names.title
    printed = sorted(
        (
            r
            for r in results
            if not r.matchup.archived
            and _skip_reason(r.matchup.hero, fmt, cards) is None
        ),
        key=lambda r: (order(r.matchup.hero.name), r.matchup.key),
    )
    return tuple(
        replace(
            _sheet(result, fmt, deck_default, cards, stat_tags),
            hero=result.matchup.key.display(title(result.matchup.hero.name)),
            marker=_marker(result.matchup.hero.name),
        )
        for result in printed
    )
