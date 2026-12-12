"""Pure builders of the Matchups tab and the matchup page's read views (no Streamlit).

``services.matchups_tab`` and ``services.matchup_page`` resolve the matchups and
call these; the screens only draw what they return. The view dataclasses live
here (like ``tag_views.py``), not in ``models.py``.

An opponent's name may be a class, talent or tag target
(``domain.targets.parse_target``): never look ``matchup.hero`` up in the card
data or show ``hero.name`` raw; take the namer's ``title`` (plus the marker
badge) or ``label``. Hero facts come from ``view.plan.hero``; ``str(plan)`` is
the bare hero name of a plain matchup, so widget keys carry it.

Flag kinds of the page (``FlagView.kind``): ``error`` (no button), ``warning``
(acknowledge by fingerprint), ``stacking`` (acknowledge the rule pair),
``fat_deck`` (the over-60 warning: "Mark as fat deck"), ``info``. Stacking flags
are classified only through ``ResolvedMatchup.stacking`` and their pair: a
stacking fingerprint in ``acknowledged_fingerprints`` silences nothing.
"""

import datetime as dt
from collections import Counter
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.enums import (
    EquipZone,
    FlagLevel,
    MatchupStatus,
    Pitch,
    PlanKind,
    TurnOrder,
)
from fab_sideboard_companion.domain.loadout import assign_modular
from fab_sideboard_companion.domain.rules import rule_order
from fab_sideboard_companion.domain.targets import TargetKind, parse_target
from fab_sideboard_companion.engine.matching import applies, rule_label
from fab_sideboard_companion.engine.stacking import STACKING
from fab_sideboard_companion.engine.validate import MATCH_DECK_OVER
from fab_sideboard_companion.services.views import deck_views, rule_views
from fab_sideboard_companion.services.views.models import (
    LoadoutLine,
    ZoneLine,
    ZoneList,
)

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Mapping

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.cards import Card, CardKey
    from fab_sideboard_companion.domain.flags import Flag
    from fab_sideboard_companion.domain.hero_names import HeroNamer
    from fab_sideboard_companion.domain.loadout import Loadout
    from fab_sideboard_companion.domain.matchup import Matchup, PlanKey
    from fab_sideboard_companion.domain.rules import Rule, RulePair
    from fab_sideboard_companion.domain.tags import DeckTags
    from fab_sideboard_companion.engine.deck_resolution import MatchupResult

KIND_ERROR = "error"
KIND_WARNING = "warning"
KIND_STACKING = "stacking"
KIND_FAT_DECK = "fat_deck"
KIND_INFO = "info"

CHOICE_MESSAGE = "Pick the default loadout on the Deck tab first."

CHOICE_DEFAULT = "default"
NOTE_PREVIEW_LENGTH = 80
"""The most characters of a note the Matchups tab shows."""
_PITCH_LABELS = {
    Pitch.RED: "Red",
    Pitch.YELLOW: "Yellow",
    Pitch.BLUE: "Blue",
    Pitch.PURPLE: "Purple",
    Pitch.WHITE: "No pitch",
}
_PITCH_ORDER = (Pitch.RED, Pitch.YELLOW, Pitch.BLUE, Pitch.PURPLE, Pitch.WHITE)


# --- Turn order ---------------------------------------------------------------


def turn_choice(order: TurnOrder | None) -> str:
    """Return the radio option of a stored turn order, or "default" when unset."""
    return CHOICE_DEFAULT if order is None else order.value


def turn_order_from_choice(choice: str) -> TurnOrder | None:
    """Return the stored turn order of a radio option (``None`` for default)."""
    return None if choice == CHOICE_DEFAULT else TurnOrder(choice)


def order_words(order: TurnOrder) -> str:
    """Return "first", "second" or "no preference"."""
    return order.value.replace("_", " ")


def _go(order: TurnOrder) -> str:
    """Return "Go first", "Go second" or "No preference"."""
    if order is TurnOrder.NO_PREFERENCE:
        return order_words(order).capitalize()
    return f"Go {order_words(order)}"


