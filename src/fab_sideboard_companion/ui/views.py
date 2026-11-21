"""Views of library data for the screens (pure: no Streamlit, no database).

``ui/services.py`` calls these with the card database it holds; they turn a
``DeckList``, a derived loadout or parsed exports into the plain data of
``ui/models.py``: the deck counts and their captions, the decklist by zone
with icons, the default loadout's lines, the loadout picker's live check and
the split editor's rows and edits.
"""

from collections import Counter
from datetime import timedelta
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.decklist import DeckList, DeckZone
from fab_sideboard_companion.domain.enums import EquipZone, HandUse
from fab_sideboard_companion.domain.loadout import (
    HANDS_SUBJECT,
    MODULAR_SUBJECT,
    DerivedLoadout,
    NeedsChoice,
    assign_modular,
    choice_conflicts,
    derive_default,
)
from fab_sideboard_companion.importers.fabrary.deck import hero_format
from fab_sideboard_companion.ui.icons import HANDS, icon_for, slot_label
from fab_sideboard_companion.ui.markup import cap
from fab_sideboard_companion.ui.models import (
    PAIRS,
    ChoiceNeeded,
    ConflictView,
    LoadoutLine,
    LoadoutView,
    Metric,
    ParsedSummary,
    PickResult,
    SplitRow,
    ZoneLine,
    ZoneList,
)

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping
    from datetime import datetime, tzinfo

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.changes.sync import TargetOption
    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.domain.loadout import Loadout, LoadoutChoice
    from fab_sideboard_companion.importers import ParsedExports
    from fab_sideboard_companion.ui.models import Counts

DECKLIST = "Decklist"
MAIN_CARDS = "Main Cards"
SIDEBOARD_CARDS = "Sideboard Cards"

ZONE_TITLES: dict[DeckZone, str] = {
    DeckZone.MAIN: "Main",
    DeckZone.DEFAULT_LOADOUT: "Main-deck equipment",
    DeckZone.SIDE_CARDS: "Sideboard",
    DeckZone.SIDE_EQUIPMENT: "Sideboard equipment",
    DeckZone.DEMI_HEROES: "Demi-Heroes",
}
_EQUIPMENT_ZONES = frozenset({DeckZone.DEFAULT_LOADOUT, DeckZone.SIDE_EQUIPMENT})
_HANDS_GROUP = "Hands"
_CONFLICT_TITLES = {HANDS_SUBJECT: "Hands", MODULAR_SUBJECT: "Modular equipment"}

EMPTY_FITS = "Left empty."
NOTHING_EQUIPPED = (
    "Equip at least one item: a default loadout can't be empty. Pick an item, "
    'or move the main-deck equipment to the sideboard under "Main and '
    'sideboard", Equipment tab (untick "Only cards with sideboard copies or '
    'edits" to see every item).'
)


# --- Counts -------------------------------------------------------------------


def plural(count: int, one: str, many: str) -> str:
    """Return "1 deck card" / "2 deck cards"."""
    return f"{count} {one if count == 1 else many}"


def deck_counts(decklist: DeckList) -> tuple[Metric, Metric, Metric]:
    """Return the display counts: Decklist, Main Cards and Sideboard Cards.

    Owner decision: Main Cards = main deck cards + main-deck equipment
    (weapons and the spares the slots can't hold included); Sideboard Cards =
    sideboard deck cards + sideboard equipment (weapons included) +
    Demi-Heroes, which always count on the sideboard side. Each caption is its
    count's breakdown ("60 deck cards + 6 equipment", "6 deck cards + 7
    equipment cards + 1 Demi-Hero"; the Demi-Hero part only when there are
    any), so Main + Sideboard = Decklist. Display only: the format checks
    (match deck sizes) are unchanged.
    """
    main_cards = decklist.match_deck_count
    main_equipment = decklist.default_loadout.total()
    side_cards = decklist.side_cards.total()
    side_equipment = decklist.side_equipment.total()
    demi_heroes = decklist.demi_heroes.total()
    side_parts = [
        plural(side_cards, "deck card", "deck cards"),
        plural(side_equipment, "equipment card", "equipment cards"),
    ]
    if demi_heroes:
        side_parts.append(plural(demi_heroes, "Demi-Hero", "Demi-Heroes"))
    main_caption = (
        f"{plural(main_cards, 'deck card', 'deck cards')} + {main_equipment} equipment"
    )
    return (
        Metric(DECKLIST, decklist.decklist_total, ""),
        Metric(MAIN_CARDS, main_cards + main_equipment, main_caption),
        Metric(
            SIDEBOARD_CARDS,
            side_cards + side_equipment + demi_heroes,
            " + ".join(side_parts),
        ),
    )


