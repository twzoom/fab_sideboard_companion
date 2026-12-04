"""Views of library data for the screens (pure: no Streamlit, no database).

``ui/services/`` calls these with the card database it holds; they turn a
``DeckList``, a derived loadout or parsed exports into the plain data of
``ui/models.py``: the deck counts and their captions, the decklist by zone
with icons, the default loadout's lines, the loadout picker's live check and
the split editor's rows and edits.
"""

from collections import Counter
from dataclasses import dataclass, replace
from datetime import timedelta
from typing import TYPE_CHECKING
from urllib.parse import quote

from fab_sideboard_companion.changes.matchup_import import SKIPPED_BY_USER, LeftOut
from fab_sideboard_companion.domain.decklist import DeckList, DeckZone
from fab_sideboard_companion.domain.enums import EquipZone, Format, HandUse, PlanKind
from fab_sideboard_companion.domain.icons import VIEW_BOX
from fab_sideboard_companion.domain.loadout import (
    HANDS_SUBJECT,
    MODULAR_SUBJECT,
    DerivedLoadout,
    Loadout,
    NeedsChoice,
    assign_modular,
    choice_conflicts,
    derive_default,
    hands_after_adding,
    is_zoneless_modular,
    place,
    sorted_zones,
    validate,
)
from fab_sideboard_companion.domain.matchup import PlanKey, variant_name_problem
from fab_sideboard_companion.domain.rules import (
    ConcreteSwap,
    HandsChange,
    ModularChange,
    ZoneChange,
)
from fab_sideboard_companion.formats.rules import rules_for
from fab_sideboard_companion.formats.validate import card_pool_flags
from fab_sideboard_companion.importers.fabrary.deck import hero_formats
from fab_sideboard_companion.ui.icons import HANDS, ICONS, icon_for
from fab_sideboard_companion.ui.markup import cap
from fab_sideboard_companion.ui.models import (
    PAIRS,
    ChoiceNeeded,
    ConflictView,
    EquipmentPick,
    EquipmentView,
    ImportNotes,
    ItemChip,
    LoadoutAnswer,
    LoadoutLine,
    LoadoutView,
    MatchupImportView,
    MatchupLine,
    Metric,
    ParsedSummary,
    ReadyRow,
    SlotRow,
    SplitRow,
    WornState,
    ZoneLine,
    ZoneList,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from datetime import datetime, tzinfo

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.changes.diff import DecklistDiff
    from fab_sideboard_companion.changes.matchup_import import (
        HeroAnswer,
        HeroQuestion,
        MatchupImportResult,
        SkippedMatchup,
        StagedMatchupImport,
    )
    from fab_sideboard_companion.changes.sync_stage import StagedSync
    from fab_sideboard_companion.changes.sync_target import TargetOption
    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.domain.loadout import LoadoutChoice, ModularZones
    from fab_sideboard_companion.domain.rules import Action
    from fab_sideboard_companion.domain.tags import DeckTags
    from fab_sideboard_companion.importers import ParsedExports
    from fab_sideboard_companion.importers.fabrary.matchups import (
        LoadoutQuestion,
        MatchupDraft,
    )
    from fab_sideboard_companion.importers.fabrary.pdf import FabraryMatchup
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

NOTHING_EQUIPPED = "Wear at least one item: a default loadout can't be empty."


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


def split_differences(saved: DeckList, fabrary: DeckList) -> tuple[str, ...]:
    """Return one line per card whose copies two splits of one decklist place apart."""
    totals = [
        (pair_totals(deck, 0) + pair_totals(deck, 1), deck.main + deck.default_loadout)
        for deck in (saved, fabrary)
    ]
    lines: list[str] = []
    for key in sorted(set(totals[0][0]) | set(totals[1][0])):
        places = [(main[key], total[key] - main[key]) for total, main in totals]
        if places[0] != places[1]:
            (main_now, side), (other_main, other_side) = places
            lines.append(
                f"{key}: saved {main_now} main, {side} side · "
                f"Fabrary {other_main} main, {other_side} side"
            )
    return tuple(lines)


def option_caption(changes: DecklistDiff) -> str:
    """Return what a split option changes against the approved decklist."""
    groups = (
        ("added", len(changes.added)),
        ("cut", len(changes.cut)),
        ("moved", len(changes.moves)),
        ("count changes", len(changes.count_changed)),
        ("other zone changes", len(changes.rezoned)),
    )
    parts = [f"{size} {name}" for name, size in groups if size]
    if not parts:
        return "No changes to the decklist"
    return f"Decklist: {', '.join(parts)}"


def import_notes(deck_id: int, staged: StagedSync, log: Sequence[str]) -> ImportNotes:
    """Return the "About this import" box of the deck ``staged`` created."""
    counts = staged.copy_counts
    copied = None
    if counts is not None:
        copied = (
            f"Plan copied from {staged.copy_source_name or ''}. Role tags: "
            f"{counts.role_tags}, rules: {counts.rules}, matchups: {counts.matchups}, "
            f"opponent tags: {counts.opponent_tags}. Matchups from the PDF fill only "
            "the heroes the copy lacks. Some warnings about rules must be "
            "acknowledged again."
        )
    return ImportNotes(
        deck_id,
        staged.split_label,
        None if staged.pdf_has_matchups else "Mark the sideboard on the Deck tab.",
        tuple(note.message for note in staged.split_notes),
        staged.warnings,
        copied,
        tuple(log),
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


# --- Split editor -------------------------------------------------------------


def _zones(decklist: DeckList) -> dict[str, Counter[CardKey]]:
    return {zone.value: getattr(decklist, zone.value) for zone in DeckZone}


def pair_totals(decklist: DeckList, pair: int) -> Counter[CardKey]:
    """Return main + side copies per key of one zone pair (``PAIRS``)."""
    main, side = PAIRS[pair]
    return getattr(decklist, main.value) + getattr(decklist, side.value)


def split_rows(decklist: DeckList, staged: DeckList) -> list[SplitRow]:
    """Return one row per deck card, sorted by key; ``staged`` gives the defaults."""
    return [
        SplitRow(key, total, decklist.side_cards[key], staged.side_cards[key])
        for key, total in sorted(pair_totals(decklist, 0).items())
    ]


def split_counts(decklist: DeckList) -> tuple[int, int]:
    """Return the deck cards' copies in ``(main, sideboard)``."""
    return decklist.main.total(), decklist.side_cards.total()


def move_one_copy(row: SplitRow, *, to_sideboard: bool) -> int:
    """Return the row's sideboard copies after moving one copy.

    Raises:
        ValueError: nothing is left to move that way.

    """
    if to_sideboard and not row.main:
        msg = f"{row.key} has no copy in main to move"
        raise ValueError(msg)
    if not to_sideboard and not row.side:
        msg = f"{row.key} has no copy in the sideboard to move"
        raise ValueError(msg)
    return row.side + (1 if to_sideboard else -1)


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
    decklist: DeckList, cards: CardDatabase, side: Mapping[CardKey, int]
) -> DeckList:
    """Return ``decklist`` with the editor's sideboard copies of deck cards."""
    return with_side(decklist, cards, 0, side)


# --- Worn state (the review's Default loadout section) ------------------------


def initial_worn(
    decklist: DeckList,
    cards: CardDatabase,
    kept_choice: LoadoutChoice | None,
    kept_zones: ModularZones = (),
) -> WornState:
    """Return what is worn at the start of the review.

    The derived default loadout (with the deck's kept choice) when it fits.
    When the main equipment overflows, only its uncontested items are worn
    and the contested groups are pending, to be answered by the owner.
    """
    derived = derive_default(
        decklist.default_loadout, cards, decklist.hero, kept_choice
    )
    if isinstance(derived, NeedsChoice):
        pending = tuple(
            _conflict_view(
                option.subject,
                option.candidates,
                "; ".join(cap(flag.message) for flag in option.flags),
            )
            for option in derived.options
        )
        worn = dict(Counter(derived.fixed))
        return WornState(worn, frozenset(), pending, kept_zones, kept_zones)
    worn = dict(Counter(derived.loadout.items))
    return WornState(worn, zones=kept_zones, chosen=kept_zones)


def _answers(group: ConflictView, worn: Mapping[CardKey, int]) -> bool:
    return any(worn.get(key, 0) > 0 for key in group.copies)


def _worn_loadout(
    worn: Mapping[CardKey, int], cards: CardDatabase, zones: ModularZones = ()
) -> Loadout:
    loadout = Loadout()
    for key in sorted(worn):
        for _ in range(worn[key]):
            loadout = place(loadout, key, cards)
    return replace(loadout, preferred=zones)


def _placed(loadout: Loadout) -> dict[EquipZone, CardKey]:
    """Return the zone each placed modular item of ``loadout`` takes."""
    return {zone: key for key, zone in assign_modular(loadout).placed}


class _Click:
    """One click on a chip, applied to a copy of the worn state."""

    def __init__(
        self, state: WornState, decklist: DeckList, cards: CardDatabase
    ) -> None:
        self.cards = cards
        self.hero = decklist.hero
        self.totals = decklist.default_loadout + decklist.side_equipment
        self.loadout = _worn_loadout(state.worn, cards, state.zones)
        self.placed = _placed(self.loadout)
        self.chosen = set(state.chosen)
        self.worn = Counter(state.worn)

    def _check_copies(self, key: CardKey) -> None:
        if self.worn[key] >= self.totals[key]:
            msg = f"all {self.totals[key]} copies of {key} are worn already"
            raise ValueError(msg)

    def hands(self, key: CardKey, copy: int) -> None:
        if copy < self.worn[key]:
            self.worn[key] -= 1
            return
        self._check_copies(key)
        held = hands_after_adding(self.loadout.hands, key, self.cards, self.hero)
        self.worn.subtract(self.loadout.hands)
        self.worn.update(held)

    def zone(self, zone: EquipZone, key: CardKey) -> None:
        holder = self.loadout.zone(zone) or self.placed.get(zone)
        if holder == key:
            self.worn[key] -= 1
            self.placed.pop(zone, None)
            return
        self._check_copies(key)
        moved = None
        if holder is not None:
            self.placed.pop(zone, None)
            auto = (zone, holder) not in self.chosen
            if auto and is_zoneless_modular(self.cards.get(holder)):
                moved = holder
            else:
                self.worn[holder] -= 1
        self.worn[key] += 1
        if is_zoneless_modular(self.cards.get(key)):
            self.placed[zone] = key
            self.chosen.add((zone, key))
        if moved is not None:
            self._move(moved)

    def _move(self, key: CardKey) -> None:
        """Give the pushed-out modular copy of ``key`` a free slot, if one is left."""
        loadout = _worn_loadout(
            +self.worn, self.cards, sorted_zones(self.placed.items())
        )
        zoned = sum(loadout.zone(zone) is not None for zone in EquipZone)
        if zoned + len(loadout.modular) > len(EquipZone):
            self.worn[key] -= 1
        else:
            self.placed = _placed(loadout)


def toggle(
    state: WornState,
    row: str,
    chip: ItemChip,
    decklist: DeckList,
    cards: CardDatabase,
) -> WornState:
    """Return ``state`` after a click on ``chip`` in the slot ``row``.

    A worn item comes off. An unworn one goes on: a zone row swaps whatever
    the slot holds (a modular copy the user put there becomes unassigned, an
    automatically placed one moves to a free slot); the hands give up as little
    as needed, the rightmost first (``hands_after_adding``).
    Modular copies keep the slots they show in, so nothing else moves.

    Raises:
        ValueError: the deck holds no copy of the item left to wear, the hero
            can't use it, or the result doesn't fit the slots.

    """
    key = chip.key
    click = _Click(state, decklist, cards)
    if click.totals[key] == 0:
        msg = f"{key} is not in the deck's equipment"
        raise ValueError(msg)
    if row == _HANDS_GROUP:
        click.hands(key, chip.copy)
    else:
        click.zone(EquipZone(row.lower()), key)
    found = +click.worn
    added = found[key] > state.worn.get(key, 0)
    if added:
        conflicts = choice_conflicts(found, cards, decklist.hero)
        if conflicts:
            why = "; ".join(flag.message for c in conflicts for flag in c.flags)
            msg = f"{key} doesn't fit: {why}"
            raise ValueError(msg)
    answered = {g.subject for g in state.pending if key in g.copies} if added else set()
    return replace(
        state,
        worn=dict(found),
        left_empty=state.left_empty - answered,
        zones=sorted_zones(click.placed.items()),
        chosen=sorted_zones(
            (zone, held)
            for zone, held in click.chosen
            if click.placed.get(zone) == held
        ),
    )


def leave_empty(state: WornState, subject: str) -> WornState:
    """Return ``state`` with the pending group ``subject`` marked "Leave empty".

    Raises:
        ValueError: no such pending group, or one of its candidates is worn
            (take it off first).

    """
    group = next((g for g in state.pending if g.subject == subject), None)
    if group is None:
        msg = f"no pending group {subject!r}"
        raise ValueError(msg)
    if _answers(group, state.worn):
        msg = f"take off the worn {group.title} items first"
        raise ValueError(msg)
    return replace(state, left_empty=state.left_empty | {subject})


def unanswered(state: WornState) -> tuple[ConflictView, ...]:
    """Return the pending groups with no worn candidate and no "Leave empty"."""
    return tuple(
        group
        for group in state.pending
        if group.subject not in state.left_empty and not _answers(group, state.worn)
    )


def _zones_to_save(loadout: Loadout) -> ModularZones:
    """Return the slots to store: none when they are the automatic ones."""
    placed = _placed(loadout)
    if placed == _placed(replace(loadout, preferred=())):
        return ()
    return sorted_zones(placed.items())


def same_worn(first: WornState, second: WornState, cards: CardDatabase) -> bool:
    """Whether two worn states show the same loadout and pick answers."""

    def shown(state: WornState) -> tuple[object, ...]:
        loadout = _worn_loadout(state.worn, cards, state.zones)
        return (+Counter(state.worn), state.left_empty, _placed(loadout))

    return shown(first) == shown(second)


def loadout_answer(
    base: DeckList,
    cards: CardDatabase,
    state: WornState,
    kept_choice: LoadoutChoice | None,
) -> LoadoutAnswer:
    """Return the review's decklist, loadout choice and modular slots.

    ``base`` is the split-corrected decklist. Worn copies not in main move
    there from the sideboard equipment; main equipment that is not worn stays
    in main as a spare. The choice is the worn set, except when it is what
    the final main equipment equips anyway and no choice was kept (a later
    sync's new main equipment is then still worn automatically).
    """
    totals = base.default_loadout + base.side_equipment
    main = {
        key: max(base.default_loadout[key], min(state.worn.get(key, 0), total))
        for key, total in totals.items()
    }
    final = with_side(
        base, cards, 1, {key: total - main[key] for key, total in totals.items()}
    )
    missing = tuple(group.title for group in unanswered(state))
    worn = Counter(state.worn)
    problems: dict[str, str] = {}
    choice: Counts | None = None
    if not worn:
        problems["loadout"] = NOTHING_EQUIPPED
    elif not missing:
        default = derive_default(final.default_loadout, cards, final.hero)
        fits_by_itself = (
            isinstance(default, DerivedLoadout)
            and Counter(default.loadout.items) == worn
        )
        choice = dict(worn) if kept_choice is not None or not fits_by_itself else None
        derived = derive_default(final.default_loadout, cards, final.hero, choice)
        if (
            not isinstance(derived, DerivedLoadout)
            or derived.dropped
            or Counter(derived.loadout.items) != worn
        ):
            problems["loadout"] = "These items don't fit the hero's slots together."
            choice = None
    zones = state.zones
    if not problems and not missing:
        zones = _zones_to_save(_worn_loadout(worn, cards, state.zones))
    return LoadoutAnswer(final, choice, missing, problems, zones)


# --- Equipment list -----------------------------------------------------------


_ICON_RULE = (
    '[class*="st-key-eq__"][class*="__i_{name}__"] button p::before {{content:"";'
    "display:inline-block;width:1.15em;height:1.15em;margin-right:0.4em;"
    "vertical-align:-0.2em;background-color:currentColor;"
    '-webkit-mask:url("{url}") center/contain no-repeat;'
    'mask:url("{url}") center/contain no-repeat}}'
)
_OPEN_ROW_RULE = '[class*="st-key-eqrow_open_"] {border-color:#f0a202}'
_LOCKED_WORN_RULE = (
    # Streamlit draws a disabled primary button like any disabled one.
    '[class*="st-key-eq__"] button[kind="primary"]:disabled '
    "{background-color:#C4213A;border-color:#C4213A;color:#fff;opacity:0.6}\n"
    '[class*="st-key-eq__"] button[kind="primary"]:disabled p {color:#fff}'
)


def icon_css() -> str:
    """Return the style sheet of the loadout buttons: their equipment icons.

    A button can't hold inline SVG, so each icon is a mask over the button's
    text color, chosen by the icon name in the button key
    (``..__i_<icon>__..``). Rows with an open pick get an orange border.
    """
    rules = [_OPEN_ROW_RULE, _LOCKED_WORN_RULE]
    for name, path in sorted(ICONS.items()):
        image = (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{VIEW_BOX}">'
            f'<path d="{path}"/></svg>'
        )
        url = f"data:image/svg+xml,{quote(image)}"
        rules.append(_ICON_RULE.format(name=name, url=url))
    return "\n".join(rules)


def _unusable(key: CardKey, cards: CardDatabase, hero: CardKey) -> str:
    """Return why ``hero`` can't wear ``key`` at all ("": they can)."""
    card = cards.get(key)
    if card_pool_flags(card, cards.get(hero)) or validate(
        place(Loadout(), key, cards), cards, hero
    ):
        return f"doesn't fit {hero}"
    return ""


@dataclass(frozen=True)
class _Items:
    """What the rows are built from: copies in the deck, copies worn."""

    totals: Counter[CardKey]
    worn: Counter[CardKey]
    loadout: Loadout
    cards: CardDatabase
    hero: CardKey

    def chip(self, key: CardKey, *, worn: bool, copy: int = 0) -> ItemChip:
        card = self.cards.get(key)
        two_handed = card.hand_use is HandUse.TWO_HANDED
        modular = card.hand_use is None and card.equip_zone is None
        left = self.totals[key] - self.worn[key]
        return ItemChip(
            key,
            icon_for(card),
            worn,
            copy,
            "2H" if two_handed else "",
            "" if worn else _unusable(key, self.cards, self.hero),
            left if modular and self.totals[key] > 1 else 0,
        )

    def hands(self) -> tuple[ItemChip, ...]:
        return tuple(
            self.chip(key, worn=copy < self.worn[key], copy=copy)
            for key in sorted(self.totals)
            if self.cards.get(key).hand_use is not None
            for copy in range(self.totals[key])
        )

    def zone(self, zone: EquipZone) -> tuple[ItemChip, ...]:
        holder = self.loadout.zone(zone) or _placed(self.loadout).get(zone)
        chips: list[ItemChip] = []
        for key in sorted(self.totals):
            card = self.cards.get(key)
            if card.hand_use is not None:
                continue
            if card.equip_zone is None:
                if key == holder or self.totals[key] > self.worn[key]:
                    chips.append(self.chip(key, worn=key == holder))
            elif card.equip_zone is zone:
                chips.append(self.chip(key, worn=key == holder))
        return tuple(chips)


def equipment_view(
    decklist: DeckList, cards: CardDatabase, state: WornState
) -> EquipmentView:
    """Return the Default loadout section for a worn state.

    Every equipment card and weapon of the deck is a chip in each row it can
    go in: the Hands row one per copy, a zone row one per card. A modular
    item is offered in every zone row while a copy is unassigned, and shows
    worn in the row holding it. An unworn item the hero can't use carries the
    reason. Rows holding candidates of an unanswered pending group are marked.
    """
    totals = decklist.default_loadout + decklist.side_equipment
    worn = Counter(state.worn)
    loadout = _worn_loadout(state.worn, cards, state.zones)
    items = _Items(totals, worn, loadout, cards, decklist.hero)
    waiting = unanswered(state)
    # "modular" comes last: a zone or hands group of the same item wins.
    waits = {key: g.subject for g in reversed(waiting) for key in g.copies}
    modular = [g for g in waiting if g.subject == MODULAR_SUBJECT]
    rows: list[SlotRow] = []
    for title in (_HANDS_GROUP, *(zone.value.capitalize() for zone in EquipZone)):
        subject = title.lower()
        chips = (
            items.hands() if title == _HANDS_GROUP else items.zone(EquipZone(subject))
        )
        chips = tuple(replace(c, waits=waits.get(c.key, "")) for c in chips)
        own = any(g.subject == subject for g in waiting)
        listed = any(chip.key in g.copies for g in modular for chip in chips)
        rows.append(
            SlotRow(
                title,
                chips,
                pending=own or listed,
                leave_empty=subject if own else "",
                left_empty=subject in state.left_empty
                and not any(chip.worn for chip in chips),
            )
        )
    return EquipmentView(tuple(rows), waiting)


# --- Import -------------------------------------------------------------------


def parsed_summary(parsed: ParsedExports, cards: CardDatabase) -> ParsedSummary:
    """Return what the exports say: sources, name, hero, format, link.

    A decklist registration pdf alone states no format: it is the one inferred
    from the hero, else open (``format`` is ``None``).
    """
    text = parsed.text
    if text is not None and parsed.pdf is not None:
        sources = "card list txt and decklist registration pdf"
    else:
        sources = (
            "card list txt" if text is not None else "decklist registration pdf only"
        )
    return ParsedSummary(
        sources=sources,
        has_text=text is not None,
        name=None if text is None else text.name,
        hero=parsed.hero,
        format=parsed.format,
        stated_format=parsed.stated_format,
        deck_link=parsed.deck_link,
        format_options=parsed.format_options,
        legal_formats=hero_formats(cards.get(parsed.hero_key)),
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


# --- Matchup import (#18) -------------------------------------------------------

_TWICE = 2


def counted(count: int, word: str) -> str:
    """Return "1 matchup" / "2 matchups"."""
    return f"{count} {word}{'' if count == 1 else 's'}"


def _cards_text(deck_size: int, *, fat: bool) -> str:
    return f"{deck_size}{' (fat deck)' if fat else ''}"


def matchup_line(matchup: FabraryMatchup, fmt: Format) -> MatchupLine:
    """Return a Fabrary matchup's summary line for the hero picker."""
    rules = rules_for(fmt)
    fat = rules.allows_fat_deck and matchup.deck_size > rules.min_match_deck
    return MatchupLine(
        turn_order=matchup.turn_order.value,
        cards=f"{_cards_text(matchup.deck_size, fat=fat)} cards",
        changes=tuple((change.delta, change.key) for change in matchup.changes),
        note=matchup.note,
    )


def _action_text(action: Action) -> str:
    match action:
        case ConcreteSwap():
            ins = sum(entry.count for entry in action.ins)
            outs = sum(entry.count for entry in action.outs)
            parts = [counted(min(ins, outs), "swap")] if min(ins, outs) else []
            if ins != outs:
                parts.append(f"{ins - outs:+d}")
            return " · ".join(parts)
        case ZoneChange():
            item = "none" if action.item is None else action.item.name
            return f"{action.zone.value}: {item}"
        case HandsChange():
            items = ", ".join(key.name for key in action.items) or "none"
            return f"hands: {items}"
        case ModularChange():
            verb = "wear" if action.wear else "take off"
            return f"{verb} {action.count} {action.item.name}"
        case _:
            return action.kind


def changes_summary(draft: MatchupDraft | None) -> str:
    """Return a draft's changes in short ("2 swaps · head: Crown of Reflection")."""
    if draft is None:
        return "equipment to pick"
    return " · ".join(_action_text(action) for action in draft.actions) or (
        "no changes"
    )


def ready_rows(
    staged: StagedMatchupImport, tags: DeckTags | None = None
) -> tuple[ReadyRow, ...]:
    """Return the Ready table: the matchups that map to one hero by themselves.

    Without a Fabrary preference the turn order reads "second (tag)" when the
    hero has a built-in turn-order tag in ``tags``, else "deck default".
    """
    rows = []
    for item in staged.ready:
        draft = item.draft
        source = staged.matchups[item.index]
        turn = None if draft is None else draft.turn_order
        fat = draft is not None and draft.fat_deck
        tagged = None if tags is None else tags.turn_order(item.hero)
        unset = "deck default" if tagged is None else f"{tagged.value} (tag)"
        rows.append(
            ReadyRow(
                index=item.index,
                matchup=item.name,
                hero=item.hero.name,
                turn_order=unset if turn is None else turn.value,
                cards=_cards_text(source.deck_size, fat=fat),
                changes=changes_summary(draft),
                warnings=() if draft is None else draft.warnings,
            )
        )
    return tuple(rows)


def _picked_plans(
    answers: Mapping[int, HeroAnswer],
) -> list[tuple[int, PlanKey]]:
    """Return the plans the answers fill, with the question's index.

    An answer without a valid custom name fills none.
    """
    found = []
    for index, answer in answers.items():
        custom = answer.name if answer.kind is PlanKind.CUSTOM else ""
        if answer.kind is PlanKind.CUSTOM and variant_name_problem(custom):
            continue
        found.extend(
            (index, PlanKey(hero, answer.kind, custom))
            for hero in dict.fromkeys(answer.heroes)
        )
    return found


def duplicate_picks(
    staged: StagedMatchupImport, answers: Mapping[int, HeroAnswer]
) -> dict[int, str]:
    """Return the warning for each hero question whose plan is picked twice.

    Ready matchups count too: picking a Ready hero's plain matchup is a
    duplicate. Custom names are compared ignoring case.
    """
    ready = [(item.index, PlanKey(item.hero)) for item in staged.ready]
    uses: dict[tuple[CardKey, PlanKind, str], list[int]] = {}
    named: dict[tuple[CardKey, PlanKind, str], PlanKey] = {}
    for index, plan in (*ready, *_picked_plans(answers)):
        uses.setdefault(plan.slot, []).append(index)
        named.setdefault(plan.slot, plan)
    warnings: dict[int, list[str]] = {}
    for slot, indexes in uses.items():
        if len(indexes) < _TWICE:
            continue
        message = f"{named[slot]} is picked for {len(indexes)} names: keep it on one."
        for index in indexes:
            if index in answers:
                warnings.setdefault(index, []).append(message)
    return {index: " ".join(found) for index, found in sorted(warnings.items())}


def taken_picks(
    staged: StagedMatchupImport, answers: Mapping[int, HeroAnswer]
) -> dict[int, str]:
    """Return the warning for each hero question picking a plan the deck has."""
    taken = {plan.slot for plan in staged.taken}
    warnings: dict[int, list[str]] = {}
    for index, plan in _picked_plans(answers):
        if plan.slot in taken:
            message = f"{plan} already exists: pick another plan."
            warnings.setdefault(index, []).append(message)
    return {index: " ".join(found) for index, found in sorted(warnings.items())}


def name_problems(answers: Mapping[int, HeroAnswer]) -> dict[int, str]:
    """Return what is wrong with the custom name of each answer that needs one."""
    found = {}
    for index, answer in sorted(answers.items()):
        if answer.heroes and answer.kind is PlanKind.CUSTOM:
            problem = variant_name_problem(answer.name)
            if problem is not None:
                found[index] = problem
    return found


def equipment_pick(
    index: int,
    question: LoadoutQuestion,
    picks: Mapping[str, CardKey],
    cards: CardDatabase,
    hero: CardKey,
) -> EquipmentPick:
    """Return the whole pool loadout of a loadout answer, or why it doesn't fit.

    The answer is the question's fixed items plus one pick per conflict; it is
    complete once every conflict has a pick.
    """
    if any(conflict.subject not in picks for conflict in question.conflicts):
        return EquipmentPick(index)
    # Fixed items plus one copy of each picked card (a sum: a pick that is also
    # fixed counts twice, so the fit check sees both copies).
    choice = Counter(question.fixed) + Counter(set(picks.values()))
    problems = choice_conflicts(choice, cards, hero)
    if problems:
        reason = "; ".join(
            flag.message for conflict in problems for flag in conflict.flags
        )
        return EquipmentPick(index, problem=f"These picks don't fit: {reason}")
    return EquipmentPick(index, choice=dict(choice))


def matchup_import_view(
    staged: StagedMatchupImport,
    answers: Mapping[int, HeroAnswer],
    loadout_picks: Mapping[int, Mapping[str, CardKey]],
    cards: CardDatabase,
    hero: CardKey,
) -> MatchupImportView:
    """Return the import screen's state: caption, Ready rows, warnings, Import.

    Import waits for the equipment picks of matchups that will be imported
    (Ready ones, or with a hero picked), a valid name for every custom plan, and
    for no plan picked twice or already there.
    """
    questions = {item.index: item.question for item in staged.loadout_questions}
    wanted = {item.index for item in staged.ready}
    wanted |= {index for index, answer in answers.items() if answer.heroes}
    picks = tuple(
        equipment_pick(
            index, questions[index], loadout_picks.get(index, {}), cards, hero
        )
        for index in sorted(questions)
    )
    found = (
        (duplicate_picks(staged, answers), "A plan is picked for more than one name."),
        (taken_picks(staged, answers), "A picked plan already exists."),
        (name_problems(answers), "A custom plan needs a valid name."),
    )
    warnings: dict[int, str] = {}
    blockers: list[str] = []
    for problems, blocker in found:
        if problems:
            blockers.append(blocker)
        for index, message in problems.items():
            warnings[index] = f"{warnings.get(index, '')} {message}".strip()
    for pick in picks:
        if pick.index in wanted and pick.choice is None:
            name = staged.matchups[pick.index].name
            blockers.append(pick.problem or f"Pick the equipment for {name}.")
    count = len(staged.ready) + sum(len(set(a.heroes)) for a in answers.values())
    parts = [f"{len(staged.ready)} ready"]
    if staged.hero_questions:
        parts.append(f"{len(staged.hero_questions)} need a hero or target")
    if questions:
        parts.append(f"{len(questions)} need equipment")
    if staged.skipped:
        parts.append(f"{len(staged.skipped)} skipped")
    caption = f"{counted(len(staged.matchups), 'Fabrary matchup')}: " + " · ".join(
        parts
    )
    return MatchupImportView(
        caption=caption,
        ready=ready_rows(staged),
        warnings=dict(sorted(warnings.items())),
        picks=picks,
        import_count=count,
        blockers=tuple(blockers),
        nothing_new=not staged.ready and not staged.hero_questions,
    )


_LEFT_OUT = {
    LeftOut.SHARED: "several heroes have this name",
    LeftOut.ILLEGAL: "not legal in this format",
    LeftOut.TAKEN: "the deck already has this plan",
    LeftOut.READY: "filled by the name “{}”",
}


def left_out_lines(question: HeroQuestion) -> tuple[str, ...]:
    """Return one line per listed hero a question does not preselect, with why."""
    return tuple(
        f"{item.name}: {_LEFT_OUT[item.why].format(item.filled_by)}"
        for item in question.left_out
    )


def skipped_line(skipped: SkippedMatchup) -> str:
    """Return a skipped matchup as the Skipped list shows it."""
    heroes = ", ".join(str(hero) for hero in skipped.heroes)
    return f"{skipped.name}: {skipped.why}" + (f" ({heroes})" if heroes else "")


def imported_message(result: MatchupImportResult) -> str:
    """Return the one-time message after Import (Board D)."""
    created = len(result.created)
    message = f"Imported {counted(created, 'matchup')} from Fabrary."
    by_user = [s.name for s in result.skipped if s.why == SKIPPED_BY_USER]
    there = sum(1 for s in result.skipped if s.why != SKIPPED_BY_USER)
    parts = list(by_user)
    if there:
        parts.append(f"{counted(there, 'matchup')} already imported or with a matchup")
    if parts:
        message += f" Skipped: {'; '.join(parts)}."
    return message