def turn_text(
    order: TurnOrder | None,
    deck_default: TurnOrder | None,
    tag_order: TurnOrder | None = None,
) -> str:
    """Return "First" / "Second" / "No preference"; "(tag)" / "(default)" when unset.

    Without a ``deck_default`` an unset order with no tag reads "Deck default".
    """
    if order is not None:
        return order_words(order).capitalize()
    if tag_order is not None:
        return f"{order_words(tag_order).capitalize()} (tag)"
    if deck_default is None:
        return "Deck default"
    return f"{order_words(deck_default).capitalize()} (default)"


def automatic_label(deck_default: TurnOrder, tag_order: TurnOrder | None) -> str:
    """Return the radio label of the unset choice, naming what applies."""
    if tag_order is not None:
        return f"Automatic: {_go(tag_order)} (opponent tag)"
    return f"Automatic: {_go(deck_default)} (deck default)"


_BUILT_IN_TURNS = {
    PlanKind.FIRST: "When going first",
    PlanKind.SECOND: "When going second",
}


def plan_title(plan: PlanKey) -> str:
    """Return the plan's name among its hero's plans ("Matchup" for the plain one)."""
    return plan.suffix or "Matchup"


KIND_TITLES = {
    PlanKind.PLAIN: "Matchup",
    PlanKind.FIRST: "Going first",
    PlanKind.SECOND: "Going second",
    PlanKind.CUSTOM: "Custom",
}
"""The plan kinds as picks name them."""


@dataclass(frozen=True)
class VariantOptions:
    """What the "new plan" dialog offers against a hero."""

    label: str
    kinds: tuple[PlanKind, ...]
    """The kinds still free: custom always."""
    rules: tuple[tuple[str, str], ...]
    """The hero rules a new plan can use: id and title."""


def variant_options(
    hero_label: str,
    used: Iterable[Matchup],
    rules: Iterable[Rule],
    role_names: Collection[str] = (),
) -> VariantOptions:
    """Return the dialog's choices; ``used`` and ``rules`` are the hero's.

    ``role_names`` are the deck's role tags (``rule_label``).
    """
    taken = {matchup.kind for matchup in used} - {PlanKind.CUSTOM}
    return VariantOptions(
        hero_label,
        tuple(kind for kind in PlanKind if kind not in taken),
        tuple((rule.id, rule_label(rule, role_names)) for rule in rules),
    )


def preference(result: MatchupResult, deck_default: TurnOrder) -> tuple[TurnOrder, str]:
    """Return a built-in variant's preferred turn order and where it comes from."""
    plain = result.plain_turn_order
    tagged = result.tags.turn_order(result.matchup.hero)
    order = result.matchup.effective_turn_order(deck_default, tagged, plain)
    if plain is not None:
        source = "plain matchup"
    elif tagged is not None:
        source = "opponent tag"
    else:
        source = "deck default"
    return order, source


def preference_text(result: MatchupResult, deck_default: TurnOrder, label: str) -> str:
    """Return the info box of a built-in variant's page (plain text)."""
    order, source = preference(result, deck_default)
    when = result.matchup.kind.value
    return (
        f"Use this plan when you go {when}. Preferred turn order against {label}: "
        f"{order_words(order)} ({source})."
    )


def turn_columns(result: MatchupResult, deck_default: TurnOrder) -> tuple[str, str]:
    """Return the turn order as shown, and a built-in variant's preference ("")."""
    matchup = result.matchup
    if matchup.key.built_in:
        order, _ = preference(result, deck_default)
        return _BUILT_IN_TURNS[matchup.kind], f"Preferred: {order_words(order)}"
    tagged = result.tags.turn_order(matchup.hero)
    return turn_text(matchup.turn_order, deck_default, tagged), ""


# --- Changes ------------------------------------------------------------------


def _deck_changes(result: MatchupResult) -> tuple[Counter[CardKey], Counter[CardKey]]:
    now = result.resolved.config.match_deck
    before = result.start.match_deck
    return now - before, before - now


@dataclass(frozen=True)
class LoadoutRow:
    """One line of the result's loadout: ``replaced`` is what it held at the start."""

    line: LoadoutLine
    changed: bool
    replaced: CardKey | None = None