def count_line(decklist: DeckList) -> str:
    """Return the review's count line, with the deck page's labels and captions."""
    total, main, side = deck_counts(decklist)
    return (
        f"{main.label}: {main.value} ({main.caption}) · "
        f"{side.label}: {side.value} ({side.caption}) · {total.label}: {total.value}"
    )


# --- Decklist -----------------------------------------------------------------


def zone_lists(decklist: DeckList, cards: CardDatabase) -> tuple[ZoneList, ...]:
    """Return the non-empty zones in ``DeckZone`` order, cards sorted by key.

    Equipment and weapons carry their icon (``icon_for``).
    """
    found: list[ZoneList] = []
    for zone in DeckZone:
        counts: Counter[CardKey] = getattr(decklist, zone.value)
        if not counts:
            continue
        lines = tuple(
            ZoneLine(
                count,
                key,
                icon_for(cards.get(key)) if zone in _EQUIPMENT_ZONES else "",
            )
            for key, count in sorted(counts.items())
        )
        found.append(ZoneList(ZONE_TITLES[zone], counts.total(), lines))
    return tuple(found)


# --- Default loadout ----------------------------------------------------------


def loadout_lines(loadout: Loadout, cards: CardDatabase) -> tuple[LoadoutLine, ...]:
    """Return a loadout's lines: hands first, then head, chest, arms, legs.

    An empty group gets one line without a key (its zone icon, or the
    empty-hands icon); a Modular item shows in the zone ``assign_modular``
    puts it in; modular items left without a zone come last as "Other".
    """
    lines: list[LoadoutLine] = []
    for key in loadout.hands:
        card = cards.get(key)
        note = "2H" if card.hand_use is HandUse.TWO_HANDED else ""
        lines.append(LoadoutLine(_HANDS_GROUP, icon_for(card), key, note))
    if not lines:
        lines.append(LoadoutLine(_HANDS_GROUP, HANDS, None))
    assignment = assign_modular(loadout)
    placed = {zone: key for key, zone in assignment.placed}
    for zone in EquipZone:
        title = zone.value.capitalize()
        key = loadout.zone(zone)
        if key is None:
            key = placed.get(zone)
        icon = zone.value if key is None else icon_for(cards.get(key))
        lines.append(LoadoutLine(title, icon, key))
    lines.extend(
        LoadoutLine("Other", icon_for(cards.get(key)), key)
        for key in assignment.unplaced
    )
    return tuple(lines)


def _conflict_view(
    conflict_subject: str, candidates: tuple[CardKey, ...], message: str
) -> ConflictView:
    title = _CONFLICT_TITLES.get(conflict_subject, conflict_subject.capitalize())
    return ConflictView(conflict_subject, title, message, dict(Counter(candidates)))


def choice_needed(needs: NeedsChoice, *, stale: bool) -> ChoiceNeeded:
    """Return the picker's view of a ``NeedsChoice`` (flag messages joined)."""
    conflicts = tuple(
        _conflict_view(
            option.subject,
            option.candidates,
            "; ".join(cap(flag.message) for flag in option.flags),
        )
        for option in needs.options
    )
    return ChoiceNeeded(needs.fixed, conflicts, needs.spares, stale=stale)