def _slots(loadout: Loadout) -> dict[str, tuple[CardKey | None, ...]]:
    """Return the loadout by row group (lowercase: "hands", "head", ..., "other")."""
    assignment = assign_modular(loadout)
    placed = dict(assignment.placed)
    slots: dict[str, tuple[CardKey | None, ...]] = {"hands": loadout.hands}
    for zone in EquipZone:
        key = loadout.zone(zone)
        if key is None:
            key = next((k for k, z in placed.items() if z is zone), None)
        slots[zone.value] = (key,)
    slots["other"] = assignment.unplaced
    return slots


def changed_zones(start: Loadout, now: Loadout) -> tuple[str, ...]:
    """Return the names of the rows that differ ("hands", "head", ...)."""
    before = _slots(start)
    after = _slots(now)
    return tuple(name for name in after if before[name] != after[name])


def _loadout_rows(result: MatchupResult, cards: CardDatabase) -> tuple[LoadoutRow, ...]:
    now = result.resolved.config.loadout
    changed = changed_zones(result.start.loadout, now)
    before = _slots(result.start.loadout)
    rows: list[LoadoutRow] = []
    seen: Counter[str] = Counter()
    for line in deck_views.loadout_lines(now, cards):
        name = line.group.lower()
        index = seen[name]
        seen[name] += 1
        old = before.get(name, ())
        replaced = old[index] if index < len(old) else None
        is_changed = name in changed
        rows.append(
            LoadoutRow(
                line,
                is_changed,
                replaced if is_changed and replaced != line.key else None,
            )
        )
    return tuple(rows)


@dataclass(frozen=True)
class HeroEntry:
    """A Not started hero: ``hero`` is the full name, ``label`` what is shown."""

    hero: str
    label: str


def filter_heroes(entries: Iterable[HeroEntry], text: str) -> tuple[HeroEntry, ...]:
    """Return the entries whose label or full name contains ``text``.

    The text is trimmed and the case ignored.
    """
    needle = text.strip().casefold()
    return tuple(
        entry
        for entry in entries
        if needle in entry.label.casefold() or needle in entry.hero.casefold()
    )


@dataclass(frozen=True)
class UnreleasedHero:
    """A row of the Unreleased list: a hero not released yet, without a matchup.

    ``hero`` is the full name, ``label`` what is shown.
    """

    hero: str
    label: str
    release_date: dt.date | None

    @property
    def date_text(self) -> str:
        """Return when the hero is released, as the list shows it."""
        if self.release_date is None:
            return "Release date unknown"
        return f"Releases {self.release_date.isoformat()}"


def split_by_release(
    heroes: Iterable[Card], today: dt.date, namer: HeroNamer
) -> tuple[tuple[HeroEntry, ...], tuple[UnreleasedHero, ...]]:
    """Return the released heroes, by label, and the unreleased heroes.

    Unreleased heroes are ordered by release date (unknown last), then label.
    """
    released: list[HeroEntry] = []
    unreleased: list[UnreleasedHero] = []
    for card in heroes:
        name = card.key.name
        if card.released_by(today):
            released.append(HeroEntry(name, namer.label(name)))
        else:
            unreleased.append(
                UnreleasedHero(name, namer.label(name), card.release_date)
            )
    released.sort(key=lambda entry: namer.sort_key(entry.hero))
    unreleased.sort(
        key=lambda row: (row.release_date or dt.date.max, namer.sort_key(row.hero))
    )
    return tuple(released), tuple(unreleased)


# --- Status and the list row --------------------------------------------------


def status_reasons(result: MatchupResult) -> tuple[str, ...]:
    """Return why a matchup needs attention, only the non-zero parts, in order.

    An archived matchup needs none (its hero-legality Error is why it is archived).
    """
    if result.status is MatchupStatus.ARCHIVED:
        return ()
    errors = sum(f.level is FlagLevel.ERROR for f in result.open_flags)
    warnings = sum(f.level is FlagLevel.WARNING for f in result.open_flags)
    reasons: list[str] = []
    if errors:
        reasons.append(deck_views.plural(errors, "error", "errors"))
    if warnings:
        reasons.append(
            deck_views.plural(
                warnings, "unacknowledged warning", "unacknowledged warnings"
            )
        )
    return tuple(reasons)


def note_preview(note: str) -> str:
    """Return the note's first non-blank line for the list, "-" for a blank note.

    A line over ``NOTE_PREVIEW_LENGTH`` characters is cut at its last space up
    to there (else right there); " …" marks a cut or more text.
    """
    lines = note.strip().splitlines()
    if not lines:
        return "-"
    first = lines[0].rstrip()
    if len(first) > NOTE_PREVIEW_LENGTH:
        space = first.rfind(" ", 0, NOTE_PREVIEW_LENGTH + 1)
        cut = first[:space].rstrip() if space > 0 else first[:NOTE_PREVIEW_LENGTH]
        return f"{cut} …"
    return f"{first} …" if len(lines) > 1 else first


@dataclass(frozen=True)
class MatchupRowView:
    """One row of the Matchups tab: ``label`` names the plan ``plan``."""

    plan: PlanKey
    label: str
    status: MatchupStatus
    reasons: tuple[str, ...]
    turn_order: str
    deck_size: int
    changes: str
    note: str
    """The note's preview (``note_preview``)."""
    preferred: str = ""
    """A built-in variant's preferred turn order, below ``turn_order``."""
    marker: str = ""
    """"class", "talent" or "tag" for a matchup target, "" for a hero."""
    covers: str = ""
    """A target's "covers N heroes", "" for a hero."""
    without_hero: bool = False
    """Whether it is an imported matchup whose hero is not picked yet."""


def list_row(
    result: MatchupResult, deck_default: TurnOrder, hero_label: str
) -> MatchupRowView:
    """Return the list row: "-3 +3 · head" in Changes, "-" when nothing changed.

    ``hero_label`` is what is shown for the opponent hero.
    """
    ins, outs = _deck_changes(result)
    deck_part = " ".join(
        text
        for text in (
            f"-{outs.total()}" if outs else "",
            f"+{ins.total()}" if ins else "",
        )
        if text
    )
    zones = ", ".join(
        changed_zones(result.start.loadout, result.resolved.config.loadout)
    )
    parts = [part for part in (deck_part, zones) if part]
    matchup = result.matchup
    turn, preferred = turn_columns(result, deck_default)
    return MatchupRowView(
        plan=matchup.key,
        label=matchup.key.display(hero_label),
        status=result.status,
        reasons=status_reasons(result),
        turn_order=turn,
        deck_size=result.resolved.config.match_deck_count,
        changes=" · ".join(parts) or "-",
        note=note_preview(matchup.note),
        preferred=preferred,
        marker=marker_of(matchup.hero),
        without_hero=without_hero(matchup.hero),
    )


def marker_of(hero: CardKey) -> str:
    """Return a matchup target's marker, "" for a hero."""
    target = parse_target(hero.name)
    return "" if target is None else target.marker


def without_hero(hero: CardKey) -> bool:
    """Return whether ``hero`` is the name of a matchup without a hero."""
    target = parse_target(hero.name)
    return target is not None and target.kind is TargetKind.NAME


def covers_text(count: int) -> str:
    """Return how many heroes a target matchup covers."""
    return f"covers {deck_views.plural(count, 'hero', 'heroes')}"


@dataclass(frozen=True)
class CoveredHero:
    """A hero without a matchup that targets cover: ``by`` names them."""

    hero: str
    label: str
    by: str


@dataclass(frozen=True)
class TargetOption:
    """One target the "new class/tag matchup" dialog offers.

    ``name`` is its key name, ``heroes`` the labels of the heroes it covers.
    """

    name: str
    label: str
    heroes: tuple[str, ...]

    @property
    def covers(self) -> str:
        """Return the dialog's line about the covered heroes (plain text)."""
        if not self.heroes:
            return "Covers no hero yet."
        count = deck_views.plural(len(self.heroes), "hero", "heroes")
        return f"Covers {count}: {', '.join(self.heroes)}"


@dataclass(frozen=True)
class CoveredLine:
    """A hero a target page lists: ``own`` when it has its own matchup."""

    label: str
    own: bool