def describe_loadout(
    decklist: DeckList, cards: CardDatabase, choice: LoadoutChoice | None
) -> LoadoutView | ChoiceNeeded:
    """Return the default loadout of ``decklist`` with the saved ``choice``.

    A ``ChoiceNeeded`` when the main equipment overflows and the choice (if
    any) no longer applies (``stale``).
    """
    derived = derive_default(decklist.default_loadout, cards, decklist.hero, choice)
    if isinstance(derived, NeedsChoice):
        return choice_needed(derived, stale=choice is not None)
    from_choice = choice is not None and isinstance(
        derive_default(decklist.default_loadout, cards, decklist.hero), NeedsChoice
    )
    return LoadoutView(
        loadout_lines(derived.loadout, cards), derived.spares, from_choice=from_choice
    )


def _fits(picked: Counts, cards: CardDatabase, subject: str) -> str:
    if subject == HANDS_SUBJECT and any(
        cards.get(key).hand_use is HandUse.TWO_HANDED for key in picked
    ):
        return "Fits: one two-handed weapon."
    return f"Fits: {plural(sum(picked.values()), 'item', 'items')}."


def check_picks(
    decklist: DeckList,
    cards: CardDatabase,
    needed: ChoiceNeeded,
    picks: Mapping[str, Mapping[CardKey, int]],
    empty: Collection[str] = (),
) -> PickResult:
    """Check the loadout picker's answers live.

    ``picks`` holds, per conflict subject, the copies the user picked;
    ``empty`` the subjects the user answered "Leave empty" (owner decision:
    every group offers it; for the hands it means no weapon or off-hand). A
    group left empty contributes nothing, whatever its inputs hold; a group
    with neither a pick nor "Leave empty" is unanswered. The choice is
    ``fixed`` plus every pick (a key picked in two groups counts once, at its
    highest count); ``choice_conflicts`` says which slot group overflows
    (``problems``, keyed by subject: a group the picker doesn't show, e.g.
    "head" picked under "modular", keeps its own subject). Once every group
    is answered and nothing overflows, ``derive_default`` with the choice
    must equip exactly it: then ``loadout`` is the preview and ``choice`` the
    answer. A choice can't be empty (``confirm_sync`` refuses one): that is a
    ``"loadout"`` problem.
    """
    choice: Counter[CardKey] = Counter(needed.fixed)
    unanswered: list[str] = []
    answered: dict[str, Counts] = {}
    fits: dict[str, str] = {}
    for conflict in needed.conflicts:
        if conflict.subject in empty:
            fits[conflict.subject] = EMPTY_FITS
            continue
        picked = {
            key: min(count, conflict.copies[key])
            for key, count in picks.get(conflict.subject, {}).items()
            if count > 0 and key in conflict.copies
        }
        if not picked:
            unanswered.append(conflict.subject)
            continue
        answered[conflict.subject] = picked
        for key, count in picked.items():
            choice[key] = max(choice[key], count)
    problems = {
        conflict.subject: "Doesn't fit: "
        + "; ".join(flag.message for flag in conflict.flags)
        for conflict in (
            choice_conflicts(choice, cards, decklist.hero) if choice else ()
        )
    }
    fits |= {
        subject: _fits(picked, cards, subject)
        for subject, picked in answered.items()
        if subject not in problems
    }
    if unanswered or problems:
        return PickResult(None, None, tuple(unanswered), problems, fits)
    if not choice:
        problems = {"loadout": NOTHING_EQUIPPED}
        return PickResult(None, None, (), problems, fits)
    derived = derive_default(decklist.default_loadout, cards, decklist.hero, choice)
    if (
        not isinstance(derived, DerivedLoadout)
        or derived.dropped
        or Counter(derived.loadout.items) != choice
    ):
        problems = {"loadout": "These picks don't fit the hero's slots together."}
        return PickResult(None, None, (), problems, fits)
    view = LoadoutView(
        loadout_lines(derived.loadout, cards), derived.spares, from_choice=True
    )
    return PickResult(view, dict(choice), (), {}, fits)


# --- Split editor -------------------------------------------------------------


def _zones(decklist: DeckList) -> dict[str, Counter[CardKey]]:
    return {zone.value: getattr(decklist, zone.value) for zone in DeckZone}