@dataclass(frozen=True)
class TargetPage:
    """What the page of a class, talent or tag matchup shows about its target."""

    marker: str
    heroes: tuple[CoveredLine, ...] = ()

    @property
    def heading(self) -> str:
        """The expander's title."""
        return f"Covers {deck_views.plural(len(self.heroes), 'hero', 'heroes')}"

    @property
    def empty_text(self) -> str:
        """What the expander says without a hero."""
        if self.marker == TargetKind.TAG.value:
            return "Covers no hero yet. Tag heroes on the Tags tab."
        return "Covers no hero."


@dataclass(frozen=True)
class ArchivedRow:
    """A row of the Archived list: ``reason`` is computed live."""

    plan: PlanKey
    label: str
    reason: str


@dataclass(frozen=True)
class ArchiveSuggestionRow:
    """A hero whose live matchups are illegal now: the archive offer for them."""

    hero: str
    label: str
    reason: str
    plans: int
    """How many plans of the hero would be archived."""


@dataclass(frozen=True)
class MatchupsTabView:
    """Everything the Matchups tab shows; ``message`` replaces the list.

    ``suggested`` are the new heroes offered; ``archive_notices`` and
    ``restore_notices`` are display lines until dismissed.
    """

    rows: tuple[MatchupRowView, ...] = ()
    not_started: tuple[HeroEntry, ...] = ()
    unreleased: tuple[UnreleasedHero, ...] = ()
    message: str | None = None
    suggested: tuple[HeroEntry, ...] = ()
    archived: tuple[ArchivedRow, ...] = ()
    archive_notices: tuple[str, ...] = ()
    restore_notices: tuple[str, ...] = ()
    covered: tuple[CoveredHero, ...] = ()
    """The heroes without a matchup that a class or tag matchup covers."""
    archive_suggestions: tuple[ArchiveSuggestionRow, ...] = ()
    """Heroes with live matchups that are illegal now (archiving is a suggestion)."""
    deck_target: int = 60
    """The match deck size the format asks for (``FormatRules.min_match_deck``)."""

    @property
    def all_started_text(self) -> str:
        """What an empty Not started list says."""
        if self.covered:
            return "Every released hero has a matchup or is covered by one."
        return "Every released hero has a matchup."

    @property
    def counts(self) -> Mapping[MatchupStatus, int]:
        """Return the number of rows per listed status (never Archived)."""
        counts = dict.fromkeys((MatchupStatus.READY, MatchupStatus.NEEDS_ATTENTION), 0)
        for row in self.rows:
            counts[row.status] += 1
        return counts


# --- The result ---------------------------------------------------------------


@dataclass(frozen=True)
class ResultView:
    """A resolved matchup: Out, In, the loadout and the whole match deck."""

    outs: tuple[tuple[int, CardKey], ...]
    ins: tuple[tuple[int, CardKey], ...]
    loadout: tuple[LoadoutRow, ...]
    match_deck_count: int
    turn_order: str
    full_deck: tuple[ZoneList, ...]


def _counted(counts: Counter[CardKey]) -> tuple[tuple[int, CardKey], ...]:
    return tuple((count, key) for key, count in sorted(counts.items()))


def _full_deck(match_deck: Counter[CardKey]) -> tuple[ZoneList, ...]:
    lists: list[ZoneList] = []
    for pitch in _PITCH_ORDER:
        counts = {k: n for k, n in match_deck.items() if k.pitch is pitch}
        if counts:
            lines = tuple(ZoneLine(n, key) for key, n in sorted(counts.items()))
            lists.append(ZoneList(_PITCH_LABELS[pitch], sum(counts.values()), lines))
    return tuple(lists)


def result_view(
    result: MatchupResult,
    cards: CardDatabase,
    deck_default: TurnOrder | None = None,
) -> ResultView:
    """Return Out / In against the start, the loadout rows and the full deck."""
    ins, outs = _deck_changes(result)
    match_deck = result.resolved.config.match_deck
    if result.matchup.key.built_in and deck_default is not None:
        turn, preferred = turn_columns(result, deck_default)
        turn = f"{turn} · {preferred.lower()}"
    else:
        turn = turn_text(
            result.matchup.turn_order,
            deck_default,
            result.tags.turn_order(result.matchup.hero),
        )
    return ResultView(
        outs=_counted(outs),
        ins=_counted(ins),
        loadout=_loadout_rows(result, cards),
        match_deck_count=match_deck.total(),
        turn_order=turn,
        full_deck=_full_deck(match_deck),
    )