def pair_totals(decklist: DeckList, pair: int) -> Counter[CardKey]:
    """Return main + side copies per key of one zone pair (``PAIRS``)."""
    main, side = PAIRS[pair]
    return getattr(decklist, main.value) + getattr(decklist, side.value)


def split_rows(decklist: DeckList, pair: int, cards: CardDatabase) -> list[SplitRow]:
    """Return one row per key of a zone pair, sorted by key (equipment: slot)."""
    side: Counter[CardKey] = getattr(decklist, PAIRS[pair][1].value)
    return [
        SplitRow(key, slot_label(cards.get(key)) if pair else "", total, side[key])
        for key, total in sorted(pair_totals(decklist, pair).items())
    ]


def with_side(
    decklist: DeckList, cards: CardDatabase, pair: int, side: Mapping[CardKey, int]
) -> DeckList:
    """Return ``decklist`` with ``side`` copies in the pair's side zone.

    Keys not in ``side`` keep their side copies; each count is clamped to
    0..total, the rest of the key's copies go to the pair's main zone.
    """
    main_zone, side_zone = PAIRS[pair]
    zones = _zones(decklist)
    old_side = zones[side_zone.value]
    totals = pair_totals(decklist, pair)
    new_side = Counter(
        {key: min(max(side.get(key, old_side[key]), 0), n) for key, n in totals.items()}
    )
    zones[side_zone.value] = +new_side
    zones[main_zone.value] = +(totals - new_side)
    return DeckList(decklist.hero, cards, **zones)


def with_side_edits(
    decklist: DeckList, cards: CardDatabase, edits: Mapping[int, Mapping[CardKey, int]]
) -> DeckList:
    """Return ``decklist`` with the editor's sideboard copies per zone pair."""
    for pair, side in sorted(edits.items()):
        decklist = with_side(decklist, cards, pair, side)
    return decklist


# --- Import -------------------------------------------------------------------


def parsed_summary(parsed: ParsedExports, cards: CardDatabase) -> ParsedSummary:
    """Return what the exports say: sources, name, hero, format, link.

    A decklist registration pdf alone states no format: it is the hero's (``hero_format``).
    """
    text = parsed.text
    if text is not None and parsed.pdf is not None:
        sources = "card list txt and decklist registration pdf"
    else:
        sources = (
            "card list txt" if text is not None else "decklist registration pdf only"
        )
    stated = parsed.stated_format
    deck_format = stated or hero_format(cards.get(parsed.hero_key))
    return ParsedSummary(
        sources=sources,
        has_text=text is not None,
        name=None if text is None else text.name,
        hero=parsed.hero,
        format=deck_format,
        stated_format=stated,
        deck_link=parsed.deck_link,
    )


_MONTHS = (
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
)


def format_modified(
    moment: datetime, *, now: datetime, zone: tzinfo | None = None
) -> str:
    """Return ``moment`` in ``zone`` (default: local time) as the UI shows it.

    "today, 14:05", "yesterday, 22:30", else "18 Nov 2026, 09:12" (day without
    a leading zero). ``now`` decides what today is, in the same zone.
    """
    local = moment.astimezone(zone)
    today = now.astimezone(zone).date()
    clock = f"{local:%H:%M}"
    if local.date() == today:
        return f"today, {clock}"
    if local.date() == today - timedelta(days=1):
        return f"yesterday, {clock}"
    return f"{local.day} {_MONTHS[local.month - 1]} {local.year}, {clock}"


def option_label(
    option: TargetOption, *, now: datetime, zone: tzinfo | None = None
) -> str:
    """Return a saved-deck option as the choice list shows it.

    "Name (Format) · same link · modified <time>" (``same link`` only for a deck
    holding the export's link).
    """
    parts = [option.label]
    if option.link_match:
        parts.append("same link")
    if option.modified_at is not None:
        parts.append(
            f"modified {format_modified(option.modified_at, now=now, zone=zone)}"
        )
    return " · ".join(parts)