# --- Flags --------------------------------------------------------------------


@dataclass(frozen=True)
class FlagView:
    """One flag of the page: ``pair`` is set for stacking flags."""

    level: FlagLevel
    kind: str
    message: str
    fingerprint: str
    pair: RulePair | None = None


@dataclass(frozen=True)
class FlagsView:
    """Open flags (block Ready), infos and the acknowledged warnings."""

    open: tuple[FlagView, ...]
    infos: tuple[FlagView, ...]
    acknowledged: tuple[FlagView, ...]


def _pair_of(result: MatchupResult, flag: Flag) -> RulePair | None:
    for found in result.resolved.stacking:
        if found.flag == flag:
            return found.pair
    return None


def _open_view(result: MatchupResult, flag: Flag) -> FlagView:
    pair = _pair_of(result, flag) if flag.code == STACKING else None
    if flag.level is FlagLevel.ERROR:
        kind = KIND_ERROR
    elif flag.code == STACKING:
        kind = KIND_STACKING
    elif flag.code == MATCH_DECK_OVER:
        kind = KIND_FAT_DECK
    else:
        kind = KIND_WARNING
    return FlagView(flag.level, kind, flag.message, flag.fingerprint, pair)


def flag_views(result: MatchupResult, pair_acks: Collection[RulePair]) -> FlagsView:
    """Classify the flags; the fat-deck warning is never listed as acknowledged."""
    config_flags = tuple(result.resolved.config.flags)
    matchup = result.matchup
    acked_prints = matchup.acknowledged_fingerprints
    acknowledged = [
        FlagView(f.level, KIND_WARNING, f.message, f.fingerprint)
        for f in config_flags
        if f.level is FlagLevel.WARNING
        and f.code != STACKING
        and f.fingerprint in acked_prints
        and not (f.code == MATCH_DECK_OVER and matchup.fat_deck)
    ]
    acknowledged.extend(
        FlagView(
            found.flag.level,
            KIND_STACKING,
            found.flag.message,
            found.flag.fingerprint,
            found.pair,
        )
        for found in result.resolved.stacking
        if found.pair in pair_acks
    )
    return FlagsView(
        open=tuple(_open_view(result, f) for f in result.open_flags),
        infos=tuple(
            FlagView(f.level, KIND_INFO, f.message, f.fingerprint)
            for f in config_flags
            if f.level is FlagLevel.INFO
        ),
        acknowledged=tuple(acknowledged),
    )


# --- The page -----------------------------------------------------------------


@dataclass(frozen=True)
class MatchupPageView:
    """Everything the matchup page shows; ``message`` replaces ``result``/``flags``.

    ``turn_order`` is the matchup's own value (``None``: ``tag_turn_order``, else
    ``deck_turn_default``, applies); the other stored fields feed the settings.
    ``plan`` is the plan shown, ``label`` what the page shows for its hero.
    ``plans`` are all the hero's plans, in their order.
    """

    title: str
    plan: PlanKey
    label: str
    full_name: str | None = None
    """The caption under the title; ``None`` when the label is the full name."""
    status: MatchupStatus | None = None
    archived_reason: str | None = None
    """Why the matchup is archived (live), ``None`` when it is not."""
    reasons: tuple[str, ...] = ()
    turn_order: TurnOrder | None = None
    deck_turn_default: TurnOrder = TurnOrder.FIRST
    tag_turn_order: TurnOrder | None = None
    """What the opponent's built-in turn-order tag sets (``None``: no tag)."""
    note: str = ""
    fat_deck: bool = False
    fat_deck_option: bool = False
    """Whether the format has fat-deck matchups (CC only)."""
    fabrary_name: str | None = None
    result: ResultView | None = None
    flags: FlagsView | None = None
    message: str | None = None
    plans: tuple[PlanKey, ...] = ()
    preference: str = ""
    """A built-in variant's info box (``preference_text``), else ""."""
    target: TargetPage | None = None
    """Set for a class, talent or tag matchup."""
    editor: PlanEditorView | None = None
    """What the in-place editor lists; ``None`` with a ``message``."""
    without_hero: bool = False
    """Whether it is an imported matchup whose hero is not picked yet."""
    heroes_to_pick: tuple[HeroEntry, ...] = ()
    """For a matchup without a hero: the heroes that can take its plain plan."""
    deck_target: int = 60
    """The match deck size the format asks for (``FormatRules.min_match_deck``)."""

    @property
    def shown(self) -> str:
        """What the page calls this plan: the hero label and the variant's name."""
        return self.plan.display(self.label)


# --- The editor ---------------------------------------------------------------


@dataclass(frozen=True)
class EditorLine:
    """One deck card of the in-place editor.

    ``main`` and ``side`` are the decklist's copies, ``now`` the plan's match-deck
    copies and ``start`` the default configuration's. A copy count may go from
    ``min_now`` (the card's ``main`` copies when it is tagged ``core``, else 0) up
    to ``main + side``.
    """

    key: CardKey
    main: int
    side: int
    now: int
    start: int
    min_now: int
    shared: str = ""
    """The id of the shared swap the plan reads for the card, "" for none."""

    @property
    def changed(self) -> bool:
        """Whether this plan plays another number of copies than the default."""
        return self.now != self.start


@dataclass(frozen=True)
class EquipSlot:
    """One worn item of the plan and what can be worn in its place.

    ``options`` are the deck's other equipment and weapons that a swap accepts
    (the same check the swap itself makes).
    """

    group: str
    icon: str
    worn: CardKey
    options: tuple[CardKey, ...]


@dataclass(frozen=True)
class PlanEditorView:
    """What the editor lists: sideboard cards, main deck cards, worn equipment.

    Cards are sorted changed first, then by key.
    """

    sideboard: tuple[EditorLine, ...]
    main: tuple[EditorLine, ...]
    equipment: tuple[EquipSlot, ...]


def editor_lines(
    main: Mapping[CardKey, int],
    side: Mapping[CardKey, int],
    now: Mapping[CardKey, int],
    start: Mapping[CardKey, int],
    core: Collection[CardKey],
) -> tuple[tuple[EditorLine, ...], tuple[EditorLine, ...]]:
    """Return the sideboard lines and the main deck lines, changed first.

    A card with copies in the main deck is a main deck line, one only in the
    sideboard a sideboard line.
    """
    keys = sorted({*main, *side})
    lines = [
        EditorLine(
            key,
            main.get(key, 0),
            side.get(key, 0),
            now.get(key, 0),
            start.get(key, 0),
            main.get(key, 0) if key in core else 0,
        )
        for key in keys
    ]

    def order(line: EditorLine) -> tuple[bool, CardKey]:
        return not line.changed, line.key

    return (
        tuple(sorted((x for x in lines if not x.main), key=order)),
        tuple(sorted((x for x in lines if x.main), key=order)),
    )


# --- The rules section ----------------------------------------------------------


@dataclass(frozen=True)
class MatchupRuleRow:
    """One rule of the matchup page's rules section."""

    rule_id: str
    title: str
    caption: str | None
    """The action summary under a named rule's title; ``None`` when unnamed."""
    enabled: bool
    number: int | None = None
    """General rules: the 1-based place among all general rules of the deck."""
    condition: str = ""
    shared: str = ""
    """Hero rules: the other plans of the hero that have it on ("" for none)."""


@dataclass(frozen=True)
class MatchupRulesView:
    """The hero's own rules and the general rules that match the hero."""

    hero_rules: tuple[MatchupRuleRow, ...] = ()
    general: tuple[MatchupRuleRow, ...] = ()
    general_total: int = 0
    """All general rules of the deck (for "2 of 3")."""
    several: bool = False
    """Whether the hero has plans to share its rules with, or only a variant."""


def _rule_row(
    rule: Rule,
    matchup: Matchup,
    role_names: Collection[str],
    number: int | None = None,
) -> MatchupRuleRow:
    condition = rule.condition
    return MatchupRuleRow(
        rule_id=rule.id,
        title=rule_label(rule, role_names),
        caption=rule_label(rule.replace(name=None), role_names) if rule.name else None,
        enabled=matchup.is_enabled(rule),
        number=number,
        condition="" if condition is None else rule_views.condition_text(condition),
    )


def _shared(rule: Rule, matchup: Matchup, siblings: Iterable[Matchup]) -> str:
    others = [m.key for m in siblings if m.key != matchup.key and m.is_enabled(rule)]
    if not others:
        return ""
    lead = "Also on in" if matchup.is_enabled(rule) else "On in"
    return f"{lead}: {rule_views.plan_names(sorted(others))}"


def rule_rows(
    matchup: Matchup,
    rules: Iterable[Rule],
    tags: DeckTags,
    hero_card: Card | None,
    siblings: Iterable[Matchup] = (),
) -> MatchupRulesView:
    """Return the rules section: the hero's rules and the matching general ones.

    ``siblings`` are the hero's plans. Without a ``hero_card`` (a hero gone from
    the card data) general rules are matched by the hero's opponent tags only.
    """
    all_rules = tuple(rules)
    plans = tuple(siblings)
    hero_tags = tags.opponent_tags(matchup.hero)
    general = [r for r in sorted(all_rules, key=rule_order) if r.hero is None]
    return MatchupRulesView(
        hero_rules=tuple(
            replace(
                _rule_row(r, matchup, tags.role_tag_names),
                shared=_shared(r, matchup, plans),
            )
            for r in matchup.hero_rules(all_rules)
        ),
        general=tuple(
            _rule_row(rule, matchup, tags.role_tag_names, number)
            for number, rule in enumerate(general, start=1)
            if applies(rule, matchup.hero, hero_tags, hero_card)
        ),
        general_total=len(general),
        several=len(plans) > 1 or matchup.kind is not PlanKind.PLAIN,
    )


# --- Deleting a plan ----------------------------------------------------------


@dataclass(frozen=True)
class DeleteDialog:
    """What the delete confirmation says: ``confirm`` is the button's label."""

    title: str
    text: str
    confirm: str


def _count(count: int, one: str, many: str) -> str:
    return f"1 {one}" if count == 1 else f"{count} {many}"


def _pairs_text(pairs: int) -> str:
    if not pairs:
        return ""
    what = _count(
        pairs, "acknowledged stacking warning", "acknowledged stacking warnings"
    )
    verb = "goes" if pairs == 1 else "go"
    return f" {what} of those rules {verb} too."


@dataclass(frozen=True)
class DeleteFacts:
    """What the delete wording depends on, besides the plan and its label."""

    hero_rules: int
    """Rules of the opponent deleted with the plan."""
    pairs: int
    """Acknowledged stacking pairs that name one of those rules."""
    last: bool
    """It is the opponent's only plan."""
    unreleased: bool
    """The opponent is not released yet."""
    is_target: bool
    """The opponent is a class, talent or tag, not a hero."""
    plan_count: int
    """How many plans the opponent has."""


def delete_dialog(plan: PlanKey, label: str, facts: DeleteFacts) -> DeleteDialog:
    """Return the delete confirmation of ``plan``, the opponent shown as ``label``."""
    noun = "rule" if facts.is_target else "hero rule"
    rules = _count(facts.hero_rules, noun, f"{noun}s")
    if facts.last:
        text = "Its notes, turn order, toggles and acknowledgments go with it"
        if facts.hero_rules:
            text += f", and so do its {rules}"
        text += f".{_pairs_text(facts.pairs)}"
        if not facts.is_target:
            where = "Unreleased" if facts.unreleased else "Not started"
            text += f" {label} goes back to {where}."
    else:
        text = "Its note and settings are removed."
        if facts.hero_rules:
            verb = "is" if facts.hero_rules == 1 else "are"
            text += f" {rules} used by no other plan {verb} deleted too."
        text += _pairs_text(facts.pairs)
    text += " This can't be undone."
    if facts.plan_count == 1 and not plan.suffix:
        return DeleteDialog(
            f"Delete the matchup against {label}?", text, "Delete matchup"
        )
    return DeleteDialog(f"Delete {plan.display(label)}?", text, "Delete plan")
